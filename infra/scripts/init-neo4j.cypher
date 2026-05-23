// DataOps Knowledge Hub — Neo4j Schema + Seed (Brain)
// Constraints (uniqueness)
CREATE CONSTRAINT pipeline_name  IF NOT EXISTS FOR (p:Pipeline)  REQUIRE p.name IS UNIQUE;
CREATE CONSTRAINT table_name     IF NOT EXISTS FOR (t:Table)     REQUIRE t.name IS UNIQUE;
CREATE CONSTRAINT dashboard_name IF NOT EXISTS FOR (d:Dashboard) REQUIRE d.name IS UNIQUE;
CREATE CONSTRAINT team_name      IF NOT EXISTS FOR (tm:Team)     REQUIRE tm.name IS UNIQUE;

// Teams — `n.` prefix is required: SET inside ON CREATE refers to node properties
// via the bound variable, not bare names (those would be undefined identifiers).
MERGE (n:Team {name: 'team-billing'})   ON CREATE SET n.slack_channel = '#billing-eng';
MERGE (n:Team {name: 'team-analytics'}) ON CREATE SET n.slack_channel = '#analytics';
MERGE (n:Team {name: 'team-platform'})  ON CREATE SET n.slack_channel = '#platform-eng';

// Tables
MERGE (n:Table {name: 'customers'})      ON CREATE SET n.schema = 'public',    n.database = 'dataops',   n.row_count = 5000;
MERGE (n:Table {name: 'orders'})         ON CREATE SET n.schema = 'public',    n.database = 'dataops',   n.row_count = 50000;
MERGE (n:Table {name: 'products'})       ON CREATE SET n.schema = 'public',    n.database = 'dataops',   n.row_count = 200;
MERGE (n:Table {name: 'fact_revenue'})   ON CREATE SET n.schema = 'analytics', n.database = 'warehouse', n.row_count = 120000;
MERGE (n:Table {name: 'dim_customers'})  ON CREATE SET n.schema = 'analytics', n.database = 'warehouse', n.row_count = 5000;

// Pipelines
MERGE (n:Pipeline {name: 'etl_billing_daily'})     ON CREATE SET n.schedule = '0 3 * * *', n.owner = 'team-billing',   n.sla_minutes = 45;
MERGE (n:Pipeline {name: 'etl_orders_hourly'})     ON CREATE SET n.schedule = '0 * * * *', n.owner = 'team-billing',   n.sla_minutes = 15;
MERGE (n:Pipeline {name: 'etl_customer_sync'})     ON CREATE SET n.schedule = '0 6 * * *', n.owner = 'team-platform',  n.sla_minutes = 30;
MERGE (n:Pipeline {name: 'analytics_revenue_agg'}) ON CREATE SET n.schedule = '0 5 * * *', n.owner = 'team-analytics', n.sla_minutes = 60;

// Dashboards
MERGE (n:Dashboard {name: 'Revenue Overview'})  ON CREATE SET n.tool = 'Metabase', n.owner = 'team-analytics', n.refresh_frequency = 'hourly';
MERGE (n:Dashboard {name: 'Customer Health'})   ON CREATE SET n.tool = 'Metabase', n.owner = 'team-billing',   n.refresh_frequency = 'daily';
MERGE (n:Dashboard {name: 'Pipeline Monitor'})  ON CREATE SET n.tool = 'Grafana',  n.owner = 'team-platform',  n.refresh_frequency = 'realtime';

// Relationships — Pipeline reads/writes
MATCH (p:Pipeline {name: 'etl_billing_daily'}),     (t:Table {name: 'orders'})        MERGE (p)-[:READS_FROM]->(t);
MATCH (p:Pipeline {name: 'etl_billing_daily'}),     (t:Table {name: 'fact_revenue'})  MERGE (p)-[:WRITES_TO]->(t);
MATCH (p:Pipeline {name: 'etl_orders_hourly'}),     (t:Table {name: 'orders'})        MERGE (p)-[:READS_FROM]->(t);
MATCH (p:Pipeline {name: 'etl_customer_sync'}),     (t:Table {name: 'customers'})     MERGE (p)-[:READS_FROM]->(t);
MATCH (p:Pipeline {name: 'etl_customer_sync'}),     (t:Table {name: 'dim_customers'}) MERGE (p)-[:WRITES_TO]->(t);
MATCH (p:Pipeline {name: 'analytics_revenue_agg'}), (t:Table {name: 'fact_revenue'})  MERGE (p)-[:READS_FROM]->(t);

// Relationships — Pipeline feeds pipeline
MATCH (a:Pipeline {name: 'etl_billing_daily'}),    (b:Pipeline {name: 'analytics_revenue_agg'}) MERGE (a)-[:FEEDS]->(b);
MATCH (a:Pipeline {name: 'etl_customer_sync'}),    (b:Pipeline {name: 'analytics_revenue_agg'}) MERGE (a)-[:FEEDS]->(b);

// Relationships — Table used by dashboard
MATCH (t:Table {name: 'fact_revenue'}),  (d:Dashboard {name: 'Revenue Overview'})  MERGE (t)-[:USED_BY]->(d);
MATCH (t:Table {name: 'dim_customers'}), (d:Dashboard {name: 'Customer Health'})   MERGE (t)-[:USED_BY]->(d);
MATCH (t:Table {name: 'orders'}),        (d:Dashboard {name: 'Pipeline Monitor'})  MERGE (t)-[:USED_BY]->(d);

// Relationships — Team owns
MATCH (tm:Team {name: 'team-billing'}),   (p:Pipeline {name: 'etl_billing_daily'})    MERGE (tm)-[:OWNS]->(p);
MATCH (tm:Team {name: 'team-billing'}),   (p:Pipeline {name: 'etl_orders_hourly'})    MERGE (tm)-[:OWNS]->(p);
MATCH (tm:Team {name: 'team-platform'}),  (p:Pipeline {name: 'etl_customer_sync'})    MERGE (tm)-[:OWNS]->(p);
MATCH (tm:Team {name: 'team-analytics'}), (p:Pipeline {name: 'analytics_revenue_agg'}) MERGE (tm)-[:OWNS]->(p);
MATCH (tm:Team {name: 'team-billing'}),   (t:Table {name: 'orders'})    MERGE (tm)-[:OWNS]->(t);
MATCH (tm:Team {name: 'team-platform'}),  (t:Table {name: 'customers'}) MERGE (tm)-[:OWNS]->(t);
MATCH (tm:Team {name: 'team-analytics'}), (t:Table {name: 'fact_revenue'}) MERGE (tm)-[:OWNS]->(t);
