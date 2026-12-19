#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Monitoring install entrypoint. Works with AWS ParallelCluster (via
# OnNodeConfigured CustomActions) and AWS PCS (via a node lifecycle action,
# or launch template user data).
#
# Usage: post-install.sh [ref] [repo_slug] [options]
#   ref        Git tag, branch, or "latest": the release that
#              https://github.com/<repo_slug>/releases/latest points to when
#              the node boots. The install fails when that can't be read.
#              Default (also for an empty argument): latest
#   repo_slug  GitHub "owner/repo" to download from.
#              Default: aws-samples/aws-parallelcluster-monitoring
#   More positional arguments are ignored, with a warning.
#
# Options, anywhere in the argument list:
#   --role login|compute
#              AWS PCS only: the node's role, for node groups whose instances
#              have no monitoring-role tag in IMDS (node lifecycle actions,
#              where the node group has no launch template). login runs the
#              monitoring stack, compute the exporters. Also --role=<role>.
#              Default: the monitoring-role instance tag, else compute.
#   --compute-failure=continue
#              On a ParallelCluster or AWS PCS compute node, a failed
#              install prints the failure and exits 0, so the node joins the
#              cluster without monitoring, or with part of it. The failed
#              component is recorded for Prometheus in
#              /var/lib/prometheus/node-exporter/monitoring_install.prom
#              until an install succeeds. Head, login and unidentified
#              nodes, and RES desktops, still fail.
#   --compute-failure=fail
#              Every failed install exits non-zero. This is the default.
#   --prometheus-retention-size=SIZE
#              Head and login nodes: the size cap on Prometheus data, for
#              example 20GB (units B, KB, MB, GB, TB, PB, EB). It is saved in
#              /etc/aws-parallelcluster-monitoring/prometheus.env and kept by
#              later runs. Default: a quarter of the disk that holds Docker's
#              data. Data older than 15 days is deleted either way. Any other
#              value, here or in PROMETHEUS_RETENTION_SIZE, exits 2 before
#              anything is downloaded, on every node.
#   --offline  ParallelCluster compute nodes on a custom AMI built with
#              parallelcluster-setup/build-ami.sh: install from the
#              monitoring tree, Docker, Compose and images in the AMI, with
#              no download, package install or image pull. It needs the
#              AMI's bake marker, /opt/aws-parallelcluster-monitoring/.ami-bake.
#              A ref, when given, must be the version the AMI holds;
#              repo_slug isn't used. Head and login nodes refuse it. See
#              "Offline boot mode" in docs/custom-ami.md.
#   --pushgateway=on|off
#              Head and login nodes: whether the Pushgateway runs, with its
#              scrape job in Prometheus and its /pushgateway/ route in nginx.
#              It is saved in
#              /etc/aws-parallelcluster-monitoring/pushgateway.env and kept by
#              later runs. Default: off, and a run that finds it off removes
#              the Pushgateway's container. Any other value, here or in
#              PUSHGATEWAY, exits 2 before anything is downloaded, on every
#              node. Compute nodes ignore it.
#   --imds-root-only
#              AWS PCS login nodes: let only root reach the instance
#              metadata service, and with it the credentials of the node's
#              role. The monitoring stack runs as root and keeps working.
#              Every other account on the node loses the role, the default
#              user included unless it uses sudo. Off by default. Once on,
#              it stays on through later runs and reboots, until
#              aws-parallelcluster-monitoring-imds.service is disabled. On
#              any other node it changes nothing, with a warning.
#   --proxy=URL
#              Clusters whose only way out is a proxy: its address,
#              http://<host>[:<port>] or https://<host>[:<port>], for a node
#              whose environment doesn't name it. ParallelCluster sets
#              HTTPS_PROXY for this script from the cluster's Proxy setting,
#              and an AWS PCS node lifecycle action can't set a variable.
#              The downloads of this run go through the proxy. The installer
#              saves it in /etc/aws-parallelcluster-monitoring/proxy.env:
#              later runs on the node use it without the option, and so do
#              the Docker daemon, when it can't pull an image without it,
#              and the monitoring stack's calls to AWS. Requests to
#              localhost, 127.0.0.1 and the instance metadata service stay
#              direct. A proxy that needs a user name or a password is not
#              supported: such an address, or any other value, exits 2
#              before anything is downloaded.
#   --prometheus-memory-limit=SIZE
#              Head and login nodes: the most memory that Prometheus may
#              use, for example 6GB (units MB and GB, read as powers of
#              1024). It is saved in
#              /etc/aws-parallelcluster-monitoring/prometheus-memory.env and
#              kept by later runs. Default: half of the node's memory. At
#              the limit Prometheus is stopped and started again, and the
#              rest of the node keeps its memory. Any other value, here or
#              in PROMETHEUS_MEMORY_LIMIT, exits 2 before anything is
#              downloaded, on every node.
#   --dcgm-exporter-image=IMAGE
#              GPU compute nodes: the dcgm-exporter image to run in place of
#              the one that compose/compute.gpu.yml pins, for example a copy
#              in a private registry. It must be dcgm-exporter 4.9.0 or
#              later: dcgm/counters.csv uses the DCGM 4.7 field names. It
#              is saved in
#              /etc/aws-parallelcluster-monitoring/dcgm-exporter.env and
#              kept by later runs on the node. A value that is no image
#              name, here or in DCGM_EXPORTER_IMAGE, exits 2 before
#              anything is downloaded, on every node.
#   --no-gpu-profiling
#              GPU compute nodes: dcgm-exporter doesn't collect its ten
#              profiling metrics (DCGM_FI_PROF_*). While it collects them,
#              it holds each GPU's performance counters, and NVIDIA's
#              profilers (Nsight Compute, and the GPU metrics of Nsight
#              Systems) fail on the node. The panels of the GPU dashboards
#              that show these metrics stay empty for the node. It is saved
#              in the same file and kept by later runs. Also
#              MONITORING_GPU_PROFILING=off in the environment, and =on to
#              collect them again.
#
set -euo pipefail

REF=latest
REPO_SLUG=aws-samples/aws-parallelcluster-monitoring
# REF_GIVEN is 1 when the arguments name a version (not empty).
REF_GIVEN=0
COMPUTE_FAILURE=fail
OFFLINE=0
role_given=0
role=""
proxy_arg=""
npos=0
# A proxy address, and the hosts that stay direct (NO_PROXY), as --proxy
# and load_saved_proxy accept them. The same two patterns as
# MONITORING_PROXY_RE and MONITORING_NO_PROXY_RE in installer/common.sh,
# where monitoring_proxy says what they leave out, and why.
proxy_re='^https?://([A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\])(:[0-9]{1,5})?/?$'
no_proxy_re='^[][A-Za-z0-9.:*/_,-]+$'
# Every argument is checked before anything is downloaded. --role takes its
# value from the next argument, or after '=', and that value doesn't count
# as a positional argument.
while [[ $# -gt 0 ]]; do
    arg="$1"
    shift
    case "${arg}" in
        --role)
            role_given=1
            role="${1:-}"
            if [[ $# -gt 0 ]]; then shift; fi ;;
        --role=*)
            role_given=1
            role="${arg#--role=}" ;;
        --compute-failure=fail|--compute-failure=continue)
            COMPUTE_FAILURE="${arg#*=}" ;;
        --prometheus-retention-size=?*)
            # Checked below, as the environment variable is;
            # installer/install.sh saves it.
            export PROMETHEUS_RETENTION_SIZE="${arg#*=}" ;;
        --offline)
            OFFLINE=1 ;;
        --pushgateway=?*)
            # Checked below, as the environment variable is;
            # installer/install.sh saves it.
            export PUSHGATEWAY="${arg#*=}" ;;
        --imds-root-only)
            # installer/install.sh applies it, on AWS PCS login nodes.
            export MONITORING_IMDS_ROOT_ONLY=1 ;;
        --proxy=?*)
            # Checked below. installer/install.sh saves it.
            proxy_arg="${arg#*=}" ;;
        --prometheus-memory-limit=?*)
            # Checked below, as the environment variable is;
            # installer/install.sh saves it.
            export PROMETHEUS_MEMORY_LIMIT="${arg#*=}" ;;
        --dcgm-exporter-image=?*)
            # Checked below, as the environment variable is;
            # installer/install.sh saves it, on GPU compute nodes.
            export DCGM_EXPORTER_IMAGE="${arg#*=}" ;;
        --no-gpu-profiling)
            # installer/install.sh saves it, on GPU compute nodes.
            export MONITORING_GPU_PROFILING=off ;;
        -*)
            echo "ERROR: unknown option '${arg}'. Options: --role login|compute, --compute-failure=continue, --prometheus-retention-size=SIZE, --offline, --pushgateway=on|off, --imds-root-only, --proxy=URL, --prometheus-memory-limit=SIZE, --dcgm-exporter-image=IMAGE, --no-gpu-profiling" >&2
            exit 2 ;;
        *)
            npos=$((npos + 1))
            case "${npos}" in
                1)
                    REF="${arg}"
                    if [[ -n "${arg}" ]]; then REF_GIVEN=1; fi ;;
                2) REPO_SLUG="${arg}" ;;
                *) echo "WARN: ignoring extra argument '${arg}'" >&2 ;;
            esac ;;
    esac
done
if [[ "${role_given}" == 1 ]]; then
    case "${role}" in
        login|compute) export MONITORING_ROLE="${role}" ;;
        *)
            echo "ERROR: --role must be login or compute, not '${role}'" >&2
            echo "Usage: post-install.sh [ref] [repo_slug] [options]. Options: --role login|compute, --compute-failure=continue, --prometheus-retention-size=SIZE, --offline, --pushgateway=on|off, --imds-root-only, --proxy=URL, --prometheus-memory-limit=SIZE, --dcgm-exporter-image=IMAGE, --no-gpu-profiling" >&2
            exit 2
            ;;
    esac
fi
# The size cap on Prometheus data, from the option or the environment.
# installer/install.sh checks it too, but on a re-run that comes after the
# download has replaced the tree, so a mistyped value would leave the node
# half-upgraded. Same pattern and message as prometheus_retention_size in
# installer/common.sh.
retention_re='^[1-9][0-9]*(B|KB|MB|GB|TB|PB|EB)$'
if [[ -n "${PROMETHEUS_RETENTION_SIZE:-}" && ! "${PROMETHEUS_RETENTION_SIZE}" =~ ${retention_re} ]]; then
    echo "ERROR: Invalid Prometheus retention size '${PROMETHEUS_RETENTION_SIZE}': use a whole number followed by B, KB, MB, GB, TB, PB or EB, for example 20GB" >&2
    exit 2
fi
# Whether the Pushgateway runs, from the option or the environment. As for
# the size cap, a value that installer/install.sh would refuse (the same
# two values as pushgateway_choice in installer/common.sh) stops here,
# before the download replaces the tree.
if [[ -n "${PUSHGATEWAY:-}" && "${PUSHGATEWAY}" != on && "${PUSHGATEWAY}" != off ]]; then
    echo "ERROR: --pushgateway must be on or off, not '${PUSHGATEWAY}'" >&2
    exit 2
fi
# The memory limit of the prometheus container, from the option or the
# environment, checked here for the same reason. Same pattern and message
# as prometheus_memory_limit in installer/common.sh.
memory_re='^[1-9][0-9]{0,8}(MB|GB)$'
if [[ -n "${PROMETHEUS_MEMORY_LIMIT:-}" && ! "${PROMETHEUS_MEMORY_LIMIT}" =~ ${memory_re} ]]; then
    echo "ERROR: Invalid Prometheus memory limit '${PROMETHEUS_MEMORY_LIMIT}': use a whole number followed by MB or GB, for example 6GB" >&2
    exit 2
fi
# The dcgm-exporter image of GPU compute nodes and the switch for its
# profiling metrics, from the options or the environment, checked here for
# the same reason. Same pattern and messages as dcgm_exporter_settings in
# installer/common.sh.
dcgm_image_re='^[A-Za-z0-9][A-Za-z0-9_./:@-]{0,254}$'
if [[ -n "${DCGM_EXPORTER_IMAGE:-}" && ! "${DCGM_EXPORTER_IMAGE}" =~ ${dcgm_image_re} ]]; then
    echo "ERROR: Invalid dcgm-exporter image '${DCGM_EXPORTER_IMAGE}': use an image name of letters, digits and . _ / : @ -, 255 characters at most, for example nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0" >&2
    exit 2
fi
case "${MONITORING_GPU_PROFILING:-}" in
    ""|on|off) ;;
    *)
        echo "ERROR: MONITORING_GPU_PROFILING must be on or off, not '${MONITORING_GPU_PROFILING}'" >&2
        exit 2 ;;
esac
# --proxy=URL: the proxy of this run's downloads and of the installer, in
# the four variables that curl, the package managers and the AWS CLI read.
# installer/install.sh completes NO_PROXY and saves the proxy
# (monitoring_proxy in installer/common.sh), and MONITORING_PROXY_SOURCE
# tells it that the proxy comes from the option. The address is saved where
# local accounts can read it, so one with a user name or a password is
# refused, and not printed.
if [[ -n "${proxy_arg}" ]]; then
    if [[ ! "${proxy_arg}" =~ ${proxy_re} ]]; then
        if [[ "${proxy_arg}" == *@* ]]; then
            echo "ERROR: --proxy takes a proxy address without a user name or a password: a proxy that needs credentials is not supported, because the address is saved where local accounts can read it" >&2
        else
            echo "ERROR: Invalid proxy address '${proxy_arg}': use http://<host>[:<port>] or https://<host>[:<port>], for example http://proxy.example.com:3128" >&2
        fi
        exit 2
    fi
    proxy_arg="${proxy_arg%/}"
    export HTTPS_PROXY="${proxy_arg}" https_proxy="${proxy_arg}" HTTP_PROXY="${proxy_arg}" http_proxy="${proxy_arg}"
    export MONITORING_PROXY_SOURCE=option
fi
REF="${REF:-latest}"
REPO_SLUG="${REPO_SLUG:-aws-samples/aws-parallelcluster-monitoring}"

MONITORING_DIR_NAME="aws-parallelcluster-monitoring"
LOG_FILE="/var/log/parallelcluster-monitoring-install.log"
INSTALLER_RAN=0
# A failure kept by --compute-failure=continue, for Prometheus: node_exporter
# reads this file, and the MonitoringInstallFailed alert fires on it.
# installer/install.sh deletes it at the end of every install that succeeds
# (INSTALL_FAILURE_TEXTFILE in installer/common.sh names the same file).
FAILURE_TEXTFILE=/var/lib/prometheus/node-exporter/monitoring_install.prom
# The component that a failure names until the installer runs: the download
# of the tree, or with --offline the tree baked into the AMI. Once the
# installer runs, it writes its own to MONITORING_COMPONENT_FILE.
COMPONENT=download
if [[ "${OFFLINE}" == 1 ]]; then COMPONENT=baked-tree; fi

# The node's role for --compute-failure: what installer/install.sh detected
# (it writes it to MONITORING_NODE_TYPE_FILE), else cfnconfig's node type on
# ParallelCluster, else nothing (not identified).
# shellcheck disable=SC2329  # called by on_exit
node_role() {
    local role=""
    if [[ -n "${MONITORING_NODE_TYPE_FILE:-}" && -r "${MONITORING_NODE_TYPE_FILE}" && -s "${MONITORING_NODE_TYPE_FILE}" ]]; then
        role="$(head -n 1 "${MONITORING_NODE_TYPE_FILE}" 2>/dev/null)" || role=""
    fi
    if [[ -z "${role}" && -n "${cfn_node_type:-}" ]]; then
        case "${cfn_node_type}" in
            ComputeFleet) role="compute" ;;
            HeadNode)     role="head" ;;
            *)            role="${cfn_node_type}" ;;
        esac
    fi
    echo "${role}"
}

# The components that failed, one per line: what installer/install.sh wrote
# to MONITORING_COMPONENT_FILE once it ran, else COMPONENT.
# shellcheck disable=SC2329  # called by on_exit
failed_components() {
    if [[ "${INSTALLER_RAN}" != 1 ]]; then
        echo "${COMPONENT}"
    elif [[ -s "${MONITORING_COMPONENT_FILE:-}" ]]; then
        cat "${MONITORING_COMPONENT_FILE}"
    else
        echo installer
    fi
}

# Writes FAILURE_TEXTFILE with one aws_parallelcluster_monitoring_install_failed
# series per component in $1 (one per line). node_exporter reads only *.prom
# files, as nobody, so the file is written aside, made world-readable and
# then renamed.
# shellcheck disable=SC2329  # called by on_exit
record_kept_failure() {
    local tmp c
    mkdir -p "${FAILURE_TEXTFILE%/*}" || return 1
    tmp="$(mktemp "${FAILURE_TEXTFILE}.XXXXXX")" || return 1
    if {
        echo "# HELP aws_parallelcluster_monitoring_install_failed The monitoring install failed in this component, and post-install.sh --compute-failure=continue kept the node."
        echo "# TYPE aws_parallelcluster_monitoring_install_failed gauge"
        while read -r c; do
            echo "aws_parallelcluster_monitoring_install_failed{component=\"${c}\"} 1"
        done <<<"$1"
    } > "${tmp}" && chmod 0644 "${tmp}" && mv -f "${tmp}" "${FAILURE_TEXTFILE}"; then
        return 0
    fi
    rm -f "${tmp}"
    return 1
}

# Reports every failure, then applies --compute-failure. Head, login and
# unidentified nodes always keep the failure, so a monitoring node is never
# left without monitoring by mistake. So do RES desktops, which the
# installer names "RES desktop" in the node-type file: no alert covers a
# desktop whose node_exporter is down.
# shellcheck disable=SC2329  # the EXIT trap calls it
on_exit() {
    local rc=$? role msg components c list="" seen see
    if [[ ${rc} -eq 0 ]]; then
        rm -rf "${WORK_DIR}"
        return 0
    fi
    echo "=============================================================" >&2
    echo "monitoring install FAILED with exit ${rc}" >&2
    if [[ "${INSTALLER_RAN}" == 1 ]]; then
        echo "last 80 lines of the installer's output (the full trace is in ${LOG_FILE}):" >&2
    fi
    echo "=============================================================" >&2
    # The installer's output, not the install log: the log also holds the
    # shell trace, which stays out of standard output and standard error.
    if [[ "${INSTALLER_RAN}" == 1 ]]; then
        tail -n 80 "${WORK_DIR}/output" >&2 || true
    fi
    if [[ "${COMPUTE_FAILURE}" == continue ]]; then
        role="$(node_role)" || role=""
        if [[ "${role}" == compute ]]; then
            components="$(failed_components)" || components=installer
            while read -r c; do list="${list:+${list}, }${c}"; done <<<"${components}"
            if record_kept_failure "${components}"; then
                seen="${FAILURE_TEXTFILE} records it as aws_parallelcluster_monitoring_install_failed: Prometheus on the head or login node raises MonitoringInstallFailed while this node's node_exporter answers, and ComputeNodeNotMonitored after 15 minutes when it doesn't. The next install that succeeds deletes the file."
            else
                seen="Could not write ${FAILURE_TEXTFILE}, so only ComputeNodeNotMonitored can flag this node, after 15 minutes without node_exporter."
            fi
            # The install log covers this run only once the installer ran.
            # Before that it is missing, or left from an earlier run.
            if [[ "${INSTALLER_RAN}" == 1 ]]; then
                see="See ${LOG_FILE}."
            else
                see="The installer didn't run, so ${LOG_FILE} doesn't cover this run: see the error that post-install.sh printed before this line."
            fi
            msg="WARN: monitoring install failed with exit ${rc} on this compute node (component: ${list}); continuing because of --compute-failure=continue. ${seen} ${see}"
            echo "${msg}" >&2
            logger -t aws-parallelcluster-monitoring -p user.warning -- "${msg}" 2>/dev/null || true
            rm -rf "${WORK_DIR}"
            exit 0
        fi
        echo "--compute-failure=continue applies to compute nodes only (this node: ${role:-not identified}); the failure is fatal" >&2
    fi
    rm -rf "${WORK_DIR}"
    exit "${rc}"
}

# Download into a private directory that is removed on exit. A fixed /tmp
# path could be pre-created by another local user, who could then block the
# install or replace the tarball before root extracts it. It also holds the
# node-type file that installer/install.sh writes for on_exit.
WORK_DIR="$(mktemp -d)"
trap on_exit EXIT
TARBALL="${WORK_DIR}/${MONITORING_DIR_NAME}.tar.gz"

# Platform detection
if [[ -r /etc/parallelcluster/cfnconfig ]]; then
    # shellcheck disable=SC1091
    . /etc/parallelcluster/cfnconfig
    # shellcheck disable=SC2154  # cfn_cluster_user is set by cfnconfig
    CLUSTER_USER="${cfn_cluster_user}"
else
    # PCS / other: Detect the cluster user. Ubuntu-based AMIs use 'ubuntu',
    # Amazon Linux and RHEL use 'ec2-user', and Rocky Linux AMIs use 'rocky'
    # (they have no ec2-user).
    CLUSTER_USER="ec2-user"
    if [[ -d /home/ubuntu ]] && id ubuntu >/dev/null 2>&1; then
        CLUSTER_USER="ubuntu"
    elif ! id ec2-user >/dev/null 2>&1 && id rocky >/dev/null 2>&1; then
        CLUSTER_USER="rocky"
    fi
fi

# Save the RES environment of a monitoring node that an earlier release set
# up, before the download replaces its prometheus.yml with the template:
#   remember_res_environment <prometheus.yml> <res.env>
# Up to v3.4.3 the installer kept RES discovery (the res_instances scrape
# job) on a post-install.sh re-run only when RES_ENVIRONMENT_NAME was passed
# again, so an upgrade removed it without a message. This reads the
# environment name from the job in the node's prometheus.yml and saves it
# where installer/install.sh reads it (res_environment_name in
# installer/common.sh, which has the same file and the same name pattern).
# It does nothing when RES_ENVIRONMENT_NAME is set, when a name is saved
# already, or when the file has no such job, as on compute nodes. It never
# fails the install.
remember_res_environment() {
    local config="$1" env_file="$2" name=""
    local re='^[A-Za-z0-9][A-Za-z0-9 +=._:/@-]{0,255}$'
    if [[ -n "${RES_ENVIRONMENT_NAME:-}" || -e "${env_file}" || ! -f "${config}" ]]; then
        return 0
    fi
    name="$(sed -n "/^ *- job_name: *'res_instances' *\$/,\$ {
        /^ *- name: *tag:res:EnvironmentName *\$/ {
            n
            s/^ *values: *\\['\\(.*\\)'\\] *\$/\\1/p
            q
        }
    }" "${config}" 2>/dev/null)" || name=""
    if [[ -z "${name}" ]]; then
        return 0
    fi
    if [[ ! "${name}" =~ ${re} ]]; then
        echo "WARN: ${config} has a res_instances job, but its environment name can't be carried over. Run the installer again with RES_ENVIRONMENT_NAME=<name> to keep RES discovery" >&2
        return 0
    fi
    if install -d -m 0755 "${env_file%/*}" \
        && printf 'RES_ENVIRONMENT_NAME=%s\n' "${name}" > "${env_file}.new" \
        && chmod 0644 "${env_file}.new" \
        && mv -f "${env_file}.new" "${env_file}"; then
        echo "RES discovery is on for the environment ${name}: saved to ${env_file}, so this run and later ones keep it"
    else
        echo "WARN: could not save the RES environment name ${name} to ${env_file}. Run the installer again with RES_ENVIRONMENT_NAME=${name} to keep RES discovery" >&2
    fi
    return 0
}

# Use the proxy that an earlier install saved:
#   load_saved_proxy <proxy.env>
# On a cluster whose only way out is a proxy, the first boot has it in its
# environment (ParallelCluster's Proxy setting), and installer/install.sh
# saves it in that file (monitoring_proxy in installer/common.sh). sudo and
# Systems Manager start a re-run or an upgrade without that environment, and
# the downloads below would reach nothing. Called when the environment
# names no HTTPS proxy. It exports HTTPS_PROXY, https_proxy, HTTP_PROXY and
# http_proxy, NO_PROXY and no_proxy when the file has them, and
# MONITORING_PROXY_SOURCE=saved, which tells the installer where the proxy
# comes from, and prints one line. The file is read line by line for these
# six names and never sourced. A value that is no proxy address, or no list
# of hosts, is not used: without a valid HTTPS proxy, nothing is exported,
# and the HTTP proxy is the HTTPS proxy unless the file has a valid one.
load_saved_proxy() {
    local file="$1" line proxy="" lower="" http="" http_lower="" no="" no_lower=""
    [[ -r "${file}" ]] || return 0
    while IFS= read -r line || [[ -n "${line}" ]]; do
        case "${line}" in
            HTTPS_PROXY=*) proxy="${line#*=}" ;;
            https_proxy=*) lower="${line#*=}" ;;
            HTTP_PROXY=*)  http="${line#*=}" ;;
            http_proxy=*)  http_lower="${line#*=}" ;;
            NO_PROXY=*)    no="${line#*=}" ;;
            no_proxy=*)    no_lower="${line#*=}" ;;
        esac
    done < "${file}"
    proxy="${proxy:-${lower}}" http="${http:-${http_lower}}" no="${no:-${no_lower}}"
    [[ "${proxy}" =~ ${proxy_re} ]] || return 0
    [[ "${http}" =~ ${proxy_re} ]] || http="${proxy}"
    export HTTPS_PROXY="${proxy}" https_proxy="${proxy}" HTTP_PROXY="${http}" http_proxy="${http}"
    if [[ "${no}" =~ ${no_proxy_re} ]]; then
        export NO_PROXY="${no}" no_proxy="${no}"
    fi
    export MONITORING_PROXY_SOURCE=saved
    echo "Using the proxy ${proxy}, which an earlier install saved in ${file}"
}

# Print the tag that https://github.com/<repo>/releases/latest redirects to.
# That page isn't part of the GitHub REST API, whose unauthenticated limit
# (60 requests an hour per IP address) one scale-out behind a NAT gateway can
# use up. 3 attempts, 5 s and then 10 s apart. When none gives a release
# tag, it prints an error and returns 1: installing any other version would
# leave nodes on a different version than latest names, without saying so.
resolve_latest() {
    local url="https://github.com/${REPO_SLUG}/releases/latest" location="" tag attempt
    for attempt in 1 2 3; do
        location=$(curl -fsS -o /dev/null --max-time 30 -w '%{redirect_url}' "${url}") || location=""
        tag="${location##*/releases/tag/}"
        if [[ "${tag}" != "${location}" && "${tag}" =~ ^[A-Za-z0-9._-]+$ ]]; then
            echo "${tag}"
            return 0
        fi
        if [[ "${attempt}" -lt 3 ]]; then
            sleep "$((attempt * 5))"
        fi
    done
    echo "ERROR: could not resolve latest from ${url} (redirect: ${location:-none}); not falling back to another version. Pass a release tag instead of latest to skip this lookup" >&2
    return 1
}

# Install the monitoring tree on NODE-LOCAL disk, NOT under /home.
# On AWS PCS, /home is a SHARED filesystem (FSx for OpenZFS over NFS) mounted on
# every node. Extracting/owning/sed-ing the tree there makes the login node and
# every compute node race on the same files at first boot, which intermittently
# fails with "error reading input file: Stale file handle" (one node's tar
# replaces an inode another node is mid-read). /opt is local to each node, so
# each install is independent.
MONITORING_HOME="/opt/${MONITORING_DIR_NAME}"

# Download a file, and try again when the network or the server fails:
#   download <url> <file>
# Up to 4 attempts, 5, 15 and 30 s apart, each with 15 s to connect and
# 300 s in all. It tries again after a network error, a timeout and the
# HTTP statuses 408, 429 and 5xx, and prints a WARN line before each wait.
# Behind a proxy, the answer to an https:// address can be the proxy's own,
# to the CONNECT that asks it for the connection: a 503 or a 504 when it
# can't reach the server, a 403 when its rules don't allow the host. The
# same statuses of a proxy are tried again.
# It returns:
#   0  the file is there. An attempt writes <file>.part and renames it, so
#      a download that fails never leaves a part of a file, and never
#      replaces the file of an earlier download.
#   2  the server answered with another HTTP status of 400 or more: the
#      address doesn't exist, or isn't allowed. Asked once, without a
#      message: the caller knows what it means.
#   1  after the fourth attempt, with an ERROR line that names the
#      address, the attempts and the last error. And at once, with such a
#      line, when a proxy answered with another status of 400 or more:
#      never 2, because a proxy's answer says nothing about the address.
# After 1 and 2, DOWNLOAD_ERROR holds the last error, for the caller's own
# message. installer/common.sh and
# parallelcluster-setup/build-custom-ami-component.sh have the same
# function, word for word (a unit test compares the three): this script
# and the AMI build component run before the tree exists.
download() {
    local url="$1" file="$2" attempt rc out code connect
    local waits=(5 15 30) code_re='http_code=([0-9]{3})' connect_re='http_connect=([0-9]{3})'
    for attempt in 1 2 3 4; do
        rc=0
        # mv is part of the attempt, so that its error is reported as
        # curl's is. -T: a directory in the file's place is an error.
        out="$(curl -fsSL --connect-timeout 15 --max-time 300 -o "${file}.part" \
            -w 'http_code=%{http_code} http_connect=%{http_connect}' \
            "${url}" 2>&1 && mv -f -T "${file}.part" "${file}" 2>&1)" || rc=$?
        if [[ "${rc}" == 0 ]]; then
            return 0
        fi
        rm -f "${file}.part"
        code=000 connect=000
        if [[ "${out}" =~ ${code_re} ]]; then code="${BASH_REMATCH[1]}"; fi
        if [[ "${out}" =~ ${connect_re} ]]; then connect="${BASH_REMATCH[1]}"; fi
        # The error message on one line, without the statuses that -w printed.
        out="${out//http_code=[0-9][0-9][0-9]/}"
        out="${out//http_connect=[0-9][0-9][0-9]/}"
        read -r out <<<"${out//$'\n'/ }" || true
        DOWNLOAD_ERROR="${out:-curl exit status ${rc}}"
        if [[ "${connect}" == [45][0-9][0-9] ]]; then
            # A proxy answered the CONNECT for an https:// address itself.
            # curl -f exits 22 for that too, with the proxy's status in its
            # message and no status of the server. It says nothing about
            # the address, so it never returns 2.
            DOWNLOAD_ERROR="the proxy answered with HTTP status ${connect} (${DOWNLOAD_ERROR})"
            case "${connect}" in
                408|429|5??) ;;
                *)
                    out="${attempt} attempts"
                    if [[ "${attempt}" == 1 ]]; then out="1 attempt"; fi
                    echo "ERROR: could not download ${url} after ${out}: ${DOWNLOAD_ERROR}. Not tried again. The hosts that a proxy must allow are in 'Network requirements' of README.md" >&2
                    return 1 ;;
            esac
        elif [[ "${rc}" == 22 ]]; then
            # curl -f exits 22 for an HTTP status of 400 or more.
            case "${code}" in
                408|429|5??) ;;
                *) return 2 ;;
            esac
        fi
        if [[ "${attempt}" -lt 4 ]]; then
            echo "WARN: could not download ${url} (${DOWNLOAD_ERROR}): attempt $((attempt + 1)) of 4 in ${waits[attempt - 1]} s" >&2
            sleep "${waits[attempt - 1]}"
        fi
    done
    echo "ERROR: could not download ${url} after 4 attempts: ${DOWNLOAD_ERROR}" >&2
    return 1
}

# Fetch the tarball. /archive supports both tag and branch paths. The branch
# is tried only when GitHub says that there is no such tag (download
# returns 2). When the tag's tarball can't be downloaded (1), download has
# said why, and a branch of the same name must not be installed instead:
# that holds for an answer of a proxy too, which is never 2. When GitHub
# has neither, download has printed nothing: the message names both
# addresses, each asked once, with GitHub's answers.
fetch_tarball() {
    local tag_url="https://github.com/${REPO_SLUG}/archive/refs/tags/${REF}.tar.gz"
    local branch_url="https://github.com/${REPO_SLUG}/archive/refs/heads/${REF}.tar.gz"
    local rc=0 tag_error
    download "${tag_url}" "${TARBALL}" || rc=$?
    if [[ "${rc}" == 0 ]]; then
        echo "fetched tag: ${tag_url}"
        return 0
    fi
    if [[ "${rc}" == 2 ]]; then
        tag_error="${DOWNLOAD_ERROR}"
        rc=0
        download "${branch_url}" "${TARBALL}" || rc=$?
        if [[ "${rc}" == 0 ]]; then
            echo "fetched branch: ${branch_url}"
            return 0
        fi
        if [[ "${rc}" == 2 ]]; then
            echo "ERROR: no tag and no branch ${REF}: ${tag_url} (${tag_error}) and ${branch_url} (${DOWNLOAD_ERROR}) were each asked once" >&2
        fi
    fi
    echo "ERROR: could not fetch ${REF} from ${REPO_SLUG}" >&2
    return 1
}

# --offline: use the tree that parallelcluster-setup/build-ami.sh baked into
# the AMI. The bake marker, which build-custom-ami-component.sh writes as its
# last step, names the version the AMI holds. Each error returns 1, so
# on_exit reports it and --compute-failure applies.
use_baked_tree() {
    local marker="${MONITORING_HOME}/.ami-bake" f baked_ref
    for f in "${marker}" "${MONITORING_HOME}/installer/install.sh"; do
        if [[ ! -r "${f}" ]]; then
            echo "ERROR: offline mode needs the monitoring tree that parallelcluster-setup/build-ami.sh bakes into the AMI; ${f} not found" >&2
            return 1
        fi
    done
    baked_ref="$(sed -n 's/^MONITORING_REF=//p' "${marker}" | head -n 1)"
    if [[ "${REF_GIVEN}" == 1 && "${REF}" == latest ]]; then
        echo "ERROR: offline mode can't resolve latest (it needs GitHub); this AMI holds ${baked_ref}: pass that version or none" >&2
        return 1
    fi
    if [[ "${REF_GIVEN}" == 1 && "${REF}" != "${baked_ref}" ]]; then
        echo "ERROR: Args ask for ${REF}, but this AMI holds ${baked_ref}: rebuild the AMI or change Args" >&2
        return 1
    fi
    echo "Offline mode: using ${baked_ref} baked into this AMI (${MONITORING_HOME}); no download"
}

if [[ "${OFFLINE}" == 1 ]]; then
    use_baked_tree || exit 1
    # The tree is the one that the AMI build baked, and the bake marker
    # names its version: a ref that an earlier download recorded is not
    # this tree's.
    rm -f "${MONITORING_HOME}/.installed-ref"
    # installer/install.sh then downloads nothing, installs no package and
    # pulls no image.
    export MONITORING_OFFLINE=1
else
    # A re-run or an upgrade behind a proxy has no proxy in its
    # environment: the downloads use the one that an earlier install saved.
    if [[ -z "${HTTPS_PROXY:-}${https_proxy:-}" ]]; then
        load_saved_proxy /etc/aws-parallelcluster-monitoring/proxy.env
    fi
    if [[ "${REF}" == "latest" ]]; then
        RESOLVED="$(resolve_latest)" || exit 1
        echo "Resolved 'latest' → ${RESOLVED} (https://github.com/${REPO_SLUG}/releases/latest)"
        REF="${RESOLVED}"
    fi
    remember_res_environment "${MONITORING_HOME}/prometheus/prometheus.yml" /etc/aws-parallelcluster-monitoring/res.env
    mkdir -p "${MONITORING_HOME}"
    fetch_tarball
    # The downloaded tree replaces any tree baked into a custom AMI, so the
    # bake marker would name the wrong version: remove it.
    rm -f "${MONITORING_HOME}/.ami-bake"
    tar xzf "${TARBALL}" -C "${MONITORING_HOME}" --strip-components 1
    rm -f "${TARBALL}"
    # The version of the tree that is there now: the tag, or the branch of
    # an install from a branch. installer/install.sh exports it for
    # Prometheus (write_version_metric in installer/common.sh).
    printf '%s\n' "${REF}" > "${MONITORING_HOME}/.installed-ref"
fi

chown -R "${CLUSTER_USER}:${CLUSTER_USER}" "${MONITORING_HOME}"
# But not nginx's TLS key and certificate on a head or login node that an
# earlier run set up: they are root's, and the installer keeps them
# (install_nginx_tls in installer/common.sh). Give them back at once.
if [[ -d "${MONITORING_HOME}/nginx/ssl" ]]; then
    chown -R root:root "${MONITORING_HOME}/nginx/ssl"
fi

# Hand off to the platform-aware installer.
# The installer runs under bash -x, and its shell trace goes only to the
# install log: BASH_XTRACEFD names descriptor 3, which is open on the log.
# That bash takes the variable out of its environment (export -n) before it
# reads install.sh, so the variable stays with the installer's shell and
# reaches no process that the installer starts. A bash that finds it in its
# environment and has no descriptor 3 prints "BASH_XTRACEFD: 3: invalid
# value for trace file descriptor": rpm closes the descriptor before it
# runs a package's scriptlet, and /bin/sh is bash on Amazon Linux, RHEL and
# Rocky Linux, so each scriptlet of the OS bootstrap would print that line
# into the installer's output. This script does it, and not install.sh,
# because it also starts the installers of earlier releases: a node whose
# script address names the main branch and whose argument names a release
# runs this script with that release's tree.
# The log is root-only. tee keeps an existing file's mode, so create the
# file first; this also tightens a world-readable log left by an older
# version. Up to v3.4.4 the trace also went to standard output, and from
# there to cfn-init.log and CloudWatch Logs on ParallelCluster, and to the
# log of the node lifecycle action or cloud-init-output.log on AWS PCS.
# The installer's own output (stdout and stderr) goes to standard output, to
# the log, and to a file in the work directory, whose last lines on_exit
# prints when the install fails. The trace and the output reach the log
# through two writers, both appending, so their order there is close, not
# exact.
install -m 0600 /dev/null "${LOG_FILE}"
INSTALLER_RAN=1
export MONITORING_NODE_TYPE_FILE="${WORK_DIR}/node-type"
export MONITORING_COMPONENT_FILE="${WORK_DIR}/component"
set +e
# SC2094: both sides append to the log, and neither reads it. SC2016: "$0"
# is for the bash that runs the installer, which gets install.sh as $0.
# shellcheck disable=SC2016,SC2094
BASH_XTRACEFD=3 bash -x -c 'export -n BASH_XTRACEFD; . "$0"' "${MONITORING_HOME}/installer/install.sh" \
    3>>"${LOG_FILE}" 2>&1 | tee -a "${LOG_FILE}" "${WORK_DIR}/output"
rc=${PIPESTATUS[0]}
set -e
exit "${rc}"
