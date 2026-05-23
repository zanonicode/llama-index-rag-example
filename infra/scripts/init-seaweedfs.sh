#!/bin/sh
# Create the S3-compatible bucket on SeaweedFS.
# Idempotent — `mb` on an existing bucket exits non-zero, swallowed with `|| true`.

set -e

BUCKET="${SEAWEEDFS_BUCKET:-dataops-lake}"
ENDPOINT="http://seaweedfs:8333"

echo "Waiting for SeaweedFS at ${ENDPOINT}..."
# SeaweedFS exposes /cluster/status on the master port 9333.
until aws --endpoint-url "${ENDPOINT}" s3 ls > /dev/null 2>&1; do
    sleep 2
done

echo "Creating bucket s3://${BUCKET}..."
aws --endpoint-url "${ENDPOINT}" s3 mb "s3://${BUCKET}" 2>/dev/null || true

echo "SeaweedFS bucket '${BUCKET}' ready."
