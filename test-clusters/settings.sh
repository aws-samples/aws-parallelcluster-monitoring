# shellcheck shell=bash disable=SC2034  # the scripts that source this file use the variables
#
# Parameters of the test-cluster scripts, sourced by each of them. Set them in
# the environment or in config.env next to this file, which git ignores (see
# config.env.example). A value in config.env replaces the environment's.
#
#   REGION         AWS Region of the clusters. Default: AWS_REGION, then
#                  AWS_DEFAULT_REGION.
#   SUBNET_ID      Subnet for every node (required to create). It needs a
#                  route to the internet, through an internet gateway or a
#                  NAT gateway, for the installer's downloads and for SSM.
#   REF            Tag or branch of the monitoring stack to install. Default:
#                  main.
#   REPO           GitHub owner/repo to install it from. Default:
#                  aws-samples/aws-parallelcluster-monitoring.
#   PREFIX         Prefix of the cluster and resource names. Default:
#                  monitoring-test.
#   KEY_NAME       EC2 key pair for SSH. Optional: the scripts connect through
#                  SSM.
#   SSH_ALLOWED_IPS The address range that may reach the head node's SSH port
#                  of the ParallelCluster cluster, in CIDR notation.
#                  Default: the IPv4 range of SUBNET_ID's VPC. ParallelCluster
#                  opens that port to every IPv4 address when its
#                  configuration names no range, also without a key pair.
#   FSX_ID         Existing FSx for Lustre file system that the ParallelCluster
#                  cluster mounts at /shared. Optional. Its security group
#                  must accept Lustre traffic from the cluster's nodes.
#   SLURM_VERSION  Slurm version of the AWS PCS cluster. Default: 26.05.
#   AMI_ID         AMI of the AWS PCS login and CPU nodes. Default: the newest
#                  AWS PCS sample AMI for Amazon Linux 2023 (x86_64).
#   GPU_AMI_ID     AMI of the AWS PCS GPU node. Default: the newest PCS-ready
#                  DLAMI for Ubuntu 24.04 (x86_64), which has the NVIDIA
#                  driver.
#   TAGS           Extra tags for every resource, as key=value pairs
#                  separated by commas. Optional.

TC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "${TC_DIR}/config.env" ]]; then
    # shellcheck source=/dev/null
    . "${TC_DIR}/config.env"
fi
REGION="${REGION:-${AWS_REGION:-${AWS_DEFAULT_REGION:-}}}"
SUBNET_ID="${SUBNET_ID:-}"
REF="${REF:-main}"
REPO="${REPO:-aws-samples/aws-parallelcluster-monitoring}"
PREFIX="${PREFIX:-monitoring-test}"
KEY_NAME="${KEY_NAME:-}"
SSH_ALLOWED_IPS="${SSH_ALLOWED_IPS:-}"
FSX_ID="${FSX_ID:-}"
SLURM_VERSION="${SLURM_VERSION:-26.05}"
AMI_ID="${AMI_ID:-}"
GPU_AMI_ID="${GPU_AMI_ID:-}"
TAGS="${TAGS:-}"

if [[ -z "${REGION}" ]]; then
    echo "Set REGION to the AWS Region of the test clusters (see settings.sh)" >&2
    exit 1
fi
export AWS_REGION="${REGION}" AWS_DEFAULT_REGION="${REGION}" AWS_PAGER=""

PC_CLUSTER="${PREFIX}-pc"
PCS_CLUSTER="${PREFIX}-pcs"
STATE="${TC_DIR}/.state"
TAG_KEY="aws-parallelcluster-monitoring-test"
POST_INSTALL_URL="https://raw.githubusercontent.com/${REPO}/${REF}/post-install.sh"
# The IAM policy that the ParallelCluster queues and the AWS PCS compute nodes
# get for SSM access: iam/monitoring-compute-node-policy.json.
COMPUTE_POLICY_NAME="${PREFIX}-compute-nodes"
# The IAM policies of the ParallelCluster head node and of the AWS PCS login
# node: what iam/render-policy.sh prints for each test cluster.
HEAD_POLICY_NAME="${PREFIX}-pc-monitoring"
LOGIN_POLICY_NAME="${PREFIX}-pcs-login"

vpc_cidr() { # vpc_cidr SUBNET-ID: the IPv4 range of the subnet's VPC
    aws ec2 describe-vpcs --vpc-ids "$(aws ec2 describe-subnets --subnet-ids "$1" \
        --query 'Subnets[0].VpcId' --output text)" \
        --query 'Vpcs[0].CidrBlock' --output text
}
require() { # require VARIABLE DESCRIPTION
    if [[ -z "${!1}" ]]; then
        echo "Set $1 to $2 (see settings.sh)" >&2
        exit 1
    fi
}

# The tags of a resource: TAG_KEY=VALUE and TAGS, one key=value per line.
tag_lines() { # tag_lines VALUE
    printf '%s=%s\n' "${TAG_KEY}" "$1"
    if [[ -n "${TAGS}" ]]; then
        tr ',' '\n' <<<"${TAGS}"
    fi
}

# The tags as a JSON list of Key/Value objects (EC2, EFS, IAM).
tag_list() { # tag_list VALUE
    tag_lines "$1" | jq -R -s -c \
        '[split("\n")[] | select(length > 0) | capture("^(?<Key>[^=]+)=(?<Value>.*)$")]'
}

# The tags as a JSON object (AWS PCS).
tag_map() { # tag_map VALUE
    tag_list "$1" | jq -c 'map({key: .Key, value: .Value}) | from_entries'
}

# Print the ARN of the account's IAM policy of that name, or nothing when it
# has none. JSON output: with text output, the AWS CLI applies the query to
# each page of the list by itself.
find_policy() { # find_policy NAME
    aws iam list-policies --scope Local --output json \
        --query "Policies[?PolicyName=='$1'].Arn" | jq -r '.[0] // empty'
}

# Print the ARN of the compute nodes' IAM policy, or nothing when the account
# has no policy of that name.
find_compute_policy() {
    find_policy "${COMPUTE_POLICY_NAME}"
}

# Print the ARN of the compute nodes' IAM policy. Creates the policy first,
# from iam/monitoring-compute-node-policy.json, if it doesn't exist.
compute_policy_arn() {
    local arn
    arn="$(find_compute_policy)" || return 1
    if [[ -z "${arn}" ]]; then
        arn="$(aws iam create-policy --policy-name "${COMPUTE_POLICY_NAME}" \
            --policy-document "file://${TC_DIR}/../iam/monitoring-compute-node-policy.json" \
            --tags "$(tag_list iam)" --query Policy.Arn --output text)" || return 1
        echo "Created the IAM policy ${COMPUTE_POLICY_NAME}" >&2
    fi
    echo "${arn}"
}

# Print the ARN of the IAM policy NAME, whose document is what
# iam/render-policy.sh prints for RENDER-ARGUMENTS and the Region. Creates the
# policy if it doesn't exist. Otherwise the document becomes the policy's
# default version, in place of what an earlier run or an earlier release
# rendered. A managed policy holds at most five versions, so the other
# versions are deleted first.
rendered_policy_arn() { # rendered_policy_arn NAME TAG-VALUE RENDER-ARGUMENT...
    local name="$1" tag="$2" arn document version
    shift 2
    document="$("${TC_DIR}/../iam/render-policy.sh" "$@" "${REGION}")" || return 1
    arn="$(find_policy "${name}")" || return 1
    if [[ -z "${arn}" ]]; then
        arn="$(aws iam create-policy --policy-name "${name}" --policy-document "${document}" \
            --tags "$(tag_list "${tag}")" --query Policy.Arn --output text)" || return 1
        echo "Created the IAM policy ${name}" >&2
    else
        for version in $(aws iam list-policy-versions --policy-arn "${arn}" \
            --query 'Versions[?!IsDefaultVersion].VersionId' --output text); do
            aws iam delete-policy-version --policy-arn "${arn}" --version-id "${version}" || return 1
        done
        aws iam create-policy-version --policy-arn "${arn}" --policy-document "${document}" \
            --set-as-default >/dev/null || return 1
        echo "Updated the IAM policy ${name}" >&2
    fi
    echo "${arn}"
}

# Print the ARN of the ParallelCluster head node's IAM policy: the
# least-privilege policy of iam/monitoring-head-node-policy.json, rendered
# for the test cluster.
head_policy_arn() {
    rendered_policy_arn "${HEAD_POLICY_NAME}" pc "${PC_CLUSTER}"
}

# Print the ARN of the AWS PCS login node's IAM policy: the policy of
# iam/monitoring-login-node-policy.json, rendered for the cluster with that
# ID.
login_policy_arn() { # login_policy_arn CLUSTER-ID
    rendered_policy_arn "${LOGIN_POLICY_NAME}" pcs --platform pcs "$1"
}
