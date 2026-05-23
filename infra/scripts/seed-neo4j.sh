#!/bin/bash
# Seed the Neo4j graph from a sidecar container.
# Credentials and connection target come from env vars (.env).

set -e

: "${NEO4J_USER:?NEO4J_USER must be set}"
: "${NEO4J_PASSWORD:?NEO4J_PASSWORD must be set}"
NEO4J_ADDRESS="${NEO4J_ADDRESS:-bolt://neo4j:7687}"

echo "Waiting for Neo4j at ${NEO4J_ADDRESS}..."
until cypher-shell -a "${NEO4J_ADDRESS}" -u "${NEO4J_USER}" -p "${NEO4J_PASSWORD}" "RETURN 1" > /dev/null 2>&1; do
    sleep 3
done

echo "Applying init-neo4j.cypher..."
cypher-shell -a "${NEO4J_ADDRESS}" -u "${NEO4J_USER}" -p "${NEO4J_PASSWORD}" -f /scripts/init-neo4j.cypher

echo "Neo4j seeded successfully."
