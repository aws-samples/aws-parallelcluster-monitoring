#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Fetches IAM role credentials from IMDS and writes them where the
# containers that call AWS read them. Required because ParallelCluster's
# Imds.Secured=true restricts IMDS access to specific UIDs (root, ssm-user,
# etc.) — containers running as non-root can't reach IMDS directly.
#
# Runs as root on the host via systemd timer (every 5 minutes). Writes two
# files to /run/prometheus-ec2-creds, which compose/head.yml bind-mounts
# read-only into the prometheus, grafana and cloudwatch-exporter containers:
#   process.json  the credentials and their Expiration, in the format of
#                 credential_process. The containers' AWS SDKs get their
#                 credentials from credential_process (compose/aws-config),
#                 which prints this file. Each SDK keeps them until their
#                 Expiration, then runs the command again and gets the key
#                 that this script wrote last. A new key therefore needs no
#                 restart of the containers.
#   credentials   the same key in the format of the shared credentials file,
#                 which earlier releases gave the containers. Nothing in the
#                 stack reads it any more.
#
# REFRESH_CREDS_TEST_DIR: for tests only, a directory to write to instead of
# /run/prometheus-ec2-creds. The systemd unit sets nothing.
#
set -euo pipefail
umask 0027   # new files, the tmp files included, get no access for others

CREDS_DIR="${REFRESH_CREDS_TEST_DIR:-/run/prometheus-ec2-creds}"
CREDS_FILE="${CREDS_DIR}/credentials"
PROCESS_FILE="${CREDS_DIR}/process.json"
# These are the instance role's credentials. On ParallelCluster they carry
# everything the head node's role grants, which is why Imds.Secured limits
# IMDS to root. Only root and the containers that call AWS may read them:
# prometheus (EC2 SD, uid 65534), cloudwatch-exporter (uid 65534 since
# v0.18.0) and grafana (CloudWatch datasource, uid 472). compose/head.yml
# gives those containers this group (group_add); installer/install.sh
# creates it. Keep the name in sync with CREDS_GROUP in installer/common.sh.
CREDS_GROUP="monitoring-creds"
if ! getent group "${CREDS_GROUP}" >/dev/null; then
    echo "ERROR: group ${CREDS_GROUP} is missing; re-run installer/install.sh" >&2
    exit 1
fi
mkdir -p "${CREDS_DIR}"
chown "root:${CREDS_GROUP}" "${CREDS_DIR}"
chmod 0750 "${CREDS_DIR}"

# IMDSv2 token
TOKEN=$(curl -sS --max-time 5 -X PUT "http://169.254.169.254/latest/api/token" \
    -H "X-aws-ec2-metadata-token-ttl-seconds: 300")

# Get the role name
ROLE=$(curl -sS --max-time 5 -H "X-aws-ec2-metadata-token: ${TOKEN}" \
    "http://169.254.169.254/latest/meta-data/iam/security-credentials/")

# Get the credentials JSON
CREDS_JSON=$(curl -sS --max-time 5 -H "X-aws-ec2-metadata-token: ${TOKEN}" \
    "http://169.254.169.254/latest/meta-data/iam/security-credentials/${ROLE}")

# Check IMDS's answer before writing anything. On an error, or an answer
# without the credentials, exit and keep the files of the last good run:
# their key stays valid until its Expiration. The Expiration is IMDS's own.
# A shorter one would make the SDKs refuse a key that is still valid
# whenever this timer stops for longer than that. The credentials go to jq
# through a pipe: a here-string can be a temp file.
if ! PROCESS_JSON="$(printf '%s' "${CREDS_JSON}" | jq -ce '
        if .Code == "Success"
            and ([.AccessKeyId, .SecretAccessKey, .Token, .Expiration]
                 | map(type == "string" and length > 0) | all)
        then {Version: 1, AccessKeyId, SecretAccessKey, SessionToken: .Token, Expiration}
        else error("incomplete answer")
        end' 2>/dev/null)"; then
    echo "ERROR: IMDS gave no complete credentials (Code Success, with AccessKeyId, SecretAccessKey, Token and Expiration); keeping the files of the last good run" >&2
    exit 1
fi

# Write stdin to a file atomically, via a temp file and a rename, so that no
# reader sees a partial file. Readable by root and the monitoring-creds
# group only (see above); the rename keeps the mode. tmpfs-backed, so never
# on persistent disk.
write_file() {
    local tmp="$1.tmp"
    cat > "${tmp}"
    chown "root:${CREDS_GROUP}" "${tmp}"
    chmod 0640 "${tmp}"
    mv -f "${tmp}" "$1"
}

printf '%s\n' "${PROCESS_JSON}" | write_file "${PROCESS_FILE}"
CREDS_INI="$(printf '%s' "${PROCESS_JSON}" | jq -r '"[default]",
    "aws_access_key_id = \(.AccessKeyId)",
    "aws_secret_access_key = \(.SecretAccessKey)",
    "aws_session_token = \(.SessionToken)"')"
printf '%s\n' "${CREDS_INI}" | write_file "${CREDS_FILE}"
