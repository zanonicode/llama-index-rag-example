"""Brain engine — natural-language → Cypher → Neo4j traversal."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from llama_index.core.prompts import PromptTemplate
from neo4j import GraphDatabase
from neo4j.exceptions import CypherSyntaxError, Neo4jError, ServiceUnavailable
from pydantic import BaseModel, Field

from src.engines.config import EngineConfig, configure_llamaindex
from src.schemas.domain import DependencyChain
from src.schemas.query import BrainQueryResult

log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Schema + few-shot prompt context — kept in code (not env) so the prompt is
# versioned alongside the graph structure it describes.
# ─────────────────────────────────────────────────────────────────────────────

GRAPH_SCHEMA = """
Nodes:
- (:Team {name, slack_channel})
- (:Pipeline {name, schedule, owner, sla_minutes})
- (:Table {name, schema, database, row_count})
- (:Dashboard {name, tool, owner, refresh_frequency})

Relationships:
- (:Team)-[:OWNS]->(:Pipeline)
- (:Team)-[:OWNS]->(:Table)
- (:Pipeline)-[:READS_FROM]->(:Table)
- (:Pipeline)-[:WRITES_TO]->(:Table)
- (:Pipeline)-[:FEEDS]->(:Pipeline)
- (:Table)-[:USED_BY]->(:Dashboard)
""".strip()

FEW_SHOTS = """
Examples:

Q: What pipelines does team-billing own?
Cypher: MATCH (t:Team {name:'team-billing'})-[:OWNS]->(p:Pipeline) RETURN p.name AS pipeline

Q: What would be impacted if the orders table goes down?
Cypher: MATCH (t:Table {name:'orders'})<-[:READS_FROM]-(p:Pipeline)
        OPTIONAL MATCH (p)-[:WRITES_TO]->(t2:Table)-[:USED_BY]->(d:Dashboard)
        OPTIONAL MATCH (p)-[:FEEDS*1..3]->(p2:Pipeline)
        RETURN p.name AS pipeline, collect(DISTINCT t2.name) AS tables,
               collect(DISTINCT d.name) AS dashboards, collect(DISTINCT p2.name) AS downstream_pipelines

Q: Show the lineage of fact_revenue.
Cypher: MATCH path=(source)-[:READS_FROM|WRITES_TO|FEEDS*1..5]->(t:Table {name:'fact_revenue'})
        RETURN [n IN nodes(path) | coalesce(n.name, '?')] AS lineage
""".strip()


CYPHER_GEN_PROMPT = PromptTemplate(
    """You translate questions about a data-platform graph into Cypher.

Schema:
{schema}

{examples}

Rules:
- Return only the Cypher query in the `cypher` field. No prose, no markdown fences.
- If the question is about downstream impact, dependencies, or lineage,
  set `needs_dependency_walk` to true.
- Use only the node labels and relationship types from the schema.
- If the question cannot be answered from this graph, return an empty
  cypher string and set `needs_dependency_walk` to false.

Question: {question}
"""
)


SYNTHESIS_PROMPT = PromptTemplate(
    """You answer questions about a data-platform graph.

Question: {question}

The Cypher query that was executed:
{cypher}

Result rows (up to 50, JSON-like):
{rows}

Produce a JSON object with:
- summary: a natural-language answer to the question
- relationships_found: a list of short strings describing key relationships
  surfaced by the rows (e.g. "Pipeline etl_billing_daily FEEDS analytics_revenue_agg")
- dependency_chain: include only when the question is about downstream
  impact or lineage. Use the originating entity name as `source`. Populate
  downstream_pipelines / downstream_tables / downstream_dashboards /
  impacted_teams from the rows. Use [] for lists with no entries. Omit
  this field (set to null) for non-dependency questions.
"""
)


# ─────────────────────────────────────────────────────────────────────────────
# Structured-output models (LLM-side, distinct from the API-facing schemas)
# ─────────────────────────────────────────────────────────────────────────────


class _CypherGeneration(BaseModel):
    cypher: str = Field(description="The Cypher query to execute, or empty if unanswerable")
    needs_dependency_walk: bool = Field(
        default=False,
        description="True when the question is about downstream impact, lineage, or dependencies",
    )


class _BrainSynthesis(BaseModel):
    summary: str = Field(description="Natural-language answer derived from the rows")
    relationships_found: list[str] = Field(
        default_factory=list,
        description="Short human-readable descriptions of key relationships",
    )
    dependency_chain: Optional[DependencyChain] = Field(
        default=None,
        description="Populated only for dependency / impact / lineage questions",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Engine
# ─────────────────────────────────────────────────────────────────────────────


def _strip_fence(cypher: str) -> str:
    """LLMs sometimes wrap their output in ```cypher fences despite instructions."""
    s = cypher.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("cypher"):
            s = s[len("cypher") :]
    return s.strip()


class BrainEngine:
    """LLM-generated Cypher executed against Neo4j, with structured synthesis."""

    def __init__(self, config: EngineConfig) -> None:
        self.config = config
        llm, _ = configure_llamaindex(config)
        self._llm = llm
        self._driver = GraphDatabase.driver(
            config.neo4j_uri,
            auth=(config.neo4j_user, config.neo4j_password),
        )

    def close(self) -> None:
        self._driver.close()

    def _run_cypher(self, cypher: str) -> list[dict]:
        with self._driver.session() as session:
            result = session.run(cypher)
            return [dict(record) for record in result]

    async def query(self, question: str) -> BrainQueryResult:
        try:
            return await asyncio.wait_for(
                self._query_inner(question),
                timeout=self.config.query_timeout_seconds,
            )
        except asyncio.TimeoutError:
            log.warning("brain query timed out: %s", question)
            return BrainQueryResult(
                cypher_query_executed="",
                summary=f"Query timed out after {self.config.query_timeout_seconds}s.",
                nodes_traversed=0,
                relationships_found=[],
                dependency_chain=None,
            )

    async def _query_inner(self, question: str) -> BrainQueryResult:
        # 1) Generate Cypher
        try:
            gen: _CypherGeneration = await self._llm.astructured_predict(
                _CypherGeneration,
                CYPHER_GEN_PROMPT,
                schema=GRAPH_SCHEMA,
                examples=FEW_SHOTS,
                question=question,
            )
        except Exception as exc:  # noqa: BLE001 — surface as a graceful result
            log.warning("brain cypher generation failed: %s", exc)
            return BrainQueryResult(
                cypher_query_executed="",
                summary=f"Could not generate Cypher: {exc}",
                nodes_traversed=0,
                relationships_found=[],
            )

        cypher = _strip_fence(gen.cypher)
        if not cypher:
            return BrainQueryResult(
                cypher_query_executed="",
                summary="The question doesn't map to anything in the graph schema.",
                nodes_traversed=0,
                relationships_found=[],
            )

        # 2) Execute
        try:
            rows = await asyncio.to_thread(self._run_cypher, cypher)
        except (CypherSyntaxError, Neo4jError) as exc:
            log.warning("brain cypher execution failed: %s", exc)
            return BrainQueryResult(
                cypher_query_executed=cypher,
                summary=f"Cypher execution failed: {exc}",
                nodes_traversed=0,
                relationships_found=[],
            )
        except ServiceUnavailable as exc:
            raise RuntimeError(f"Neo4j unreachable at {self.config.neo4j_uri}: {exc}") from exc

        # 3) Synthesize (structured)
        try:
            synth: _BrainSynthesis = await self._llm.astructured_predict(
                _BrainSynthesis,
                SYNTHESIS_PROMPT,
                question=question,
                cypher=cypher,
                rows=str(rows[:50]),
            )
        except Exception as exc:  # noqa: BLE001 — fall back to a minimal answer
            log.warning("brain synthesis failed: %s", exc)
            return BrainQueryResult(
                cypher_query_executed=cypher,
                summary=f"Executed Cypher but synthesis failed: {exc}",
                nodes_traversed=len(rows),
                relationships_found=[],
            )

        return BrainQueryResult(
            cypher_query_executed=cypher,
            summary=synth.summary,
            nodes_traversed=len(rows),
            relationships_found=synth.relationships_found,
            dependency_chain=synth.dependency_chain if gen.needs_dependency_walk else None,
        )
