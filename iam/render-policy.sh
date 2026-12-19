#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Render a least-privilege policy template for a specific cluster.
#
# Usage:
#   iam/render-policy.sh [--platform parallelcluster|pcs] <cluster> <region> [account-id] [s3-bucket] > out.json
#
# --platform parallelcluster, the default, renders the policy of a
# ParallelCluster head node (monitoring-head-node-policy.json). <cluster> is
# the cluster's name.
# --platform pcs renders the policy of an AWS PCS login node
# (monitoring-login-node-policy.json). <cluster> is the cluster's ID
# (pcs_...), not its name: the ID is what the cluster's ARN and the names of
# its Grafana parameters hold.
#
# If account-id is omitted, it's pulled from sts get-caller-identity.
# s3-bucket is optional: pass it only if you host post-install.sh in your
# own S3 bucket, to grant read access to that bucket. Without it, the S3
# statement is removed.
#
set -euo pipefail

USAGE="usage: $0 [--platform parallelcluster|pcs] <cluster> <region> [account] [s3-bucket]"
PLATFORM="parallelcluster"
case "${1:-}" in
    --platform)
        if [[ $# -lt 2 ]]; then
            echo "${USAGE}" >&2
            exit 1
        fi
        PLATFORM="$2"
        shift 2
        ;;
    --platform=*)
        PLATFORM="${1#--platform=}"
        shift
        ;;
esac
# The template, and the name of its placeholder for the cluster.
case "${PLATFORM}" in
    parallelcluster) TEMPLATE="monitoring-head-node-policy.json"; CLUSTER_PLACEHOLDER="ClusterName" ;;
    pcs)             TEMPLATE="monitoring-login-node-policy.json"; CLUSTER_PLACEHOLDER="ClusterId" ;;
    *)
        echo "--platform must be parallelcluster or pcs, not '${PLATFORM}'" >&2
        echo "${USAGE}" >&2
        exit 1
        ;;
esac
CLUSTER="${1:?${USAGE}}"
REGION="${2:?${USAGE}}"
if [[ "${PLATFORM}" == pcs && ! "${CLUSTER}" =~ ^pcs_[a-z0-9]+$ ]]; then
    echo "AWS PCS needs the cluster ID (pcs_...), not its name: '${CLUSTER}' is not an ID." \
         "\`aws pcs list-clusters --region ${REGION}\` prints the name and the ID of each cluster" >&2
    exit 1
fi
ACCOUNT="${3:-$(aws sts get-caller-identity --query Account --output text)}"
S3_BUCKET="${4:-}"

PARTITION="aws"
[[ "${REGION}" == us-gov-* ]] && PARTITION="aws-us-gov"
[[ "${REGION}" == cn-* ]]     && PARTITION="aws-cn"

TEMPLATE="$(dirname "$0")/${TEMPLATE}"

# Render, substituting all ${Var} placeholders.
# If S3_BUCKET is empty, strip the S3 statement block entirely.
python3 - "$TEMPLATE" "$CLUSTER_PLACEHOLDER" "$CLUSTER" "$REGION" "$ACCOUNT" "$PARTITION" "$S3_BUCKET" <<'PY'
import json, sys, re
template_path, cluster_placeholder, cluster, region, account, partition, s3_bucket = sys.argv[1:8]
p = json.load(open(template_path))
# Remove the S3 statement if no bucket provided
if not s3_bucket:
    p['Statement'] = [s for s in p['Statement'] if s.get('Sid') != 'S3ReadPostInstallBucketOnly']
text = json.dumps(p, indent=2)
for k, v in {
    cluster_placeholder: cluster,
    'Region': region,
    'AccountId': account,
    'Partition': partition,
    'PostInstallBucket': s3_bucket or 'PLACEHOLDER',
}.items():
    text = text.replace('${' + k + '}', v)
# Validate it's still valid JSON
json.loads(text)
print(text)
PY
