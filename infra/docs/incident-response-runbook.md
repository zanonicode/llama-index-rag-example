# Incident Response Runbook

**Owner:** team-platform
**Audience:** any engineer on-call for a data pipeline or dashboard
**Companion docs:** `sla-definitions.md`, `data-retention-policy.md`

---

## 1. Severity Classification

Use the **first matching** row from the table below. If unsure, classify *up* (higher severity) and downgrade later.

| Severity | Trigger examples |
|----------|------------------|
| **P1** | Revenue dashboard stale > 1 hour past SLA · Production data loss · PII leak · Auth outage |
| **P2** | Non-revenue pipeline failure · Partial data loss recoverable from replay · One downstream system degraded |
| **P3** | Pipeline slow (within SLA but trending bad) · Single non-critical dashboard broken · Data quality warning |
| **P4** | Cosmetic UI bug · Stale documentation · Non-blocking lint/warning in logs |

## 2. Communication Channels

| Channel | Purpose |
|---------|---------|
| **`#incidents`** | Active P1/P2 coordination. One thread per incident. |
| **`#data-quality`** | P3 triage and recurring quality issues. |
| **`#status-internal`** | Broadcast to all engineering when an incident is declared P1. |
| **PagerDuty** | P1/P2 paging. Schedules per team in `sla-definitions.md`. |
| **External status page** | Customer-facing; updated by the Incident Commander only. |

## 3. The First 15 Minutes (P1 / P2)

1. **Acknowledge the page** in PagerDuty within 5 minutes.
2. **Open a thread** in `#incidents` with: incident title, severity, suspected component, link to alert.
3. **Assign roles** explicitly in the thread:
   - **Incident Commander (IC)** — drives the response, owns comms.
   - **Operations lead** — runs the actual mitigation commands.
   - **Scribe** — keeps a timestamped log in the thread.
4. **Check dashboards** in this order: `Pipeline Monitor` (Grafana) → `Revenue Overview` (Metabase) → upstream source health.
5. **Determine blast radius**: which dashboards, which customer segments, which downstream pipelines (`MATCH (p:Pipeline)-[:FEEDS*]->(x) RETURN x` in Neo4j).

## 4. Rollback Procedures

### 4.1 Pipeline rollback

```bash
# Pause the failing scheduler
make pause PIPELINE=<name>

# Replay last-known-good run
make replay PIPELINE=<name> RUN_ID=<last-good-id>
```

### 4.2 Database rollback

- **Postgres:** point-in-time recovery via WAL replay; max RPO **5 minutes**. Coordinate with team-platform.
- **Neo4j:** restore from nightly snapshot in `s3://dataops-backups/neo4j/`.
- **SeaweedFS:** object versioning is enabled on `dataops-lake` — restore via `aws s3api list-object-versions` + `copy-object`.

### 4.3 Deploy rollback

```bash
# Revert the last release on Railway
railway rollback --service <service-name>
```

## 5. Resolution & Close-out

1. Confirm mitigation by re-running the failing job and watching it complete within SLA.
2. Post a one-line resolution summary in `#incidents`.
3. Update the status page (P1 only).
4. Open the **post-mortem ticket** within 24 hours.

## 6. Post-mortem Template

```markdown
# Post-mortem: <incident title>

**Date:** YYYY-MM-DD
**Severity:** P1 / P2
**Duration:** <start> → <end> (Xh Ym)
**Owner team:** team-...
**Incident Commander:** <name>

## Summary
One-paragraph description of what happened and customer impact.

## Timeline (BRT)
- HH:MM — alert fired
- HH:MM — acknowledged
- HH:MM — root cause identified
- HH:MM — mitigation applied
- HH:MM — resolved

## Root cause
Technical explanation. Avoid blame; focus on contributing factors.

## What went well
What helped us respond quickly.

## What went poorly
Where we lost time or made it worse.

## Action items
| # | Action | Owner | Due |
|---|--------|-------|-----|
| 1 | ... | @... | YYYY-MM-DD |
```

Post-mortems are **blameless**. Action items must be tracked to completion; review status at the weekly engineering sync.

---

*See also: `sla-definitions.md` for SLAs and escalation chains.*
