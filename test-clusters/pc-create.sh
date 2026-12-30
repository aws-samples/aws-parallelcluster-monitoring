#!/usr/bin/env bash
# Create the ParallelCluster test cluster, ${PREFIX}-pc, from the
# configuration this script writes to .state/pc-cluster.yaml.
#
# Usage: pc-create.sh [--dryrun]
#   --dryrun  Write the configuration and validate it with
#             `pcluster create-cluster --dryrun true`. Creates nothing but
#             the two IAM policies that the validation looks up: the head
#             node's, ${PREFIX}-pc-monitoring, and the compute nodes',
#             ${PREFIX}-compute-nodes. teardown.sh deletes them.
#
# Runs the pcluster CLI on PATH, or $PCLUSTER. Its version is the version of
# the cluster it creates.
set -euo pipefail
# shellcheck source=test-clusters/settings.sh
. "$(dirname "$0")/settings.sh"

DRYRUN=false
case "${1:-}" in
    "") ;;
    --dryrun) DRYRUN=true ;;
    *) echo "Usage: $0 [--dryrun]" >&2; exit 1 ;;
esac
require SUBNET_ID "the ID of the subnet for the cluster's nodes"
PCLUSTER="${PCLUSTER:-pcluster}"
echo "Using pcluster $("${PCLUSTER}" version | jq -r .version) ($(command -v "${PCLUSTER}"))"

# The range that the head node's SSH port admits: ParallelCluster opens it
# to every IPv4 address when the configuration names none, also without a
# key pair.
SSH_ALLOWED_IPS="${SSH_ALLOWED_IPS:-$(vpc_cidr "${SUBNET_ID}")}"
# Optional parts of the configuration, each starting on a new line.
KEY_NAME_LINE=""
if [[ -n "${KEY_NAME}" ]]; then
    KEY_NAME_LINE="
    KeyName: ${KEY_NAME}"
fi
SHARED_STORAGE=""
if [[ -n "${FSX_ID}" ]]; then
    SHARED_STORAGE="
SharedStorage:
  - Name: fsx-shared
    StorageType: FsxLustre
    MountDir: /shared
    FsxLustreSettings:
      FileSystemId: ${FSX_ID}"
fi
TAGS_YAML="$(tag_list pc | jq -r '.[] | "  - Key: \(.Key | tojson)\n    Value: \(.Value | tojson)"')"
# The queues' policy for SSM access. A job can use its node's role, and
# AmazonSSMManagedInstanceCore would let it read the Grafana admin password
# and the Cognito settings (iam/README.md, "Compute nodes").
COMPUTE_POLICY_ARN="$(compute_policy_arn)"
# The head node's policy: what iam/render-policy.sh prints for this cluster,
# and no broad AWS-managed policy (iam/README.md).
HEAD_POLICY_ARN="$(head_policy_arn)"

mkdir -p "${STATE}"
CONFIG="${STATE}/pc-cluster.yaml"
cat > "${CONFIG}" <<EOF
# Written by test-clusters/pc-create.sh: the ParallelCluster test cluster
# ${PC_CLUSTER}. A head node and two always-on compute nodes, one CPU and
# one GPU, install the monitoring stack from ${REPO} at ${REF}.
# /home is on an EFS file system that ParallelCluster creates and deletes.
Region: ${REGION}
Image:
  Os: alinux2023
HeadNode:
  InstanceType: t3.medium
  Networking:
    SubnetId: ${SUBNET_ID}
  Ssh:
    AllowedIps: ${SSH_ALLOWED_IPS}${KEY_NAME_LINE}
  LocalStorage:
    RootVolume:
      VolumeType: gp3
      Size: 50
  SharedStorageType: Efs
  CustomActions:
    OnNodeConfigured:
      Script: ${POST_INSTALL_URL}
      Args:
        - ${REF}
        - ${REPO}
  Iam:
    AdditionalIamPolicies:
      # The README's two policies, on the head node only: SSM access, and
      # the least-privilege policy rendered for this cluster.
      - Policy: arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
      - Policy: ${HEAD_POLICY_ARN}
Scheduling:
  Scheduler: slurm
  SlurmQueues:
    - Name: cpu
      ComputeResources:
        - Name: t3medium
          Instances:
            - InstanceType: t3.medium
          MinCount: 1
          MaxCount: 2
      Networking:
        SubnetIds:
          - ${SUBNET_ID}
      ComputeSettings:
        LocalStorage:
          RootVolume:
            VolumeType: gp3
      CustomActions:
        OnNodeConfigured:
          Script: ${POST_INSTALL_URL}
          Args:
            - ${REF}
            - ${REPO}
      Iam:
        AdditionalIamPolicies:
          - Policy: ${COMPUTE_POLICY_ARN}
    - Name: gpu
      ComputeResources:
        - Name: g4dnxlarge
          Instances:
            - InstanceType: g4dn.xlarge
          MinCount: 1
          MaxCount: 1
      Networking:
        SubnetIds:
          - ${SUBNET_ID}
      ComputeSettings:
        LocalStorage:
          RootVolume:
            VolumeType: gp3
      CustomActions:
        OnNodeConfigured:
          Script: ${POST_INSTALL_URL}
          Args:
            - ${REF}
            - ${REPO}
      Iam:
        AdditionalIamPolicies:
          - Policy: ${COMPUTE_POLICY_ARN}${SHARED_STORAGE}
Tags:
${TAGS_YAML}
Monitoring:
  Logs:
    CloudWatch:
      Enabled: true
      RetentionInDays: 7
      DeletionPolicy: Delete
EOF
echo "Wrote ${CONFIG}"

if [[ "${DRYRUN}" == true ]]; then
    # pcluster exits 1 even when the dry run succeeds; its message tells.
    out="$("${PCLUSTER}" create-cluster --cluster-name "${PC_CLUSTER}" --cluster-configuration "${CONFIG}" \
        --region "${REGION}" --dryrun true 2>&1)" || true
    printf '%s\n' "${out}"
    if jq -e '.message == "Request would have succeeded, but DryRun flag is set."' <<<"${out}" >/dev/null 2>&1; then
        echo "Dry run passed"
        exit 0
    fi
    echo "Dry run failed" >&2
    exit 1
fi

if status="$("${PCLUSTER}" describe-cluster -n "${PC_CLUSTER}" --region "${REGION}" --query clusterStatus 2>/dev/null)"; then
    echo "Cluster ${PC_CLUSTER} already exists (${status//\"/}). Delete it first with teardown.sh." >&2
    exit 1
fi

echo "Creating cluster ${PC_CLUSTER} (15-25 minutes)..."
"${PCLUSTER}" create-cluster --cluster-name "${PC_CLUSTER}" --cluster-configuration "${CONFIG}" --region "${REGION}"
while true; do
    status="$("${PCLUSTER}" describe-cluster -n "${PC_CLUSTER}" --region "${REGION}" --query clusterStatus | tr -d '"')"
    case "${status}" in
        CREATE_COMPLETE) echo "Cluster ready"; break ;;
        CREATE_IN_PROGRESS) echo "  status: ${status}"; sleep 30 ;;
        *) echo "Cluster ${PC_CLUSTER} failed: ${status}" >&2; exit 1 ;;
    esac
done

# For connect.sh.
HEAD_ID="$("${PCLUSTER}" describe-cluster-instances -n "${PC_CLUSTER}" --region "${REGION}" \
    --node-type HeadNode --query 'instances[0].instanceId' | tr -d '"')"
printf 'PC_HEAD_ID=%s\n' "${HEAD_ID}" > "${STATE}/pc.env"
echo "Head node: ${HEAD_ID}"
