# Data Retention Policy

**Owner:** team-platform
**Version:** 1.2
**Effective date:** 2026-01-01
**Compliance:** LGPD (Lei Geral de Proteção de Dados, Brazil)

---

## 1. Scope

This policy governs how long data is retained inside the DataOps Knowledge Hub and downstream systems, who is responsible for enforcing retention, and how data is purged at end-of-life.

It applies to all data classifications stored in PostgreSQL, MongoDB, Qdrant, Neo4j, and SeaweedFS (Data Lake).

## 2. Classifications & Retention Periods

| Classification | Examples | Retention | Storage Tier | Responsible Team |
|---------------|----------|-----------|--------------|------------------|
| **PII (Personal Identifiable Information)** | Customer name, email, address | **90 days** after account closure | Postgres `customers`, Mongo `user_activity` | team-platform |
| **Transactional / Financial** | Orders, invoices, payments | **7 years** (LGPD + tax requirement) | Postgres `orders`, `fact_revenue` | team-billing |
| **Operational Logs** | Pipeline runs, error logs, audit trails | **30 days** hot, **180 days** cold | Mongo `event_logs`, SeaweedFS | team-platform |
| **Application Metrics** | Query latency, throughput | **14 days** raw, aggregated indefinitely | Qdrant, Grafana | team-platform |
| **Internal Documentation** | Runbooks, governance, dictionaries | Indefinite (versioned) | SeaweedFS `governance/` | team-platform |

## 3. Deletion Procedures

1. **Soft-delete window (T-30 days):** rows/objects flagged `to_purge=true`; user can still request restoration.
2. **Hard-delete (T-0):** the nightly `purge_expired_data` job hard-deletes rows and cascades to dependent tables/objects.
3. **Cryptographic erasure:** SeaweedFS objects in encrypted buckets are deleted by destroying the per-object key (preferred for PII at scale).
4. **Audit log:** every deletion writes an entry to `event_logs` with `action=purge`, the table/collection, count of records, and operator (system or user).

## 4. Compliance Requirements (LGPD)

- **Right to erasure (Art. 18, VI):** customers may request deletion of their PII; SLA for processing is **15 calendar days**.
- **Right to portability (Art. 18, V):** PII export must be available in JSON or CSV within **15 calendar days**.
- **Data minimization (Art. 6, III):** any new field collected requires DPO (Data Protection Officer) sign-off and a documented purpose.
- **Cross-border transfer:** any data leaving Brazilian regions requires explicit consent; default region is `sa-east-1`.

## 5. Responsible Teams

| Responsibility | Team | Slack |
|---------------|------|-------|
| Policy ownership and review | team-platform | `#platform-eng` |
| Financial-data retention enforcement | team-billing | `#billing-eng` |
| Operational-log retention | team-platform | `#platform-eng` |
| LGPD requests (DPO routing) | team-platform | `#privacy` |

## 6. Review Cadence

- Policy reviewed **annually** by team-platform and Legal.
- Retention windows reviewed **quarterly** against storage cost and compliance audits.
- All changes require a PR against this document with sign-off from the DPO.

---

*See also: `sla-definitions.md`, `incident-response-runbook.md`, `data-dictionary.csv`.*
