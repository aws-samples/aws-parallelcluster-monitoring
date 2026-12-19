#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# AWS Parallel Computing Service (PCS) platform module.
#
# Resolves the node's cluster, compute node group and role from the first
# source that has them:
#
# 1. The node lifecycle action. On node groups in standard configuration (no
#    launch template), post-install.sh runs as a lifecycle action. The PCS
#    agent exports PCS_CLUSTER_ID and PCS_COMPUTE_NODE_GROUP_ID, and the
#    role comes from post-install.sh's --role argument (MONITORING_ROLE).
#    These nodes have no user data and no instance tags in IMDS.
#
# 2. The instance tags, through IMDS (launch templates with
#    InstanceMetadataTags=enabled):
#      aws:pcs:cluster-id, aws:pcs:compute-node-group-id
#        set by PCS on the instances of a compute node group;
#      pcs-cluster-id=<id>, monitoring-role=login
#        set by the launch template of a login node launched outside PCS,
#        which gets no aws:pcs:* tags. The aws: tag namespace is reserved by
#        AWS, hence the mirror.
#
# 3. The identity saved by an earlier install on this instance
#    (PCS_NODE_ENV_FILE, see platform.sh), for re-runs of install.sh outside
#    the lifecycle action.
#
# Reads cluster metadata (slurmctld endpoint) via the PCS API.
#

# _save_pcs_identity <cluster ID> <node group ID> <role> <instance ID>:
# write PCS_NODE_ENV_FILE (root, 0644, through a temporary file and a
# rename), with this instance's ID, which _load_pcs read from IMDS. Without
# an ID nothing is saved: a later run could not tell that the file is this
# instance's.
_save_pcs_identity() {
    local instance_id="$4" role="$3" tmp="${PCS_NODE_ENV_FILE}.new"
    if [[ -z "${instance_id}" ]]; then
        warn "Could not read this instance's ID from IMDS: not saving the PCS identity to ${PCS_NODE_ENV_FILE}"
        return 0
    fi
    # A monitoring-role tag can hold any value; save only one the file's
    # parser accepts.
    [[ "${role}" =~ ^[A-Za-z0-9_-]{0,128}$ ]] || role=""
    install -d -m 0755 "$(dirname "${PCS_NODE_ENV_FILE}")"
    printf 'INSTANCE_ID=%s\nPCS_CLUSTER_ID=%s\nPCS_COMPUTE_NODE_GROUP_ID=%s\nMONITORING_ROLE=%s\n' \
        "${instance_id}" "$1" "$2" "${role}" > "${tmp}"
    chmod 0644 "${tmp}"
    mv -f "${tmp}" "${PCS_NODE_ENV_FILE}"
}

# _pcs_slurmctld_field <region> <cluster ID> <field>: print one field of the
# cluster's SLURMCTLD endpoint, as the PCS API has it. Returns the AWS CLI's
# exit status.
_pcs_slurmctld_field() {
    aws pcs get-cluster --region "$1" --cluster-identifier "$2" \
        --query "cluster.endpoints[?type==\`SLURMCTLD\`].$3 | [0]" \
        --output text 2>/dev/null
}

_load_pcs() {
    local token
    token=$(curl -sf -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 300' \
        http://169.254.169.254/latest/api/token 2>/dev/null) \
        || die "Could not get IMDS token"

    _imds() {
        curl -sf -H "X-aws-ec2-metadata-token: $token" \
            "http://169.254.169.254/latest/meta-data/$1"
    }

    # Cluster and compute node group. A login node launched outside PCS has
    # no node group.
    local cluster_id="" ng_id="" region node_type id_source role_source
    if [[ -n "${PCS_CLUSTER_ID:-}" ]]; then
        cluster_id="${PCS_CLUSTER_ID}"
        ng_id="${PCS_COMPUTE_NODE_GROUP_ID:-}"
        id_source="node lifecycle action"
    elif cluster_id=$(_imds "tags/instance/aws:pcs:cluster-id" 2>/dev/null) \
        || cluster_id=$(_imds "tags/instance/pcs-cluster-id" 2>/dev/null); then
        ng_id=$(_imds "tags/instance/aws:pcs:compute-node-group-id" 2>/dev/null || echo "")
        id_source="instance tags"
    elif [[ -n "${SAVED_PCS_CLUSTER_ID:-}" ]]; then
        cluster_id="${SAVED_PCS_CLUSTER_ID}"
        ng_id="${SAVED_PCS_NODE_GROUP_ID:-}"
        id_source="saved identity"
    else
        die "Cannot detect the PCS cluster: no PCS_CLUSTER_ID from a node lifecycle action, no aws:pcs:cluster-id or pcs-cluster-id instance tag in IMDS, and no identity saved on this instance in ${PCS_NODE_ENV_FILE}. On node groups without a launch template, run post-install.sh as a node lifecycle action. With a launch template, set MetadataOptions.InstanceMetadataTags=enabled, and set pcs-cluster-id on login nodes launched outside PCS."
    fi
    # The IDs go into sed expressions and env files. Every PCS ID matches.
    [[ "${cluster_id}" =~ ^[A-Za-z0-9_-]{1,128}$ ]] \
        || die "Invalid PCS cluster ID from the ${id_source}: '${cluster_id:0:140}'"
    [[ -z "${ng_id}" || "${ng_id}" =~ ^[A-Za-z0-9_-]{1,128}$ ]] \
        || die "Invalid PCS compute node group ID from the ${id_source}: '${ng_id:0:140}'"

    region=$(_imds "placement/region") || die "Could not read region"

    # Node type: login runs the full monitoring stack, compute the exporters,
    # and none leaves the node out: installer/install.sh installs nothing
    # there. post-install.sh --role sets MONITORING_ROLE, to login or
    # compute; with a launch template the monitoring-role tag does. Default:
    # compute. Any other value of the tag, or of the role that an earlier
    # install saved from it, stops the install: in earlier releases a tag
    # such as Login installed nothing and the install reported success, and
    # head ran the stack without the address of the Slurm controller.
    if [[ -n "${MONITORING_ROLE:-}" ]]; then
        case "${MONITORING_ROLE}" in
            login|compute) node_type="${MONITORING_ROLE}" ;;
            *) die "MONITORING_ROLE must be login or compute, not '${MONITORING_ROLE:0:64}'" ;;
        esac
        role_source="--role"
    elif node_type=$(_imds "tags/instance/monitoring-role" 2>/dev/null); then
        role_source="monitoring-role tag"
    elif [[ -n "${SAVED_MONITORING_ROLE:-}" ]]; then
        node_type="${SAVED_MONITORING_ROLE}"
        role_source="saved identity"
    else
        node_type="compute"
        role_source="default"
    fi
    case "${node_type}" in
        login|compute|none) ;;
        *)
            if [[ "${role_source}" == "saved identity" ]]; then
                die "The role saved in ${PCS_NODE_ENV_FILE} is '${node_type:0:64}': it must be login, compute or none. Run post-install.sh with --role login or --role compute to replace it"
            fi
            die "The monitoring-role tag of this node is '${node_type:0:64}': it must be login, compute or none" ;;
    esac
    log "PCS identity from ${id_source}: cluster ${cluster_id}, node group ${ng_id:-none}, role ${node_type} (${role_source})"
    # This instance's ID, read once: for the saved identity, and for the
    # login node's own scrape target, which installer/install.sh renders.
    # Empty when IMDS gives none, or something that is no ID: it goes into
    # a sed expression and into prometheus.yml.
    local instance_id
    instance_id=$(_imds "instance-id" 2>/dev/null) || instance_id=""
    [[ "${instance_id}" =~ ^[A-Za-z0-9_-]{1,128}$ ]] || instance_id=""
    _save_pcs_identity "${cluster_id}" "${ng_id}" "${node_type}" "${instance_id}"

    # Slurmctld endpoint: needed by Prometheus to scrape native /metrics
    # on PCS. Discovered via PCS API on the login node: the endpoint's
    # privateIpAddress, or, on a cluster with IPv6 networking, where that
    # field is empty, its ipv6Address. The AWS CLI prints None for a field
    # that isn't there, as before the cluster has its endpoints.
    # PCS_SLURMCTLD_IP holds the host as a scrape target names it: an IPv4
    # address as it is, an IPv6 address in brackets. Without an address the
    # install stops here: the targets would be ':6817', which is this node.
    local slurmctld_ip="" slurmctld_ipv4="" slurmctld_ipv6=""
    if [[ "${node_type}" == "login" ]]; then
        slurmctld_ipv4=$(_pcs_slurmctld_field "${region}" "${cluster_id}" privateIpAddress) \
            || die "Could not resolve slurmctld endpoint"
        if [[ "${slurmctld_ipv4}" =~ ^[0-9]{1,3}([.][0-9]{1,3}){3}$ ]]; then
            slurmctld_ip="${slurmctld_ipv4}"
        else
            slurmctld_ipv6=$(_pcs_slurmctld_field "${region}" "${cluster_id}" ipv6Address) \
                || die "Could not resolve slurmctld endpoint"
            [[ "${slurmctld_ipv6}" =~ ^[0-9A-Fa-f:]{2,39}$ && "${slurmctld_ipv6}" == *:*:* ]] \
                || die "The PCS API gave no address for the Slurm controller of cluster ${cluster_id}: privateIpAddress is '${slurmctld_ipv4:0:64}' and ipv6Address is '${slurmctld_ipv6:0:64}'. Prometheus on this login node scrapes Slurm's metrics at that address. Check that the cluster is ACTIVE and that this node's role allows pcs:GetCluster"
            slurmctld_ip="[${slurmctld_ipv6}]"
        fi
    fi

    # The platform user: the image's default user, ubuntu, rocky or
    # ec2-user (default_cluster_user in installer/common.sh).
    local platform_user
    platform_user="$(default_cluster_user)"

    export PLATFORM="pcs"
    export PLATFORM_NODE_TYPE="${node_type}"      # login | compute | none
    export PLATFORM_CLUSTER_NAME="${cluster_id}"
    export PLATFORM_REGION="${region}"
    export PLATFORM_USER="${platform_user}"

    # PCS-specific
    export PCS_CLUSTER_ID="${cluster_id}"
    export PCS_NODE_GROUP_ID="${ng_id}"
    export PCS_SLURMCTLD_IP="${slurmctld_ip}"
    export PCS_INSTANCE_ID="${instance_id}"
}
