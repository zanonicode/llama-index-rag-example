# SLA Definitions

**Owner:** team-platform
**Last updated:** 2026-02-15
**Applies to:** all production data pipelines and their downstream dashboards.

---

## 1. Pipeline SLAs

| Pipeline | Schedule | Uptime SLA | Max Latency | Owner | On-call |
|---------|----------|------------|-------------|-------|---------|
| `etl_billing_daily` | `0 3 * * *` (03:00 BRT daily) | **99.9 %** | **45 min** | team-billing | `#billing-eng` |
| `etl_orders_hourly` | `0 * * * *` (top of every hour) | **99.5 %** | **15 min** | team-billing | `#billing-eng` |
| `etl_customer_sync` | `0 6 * * *` (06:00 BRT daily) | **99.0 %** | **30 min** | team-platform | `#platform-eng` |
| `analytics_revenue_agg` | `0 5 * * *` (05:00 BRT daily) | **99.0 %** | **60 min** | team-analytics | `#analytics` |

**Latency** = time elapsed from scheduled start to successful completion. A run that completes after `max_latency` is an SLA breach even if it completes successfully.

**Uptime** = `successful_runs / scheduled_runs` over a rolling 30-day window.

## 2. Severity Levels

| Severity | Definition | Response time | Escalation |
|----------|-----------|---------------|------------|
| **P1 — Critical** | Pipeline failed on data feeding revenue reporting OR a P&L dashboard is stale | **15 min** | Page on-call + notify Eng Lead |
| **P2 — High** | Pipeline failed but no immediate revenue impact; or dashboard refresh > 2× SLA | **1 hour** | Slack on-call channel + ticket |
| **P3 — Medium** | Pipeline degraded (slow runs, partial data); SLA at risk for next run | **4 hours** | Ticket only, assign to owner team |
| **P4 — Low** | Cosmetic or non-urgent issue, no SLA risk | **next business day** | Ticket, no immediate action |

## 3. Escalation Procedures

### P1 — Critical

1. PagerDuty alerts the on-call engineer of the owning team.
2. If no acknowledgement in **5 minutes**, escalates to the Eng Lead.
3. If unacknowledged for **15 minutes**, escalates to the Director of Data.
4. A `#incidents` Slack thread is opened automatically with the alert payload.
5. Status page is updated within **10 minutes** of incident start.

### P2 — High

1. Slack notification to the owning team's on-call channel.
2. Ticket auto-created in the team's tracker with the alert context.
3. If unacknowledged for **2 hours**, escalates to a P1.

### P3 / P4

1. Ticket created and assigned via round-robin within the owning team.
2. Triaged at the next standup.

## 4. SLA Reporting

- A weekly digest of all SLA breaches is posted to `#data-quality` every Monday 09:00 BRT.
- Monthly SLA scorecards are reviewed in the engineering all-hands.
- Repeated breaches (3+ in a 30-day window) trigger a root-cause review.

---

*See also: `incident-response-runbook.md`, `data-retention-policy.md`.*
