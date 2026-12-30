#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Shared helpers and pinned versions for the monitoring installer.
# Sourced by installer/install.sh and installer/os/*.sh

set -euo pipefail

# ---------------------------------------------------------------------------
# Pinned upstream versions.
# Bump these deliberately; do not use floating tags like "latest".
# ---------------------------------------------------------------------------
readonly SLURM_EXPORTER_VERSION="1.8.0"
readonly SLURM_EXPORTER_REPO="rivosinc/prometheus-slurm-exporter"
# SHA-256 of the release tarballs, as published in the release's
# prometheus-slurm-exporter_1.8.0_checksums.txt. Update them with the version.
readonly SLURM_EXPORTER_SHA256_AMD64="903b8e3c9684a6c43e433b36a3582c1c93d461a1a9516a666d2ef0a8886c2046"
readonly SLURM_EXPORTER_SHA256_ARM64="38adb5e51df1c4fa43709e4f03cc9eb67264bd923eff63ef357b13a96d1a09ef"

# Docker Compose v2 plugin. Amazon Linux 2 / 2023 install this binary directly
# (their repos don't ship docker-compose-plugin); RHEL/Ubuntu get it from the
# docker-ce repo. Kept here as the single source of truth so the OS scripts and
# the idempotency check below agree on one version.
readonly COMPOSE_PLUGIN_VERSION="v5.8.1"
readonly COMPOSE_PLUGIN_PATH="/usr/libexec/docker/cli-plugins/docker-compose"
# SHA-256 of the release's docker-compose-linux-x86_64 and
# docker-compose-linux-aarch64 binaries, as published in the release's
# checksums.txt. Update them with the version.
readonly COMPOSE_PLUGIN_SHA256_X86_64="cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359"
readonly COMPOSE_PLUGIN_SHA256_AARCH64="e169103deb35aa6633a78eca0a2a0658275d573dd689a33c839c71badfa00cce"

# System group that may read the instance-role credentials in
# /run/prometheus-ec2-creds. custom-metrics/refresh-ec2-credentials.sh uses
# the same name.
# shellcheck disable=SC2034  # used by installer/install.sh
readonly CREDS_GROUP="monitoring-creds"

# Where the installer keeps what later runs, the containers and the units
# read: the settings that a run saved (prometheus.env,
# prometheus-memory.env, res.env, proxy.env, dcgm-exporter.env), the
# containers' AWS configuration and the units' environment files. Not
# readonly: the unit tests point it at a temporary directory.
MONITORING_ETC_DIR=/etc/aws-parallelcluster-monitoring

# Container images are pinned, by version and by digest, in the compose
# files themselves (compose/{head,compute,compute.gpu}.yml). The installer
# does not rewrite them — keeping them in compose YAML means
# `cat compose/*.yml` is the single source of truth for what's running.

# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------
log()  { printf '[monitoring-install] %s\n' "$*"; }
warn() { printf '[monitoring-install][WARN] %s\n' "$*" >&2; }
die()  { printf '[monitoring-install][ERROR] %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# Keep secrets out of the shell trace. post-install.sh runs the installer
# under `bash -x`, and the trace goes to the install log, which only root
# can read. Up to v3.4.4 it also went to standard output, and so, on
# ParallelCluster, to cfn-init.log and from there to CloudWatch Logs. Wrap
# code that handles a secret in:
#   { xtrace_suspend; } 2>/dev/null
#   ...
#   { xtrace_restore; } 2>/dev/null
# The braces and 2>/dev/null keep the toggles themselves out of the trace.
# xtrace_restore only turns tracing back on if it was on before, so a plain
# `sudo bash install.sh` re-run stays untraced.
# ---------------------------------------------------------------------------
xtrace_suspend() {
    if [[ $- == *x* ]]; then _XTRACE_WAS_ON=1; else _XTRACE_WAS_ON=0; fi
    set +x
}
xtrace_restore() {
    if [[ "${_XTRACE_WAS_ON:-0}" == 1 ]]; then set -x; fi
}

# ---------------------------------------------------------------------------
# OS detection. Writes to global OS_ID and OS_VERSION_ID.
# ---------------------------------------------------------------------------
detect_os() {
    [[ -r /etc/os-release ]] || die "/etc/os-release not found, cannot detect OS"
    # shellcheck disable=SC1091
    . /etc/os-release
    OS_ID="${ID:-unknown}"
    OS_VERSION_ID="${VERSION_ID:-unknown}"
    export OS_ID OS_VERSION_ID
    log "Detected OS: ${OS_ID} ${OS_VERSION_ID}"
}

# Pick the right OS-specific install script. Returns path or empty.
pick_os_script() {
    local dir="$1"
    case "${OS_ID}:${OS_VERSION_ID}" in
        amzn:2)            echo "${dir}/alinux2.sh" ;;
        amzn:2023)         echo "${dir}/alinux2023.sh" ;;
        ubuntu:22.04|ubuntu:24.04|ubuntu:26.04) echo "${dir}/ubuntu.sh" ;;
        rhel:9*|rocky:9*|almalinux:9*|centos:9*) echo "${dir}/rhel9.sh" ;;
        rhel:10*|rocky:10*|almalinux:10*|centos:10*) echo "${dir}/rhel10.sh" ;;
        *) echo "" ;;
    esac
}

# ---------------------------------------------------------------------------
# Print the default user of a node whose platform doesn't name it: an AWS
# PCS node, an Amazon RES desktop, or the instance of an AMI build
# (ParallelCluster names it in cfnconfig):
#   default_cluster_user
# ubuntu on Ubuntu images, rocky on Rocky Linux images, which have no
# ec2-user, and ec2-user everywhere else, also on a node that has none of
# the three. post-install.sh has the same lookup, because it runs before
# the tree exists, and a unit test runs both on the same nodes.
# ---------------------------------------------------------------------------
default_cluster_user() {
    if [[ -d /home/ubuntu ]] && id ubuntu >/dev/null 2>&1; then
        echo ubuntu
    elif ! id ec2-user >/dev/null 2>&1 && id rocky >/dev/null 2>&1; then
        echo rocky
    else
        echo ec2-user
    fi
}

# ---------------------------------------------------------------------------
# Let the node's default user (PLATFORM_USER) run docker without sudo:
#   add_user_to_docker_group
# installer/install.sh calls it once, after the OS bootstrap or the fast
# path. No part of the monitoring stack needs it, so a failure is a warning:
# when the OS scripts ran usermod themselves, a user that didn't exist ended
# the install with exit status 6.
# ---------------------------------------------------------------------------
add_user_to_docker_group() {
    local error
    if ! error="$(usermod -a -G docker "${PLATFORM_USER}" 2>&1)"; then
        warn "Could not add ${PLATFORM_USER} to the docker group (${error}): that user needs sudo to run docker. The monitoring stack doesn't need it"
    fi
}

# ---------------------------------------------------------------------------
# Detect CPU arch for downloading the right exporter binary.
# ---------------------------------------------------------------------------
detect_arch() {
    case "$(uname -m)" in
        x86_64)  echo "amd64" ;;
        aarch64) echo "arm64" ;;
        *) die "Unsupported CPU arch: $(uname -m)" ;;
    esac
}

# ---------------------------------------------------------------------------
# Detect GPU instances by checking for an NVIDIA device, not by parsing the
# instance-type string. Works for current and future GPU families.
# ---------------------------------------------------------------------------
has_nvidia_gpu() {
    grep -qi 'nvidia' <<<"$(lspci 2>/dev/null)" && return 0
    [[ -e /dev/nvidia0 ]] && return 0
    return 1
}


# ---------------------------------------------------------------------------
# Install a file only when it changed:
#   install_changed <mode> <src> <dst>
# Returns 1, and touches nothing, when dst exists with the content of src
# and that mode. Otherwise installs src as dst with the mode, or dies, and
# returns 0.
# ---------------------------------------------------------------------------
install_changed() {
    local mode="$1" src="$2" dst="$3"
    if [[ -f "${dst}" ]] && cmp -s "${src}" "${dst}" && [[ "$(stat -c %a "${dst}")" == "${mode#0}" ]]; then
        return 1
    fi
    install -m "${mode}" "${src}" "${dst}" || die "Could not install ${dst}"
    return 0
}

# ---------------------------------------------------------------------------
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
# message. post-install.sh and
# parallelcluster-setup/build-custom-ami-component.sh have the same
# function, word for word (a unit test compares the three): they run
# before the tree, and this file with it, exists.
# ---------------------------------------------------------------------------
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

# ---------------------------------------------------------------------------
# apt-get that waits while another apt or dpkg process holds a lock:
#   apt_get <arguments...>
# Every apt-get call of the installer goes through it. On a node booted from
# an image that is more than a day old, unattended-upgrades or apt-daily can
# run in the first minutes after boot, and plain apt-get then fails at once
# with exit status 100 and "Could not get lock":
#   - DPkg::Lock::Timeout=600 makes apt-get install wait for the lock of
#     dpkg, which an upgrade holds for minutes;
#   - apt-get update doesn't wait for the lock of the package lists
#     (/var/lib/apt/lists/lock), whatever that timeout. So while apt-get
#     reports that it could not get a lock, the command is run again every
#     10 s, with a line before each wait, for up to 10 minutes.
# Any other failure returns at once. apt-get's exit status is returned, and
# its messages go to stderr when it ends. It runs without a prompt
# (DEBIAN_FRONTEND=noninteractive).
# ---------------------------------------------------------------------------
apt_get() {
    local err rc lock start=${SECONDS} waited=0
    err="$(mktemp)"
    while :; do
        rc=0
        DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 "$@" 2> "${err}" || rc=$?
        cat "${err}" >&2
        lock="$(grep -m 1 'Could not get lock' "${err}")" || lock=""
        if [[ "${rc}" == 0 || -z "${lock}" ]]; then
            break
        fi
        # 10 minutes by the clock, which an apt-get install that waited for
        # the lock of dpkg has used up, or 60 waits.
        if (( SECONDS - start >= 600 || waited >= 600 )); then
            warn "apt-get $1: another apt or dpkg process still holds a lock after 10 minutes"
            break
        fi
        log "apt-get $1: another apt or dpkg process holds a lock (${lock#E: }); trying again in 10 s"
        sleep 10
        waited=$((waited + 10))
    done
    rm -f "${err}"
    return "${rc}"
}

# ---------------------------------------------------------------------------
# Install rivosinc prometheus-slurm-exporter from a prebuilt release.
# Replaces the old "go build from vpenso fork" flow. A restart leaves
# 127.0.0.1:9092 free for a moment, where any local user could listen, so
# the exporter restarts only to run a new binary or unit, or to start when
# it isn't running.
# ---------------------------------------------------------------------------
install_slurm_exporter() {
    local arch tmpdir asset url expected changed=0
    arch="$(detect_arch)"
    case "${arch}" in
        amd64) expected="${SLURM_EXPORTER_SHA256_AMD64}" ;;
        arm64) expected="${SLURM_EXPORTER_SHA256_ARM64}" ;;
    esac
    asset="prometheus-slurm-exporter_linux_${arch}.tar.gz"
    url="https://github.com/${SLURM_EXPORTER_REPO}/releases/download/v${SLURM_EXPORTER_VERSION}/${asset}"
    tmpdir="$(mktemp -d)"
    log "Downloading prometheus-slurm-exporter ${SLURM_EXPORTER_VERSION} (${arch})"
    if ! download "${url}" "${tmpdir}/${asset}"; then
        rm -rf "${tmpdir}"
        die "Could not download the Slurm exporter from ${url}: ${DOWNLOAD_ERROR}"
    fi
    if ! (cd "${tmpdir}" && printf '%s  %s\n' "${expected}" "${asset}" | sha256sum -c --status -); then
        rm -rf "${tmpdir}"
        die "${asset}: SHA-256 mismatch with the published checksum, refusing to install"
    fi
    log "Verified SHA-256 of ${asset}"
    tar -xzf "${tmpdir}/${asset}" -C "${tmpdir}"
    if install_changed 0755 "${tmpdir}/prometheus-slurm-exporter" /usr/bin/prometheus-slurm-exporter; then
        changed=1
    fi
    rm -rf "${tmpdir}"

    log "Installing slurm_exporter systemd unit"
    if install_changed 0644 "${MONITORING_HOME}/prometheus-slurm-exporter/slurm_exporter.service" \
        /etc/systemd/system/slurm_exporter.service; then
        changed=1
    fi
    systemctl daemon-reload
    systemctl enable slurm_exporter
    if [[ "${changed}" == 1 ]] || ! systemctl is-active --quiet slurm_exporter; then
        systemctl restart slurm_exporter
    else
        log "slurm_exporter runs the installed binary and unit: not restarted"
    fi
}

# ---------------------------------------------------------------------------
# The port where a ParallelCluster head node's slurmctld serves Slurm's
# native metrics: the first port of ParallelCluster's SlurmctldPort range
# (6820-6829). See docs/slurm-metrics.md.
# ---------------------------------------------------------------------------
readonly SLURM_NATIVE_METRICS_PORT=6820

# ---------------------------------------------------------------------------
# Choose the Slurm metrics source of a ParallelCluster head node. Sets the
# global SLURM_METRICS_SOURCE to "native" when slurmctld answers
# /metrics/jobs with HTTP 200 and the slurm_jobs series, and to "exporter"
# (the Slurm exporter) in every other case, and logs the reason. Without an
# HTTP response it tries again every 5 s, 6 times in all, in case slurmctld
# is restarting. The body stays in a temp file: a variable would copy it
# into the install trace.
# ---------------------------------------------------------------------------
detect_slurm_metrics_source() {
    local url="http://127.0.0.1:${SLURM_NATIVE_METRICS_PORT}/metrics/jobs"
    local body code reason try
    body="$(mktemp)"
    for try in 1 2 3 4 5 6; do
        code="$(curl -s -o "${body}" -w '%{http_code}' --max-time 5 "${url}")" || code=000
        if [[ "${code}" != 000 || "${try}" == 6 ]]; then
            break
        fi
        sleep 5
    done
    if [[ "${code}" == 200 ]] && grep -q '^slurm_jobs ' "${body}"; then
        SLURM_METRICS_SOURCE=native
        reason="slurmctld serves them on 127.0.0.1:${SLURM_NATIVE_METRICS_PORT}"
    else
        SLURM_METRICS_SOURCE=exporter
        case "${code}" in
            200) reason="HTTP 200 without the slurm_jobs series: MetricsType is not metrics/openmetrics" ;;
            401) reason="HTTP 401: PrivateData is set, and slurmctld then refuses the metrics" ;;
            000) reason="no HTTP response on 127.0.0.1:${SLURM_NATIVE_METRICS_PORT}: Slurm older than 25.11, CommunicationParameters=disable_http, the http-parser library missing, or another SlurmctldPort" ;;
            *)   reason="HTTP ${code} from ${url}" ;;
        esac
    fi
    rm -f "${body}"
    log "Slurm metrics source: ${SLURM_METRICS_SOURCE} (${reason})"
}

# ---------------------------------------------------------------------------
# Fill or empty a marked block of scrape jobs in a prometheus.yml:
#   set_scrape_block <prometheus.yml> <name> [<snippet>]
# The lines between "  # BEGIN <name>" and "  # END <name>" become the jobs
# of the snippet: the snippet without its leading comment and empty lines,
# indented by two spaces. Without a snippet, the block becomes empty.
# Returns 1 and leaves the file as it is unless both lines are there, for
# example in a prometheus.yml that the operator maintains. Rewrites the file
# in place, so it keeps its mode (Prometheus reads it as nobody), its owner
# and its inode.
# ---------------------------------------------------------------------------
set_scrape_block() {
    local config="$1" name="$2" snippet="${3:-}" tmp
    grep -qxF -- "  # BEGIN ${name}" "${config}" || return 1
    grep -qxF -- "  # END ${name}" "${config}" || return 1
    tmp="$(mktemp)"
    awk -v snippet="${snippet}" -v begin="  # BEGIN ${name}" -v end="  # END ${name}" '
        $0 == begin {
            print
            body = 0
            while (snippet != "" && (getline line < snippet) > 0) {
                if (!body && (line ~ /^#/ || line == "")) continue
                body = 1
                print (line == "" ? "" : "  " line)
            }
            if (snippet != "") close(snippet)
            skip = 1
            next
        }
        $0 == end { skip = 0 }
        !skip { print }
    ' "${config}" > "${tmp}"
    cat "${tmp}" > "${config}"
    rm -f "${tmp}"
}

# ---------------------------------------------------------------------------
# Replace the Slurm scrape jobs of a ParallelCluster prometheus.yml with the
# jobs of a snippet (prometheus/scrape-slurm-exporter.yml or
# scrape-slurm-native.yml), in the block "slurm_metrics" (set_scrape_block):
#   set_slurm_scrape_jobs <prometheus.yml> <snippet>
# ---------------------------------------------------------------------------
set_slurm_scrape_jobs() {
    set_scrape_block "$1" slurm_metrics "$2"
}

# ---------------------------------------------------------------------------
# On the native path, remove what install_slurm_exporter installed: stop and
# disable slurm_exporter.service, and delete its unit and the binary. Does
# nothing when neither is there.
# ---------------------------------------------------------------------------
remove_slurm_exporter() {
    local unit=/etc/systemd/system/slurm_exporter.service bin=/usr/bin/prometheus-slurm-exporter
    [[ -e "${unit}" || -e "${bin}" ]] || return 0
    systemctl disable --now slurm_exporter.service || true
    rm -f "${unit}" "${bin}"
    systemctl daemon-reload
    log "Removed the Slurm exporter (slurm_exporter.service and ${bin}): Prometheus scrapes slurmctld's native metrics"
}

# ---------------------------------------------------------------------------
# Install the EFA hw_counters textfile collector + systemd timer.
# Safe on all nodes/instances: efa-metrics.sh writes an empty file when no
# EFA hardware is present. Called on head/login and compute nodes so EFA
# panels populate wherever EFA-capable instances run node_exporter.
# ---------------------------------------------------------------------------
install_efa_collector() {
    mkdir -p /var/lib/prometheus/node-exporter
    install -m 0755 "${MONITORING_HOME}/custom-metrics/efa-metrics.sh" /usr/local/bin/
    install -m 0644 "${MONITORING_HOME}/systemd/efa-metrics.service" /etc/systemd/system/
    install -m 0644 "${MONITORING_HOME}/systemd/efa-metrics.timer" /etc/systemd/system/
    systemctl daemon-reload
    /usr/local/bin/efa-metrics.sh || true   # first run (no-op without EFA)
    systemctl enable --now efa-metrics.timer
    log "EFA hw_counters textfile collector active"
}

# ---------------------------------------------------------------------------
# Install the NVIDIA Container Toolkit, which dcgm-exporter's container needs
# to reach the GPUs, unless the node has it:
#   install_nvidia_container_toolkit
# A node that has nvidia-ctk, from a GPU AMI or an earlier boot, gets one log
# line and nothing else: no download, no package manager, and it keeps the
# version it has. Otherwise NVIDIA's repository files are downloaded with
# retries (download) and the package is installed with dnf, yum or apt_get,
# which waits for the apt and dpkg locks. It replaces the deprecated
# nvidia-docker2. installer/install.sh calls it at boot, and
# parallelcluster-setup/build-custom-ami-component.sh when it builds an AMI.
# Registering the runtime with Docker is the caller's step.
# ---------------------------------------------------------------------------
install_nvidia_container_toolkit() {
    local nvidia=https://nvidia.github.io/libnvidia-container
    local keyring=/usr/share/keyrings/nvidia-container-toolkit-keyring.asc tmpdir
    if command -v nvidia-ctk >/dev/null 2>&1; then
        log "nvidia-container-toolkit is already installed ($(nvidia-ctk --version 2>/dev/null | head -n 1)): not installing it again"
        return 0
    fi
    case "${OS_ID}" in
        amzn|rhel|rocky|almalinux|centos)
            log "Installing nvidia-container-toolkit"
            download "${nvidia}/stable/rpm/nvidia-container-toolkit.repo" /etc/yum.repos.d/nvidia-container-toolkit.repo \
                || die "Could not download ${nvidia}/stable/rpm/nvidia-container-toolkit.repo for the NVIDIA Container Toolkit: ${DOWNLOAD_ERROR}"
            (dnf -y install nvidia-container-toolkit 2>/dev/null) \
                || yum -y install nvidia-container-toolkit
            ;;
        ubuntu|debian)
            log "Installing nvidia-container-toolkit"
            download "${nvidia}/gpgkey" "${keyring}" \
                || die "Could not download ${nvidia}/gpgkey for the NVIDIA Container Toolkit: ${DOWNLOAD_ERROR}"
            # NVIDIA's list, with the key that signs it. It is downloaded
            # into a directory that only root can write.
            tmpdir="$(mktemp -d)"
            if ! download "${nvidia}/stable/deb/nvidia-container-toolkit.list" "${tmpdir}/nvidia-container-toolkit.list"; then
                rm -rf "${tmpdir}"
                die "Could not download ${nvidia}/stable/deb/nvidia-container-toolkit.list for the NVIDIA Container Toolkit: ${DOWNLOAD_ERROR}"
            fi
            sed "s#deb https://#deb [signed-by=${keyring}] https://#g" "${tmpdir}/nvidia-container-toolkit.list" \
                > /etc/apt/sources.list.d/nvidia-container-toolkit.list
            rm -rf "${tmpdir}"
            apt_get update
            apt_get install -y nvidia-container-toolkit
            ;;
        *) warn "No NVIDIA toolkit install path for OS '${OS_ID}', skipping" ;;
    esac
}

# ---------------------------------------------------------------------------
# Print the pinned SHA-256 of the Compose plugin binary of an architecture,
# as `uname -m` names it:
#   compose_plugin_sha256 x86_64|aarch64
# Returns 1 for any other architecture. A function, so that a test can
# stand in for it.
# ---------------------------------------------------------------------------
compose_plugin_sha256() {
    case "$1" in
        x86_64)  echo "${COMPOSE_PLUGIN_SHA256_X86_64}" ;;
        aarch64) echo "${COMPOSE_PLUGIN_SHA256_AARCH64}" ;;
        *) return 1 ;;
    esac
}

# ---------------------------------------------------------------------------
# Install the Docker Compose v2 plugin binary at the pinned version,
# idempotently. Used by the OS scripts whose repos don't ship the plugin as a
# package (Amazon Linux 2 / 2023). If the pinned version is already installed
# (e.g. baked into a custom AMI, or a previous run), the ~34MB download is
# skipped — this is what stops the plugin being re-fetched on every boot.
# Root runs this binary, so the download is checked against the pinned
# SHA-256 before it gets its name: it goes to a temporary file in the plugin
# directory, and is renamed only when the checksum matches. A download that
# doesn't match is removed, and the install stops.
# ---------------------------------------------------------------------------
install_compose_plugin_binary() {
    local want="${COMPOSE_PLUGIN_VERSION#v}" have="" arch asset expected tmp url
    if [[ -x "${COMPOSE_PLUGIN_PATH}" ]]; then
        have="$(docker compose version --short 2>/dev/null | sed 's/^v//')"
    fi
    if [[ "${have}" == "${want}" ]]; then
        log "Docker Compose plugin v${want} already present — skipping download"
        return 0
    fi
    arch="$(uname -m)"
    asset="docker-compose-linux-${arch}"
    expected="$(compose_plugin_sha256 "${arch}")" \
        || die "No pinned SHA-256 for ${asset}: the Docker Compose plugin binary is installed on x86_64 and aarch64 only"
    log "Installing Docker Compose plugin ${COMPOSE_PLUGIN_VERSION}"
    install -d -m 0755 "$(dirname "${COMPOSE_PLUGIN_PATH}")"
    url="https://github.com/docker/compose/releases/download/${COMPOSE_PLUGIN_VERSION}/${asset}"
    tmp="$(mktemp "${COMPOSE_PLUGIN_PATH}.XXXXXX")"
    # A download that fails leaves the plugin of another version in place.
    if ! download "${url}" "${tmp}"; then
        rm -f "${tmp}"
        die "Could not download the Docker Compose plugin ${COMPOSE_PLUGIN_VERSION} from ${url}: ${DOWNLOAD_ERROR}"
    fi
    if ! printf '%s  %s\n' "${expected}" "${tmp}" | sha256sum -c --status -; then
        rm -f "${tmp}"
        die "${asset}: SHA-256 mismatch with the published checksum, refusing to install"
    fi
    log "Verified SHA-256 of ${asset}"
    chmod 0755 "${tmp}"
    mv -f "${tmp}" "${COMPOSE_PLUGIN_PATH}"
}

# ---------------------------------------------------------------------------
# True when the container runtime is already usable: the docker daemon
# responds and the compose v2 plugin works. On a pre-baked custom AMI this
# lets install.sh skip the whole per-OS bootstrap (docker install + compose
# download), which is the bulk of a compute node's monitoring boot overhead.
# ---------------------------------------------------------------------------
docker_runtime_ready() {
    docker info    >/dev/null 2>&1 || return 1
    docker compose version >/dev/null 2>&1 || return 1
    return 0
}

# ---------------------------------------------------------------------------
# Head/login nodes need jq (Cognito config, refresh-ec2-credentials.sh). The
# per-OS bootstrap installs it. When the fast path skips that bootstrap,
# install jq when it is missing. No package-manager call when it is present,
# so a pre-baked AMI still makes no repo calls.
# ---------------------------------------------------------------------------
ensure_jq() {
    if command -v jq >/dev/null 2>&1; then
        log "Fast path: jq already present"
        return 0
    fi
    log "Fast path: installing jq, which head and login nodes need"
    # apt_get waits for the apt and dpkg locks instead of failing:
    # unattended-upgrades can hold them in the first minutes after boot,
    # when a node lifecycle action runs on an AMI with Docker baked in.
    if [[ "${OS_ID}" == "ubuntu" ]]; then
        apt_get update || true
    fi
    case "${OS_ID}:${OS_VERSION_ID}" in
        amzn:2)   yum -y install jq ;;
        ubuntu:*) apt_get install -y jq ;;
        *)        dnf -y install jq ;;
    esac || warn "could not install jq"
    command -v jq >/dev/null 2>&1 || die "jq is required on head/login nodes and could not be installed"
}

# ---------------------------------------------------------------------------
# The official ParallelCluster Ubuntu 24.04 AMIs run apache2 on port 80. The
# monitoring nginx uses the host network and needs ports 80 and 443, so stop
# and disable apache2 when it holds either port. apache2 on other ports is
# left alone.
# ---------------------------------------------------------------------------
release_web_ports_from_apache2() {
    local listeners
    listeners="$(ss -Hltnp '( sport = :80 or sport = :443 )' 2>/dev/null)" || listeners=""
    if grep -q '"apache2"' <<<"${listeners}"; then
        log "apache2 holds port 80 or 443, which the monitoring nginx needs: stopping and disabling apache2"
        systemctl disable --now apache2
    fi
}

# ---------------------------------------------------------------------------
# Rocky Linux EC2 images enable cockpit.socket, which listens on port 9090.
# Prometheus uses the host network and needs 127.0.0.1:9090, so stop and
# disable cockpit.socket when it listens on that port. systemd holds the
# socket, so ss shows "systemd" rather than cockpit: read the unit instead.
# Disabling it also keeps it from taking the port again at the next boot.
# Cockpit on another port is left alone.
# ---------------------------------------------------------------------------
release_prometheus_port_from_cockpit() {
    local listen
    listen="$(systemctl show -p Listen --value cockpit.socket 2>/dev/null)" || listen=""
    grep -Eq '(^|:)9090 ' <<<"${listen}" || return 0
    if systemctl is-active --quiet cockpit.socket || systemctl is-enabled --quiet cockpit.socket; then
        log "cockpit.socket listens on port 9090, which Prometheus needs: stopping and disabling cockpit.socket"
        systemctl disable --now cockpit.socket
    fi
}

# ---------------------------------------------------------------------------
# nginx's self-signed TLS key and certificate, <nginx dir>/ssl/nginx.key and
# nginx.crt:
#   install_nginx_tls <nginx dir>
# The certificate names what the node is reached by: localhost and
# 127.0.0.1 (SSM port forwarding), the node's host name and its first
# address. It is valid for 10 years. For a trusted certificate, put a load
# balancer with ACM in front (docs/public-access.md).
#
# The key and certificate of an earlier run are kept when they are still
# good: both files exist, only the key's owner could read the key, the key
# belongs to the certificate, the certificate names exactly these names and
# addresses, and it is valid for 30 more days. Up to v3.4.4 every installer
# run made a new pair, so a browser that had accepted the certificate met
# an unknown one after each run. Otherwise a new pair is made: the old key
# is removed, and the new one is created under umask 077, in a subshell
# that leaves the installer's umask alone, so that its mode is 0600 on
# every OpenSSL (OpenSSL 1.0.2, on Amazon Linux 2, creates it with the
# process umask, and writing over an existing key keeps that file's mode).
#
# Both files and their directory belong to root: the key with mode 0600,
# the certificate 0644. nginx reads them as root when it starts and when it
# reloads. Up to v3.4.4 they belonged to the cluster's default user.
#
# The names go into a private copy of <nginx dir>/openssl.cnf. Up to v3.4.4
# the installer appended them to that file, which grew at every in-place
# re-run.
# ---------------------------------------------------------------------------
install_nginx_tls() {
    local nginx_dir="$1" ssl_dir="$1/ssl" key="$1/ssl/nginx.key" crt="$1/ssl/nginx.crt"
    local host_name private_ip wanted conf
    host_name="$(hostname -f 2>/dev/null)" || host_name=""
    private_ip="$(hostname -I 2>/dev/null | awk '{print $1}')" || private_ip=""
    # As `openssl x509 -text` prints them, sorted.
    wanted="$(printf '%s\n' "DNS:localhost" ${host_name:+"DNS:${host_name}"} \
        "IP Address:127.0.0.1" ${private_ip:+"IP Address:${private_ip}"} | LC_ALL=C sort -u)"
    mkdir -p "${ssl_dir}"
    if nginx_tls_is_current "${key}" "${crt}" "${wanted}"; then
        log "Kept nginx's TLS key and certificate: the node's names and addresses are unchanged"
    else
        conf="$(mktemp)"
        {
            cat "${nginx_dir}/openssl.cnf"
            echo ""
            echo "DNS.1=localhost"
            if [[ -n "${host_name}" ]]; then echo "DNS.2=${host_name}"; fi
            echo "IP.1=127.0.0.1"
            if [[ -n "${private_ip}" ]]; then echo "IP.2=${private_ip}"; fi
        } > "${conf}"
        rm -f "${key}" "${crt}"
        if ! (
            umask 077
            openssl req -new -x509 -nodes -newkey rsa:4096 -days 3650 \
                -keyout "${key}" -out "${crt}" -config "${conf}" >/dev/null 2>&1
        ); then
            rm -f "${conf}"
            die "Could not create nginx's TLS key and certificate (openssl req failed)"
        fi
        rm -f "${conf}"
        log "Created a new TLS key and certificate for nginx (SANs: localhost, ${host_name:-n/a}, 127.0.0.1, ${private_ip:-n/a})"
    fi
    chown root:root "${ssl_dir}" "${key}" "${crt}"
    chmod 0755 "${ssl_dir}"
    chmod 0600 "${key}"
    chmod 0644 "${crt}"
}

# ---------------------------------------------------------------------------
# Whether nginx's key and certificate of an earlier run can stay:
#   nginx_tls_is_current <key> <certificate> <wanted names>
# <wanted names> is the sorted list that install_nginx_tls builds, one
# "DNS:<name>" or "IP Address:<address>" per line. Returns 0 when both files
# exist, the key's mode gives group and others nothing (a key that others
# could read is replaced, not only protected), the key's modulus is the
# certificate's, the certificate's subject alternative names are exactly the
# wanted ones, and the certificate doesn't expire within 30 days. The names
# are read from `openssl x509 -text`, which OpenSSL 1.0.2 has too. Tracing
# is off meanwhile: the values are long, and one command reads the key.
# ---------------------------------------------------------------------------
nginx_tls_is_current() {
    local key="$1" crt="$2" wanted="$3" key_modulus crt_modulus names rc=1
    { xtrace_suspend; } 2>/dev/null
    if [[ -s "${key}" && -s "${crt}" && "$(stat -c %a "${key}" 2>/dev/null)" =~ ^[0-7]00$ ]]; then
        key_modulus="$(openssl rsa -noout -modulus -in "${key}" 2>/dev/null)" || key_modulus=""
        crt_modulus="$(openssl x509 -noout -modulus -in "${crt}" 2>/dev/null)" || crt_modulus=""
        names="$(openssl x509 -noout -text -in "${crt}" 2>/dev/null \
            | awk 'next_line { gsub(/^ +| +$/, ""); n = split($0, a, / *, */); for (i = 1; i <= n; i++) print a[i] }
                   { next_line = /X509v3 Subject Alternative Name/ }' | LC_ALL=C sort -u)" || names=""
        if [[ -n "${key_modulus}" && "${key_modulus}" == "${crt_modulus}" \
              && -n "${names}" && "${names}" == "${wanted}" ]] \
           && openssl x509 -noout -checkend 2592000 -in "${crt}" >/dev/null 2>&1; then
            rc=0
        fi
    fi
    unset key_modulus crt_modulus
    { xtrace_restore; } 2>/dev/null
    return "${rc}"
}

# ---------------------------------------------------------------------------
# docker compose up succeeds even when nginx then fails to bind and
# restarts in a loop, so check that it serves the landing page.
# ---------------------------------------------------------------------------
wait_for_nginx() {
    local _
    for _ in $(seq 1 30); do
        # The page goes straight into the here-string: a variable assignment
        # would copy all of it into the install trace.
        if grep -q '<title>HPC Cluster Monitoring</title>' \
            <<<"$(curl -fsk --max-time 5 https://127.0.0.1/ 2>/dev/null)"; then
            log "nginx is serving https://127.0.0.1/"
            return 0
        fi
        sleep 2
    done
    warn "listeners on ports 80 and 443:"
    ss -Hltnp '( sport = :80 or sport = :443 )' >&2 || true
    docker logs --tail 20 nginx >&2 || true
    die "nginx is not serving https://127.0.0.1/ after 60 s; another process may hold port 80 or 443"
}

# ---------------------------------------------------------------------------
# nginx reads nginx/conf.d and its certificate only when it starts or
# reloads, and Compose doesn't recreate the container when only bind-mounted
# files change. Without a reload, an in-place upgrade or a re-run would leave
# nginx serving the configuration and the certificate it started with: after
# an upgrade from v3.4 or earlier, a configuration that still proxies
# /slurmexporter/ to a port nothing in the stack serves. So a reload that
# fails, or doesn't take effect, is fatal:
#   reload_nginx [<container>]   (default: nginx)
# nginx -s reload parses the configuration before it signals the running
# nginx, so an invalid file fails there, and nginx keeps serving. Once it has
# signaled, it exits 0, and the running nginx can still keep its old
# configuration: when it can't open a listener of the new one, because
# another process holds the address, it logs "bind() to ... failed" and
# "still could not bind()", and goes on as before. nginx applies a new
# configuration with new worker processes, so the reload took effect when the
# container has a worker process that it didn't have before the reload. The
# function looks at once, and again every 0.5 s for 10 s. Without a new
# worker, it prints nginx's log since the reload and the listeners on ports
# 80 and 443, and fails.
# ---------------------------------------------------------------------------
reload_nginx() {
    local c="${1:-nginx}" before after since look
    before="$(nginx_worker_pids "${c}")" || before=""
    since="$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)"
    docker exec "${c}" nginx -s reload \
        || die "nginx did not reload: it still runs the configuration and the certificate it started with. See 'docker logs ${c}'"
    for look in $(seq 1 21); do
        after="$(nginx_worker_pids "${c}")" || after=""
        if [[ -n "$(LC_ALL=C comm -13 <(printf '%s\n' "${before}") <(printf '%s\n' "${after}"))" ]]; then
            log "nginx reloaded its configuration and certificate"
            return 0
        fi
        if [[ "${look}" -lt 21 ]]; then sleep 0.5; fi
    done
    # nginx's image sends the error log to the container's stderr and the
    # access log to its stdout, which is left out.
    warn "nginx's log since the reload:"
    docker logs --since "${since}" "${c}" >/dev/null || true
    warn "listeners on ports 80 and 443:"
    ss -Hltnp '( sport = :80 or sport = :443 )' >&2 || true
    die "nginx did not apply this run's configuration: it still runs the configuration and the certificate that it had before (no new worker process within 10 s of the reload). Its log since the reload is above. When another process holds port 80 or 443, stop it and run the installer again"
}
# The PIDs of the nginx worker processes of a container, sorted, one per
# line, from docker top:
#   nginx_worker_pids <container>
# A worker of an earlier configuration that is shutting down is not one.
nginx_worker_pids() {
    docker top "$1" -eo pid,args 2>/dev/null | awk '/ nginx: worker process$/ { print $1 }' | LC_ALL=C sort
}
# ---------------------------------------------------------------------------
# Whether the node's kernel has the IPv6 address family:
#   kernel_has_ipv6_family
# A kernel booted with ipv6.disable=1, as some hardened images are, has
# none: every socket of the family fails with EAFNOSUPPORT, and so does
# nginx's first IPv6 listener, so nginx doesn't start. A node where IPv6 is
# only switched off with net.ipv6.conf.*.disable_ipv6 has the family. The
# probe asks the kernel for one such socket, with /usr/bin/python3, which
# require_python3 has checked on head and login nodes. Returns 0 when the
# family is there, and 1 when the probe exits 97, which it does for
# EAFNOSUPPORT alone. Any other answer warns and returns 0: nginx then keeps
# the listeners that earlier releases have.
# ---------------------------------------------------------------------------
kernel_has_ipv6_family() {
    local rc=0 probe='import errno, socket, sys
try:
    socket.socket(socket.AF_INET6, socket.SOCK_STREAM).close()
except OSError as e:
    if e.errno == errno.EAFNOSUPPORT:
        sys.exit(97)
    raise'
    /usr/bin/python3 -c "${probe}" 2>/dev/null || rc=$?
    case "${rc}" in
        0)  return 0 ;;
        97) return 1 ;;
    esac
    warn "Could not tell whether this node's kernel has the IPv6 address family (python3 exited with ${rc}): nginx keeps its IPv6 listeners, and doesn't start on a kernel without that family"
    return 0
}
# ---------------------------------------------------------------------------
# nginx's IPv6 listeners on or off, in the nginx.conf of the tree:
#   nginx_ipv6_listeners <nginx.conf> on|off
# off turns the file's two IPv6 listen lines, "  listen [::]:80
# default_server;" and "  listen [::]:443 ssl;", into comments that say why,
# for a kernel without the IPv6 address family (kernel_has_ipv6_family): nginx
# then listens on ports 80 and 443 over IPv4 only. on turns such comments
# back into the lines, so that a run on a kernel that has the family again
# restores the listeners. Both can run any number of times, and on leaves
# the tree's file as it is, byte for byte. Dies when the file has one of the
# two lines in neither form. Rewrites the file in place, as set_scrape_block
# does, and only when it changes.
# ---------------------------------------------------------------------------
nginx_ipv6_listeners() {
    local conf="$1" state="$2" directive tmp
    local mark=' # no IPv6 address family on this node (nginx_ipv6_listeners)'
    for directive in 'listen [::]:80 default_server;' 'listen [::]:443 ssl;'; do
        grep -q -x -F -e "  ${directive}" -e "  #${directive}${mark}" "${conf}" \
            || die "${conf} has no line 'listen [::]:80 default_server;' or 'listen [::]:443 ssl;', in either form: it is not the nginx.conf of this release"
    done
    tmp="$(mktemp)"
    awk -v state="${state}" -v mark="${mark}" '
        BEGIN { d[1] = "listen [::]:80 default_server;"; d[2] = "listen [::]:443 ssl;" }
        {
            line = $0
            for (i = 1; i <= 2; i++) {
                if (line == "  " d[i] || line == "  #" d[i] mark) {
                    line = (state == "off") ? "  #" d[i] mark : "  " d[i]
                }
            }
            print line
        }' "${conf}" > "${tmp}"
    cmp -s "${tmp}" "${conf}" || cat "${tmp}" > "${conf}"
    rm -f "${tmp}"
    if [[ "${state}" == off ]]; then
        log "This node's kernel has no IPv6 address family (booted with ipv6.disable=1, for example): nginx listens on ports 80 and 443 over IPv4 only"
    else
        log "nginx listens on ports 80 and 443 over IPv4 and IPv6"
    fi
}

# ---------------------------------------------------------------------------
# Print what a failed install says of the memory limit of the prometheus
# container, when it has one:
#   prometheus_memory_hint
# At that limit (prometheus_memory_limit) the kernel stops Prometheus inside
# its container, Docker starts it again, and Prometheus logs nothing: the
# container then looks as it does when another process holds port 9090. So
# the messages for a prometheus container that doesn't run, or that Docker
# started again, name the limit as the other possible cause
# (wait_for_prometheus, containers_stay_up, reload_prometheus_load_rules).
# Prints the limit in MiB and the README section that says what to do, or
# nothing: for a container without a limit, as one that an earlier release
# started, for which Docker gives 0, and when Docker gives no answer.
# ---------------------------------------------------------------------------
prometheus_memory_hint() {
    local bytes
    bytes="$(docker inspect -f '{{.HostConfig.Memory}}' prometheus </dev/null 2>/dev/null)" || bytes=""
    if [[ "${bytes}" =~ ^[1-9][0-9]{0,17}$ ]]; then
        echo "the kernel may have stopped Prometheus at the memory limit of its container, $((bytes / 1048576)) MiB: see 'Prometheus memory use' in README.md"
    fi
}

# ---------------------------------------------------------------------------
# The same, for the end of a message that names the limit only when Docker
# has started the prometheus container again:
#   prometheus_restarted_hint <restart count>
# Prints "; " and what prometheus_memory_hint prints when the container's
# restart count is higher than <restart count>, which the caller read
# before, and nothing otherwise. A Prometheus that the kernel stops at the
# limit while reload_prometheus_load_rules works with it gives no answer,
# has no process, or doesn't load its configuration in time. Each of these
# has other causes while the same Prometheus runs on.
# ---------------------------------------------------------------------------
prometheus_restarted_hint() {
    local hint
    if prometheus_restarted "$1"; then
        hint="$(prometheus_memory_hint)"
        printf '%s' "${hint:+; ${hint}}"
    fi
}
# ---------------------------------------------------------------------------
# Whether Docker has started the prometheus container again since the
# caller read its restart count:
#   prometheus_restarted <restart count>
# False also when one of the two counts isn't a number, as when Docker
# gives no answer.
# ---------------------------------------------------------------------------
prometheus_restarted() {
    local now
    now="$(docker inspect -f '{{.RestartCount}}' prometheus </dev/null 2>/dev/null)" || now=""
    [[ "$1" =~ ^[0-9]{1,9}$ && "${now}" =~ ^[0-9]{1,9}$ ]] && (( 10#${now} > 10#$1 ))
}

# ---------------------------------------------------------------------------
# docker compose up also succeeds when Prometheus can't bind 127.0.0.1:9090
# and restarts in a loop, so check that it becomes ready. Fail when the
# container isn't running or restarted during the wait: it is crash-looping,
# for example because another process holds port 9090, or because the
# kernel stops Prometheus at the memory limit of its container, which the
# message then names (prometheus_memory_hint). Only warn when it
# runs but isn't ready yet, because on a re-run Prometheus can spend minutes
# replaying a large write-ahead log, and that must not fail an upgrade.
# ---------------------------------------------------------------------------
wait_for_prometheus() {
    local _ restarts_before restarts_after status hint
    restarts_before="$(docker inspect -f '{{.RestartCount}}' prometheus 2>/dev/null)" || restarts_before=0
    for _ in $(seq 1 30); do
        # Match the body: another service on port 9090 may answer too.
        if grep -q 'Prometheus Server is Ready' \
            <<<"$(curl -fs --max-time 5 http://127.0.0.1:9090/-/ready 2>/dev/null)"; then
            log "Prometheus is ready on 127.0.0.1:9090"
            return 0
        fi
        sleep 2
    done
    status="$(docker inspect -f '{{.State.Status}}' prometheus 2>/dev/null)" || status="missing"
    restarts_after="$(docker inspect -f '{{.RestartCount}}' prometheus 2>/dev/null)" || restarts_after="${restarts_before}"
    if [[ "${status}" == running && "${restarts_after}" == "${restarts_before}" ]]; then
        warn "Prometheus is running but not ready after 60 s; it may still be replaying its write-ahead log"
        return 0
    fi
    warn "listeners on port 9090:"
    ss -Hltnp '( sport = :9090 )' >&2 || true
    docker logs --tail 20 prometheus >&2 || true
    hint="$(prometheus_memory_hint)"
    die "Prometheus is not serving on 127.0.0.1:9090 (container ${status}, $((restarts_after - restarts_before)) restarts in 60 s); another process may hold port 9090${hint:+, or ${hint}}"
}

# ---------------------------------------------------------------------------
# Install compose/aws-config as ${MONITORING_ETC_DIR}/aws/config, the AWS SDK
# configuration that compose/head.yml gives prometheus, grafana and
# cloudwatch-exporter (AWS_CONFIG_FILE). Its credential_process prints the
# credentials that refresh-ec2-credentials.sh writes, so the containers get
# each new key without a restart. The file is on persistent disk because it
# must exist when Docker starts the containers at boot (see
# compose/aws-config). It holds no secret.
# ---------------------------------------------------------------------------
install_aws_config() {
    install -d -m 0755 -o root -g root "${MONITORING_ETC_DIR}" "${MONITORING_ETC_DIR}/aws"
    install -m 0644 -o root -g root "${MONITORING_HOME}/compose/aws-config" "${MONITORING_ETC_DIR}/aws/config"
    log "Installed the containers' AWS SDK configuration, ${MONITORING_ETC_DIR}/aws/config"
}

# ---------------------------------------------------------------------------
# Give uid 472, the owner of Grafana's socket directory, a local account:
# the system group and user monitoring-grafana, with uid and gid 472, home
# /, no home directory, the shell /sbin/nologin and a locked password. Only
# install_grafana_socket_dir calls this, and only where systemd-tmpfiles
# refuses the directory's entry. Returns 1 when a user already has uid 472,
# because the entry then failed for another reason, or when the account
# can't be created. A group that already has gid 472 is used as it is.
# Nobody can sign in as this account, and it adds no access: Grafana's
# container already runs as uid 472, which owns Grafana's files on the node
# by number.
# ---------------------------------------------------------------------------
add_grafana_socket_owner() {
    local id=472 name=monitoring-grafana
    if getent passwd "${id}" >/dev/null; then
        return 1
    fi
    getent group "${id}" >/dev/null || groupadd --system --gid "${id}" "${name}" || return 1
    useradd --system --uid "${id}" --gid "${id}" --no-create-home --home-dir / --shell /sbin/nologin \
        --comment "Grafana container user, aws-parallelcluster-monitoring" "${name}" || return 1
    log "Created the local account ${name} (uid ${id}, gid ${id}, no login): this systemd needs an account for the owner of Grafana's socket directory"
}

# ---------------------------------------------------------------------------
# Create the directory of Grafana's Unix socket, which nginx proxies
# /grafana/ to: /run/aws-parallelcluster-monitoring/grafana, owned by
# Grafana's user (uid 472), mode 0755, in a root-owned parent. Only root and
# Grafana can create or replace the socket there, so no other local user can
# stand in for Grafana. The tmpfiles.d entry creates both directories again
# at every boot, before Docker starts the containers, and corrects the
# owner and mode of a directory that Docker created (root:root) when it
# bind-mounted a missing path. Called before the stack starts: Grafana
# can't start without the directory.
#
# The entry names the owner by number. systemd before the versions that
# accept a numeric owner without an account looks the number up in the user
# database and rejects the entry: Amazon Linux 2 has systemd 219, which
# prints "Unknown user '472'". There, and only there, the installer creates
# the account monitoring-grafana (add_grafana_socket_owner) and runs
# systemd-tmpfiles again, so the same entry also works at every boot. On
# every other operating system the first run succeeds, and no account is
# created.
# ---------------------------------------------------------------------------
install_grafana_socket_dir() {
    local dir=/run/aws-parallelcluster-monitoring/grafana
    local conf=/etc/tmpfiles.d/aws-parallelcluster-monitoring.conf
    install -m 0644 "${MONITORING_HOME}/systemd/aws-parallelcluster-monitoring-tmpfiles.conf" "${conf}"
    if ! systemd-tmpfiles --create "${conf}"; then
        add_grafana_socket_owner \
            || die "systemd-tmpfiles could not create ${dir}, the directory of Grafana's socket"
        systemd-tmpfiles --create "${conf}" \
            || die "systemd-tmpfiles could not create ${dir}, the directory of Grafana's socket"
    fi
    [[ "$(stat -c '%u:%g %a' "${dir}")" == "472:472 755" ]] \
        || die "${dir} is not owned by uid 472 with mode 0755, so Grafana can't create its socket there: $(stat -c '%u:%g %a' "${dir}" 2>&1)"
    log "Grafana's socket directory ${dir} is ready (uid 472, mode 0755)"
}

# ---------------------------------------------------------------------------
# Old releases ran cost-metrics.sh from root's crontab (v2.12 builds that
# crontab in a pipe, but keeps the entry there). Remove that entry, the old
# script and its cache. Other crontab lines stay as they are, the MAILTO=""
# line included. No temp files. The crontab is read into a variable first, so
# that no `grep -q` can end a pipeline early under `set -o pipefail`.
# ---------------------------------------------------------------------------
remove_legacy_cost_collector() {
    local current remaining others
    if command -v crontab >/dev/null 2>&1; then
        # Root's crontab can hold operator secrets, and post-install.sh traces
        # this script: keep the crontab out of the trace.
        { xtrace_suspend; } 2>/dev/null
        current="$(crontab -l 2>/dev/null || true)"
        if [[ "${current}" == *cost-metrics.sh* ]]; then
            remaining="$(printf '%s\n' "${current}" | grep -v 'cost-metrics\.sh' || true)"
            others="$(printf '%s\n' "${remaining}" | grep -cvE '^[[:space:]]*(MAILTO=""[[:space:]]*)?$' || true)"
            if [[ "${others:-0}" -gt 0 ]]; then
                printf '%s\n' "${remaining}" | crontab -
            else
                crontab -r
            fi
            log "Removed the legacy cost-metrics cron entry"
        fi
        unset current remaining
        { xtrace_restore; } 2>/dev/null
    fi
    rm -f /usr/local/bin/cost-metrics.sh "${MONITORING_HOME}/custom-metrics/cost-metrics.sh"
    rm -rf /var/lib/prometheus/cost-cache
}

# ---------------------------------------------------------------------------
# Delete the Pushgateway group that old releases pushed (job="cost").
# DELETE returns 202 even when the group is absent. Non-fatal: Prometheus
# drops pushed cluster_cost_* series at scrape anyway. install.sh calls this
# only when the Pushgateway is on: when it is off, its container is removed,
# and the group with it.
# ---------------------------------------------------------------------------
delete_legacy_cost_push_group() {
    local _
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        curl -fsS --max-time 5 -o /dev/null -X DELETE http://127.0.0.1:9091/metrics/job/cost && return 0
        sleep 2
    done
    warn "Could not delete the legacy Pushgateway group job=cost; Prometheus no longer ingests its series, and it disappears at the next Pushgateway restart"
}

# ---------------------------------------------------------------------------
# Called right after verify_docker on head and login nodes, so a node without
# a usable python3 fails before the monitoring stack is configured.
# ---------------------------------------------------------------------------
require_python3() {
    local check='import sys; sys.exit(0 if sys.version_info >= (3, 7) else 1)'
    /usr/bin/python3 -c "${check}" 2>/dev/null && return 0
    log "Installing python3 for the cost collector"
    case "${OS_ID}:${OS_VERSION_ID}" in
        amzn:2)   yum -y install python3 ;;
        ubuntu:*) { apt_get update || true; } && apt_get install -y python3 ;;
        *)        dnf -y install python3 ;;
    esac || true
    /usr/bin/python3 -c "${check}" 2>/dev/null \
        || die "python3 3.7 or later is required on head/login nodes for the cost collector"
}

# ---------------------------------------------------------------------------
# Add the res_instances scrape job to prometheus.yml for one RES environment:
#   add_res_scrape_job <prometheus.yml> <prometheus-res.yml> <environment name>
# The fragment starts with a "# BEGIN res_instances" line and ends with
# "# END res_instances". Every block between such lines is deleted first, so
# any number of runs leaves one job, for the last name given. Appending
# alone, as earlier releases did, added a second job with the same name on
# a re-run, and Prometheus refuses to start with that. install.sh calls this
# with the name that res_environment_name prints, on every run that has one:
# from RES_ENVIRONMENT_NAME, or saved by an earlier run. A run without a
# name leaves prometheus.yml alone. No unmarked job from an older release
# can be in the file: a new installer arrives in a new tree, with a fresh
# prometheus.yml.
# ---------------------------------------------------------------------------
add_res_scrape_job() {
    local config="$1" fragment="$2" env_name="$3"
    sed -i '/^# BEGIN res_instances/,/^# END res_instances/d' "${config}" \
        && sed "s|__RES_ENVIRONMENT_NAME__|${env_name}|g" "${fragment}" >> "${config}"
}

# ---------------------------------------------------------------------------
# Print the RES environment whose desktops this monitoring node discovers
# (the res_instances scrape job), or nothing:
#   res_environment_name
# The first source that gives a name wins:
#   1. RES_ENVIRONMENT_NAME. It is saved to ${MONITORING_ETC_DIR}/res.env, so
#      that later runs keep the job without the variable: a post-install.sh
#      re-run or an upgrade, which replaces prometheus.yml with the template,
#      and every run on AWS PCS, which copies prometheus-pcs.yml. Up to
#      v3.4.3 those runs dropped the job unless the variable was passed
#      again.
#   2. The name saved there: by an earlier run, or by post-install.sh, which
#      saves the name of the job that an earlier release left in
#      prometheus.yml before the download replaces that file
#      (remember_res_environment).
# Only a name made of the characters that AWS recommends for tag values is
# saved (the same pattern as in post-install.sh). Any other name is used for
# this run, as before, with a warning. To turn RES discovery off, delete the
# file and the job (README.md, "Monitoring Amazon RES desktops").
# ---------------------------------------------------------------------------
readonly RES_ENVIRONMENT_NAME_RE='^[A-Za-z0-9][A-Za-z0-9 +=._:/@-]{0,255}$'
res_environment_name() {
    local env_file="${MONITORING_ETC_DIR}/res.env" saved=""
    if [[ -n "${RES_ENVIRONMENT_NAME:-}" ]]; then
        if [[ ! "${RES_ENVIRONMENT_NAME}" =~ ${RES_ENVIRONMENT_NAME_RE} ]]; then
            # An older saved name must not come back at the next run.
            rm -f "${env_file}"
            warn "RES_ENVIRONMENT_NAME has characters other than letters, digits, spaces and + - = . _ : / @, so it is not saved to ${env_file}: pass it again on every later run"
        elif ! { install -d -m 0755 "${MONITORING_ETC_DIR}" \
                && printf 'RES_ENVIRONMENT_NAME=%s\n' "${RES_ENVIRONMENT_NAME}" > "${env_file}.new" \
                && chmod 0644 "${env_file}.new" \
                && mv -f "${env_file}.new" "${env_file}"; }; then
            warn "Could not save the RES environment name to ${env_file}: pass RES_ENVIRONMENT_NAME again on every later run"
        fi
        printf '%s\n' "${RES_ENVIRONMENT_NAME}"
        return 0
    fi
    if [[ -r "${env_file}" ]]; then
        saved="$(sed -n 's/^RES_ENVIRONMENT_NAME=//p' "${env_file}" | tail -n 1)" || saved=""
        if [[ "${saved}" =~ ${RES_ENVIRONMENT_NAME_RE} ]]; then
            printf '%s\n' "${saved}"
            return 0
        fi
        warn "Ignoring ${env_file}: no valid RES_ENVIRONMENT_NAME line"
    fi
    return 0
}

# ---------------------------------------------------------------------------
# Print the cluster's CloudWatch log group, from ParallelCluster's dna.json:
#   pc_log_group_name /etc/chef/dna.json
# ParallelCluster writes cluster.log_group_name and cluster.cw_logging_enabled
# there. With Monitoring/Logs/CloudWatch/Enabled: false, it writes "NONE" and
# "false", and the cluster has no log group. So the name is printed only when
# the file parses as JSON, the name is a string other than NONE that matches
# [A-Za-z0-9_./#-]{1,512}, the characters of a CloudWatch Logs group name, and
# cw_logging_enabled isn't "false". A dna.json without cw_logging_enabled
# counts as logs on. The character set also keeps |, & and \ out of the sed
# replacements of configure_logs_dashboard. Otherwise nothing is printed.
# Always returns 0.
# ---------------------------------------------------------------------------
pc_log_group_name() {
    python3 -c 'import json, re, sys
try:
    c = json.load(open(sys.argv[1])).get("cluster", {})
    n = c.get("log_group_name", "")
    if (isinstance(n, str) and n != "NONE" and re.fullmatch(r"[A-Za-z0-9_./#-]{1,512}", n)
            and str(c.get("cw_logging_enabled", "")).lower() != "false"):
        print(n)
except Exception:
    pass' "$1" 2>/dev/null || true
}

# ---------------------------------------------------------------------------
# Wire the Cluster Logs dashboard to the cluster's log group, or remove it
# when the cluster has none:
#   configure_logs_dashboard <logs.json> /etc/chef/dna.json
# Each Logs panel query names the log group, its ARN and the region. The ARN
# is arn:<partition>:logs:<region>:<account>:log-group:<name>:*, with the
# partition (aws, aws-us-gov, aws-cn) and the account taken from the ARN that
# `aws sts get-caller-identity` returns, a call that needs no IAM permission.
# Earlier releases always wrote the aws partition, which names no log group
# in AWS GovCloud (US) or the China Regions. When pc_log_group_name
# prints nothing, or STS gives no valid partition and account, the file is
# removed. Grafana provisions the dashboards from files, with
# disableDeletion: false (grafana/dashboards/dashboards.yml), so it deletes
# the dashboard within seconds of the file's removal, without a restart. An
# upgrade thus also removes a dashboard that an earlier release wired to NONE.
# ---------------------------------------------------------------------------
configure_logs_dashboard() {
    local dash="$1" dna="$2" lg_name caller partition="" acct_id="" lg_arn
    lg_name="$(pc_log_group_name "${dna}")"
    caller="$(aws sts get-caller-identity --query Arn --output text 2>/dev/null)" || caller=""
    IFS=: read -r _ partition _ _ acct_id _ <<<"${caller}"
    if [[ -n "${lg_name}" && "${partition}" =~ ^aws(-[a-z]+)*$ && "${acct_id}" =~ ^[0-9]{12}$ ]]; then
        lg_arn="arn:${partition}:logs:${PLATFORM_REGION}:${acct_id}:log-group:${lg_name}:*"
        sed -i "s|__LOG_GROUP_NAME__|${lg_name}|g" "${dash}"
        sed -i "s|__LOG_GROUP_ARN__|${lg_arn}|g"   "${dash}"
        # Each Logs panel query names its region too.
        sed -i "s/__AWS_REGION__/${PLATFORM_REGION}/g" "${dash}"
        log "Cluster Logs dashboard wired to ${lg_name}"
    else
        log "WARN: could not resolve PC log group (logging disabled?); removing Logs dashboard"
        rm -f "${dash}"
    fi
}

# ---------------------------------------------------------------------------
# Print the size cap on Prometheus data (storage.tsdb.retention.size in
# prometheus.yml). Prometheus deletes its oldest blocks once the data reaches
# the cap, or once they are 15 days old. The first source that gives a value
# wins:
#   1. PROMETHEUS_RETENTION_SIZE (post-install.sh --prometheus-retention-size).
#      It is validated and saved to ${MONITORING_ETC_DIR}/prometheus.env, so
#      later re-runs and upgrades keep it: a re-run that fell back to a
#      smaller default would delete history.
#   2. The value an earlier run saved there.
#   3. The default: a quarter of the file system that holds Docker's data
#      root, where the prometheus-data volume lives, in whole MiB. Prometheus
#      then takes at most a quarter of that disk, whatever its size. The rest
#      stays for the OS, the images, Slurm, logs, ParallelCluster's /home
#      (the head node exports it from its root volume) and the write-ahead
#      log, which counts toward the cap but is never deleted to meet it.
# Prometheus reads "MB" and the other units as powers of 1024. Delete the
# file and re-run install.sh to go back to the default.
# ---------------------------------------------------------------------------
prometheus_retention_size() {
    local re='^[1-9][0-9]*(B|KB|MB|GB|TB|PB|EB)$'
    local env_file="${MONITORING_ETC_DIR}/prometheus.env" saved="" root="" bytes=""
    if [[ -n "${PROMETHEUS_RETENTION_SIZE:-}" ]]; then
        [[ "${PROMETHEUS_RETENTION_SIZE}" =~ ${re} ]] \
            || die "Invalid Prometheus retention size '${PROMETHEUS_RETENTION_SIZE}': use a whole number followed by B, KB, MB, GB, TB, PB or EB, for example 20GB"
        if ! { install -d -m 0755 "${MONITORING_ETC_DIR}" \
                && printf 'PROMETHEUS_RETENTION_SIZE=%s\n' "${PROMETHEUS_RETENTION_SIZE}" > "${env_file}.new" \
                && chmod 0644 "${env_file}.new" \
                && mv -f "${env_file}.new" "${env_file}"; }; then
            die "Could not save the Prometheus retention size to ${env_file}"
        fi
        echo "${PROMETHEUS_RETENTION_SIZE}"
        return 0
    fi
    if [[ -r "${env_file}" ]]; then
        saved="$(sed -n 's/^PROMETHEUS_RETENTION_SIZE=//p' "${env_file}" | tail -n 1)" || saved=""
        if [[ "${saved}" =~ ${re} ]]; then
            echo "${saved}"
            return 0
        fi
        warn "Ignoring ${env_file}: no valid PROMETHEUS_RETENTION_SIZE line"
    fi
    root="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)" || root=""
    [[ -n "${root}" && -d "${root}" ]] || root=/
    bytes="$(df -P -B1 "${root}" 2>/dev/null | awk 'NR==2 {print $2}')" || bytes=""
    [[ "${bytes}" =~ ^[0-9]+$ ]] || die "Could not read the size of the file system that holds ${root}"
    echo "$((bytes / 4 / 1048576))MB"
}

# ---------------------------------------------------------------------------
# Print the memory limit of the prometheus container (mem_limit in
# compose/head.yml), as Compose takes it: <n>m, a number of MiB. Earlier
# releases didn't bound Prometheus's memory: on a cluster with more series
# than the node's memory holds, it took all of it, and the kernel then chose
# what to stop, slurmctld and the users' sessions included. With a limit,
# Prometheus sets its own Go memory limit to 90% of it and first collects
# garbage harder. At the limit the kernel stops Prometheus inside its
# container, Docker starts it again, and the rest of the node keeps its
# memory. The first source that gives a value wins:
#   1. PROMETHEUS_MEMORY_LIMIT (post-install.sh --prometheus-memory-limit):
#      a whole number of MB or GB, read as powers of 1024, as the size cap
#      is. It is validated and saved to
#      ${MONITORING_ETC_DIR}/prometheus-memory.env, so later re-runs and
#      upgrades keep it.
#   2. The value an earlier run saved there.
#   3. The default: half of the node's memory (MemTotal of /proc/meminfo),
#      in whole MiB. The other half stays for the OS, slurmctld or the
#      login users, Grafana and cloudwatch-exporter.
# An upgrade never puts a running Prometheus under a limit that it already
# exceeds. When the default applies, the prometheus container runs without
# a limit (Docker's inspect gives 0, as for one that an earlier release
# started) and Prometheus reports more resident memory than 80% of the
# default, the limit is the node's whole memory. For Prometheus that
# changes nothing. The value is saved, so that later runs keep it, and a
# warning gives both numbers and the option. A container that has a limit,
# and a Prometheus that doesn't answer, get the default.
# Delete the file and re-run install.sh to go back to the default. Only the
# limit goes to stdout: installer/install.sh takes it from there.
# ---------------------------------------------------------------------------
prometheus_memory_limit() {
    # At most 9 digits: the number of GB is multiplied by 1024.
    local re='^[1-9][0-9]{0,8}(MB|GB)$'
    local env_file="${MONITORING_ETC_DIR}/prometheus-memory.env" given="" saved="" kb="" half whole current rss
    if [[ -n "${PROMETHEUS_MEMORY_LIMIT:-}" ]]; then
        [[ "${PROMETHEUS_MEMORY_LIMIT}" =~ ${re} ]] \
            || die "Invalid Prometheus memory limit '${PROMETHEUS_MEMORY_LIMIT}': use a whole number followed by MB or GB, for example 6GB"
        given="${PROMETHEUS_MEMORY_LIMIT}"
        save_prometheus_memory_limit "${env_file}" "${given}"
    elif [[ -r "${env_file}" ]]; then
        saved="$(sed -n 's/^PROMETHEUS_MEMORY_LIMIT=//p' "${env_file}" | tail -n 1)" || saved=""
        if [[ "${saved}" =~ ${re} ]]; then
            given="${saved}"
        else
            warn "Ignoring ${env_file}: no valid PROMETHEUS_MEMORY_LIMIT line"
        fi
    fi
    if [[ -n "${given}" ]]; then
        case "${given}" in
            *GB) echo "$((${given%GB} * 1024))m" ;;
            *)   echo "${given%MB}m" ;;
        esac
        return 0
    fi
    kb="$(awk '$1 == "MemTotal:" { print $2; exit }' /proc/meminfo 2>/dev/null)" || kb=""
    [[ "${kb}" =~ ^[1-9][0-9]*$ ]] || die "Could not read this node's memory (MemTotal) from /proc/meminfo"
    half=$((kb / 2 / 1024)) whole=$((kb / 1024))
    current="$(docker inspect -f '{{.HostConfig.Memory}}' prometheus 2>/dev/null)" || current=""
    if [[ "${current}" == 0 ]]; then
        # Prometheus's own metrics. It prints a large number as 3.5e+09.
        # The answer goes straight into a here-string: a variable would
        # copy its thousands of lines into the install trace.
        rss="$(awk '$1 == "process_resident_memory_bytes" { printf "%.0f\n", $2; exit }' \
            <<<"$(curl -fsS --max-time 5 http://127.0.0.1:9090/metrics 2>/dev/null)")" || rss=""
        if [[ "${rss}" =~ ^[0-9]{1,15}$ ]] && (( rss * 10 > half * 1048576 * 8 )); then
            save_prometheus_memory_limit "${env_file}" "${whole}MB"
            warn "Prometheus has run without a memory limit and uses $((rss / 1048576)) MiB, more than 80% of the default limit of ${half} MiB (half of this node's memory). So that this run doesn't put it under a limit that stops it, its limit is this node's whole memory, ${whole} MiB, saved in ${env_file}: for Prometheus, nothing changes. To set another limit, run post-install.sh with --prometheus-memory-limit=SIZE or install.sh with PROMETHEUS_MEMORY_LIMIT=SIZE: see 'Prometheus memory use' in README.md"
            echo "${whole}m"
            return 0
        fi
    fi
    echo "${half}m"
}

# save_prometheus_memory_limit <file> <limit>: keep a limit for later runs,
# as PROMETHEUS_MEMORY_LIMIT=<limit>, through a temporary file. Dies when
# the file can't be written.
save_prometheus_memory_limit() {
    if ! { install -d -m 0755 "${1%/*}" \
            && printf 'PROMETHEUS_MEMORY_LIMIT=%s\n' "$2" > "$1.new" \
            && chmod 0644 "$1.new" \
            && mv -f "$1.new" "$1"; }; then
        die "Could not save the Prometheus memory limit to $1"
    fi
}

# ---------------------------------------------------------------------------
# The proxy of a cluster whose only way out is one:
#   monitoring_proxy
# installer/install.sh calls it first, before its first request. The proxy
# is the first that one of these gives:
#   1. HTTPS_PROXY, or https_proxy, in the environment. ParallelCluster sets
#      them for a custom action from the cluster's Proxy setting, and
#      post-install.sh --proxy=URL sets them.
#   2. ${MONITORING_ETC_DIR}/proxy.env, where an earlier run saved it. sudo
#      and Systems Manager start a run without the environment of the first
#      boot, so a re-run or an upgrade would have no way out.
# With a proxy, it:
#   - completes NO_PROXY with localhost, 127.0.0.1 and 169.254.169.254, so
#     that the installer's requests to the stack and to the instance
#     metadata service stay direct. Spaces separate entries as commas do,
#     each entry stays once, and an entry that is no host, address or block
#     of addresses is left out, with a warning;
#   - exports HTTPS_PROXY, https_proxy, HTTP_PROXY, http_proxy, NO_PROXY and
#     no_proxy, for the downloads, the package managers and the AWS CLI of
#     this run. HTTP_PROXY is the environment's own, or the HTTPS proxy
#     when it has none;
#   - saves the six in proxy.env, mode 0644, through a temporary file and
#     only when the file would change. compose/head.yml gives the file to
#     prometheus, grafana and cloudwatch-exporter, and the units of the cost
#     collector and of Grafana's two refresh scripts read it. After a run
#     with a proxy the file holds these six lines and nothing else;
#   - sets MONITORING_PROXY, MONITORING_HTTP_PROXY and MONITORING_NO_PROXY
#     to the proxy, the proxy for http:// addresses and the list of hosts,
#     for docker_proxy_fallback, and logs one line with the proxy and where
#     it comes from. MONITORING_PROXY_SOURCE is post-install.sh's word for
#     that: option for --proxy, saved for the file that it read.
# Only http://<host>[:<port>] and https://<host>[:<port>] are accepted
# (MONITORING_PROXY_RE; post-install.sh has the same two patterns, and a
# unit test compares them). An address with a user name or a password is
# neither saved nor passed on: the file, the Docker daemon's unit and the
# containers' environment are readable by local accounts. It gets one
# warning, MONITORING_PROXY stays empty, and the environment stays as it
# is, so the install goes on as before. The file is read line by line,
# never sourced. Without a proxy, nothing changes.
# post-install.sh runs the installer under bash -x: the function runs with
# the trace off (xtrace_suspend), so that an address with a password is in
# no log.
# ---------------------------------------------------------------------------
readonly MONITORING_PROXY_RE='^https?://([A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\])(:[0-9]{1,5})?/?$'
# NO_PROXY, or one of its entries: host names, domains, addresses and blocks
# of addresses, with or without a port.
readonly MONITORING_NO_PROXY_RE='^[][A-Za-z0-9.:*/_,-]+$'
MONITORING_PROXY=""
MONITORING_HTTP_PROXY=""
MONITORING_NO_PROXY=""
monitoring_proxy() {
    { xtrace_suspend; } 2>/dev/null
    _monitoring_proxy
    { xtrace_restore; } 2>/dev/null
}
_monitoring_proxy() {
    local file="${MONITORING_ETC_DIR}/proxy.env"
    local name="" proxy="" http_name="" http="" no="" source="" line content also=""
    local list="" rest entry left_out=0 keep_http=0 other_lines=0 blank_re='^[[:space:]]*(#.*)?$'
    local saved_HTTPS_PROXY="" saved_https_proxy="" saved_HTTP_PROXY="" saved_http_proxy=""
    local saved_NO_PROXY="" saved_no_proxy=""
    MONITORING_PROXY="" MONITORING_HTTP_PROXY="" MONITORING_NO_PROXY=""
    if [[ -n "${HTTPS_PROXY:-}" ]]; then
        name=HTTPS_PROXY proxy="${HTTPS_PROXY}"
    elif [[ -n "${https_proxy:-}" ]]; then
        name=https_proxy proxy="${https_proxy}"
    fi
    if [[ -n "${name}" ]]; then
        if [[ ! "${proxy}" =~ ${MONITORING_PROXY_RE} ]]; then
            if [[ "${proxy}" == *@* ]]; then
                warn "${name} holds a proxy address with a user name or a password. Such an address is not saved in ${file} and not given to the Docker daemon or to the monitoring stack, where local accounts could read it. The environment stays as it is, so this install uses it for its own downloads"
            else
                warn "${name} is not a proxy address of the form http://<host>[:<port>] or https://<host>[:<port>]. It is not saved in ${file} and not given to the Docker daemon or to the monitoring stack. The environment stays as it is, so this install uses it for its own downloads"
            fi
            return 0
        fi
        case "${MONITORING_PROXY_SOURCE:-}" in
            option) source="from --proxy" ;;
            saved)  source="saved by an earlier run in ${file}" ;;
            *)      source="from ${name} in the environment" ;;
        esac
        if [[ -n "${HTTP_PROXY:-}" ]]; then
            http_name=HTTP_PROXY http="${HTTP_PROXY}"
        elif [[ -n "${http_proxy:-}" ]]; then
            http_name=http_proxy http="${http_proxy}"
        fi
        no="${NO_PROXY:-${no_proxy:-}}"
    else
        [[ -r "${file}" ]] || return 0
        while IFS= read -r line || [[ -n "${line}" ]]; do
            case "${line}" in
                HTTPS_PROXY=*|https_proxy=*|HTTP_PROXY=*|http_proxy=*|NO_PROXY=*|no_proxy=*)
                    printf -v "saved_${line%%=*}" '%s' "${line#*=}" ;;
            esac
            [[ "${line}" =~ ${blank_re} ]] || other_lines=1
        done < "${file}"
        proxy="${saved_HTTPS_PROXY:-${saved_https_proxy}}"
        if [[ ! "${proxy}" =~ ${MONITORING_PROXY_RE} ]]; then
            # An empty file is what a head or login node without a proxy
            # has. Only a file with other lines gets a warning.
            if [[ "${other_lines}" == 1 ]]; then
                warn "Ignoring ${file}: no valid HTTPS_PROXY line"
            fi
            return 0
        fi
        source="saved by an earlier run in ${file}"
        http="${saved_HTTP_PROXY:-${saved_http_proxy}}"
        [[ "${http}" =~ ${MONITORING_PROXY_RE} ]] || http=""
        no="${saved_NO_PROXY:-${saved_no_proxy}}"
    fi
    proxy="${proxy%/}"
    if [[ -n "${http}" && ! "${http}" =~ ${MONITORING_PROXY_RE} ]]; then
        warn "${http_name} is not an address that can be saved: it holds a user name or a password, or has another form than http://<host>[:<port>]. The monitoring stack gets ${proxy} for http:// addresses too. The environment's ${http_name} stays as it is"
        keep_http=1 http=""
    fi
    http="${http%/}"
    http="${http:-${proxy}}"
    # NO_PROXY: the entries that are there, each once, then the three hosts.
    rest="${no//[[:space:]]/,}"
    while [[ -n "${rest}" ]]; do
        entry="${rest%%,*}"
        if [[ "${rest}" == *,* ]]; then rest="${rest#*,}"; else rest=""; fi
        [[ -n "${entry}" ]] || continue
        if [[ ! "${entry}" =~ ${MONITORING_NO_PROXY_RE} ]]; then
            left_out=$((left_out + 1))
            continue
        fi
        [[ ",${list}," == *",${entry},"* ]] || list="${list:+${list},}${entry}"
    done
    for entry in localhost 127.0.0.1 169.254.169.254; do
        [[ ",${list}," == *",${entry},"* ]] || list="${list:+${list},}${entry}"
    done
    if [[ "${left_out}" != 0 ]]; then
        warn "NO_PROXY: left out ${left_out} of its entries, which hold characters other than letters, digits and . : * / _ - [ ]"
    fi
    export HTTPS_PROXY="${proxy}" https_proxy="${proxy}" NO_PROXY="${list}" no_proxy="${list}"
    if [[ "${keep_http}" == 0 ]]; then
        export HTTP_PROXY="${http}" http_proxy="${http}"
    fi
    MONITORING_PROXY="${proxy}" MONITORING_HTTP_PROXY="${http}" MONITORING_NO_PROXY="${list}"
    content="$(printf 'HTTPS_PROXY=%s\nhttps_proxy=%s\nHTTP_PROXY=%s\nhttp_proxy=%s\nNO_PROXY=%s\nno_proxy=%s' \
        "${proxy}" "${proxy}" "${http}" "${http}" "${list}" "${list}")"
    if [[ "$(cat "${file}" 2>/dev/null)" == "${content}" && "$(stat -c %a "${file}" 2>/dev/null)" == 644 ]]; then
        [[ "${source}" == saved* ]] || source="${source}, saved in ${file}"
    elif install -d -m 0755 "${MONITORING_ETC_DIR}" \
            && printf '%s\n' "${content}" > "${file}.new" \
            && chmod 0644 "${file}.new" \
            && mv -f "${file}.new" "${file}"; then
        [[ "${source}" == saved* ]] || source="${source}, saved in ${file}"
    else
        warn "Could not save the proxy to ${file}: later runs of the installer and the monitoring stack don't have it"
    fi
    if [[ "${http}" != "${proxy}" ]]; then also=", and ${http} for http:// addresses"; fi
    log "Proxy: ${proxy}${also} (${source}). No proxy for: ${list}"
    return 0
}

# ---------------------------------------------------------------------------
# Print whether this head or login node runs the Pushgateway: on or off.
# Nothing in the stack has pushed to it since v3.0, and it takes pushes
# without authentication from every local account and every SSM
# port-forwarding client, so it runs only where the operator turns it on.
# The first source that gives a value wins:
#   1. PUSHGATEWAY (post-install.sh --pushgateway=on|off). It is saved to
#      ${MONITORING_ETC_DIR}/pushgateway.env, so later re-runs and upgrades
#      keep it. Any value but on and off stops the install.
#   2. The value an earlier run saved there.
#   3. off.
# ---------------------------------------------------------------------------
pushgateway_choice() {
    local env_file="${MONITORING_ETC_DIR}/pushgateway.env" saved=""
    if [[ -n "${PUSHGATEWAY:-}" ]]; then
        [[ "${PUSHGATEWAY}" == on || "${PUSHGATEWAY}" == off ]] \
            || die "Invalid PUSHGATEWAY value '${PUSHGATEWAY}': use on or off"
        if ! { install -d -m 0755 "${MONITORING_ETC_DIR}" \
                && printf 'PUSHGATEWAY=%s\n' "${PUSHGATEWAY}" > "${env_file}.new" \
                && chmod 0644 "${env_file}.new" \
                && mv -f "${env_file}.new" "${env_file}"; }; then
            die "Could not save the Pushgateway choice to ${env_file}"
        fi
        echo "${PUSHGATEWAY}"
        return 0
    fi
    if [[ -r "${env_file}" ]]; then
        saved="$(sed -n 's/^PUSHGATEWAY=//p' "${env_file}" | tail -n 1)" || saved=""
        if [[ "${saved}" == on || "${saved}" == off ]]; then
            echo "${saved}"
            return 0
        fi
        warn "Ignoring ${env_file}: no valid PUSHGATEWAY line"
    fi
    echo off
}

# ---------------------------------------------------------------------------
# Turn the Pushgateway on or off in the install tree, before the stack
# starts:
#   set_pushgateway on|off
#   - prometheus.yml: its scrape job (prometheus/scrape-pushgateway.yml) in
#     the block "pushgateway" (set_scrape_block), or an empty block;
#   - nginx: its route, nginx/pushgateway.location, copied to nginx/conf.d/,
#     where nginx.conf includes *.location, or no such file;
#   - Compose: COMPOSE_PROFILES=pushgateway, the profile of its service in
#     compose/head.yml, exported for the installer's compose commands, or
#     empty.
# With the Pushgateway off, nothing of the stack listens on 127.0.0.1:9091,
# and any local account could. So no scrape job and no nginx route may then
# name that port: Prometheus would store what that account serves, and
# nginx would serve it at Grafana's origin. The running nginx and
# Prometheus load both files when the installer reloads them.
# ---------------------------------------------------------------------------
set_pushgateway() {
    local state="$1" config="${MONITORING_HOME}/prometheus/prometheus.yml"
    local location="${MONITORING_HOME}/nginx/conf.d/pushgateway.location" snippet=""
    if [[ "${state}" == on ]]; then
        snippet="${MONITORING_HOME}/prometheus/scrape-pushgateway.yml"
    fi
    if ! set_scrape_block "${config}" pushgateway "${snippet}"; then
        if [[ "${state}" == on ]]; then
            warn "${config} has no pushgateway block (the lines '  # BEGIN pushgateway' and '  # END pushgateway'): keeping its scrape jobs as they are. To scrape the Pushgateway, add the job of ${snippet} to it"
        else
            warn "${config} has no pushgateway block (the lines '  # BEGIN pushgateway' and '  # END pushgateway'): keeping its scrape jobs as they are. The Pushgateway is off, so nothing of the stack listens on 127.0.0.1:9091: remove a job that scrapes that port"
        fi
    fi
    if [[ "${state}" == on ]]; then
        install -m 0644 "${MONITORING_HOME}/nginx/pushgateway.location" "${location}" \
            || die "Could not install ${location}"
        export COMPOSE_PROFILES=pushgateway
        log "Pushgateway: on"
    else
        rm -f "${location}"
        export COMPOSE_PROFILES=
        log "Pushgateway: off (post-install.sh --pushgateway=on turns it on)"
    fi
}

# ---------------------------------------------------------------------------
# With the Pushgateway off, stop and remove its container: the one that a
# release before this option always ran, or that an earlier run with
# --pushgateway=on started. Compose leaves a container alone when its
# service's profile isn't active, so `up -d` doesn't remove it. Called last,
# after nginx and Prometheus have loaded a configuration without the
# Pushgateway's route and scrape job, so that nothing of the stack points at
# 127.0.0.1:9091 when the port becomes free. Without a container, Compose
# prints "No stopped containers" and succeeds. A failure only warns: the
# Pushgateway then keeps running, and no route or job leads to it.
# ---------------------------------------------------------------------------
remove_pushgateway_container() {
    docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head rm --stop --force pushgateway \
        || warn "Could not remove the Pushgateway's container: it may still run, without a route in nginx or a scrape job in Prometheus. See 'docker ps -a'"
}

# ---------------------------------------------------------------------------
# Print a field of Prometheus's /api/v1/status/runtimeinfo, or nothing when
# Prometheus doesn't answer:
#   prometheus_runtimeinfo lastConfigTime|reloadConfigSuccess
# lastConfigTime is the time of the last successful load of the
# configuration, to the second; reloadConfigSuccess is true or false. sed
# instead of jq, so that the unit tests need no jq.
# ---------------------------------------------------------------------------
prometheus_runtimeinfo() {
    sed -n -E "s/.*\"$1\":\"?([^\",}]*)\"?[,}].*/\1/p" \
        <<<"$(curl -fsS --max-time 5 http://127.0.0.1:9090/api/v1/status/runtimeinfo 2>/dev/null)"
}

# ---------------------------------------------------------------------------
# Send SIGHUP to the main process of the prometheus container, at which
# Prometheus loads its configuration again:
#   prometheus_sighup [<container>]   (default: prometheus)
# It leaves the PID that Docker reports for the container in PROMETHEUS_PID,
# and returns 2 without a signal when that is not a process named
# prometheus, as for a container that doesn't run, and 1 when the signal
# can't be sent: Docker's message is then on standard error.
# The signal is sent from inside the container, with docker exec. Its
# sender is then a process of the container, with the container's own
# AppArmor profile or SELinux label, and the kernel lets the processes of a
# container signal one another. A signal from this shell depends on the
# shell's confinement: on Ubuntu, every process that Systems Manager starts
# carries the AppArmor label of the SSM agent's snap, also under sudo, and
# Docker's profile for containers refuses a signal from it. From v3.4.2 to
# v3.6.1 the installer sent the signal itself, and a run from Session
# Manager or Run Command on an Ubuntu head node ended here.
# Not docker kill: Docker records a container that `docker kill` signals,
# with any signal, as stopped by hand, and then doesn't start it again when
# it exits or at the next boot, despite restart: unless-stopped.
# The container's main process is the image's entrypoint, /bin/prometheus,
# and .State.Pid is its PID on the host. compose/head.yml gives the
# container the host's PID namespace (pid: host), so that is the process's
# PID for the kill of the image too, which runs as the image's user, as
# Prometheus does: it can signal no process of another user. Never PID 1
# there: with the host's PID namespace that is the node's init.
# The smoke test (.github/ci/smoke-head-stack.sh) calls it with the name of
# its own container.
# ---------------------------------------------------------------------------
prometheus_sighup() {
    local c="${1:-prometheus}"
    PROMETHEUS_PID="$(docker inspect -f '{{.State.Pid}}' "${c}" 2>/dev/null)" || PROMETHEUS_PID=""
    [[ "${PROMETHEUS_PID}" =~ ^[1-9][0-9]*$ && "$(cat "/proc/${PROMETHEUS_PID}/comm" 2>/dev/null)" == prometheus ]] \
        || return 2
    docker exec "${c}" kill -s HUP "${PROMETHEUS_PID}" || return 1
}
# ---------------------------------------------------------------------------
# Prometheus reads prometheus.yml and its rule files only when it starts or
# reloads, and Compose doesn't recreate the container when only these
# bind-mounted files change. Send it SIGHUP, so that an in-place upgrade or
# a re-run loads rules/cost.yml and the scrape jobs that this run wrote,
# with or without the Pushgateway's. Prometheus keeps running through a reload: no gap
# in its data, and 127.0.0.1:9090 stays bound. compose/head.yml mounts the
# prometheus directory, so Prometheus sees the files that tar and sed -i
# replaced. Called last on head/login nodes, so a failure here leaves every
# collector installed. Fail when Prometheus doesn't stay up, or rejects the
# new configuration, which it then ignores and keeps running the previous
# one. A slow write-ahead-log replay only warns: Prometheus loads its
# configuration from disk once the replay is over. A Prometheus that doesn't
# stay up may be one that the kernel stops at the memory limit of its
# container, during that replay for example. It logs nothing then, so the
# message names the limit (prometheus_memory_hint), and so do the later
# messages when Docker has started the container again since this function
# began (prometheus_restarted_hint). One of them is a warning: a Prometheus
# that Docker started again after the signal has loaded the new
# configuration at its start, so the install goes on, and the line says
# that this was not a reload. Responses go straight into
# here-strings: a variable would copy them into the install trace, and
# `curl | grep -q` can fail under pipefail.
# ---------------------------------------------------------------------------
reload_prometheus_load_rules() {
    local restarts state before succeeded now ok deadline hint rc=0
    restarts="$(docker inspect -f '{{.RestartCount}}' prometheus 2>/dev/null)" || restarts=0
    deadline=$((SECONDS + 300))
    # Match the body: another service on port 9090 may answer too.
    until grep -qF 'Prometheus Server is Ready' \
        <<<"$(curl -fsS --max-time 5 http://127.0.0.1:9090/-/ready 2>/dev/null)"; do
        # The restart policy raises RestartCount each time Prometheus exits.
        state="$(docker inspect -f '{{.State.Status}}/{{.RestartCount}}' prometheus 2>/dev/null || echo missing)"
        if [[ "${state}" != "running/${restarts}" ]]; then
            # The same diagnostics as v2.13's wait_for_prometheus.
            warn "listeners on port 9090:"
            ss -Hltnp '( sport = :9090 )' >&2 || true
            docker logs --tail 20 prometheus >&2 || true
            hint="$(prometheus_memory_hint)"
            die "Prometheus is not up (${state}; RestartCount was ${restarts}); see 'docker logs prometheus'${hint:+; ${hint}}"
        fi
        if (( SECONDS >= deadline )); then
            warn "Prometheus is running but not ready after 300 s, probably still replaying its write-ahead log. It loads the configuration and the cost rules on disk once the replay is over; see 'docker logs prometheus'"
            return 0
        fi
        sleep 2
    done
    before="$(prometheus_runtimeinfo lastConfigTime)"
    succeeded="$(prometheus_runtimeinfo reloadConfigSuccess)"
    [[ -n "${before}" && -n "${succeeded}" ]] \
        || die "Prometheus is ready but its /api/v1/status/runtimeinfo has no lastConfigTime or reloadConfigSuccess; see 'docker logs prometheus'$(prometheus_restarted_hint "${restarts}")"
    # lastConfigTime has a resolution of one second: a reload in the second
    # of the last load would not change it.
    sleep 1
    # Signal the process, not the container, and from inside the container,
    # not from this shell: prometheus_sighup says why.
    prometheus_sighup || rc=$?
    if [[ "${rc}" == 2 ]]; then
        die "Could not find the process of the prometheus container (pid '${PROMETHEUS_PID}'); see 'docker ps -a'$(prometheus_restarted_hint "${restarts}")"
    elif [[ "${rc}" != 0 ]]; then
        die "Could not send SIGHUP to Prometheus (pid ${PROMETHEUS_PID}): 'docker exec prometheus kill -s HUP ${PROMETHEUS_PID}' failed, with the message above$(prometheus_restarted_hint "${restarts}")"
    fi
    deadline=$((SECONDS + 60))
    while :; do
        sleep 1
        now="$(prometheus_runtimeinfo lastConfigTime)"
        ok="$(prometheus_runtimeinfo reloadConfigSuccess)"
        if [[ -n "${now}" && "${now}" != "${before}" ]]; then
            # A Prometheus that stopped after the signal, and that Docker
            # started again, also has a new load time: it loads its
            # configuration when it starts.
            if prometheus_restarted "${restarts}"; then
                warn "Docker started Prometheus again during the reload: Prometheus loaded its configuration at that start, not with SIGHUP; see 'docker logs prometheus'$(prometheus_restarted_hint "${restarts}")"
            else
                log "Prometheus reloaded its configuration (SIGHUP), without a restart"
            fi
            break
        fi
        if [[ "${succeeded}" == true && "${ok}" == false ]]; then
            docker logs --tail 20 prometheus >&2 || true
            die "Prometheus rejected the new configuration and keeps running the previous one; see 'docker logs prometheus'"
        fi
        if (( SECONDS >= deadline )); then
            docker logs --tail 20 prometheus >&2 || true
            die "Prometheus did not reload its configuration within 60 s of SIGHUP (reloadConfigSuccess: ${ok:-no answer}); see 'docker logs prometheus'$(prometheus_restarted_hint "${restarts}")"
        fi
    done
    deadline=$((SECONDS + 30))
    while (( SECONDS < deadline )); do
        if grep -qF '"name":"cluster_cost"' \
            <<<"$(curl -fsS --max-time 5 http://127.0.0.1:9090/api/v1/rules 2>/dev/null)"; then
            log "Prometheus loaded the cluster_cost recording rules"
            return 0
        fi
        sleep 2
    done
    warn "Prometheus is up but has not loaded the cluster_cost rules; see 'docker logs prometheus'"
}

# ---------------------------------------------------------------------------
# Install the cost collector, its environment file and its systemd timer,
# and start a first run.
# ---------------------------------------------------------------------------
install_cost_collector() {
    local envdir=/etc/aws-parallelcluster-monitoring
    install -d -m 0755 "${envdir}" /var/lib/aws-parallelcluster-monitoring
    install -d -m 0750 /var/lib/aws-parallelcluster-monitoring/cost
    # The collector refuses a textfile directory that isn't root-owned or that
    # group or others can write. node_exporter runs as nobody, so it needs 0755.
    install -d -m 0755 -o root -g root /var/lib/prometheus/node-exporter
    # LOGIN_NODE_GROUP_ID: on PCS, this login node's own compute node group,
    # whose instances the collector counts as login nodes. Empty on
    # ParallelCluster and on a PCS login node launched outside PCS.
    printf 'PLATFORM=%s\nCLUSTER_ID=%s\nREGION=%s\nLOGIN_NODE_GROUP_ID=%s\n' \
        "${PLATFORM}" "${PLATFORM_CLUSTER_NAME}" "${PLATFORM_REGION}" "${PCS_NODE_GROUP_ID:-}" \
        > "${envdir}/cluster-cost.env.new"
    chmod 0644 "${envdir}/cluster-cost.env.new"
    mv -f "${envdir}/cluster-cost.env.new" "${envdir}/cluster-cost.env"
    install -m 0755 -o root -g root "${MONITORING_HOME}/cost/cluster_cost.py" /usr/local/bin/cluster-cost-collector
    install -m 0644 "${MONITORING_HOME}/systemd/cluster-cost.service" /etc/systemd/system/
    install -m 0644 "${MONITORING_HOME}/systemd/cluster-cost.timer" /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now cluster-cost.timer
    systemctl start --no-block cluster-cost.service
    log "Cluster cost collector timer active"
}

# ---------------------------------------------------------------------------
# Install the Slurm snapshot, its environment file and its systemd timer:
#   install_slurm_snapshot <native|exporter>
# slurm-snapshot.timer runs /usr/local/bin/slurm-snapshot every 60 s. Apart
# from the Slurm exporter, it is the only part of the stack that runs Slurm
# commands, and it writes
# snapshot.json (root-only, for the cost collector), slurm_jobs.prom (the
# job-to-node mapping) and slurm_snapshot.prom. With "exporter", the Slurm
# exporter feeds the Slurm panels, so the snapshot doesn't run sdiag and
# exports only its own health. Replaces v3.3's job-to-node collector.
# ---------------------------------------------------------------------------
install_slurm_snapshot() {
    local source="$1" envdir=/etc/aws-parallelcluster-monitoring
    install -d -m 0755 "${envdir}" /var/lib/aws-parallelcluster-monitoring
    # squeue's JSON holds each job's command, working directory and output
    # paths, which Slurm's PrivateData can hide from other users.
    install -d -m 0700 -o root -g root /var/lib/aws-parallelcluster-monitoring/slurm-snapshot
    # The snapshot refuses a textfile directory that isn't root-owned or that
    # group or others can write. node_exporter runs as nobody, so it needs 0755.
    install -d -m 0755 -o root -g root /var/lib/prometheus/node-exporter
    printf 'PLATFORM=%s\nSLURM_METRICS_SOURCE=%s\n' "${PLATFORM}" "${source}" > "${envdir}/slurm-snapshot.env.new"
    chmod 0644 "${envdir}/slurm-snapshot.env.new"
    mv -f "${envdir}/slurm-snapshot.env.new" "${envdir}/slurm-snapshot.env"
    install -m 0755 -o root -g root "${MONITORING_HOME}/cost/slurm_snapshot.py" /usr/local/bin/slurm-snapshot
    install -m 0644 "${MONITORING_HOME}/systemd/slurm-snapshot.service" /etc/systemd/system/
    install -m 0644 "${MONITORING_HOME}/systemd/slurm-snapshot.timer" /etc/systemd/system/
    remove_legacy_job_node_collector
    systemctl daemon-reload
    # On a first install the timer's OnBootSec is past, so it runs the
    # snapshot at once.
    systemctl enable --now slurm-snapshot.timer
    wait_for_slurm_snapshot \
        || warn "No Slurm snapshot yet: the cost collector reports SlurmSnapshotUnavailable until the first one; see 'journalctl -u slurm-snapshot'"
    log "Slurm snapshot timer active"
}

# ---------------------------------------------------------------------------
# Remove v3.3's job-to-node collector, which the Slurm snapshot replaces:
# stop its timer and service, and delete the two units, its script in
# /usr/local/bin, and the copies of all three that an in-place upgrade leaves
# in the install tree. Earlier releases copied custom-metrics/ to
# /usr/local/bin on every run, so a copy left in the tree came back at the
# next run. slurm_jobs.prom stays, and the snapshot overwrites it. Does
# nothing when none of them is there.
# ---------------------------------------------------------------------------
remove_legacy_job_node_collector() {
    local name=slurm-job-nodes path removed=()
    for path in "/etc/systemd/system/${name}.timer" "/etc/systemd/system/${name}.service" \
        "/usr/local/bin/${name}.sh" "${MONITORING_HOME}/custom-metrics/${name}.sh" \
        "${MONITORING_HOME}/systemd/${name}.timer" "${MONITORING_HOME}/systemd/${name}.service"; do
        if [[ -e "${path}" ]]; then
            removed+=("${path}")
        fi
    done
    [[ ${#removed[@]} -gt 0 ]] || return 0
    if [[ -e "/etc/systemd/system/${name}.timer" ]]; then
        systemctl disable --now "${name}.timer" || true
    fi
    if [[ -e "/etc/systemd/system/${name}.service" ]]; then
        systemctl stop "${name}.service" || true
    fi
    rm -f "${removed[@]}"
    systemctl daemon-reload
    log "Removed v3.3's job-to-node collector, which the Slurm snapshot replaces: ${removed[*]}"
}

# ---------------------------------------------------------------------------
# Wait up to 60 s for a snapshot.json written in the last 150 s, the age that
# the cost collector accepts. Returns 1 when there is none.
# ---------------------------------------------------------------------------
wait_for_slurm_snapshot() {
    local file=/var/lib/aws-parallelcluster-monitoring/slurm-snapshot/snapshot.json mtime
    local deadline=$((SECONDS + 60))
    while :; do
        mtime="$(stat -c %Y "${file}" 2>/dev/null)" || mtime=0
        if (( $(date +%s) - mtime <= 150 )); then
            return 0
        fi
        if (( SECONDS >= deadline )); then
            return 1
        fi
        sleep 2
    done
}

# ---------------------------------------------------------------------------
# Print the image of each container of a Compose project, one reference per
# line, exactly as the container was created with it (name:tag, or
# name:tag@sha256:<digest>):
#   stack_images <project>
# Called before `compose up`, so that remove_replaced_images can tell
# afterwards which images the run replaced. It asks `docker ps`, which
# lists the project's containers by their label, whatever their state.
# --no-trunc, because `docker ps` otherwise leaves the digest out of a
# reference: every image that this release pins would then differ from the
# reference in the compose file, and look replaced at every run.
# Prints nothing when no container exists or Docker doesn't answer. Always
# returns 0.
# ---------------------------------------------------------------------------
stack_images() {
    local images
    images="$(docker ps -a --no-trunc --filter "label=com.docker.compose.project=$1" --format '{{.Image}}' 2>/dev/null)" \
        || images=""
    if [[ -n "${images}" ]]; then
        printf '%s\n' "${images}" | sort -u
    fi
}

# ---------------------------------------------------------------------------
# Remove the images that this run replaced:
#   remove_replaced_images <compose file> <project> <old images>
# <old images> is what stack_images printed before `compose up`. A
# reference among them that the compose file no longer names is an image
# that the previous release ran and this one doesn't: Compose pulls the new
# image and leaves the old one on the disk, for good. Each such reference
# is removed with `docker image rm`, without -f, so Docker refuses when a
# container still uses the image, and that is only logged. For a reference
# with a digest, the name:tag part is removed too: an image that was first
# pulled by tag, as up to v3.4.4, keeps the tag as a second reference.
# No prune: it would also remove images that are not the stack's. Nothing
# is removed when the compose file's images can't be listed. Always returns
# 0.
# ---------------------------------------------------------------------------
remove_replaced_images() {
    local compose_file="$1" project="$2" old="$3" current ref
    [[ -n "${old}" ]] || return 0
    current="$(docker compose -f "${compose_file}" -p "${project}" config --images 2>/dev/null)" || current=""
    if [[ -z "${current}" ]]; then
        warn "Could not list the images of ${compose_file}: no replaced image is removed"
        return 0
    fi
    while read -r ref; do
        [[ -n "${ref}" ]] || continue
        if grep -qxF -- "${ref}" <<<"${current}"; then
            continue
        fi
        remove_replaced_image "${ref}"
        if [[ "${ref}" == *@sha256:* ]]; then
            remove_replaced_image "${ref%@sha256:*}" tag
        fi
    done <<<"${old}"
    return 0
}

# ---------------------------------------------------------------------------
# remove_replaced_image <reference> [tag]: one `docker image rm`, logged.
# With "tag", the reference is the name:tag part of one that had a digest:
# when no image has that tag, which is the usual case, nothing is logged.
# ---------------------------------------------------------------------------
remove_replaced_image() {
    local ref="$1" out
    if out="$(docker image rm "${ref}" 2>&1)"; then
        log "Removed image ${ref}, which this release no longer runs"
    elif [[ "${2:-}" == tag && "${out}" == *"No such image"* ]]; then
        return 0
    else
        log "Kept image ${ref}: in use or already removed"
    fi
}

# ---------------------------------------------------------------------------
# Verify that "docker" and "docker compose" (v2) both work.
# ---------------------------------------------------------------------------
verify_docker() {
    docker --version >/dev/null 2>&1 || die "docker not installed"
    docker compose version >/dev/null 2>&1 || die "docker compose plugin not installed"
    log "docker: $(docker --version)"
    log "compose: $(docker compose version --short)"
}

# ---------------------------------------------------------------------------
# The component of the install that runs now, for a failure that
# post-install.sh --compute-failure=continue keeps:
#   installing_component <component>...
# writes the names, one per line, to MONITORING_COMPONENT_FILE, which
# post-install.sh sets (without it, this does nothing). When it keeps a
# failure, post-install.sh writes one
# aws_parallelcluster_monitoring_install_failed{component="<name>"} 1 series
# per name to INSTALL_FAILURE_TEXTFILE. node_exporter exports it, and the
# MonitoringInstallFailed alert (prometheus/rules/monitoring-health.yml)
# fires while node_exporter answers. install.sh deletes the file at the end
# of every install that succeeds, so the alert resolves. post-install.sh
# names the same file (FAILURE_TEXTFILE).
# ---------------------------------------------------------------------------
# shellcheck disable=SC2034  # used by installer/install.sh
readonly INSTALL_FAILURE_TEXTFILE=/var/lib/prometheus/node-exporter/monitoring_install.prom
installing_component() {
    if [[ -n "${MONITORING_COMPONENT_FILE:-}" ]]; then
        printf '%s\n' "$@" > "${MONITORING_COMPONENT_FILE}"
    fi
}

# ---------------------------------------------------------------------------
# Print the version of the tree that this node installed: installed_ref.
# The first of:
#   1. ${MONITORING_HOME}/.installed-ref, which post-install.sh writes after
#      it extracted the tree: the release tag, or the branch of an install
#      from a branch.
#   2. MONITORING_REF of ${MONITORING_HOME}/.ami-bake, the marker of a tree
#      that parallelcluster-setup/build-ami.sh baked into a custom AMI, on a
#      node that boots with --offline. post-install.sh keeps only one of the
#      two: a download removes the marker, and --offline the recorded ref.
#   3. unknown, for a tree that was put there in another way.
# The version becomes a label value in a file that node_exporter reads, so
# only letters, digits and . _ / @ + - count, 128 at most: anything else is
# unknown, with a warning.
# ---------------------------------------------------------------------------
installed_ref() {
    local recorded="${MONITORING_HOME}/.installed-ref" marker="${MONITORING_HOME}/.ami-bake" source ref=""
    local re='^[A-Za-z0-9._/@+-]{1,128}$'
    if [[ -r "${recorded}" ]]; then
        source="${recorded}"
        IFS= read -r ref < "${recorded}" || true
    elif [[ -r "${marker}" ]]; then
        source="${marker}"
        ref="$(sed -n 's/^MONITORING_REF=//p' "${marker}" | head -n 1)" || ref=""
    else
        echo unknown
        return 0
    fi
    if [[ ! "${ref}" =~ ${re} ]]; then
        warn "${source} names no version (letters, digits and . _ / @ + -, 128 characters at most): this node reports the version unknown"
        ref=unknown
    fi
    echo "${ref}"
}

# ---------------------------------------------------------------------------
# Export the version that this node installed, for Prometheus:
#   write_version_metric
# installer/install.sh calls it at the end of every install that succeeds,
# on every node. It writes
#   aws_parallelcluster_monitoring_info{version="<installed_ref>"} 1
# to VERSION_TEXTFILE, in the directory that node_exporter's textfile
# collector reads, next to the collectors' files: through a temporary file,
# which node_exporter doesn't read, and with mode 0644, because
# node_exporter runs as nobody. The Monitoring Health dashboard shows the
# versions, and the MonitoringVersionSkew alert
# (prometheus/rules/monitoring-health.yml) lists the compute nodes that are
# not on the version of the head or login node, or that report none, as a
# node of a release before this metric does.
# The stack works without the file, so a failure is a warning.
# ---------------------------------------------------------------------------
readonly VERSION_TEXTFILE=/var/lib/prometheus/node-exporter/monitoring_version.prom
write_version_metric() {
    local ref tmp=""
    ref="$(installed_ref)"
    if mkdir -p "${VERSION_TEXTFILE%/*}" \
        && tmp="$(mktemp "${VERSION_TEXTFILE}.XXXXXX")" \
        && printf '%s\n' \
            "# HELP aws_parallelcluster_monitoring_info The version of aws-parallelcluster-monitoring that this node installed: a release tag, or the branch of an install from a branch." \
            "# TYPE aws_parallelcluster_monitoring_info gauge" \
            "aws_parallelcluster_monitoring_info{version=\"${ref}\"} 1" > "${tmp}" \
        && chmod 0644 "${tmp}" \
        && mv -f "${tmp}" "${VERSION_TEXTFILE}"; then
        log "Monitoring version of this node: ${ref} (${VERSION_TEXTFILE}, for Prometheus)"
        return 0
    fi
    if [[ -n "${tmp}" ]]; then rm -f "${tmp}"; fi
    warn "Could not write ${VERSION_TEXTFILE}: Prometheus doesn't get the monitoring version of this node, and the MonitoringVersionSkew alert lists a compute node without one"
    return 0
}

# ---------------------------------------------------------------------------
# Print the registry that Docker pulls an image from:
#   image_registry <image>
# The part before the first "/" when it is a host name (it has a "." or a
# ":", or is localhost), as in quay.io/prometheus/node-exporter:v1.13.1.
# Any other image, such as prom/prometheus:v3.16.0 or nginx:1.30.9-alpine,
# comes from Docker Hub.
# ---------------------------------------------------------------------------
image_registry() {
    local first="${1%%/*}"
    if [[ "$1" == */* && ( "${first}" == *.* || "${first}" == *:* || "${first}" == localhost ) ]]; then
        echo "${first}"
    else
        echo "Docker Hub (registry-1.docker.io)"
    fi
}

# ---------------------------------------------------------------------------
# Give the Docker daemon the proxy, when it can't pull an image without it:
#   docker_proxy_fallback
# pull_missing_images calls it after a pull that failed. On a cluster whose
# only way out is a proxy, the installer's downloads go through the proxy
# of its environment, but the Docker daemon has its own, and none unless
# its image or the operator gave it one: the first pull fails.
# When the installer knows a proxy (monitoring_proxy) and `docker info`
# names none for HTTPS, this writes the drop-in
#   /etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf
# with HTTP_PROXY, HTTPS_PROXY and NO_PROXY for the daemon, restarts Docker,
# waits until `docker info` answers, for 60 s at most, logs one line and
# returns 0: the pull is worth another try. Docker starts its containers
# again when it restarts.
# After a pull that failed, and not before the first one: a node that has a
# proxy in its environment and also a direct route pulls its images
# directly, and the proxy may not allow the registries.
# Returns 1, and changes nothing, in every other case: no proxy is known,
# the daemon has one, `docker info` doesn't answer, or the drop-in can't be
# written. It also returns 1, after a warning, when systemd can't restart
# Docker: the daemon then has no proxy, and no line says that it has. The
# drop-in stays, for Docker's next start. After a 1 the pulls go on as
# without a proxy. It asks Docker once per run: a later call returns 1 at
# once.
# Local accounts can read the drop-in. monitoring_proxy takes no address
# with a user name or a password, so it holds none.
# ---------------------------------------------------------------------------
DOCKER_PROXY_FALLBACK_TRIED=0
docker_proxy_fallback() {
    local dir=/etc/systemd/system/docker.service.d
    local dropin="${dir}/aws-parallelcluster-monitoring-proxy.conf" current answers=0 _
    if [[ -z "${MONITORING_PROXY}" || "${DOCKER_PROXY_FALLBACK_TRIED}" == 1 ]]; then
        return 1
    fi
    DOCKER_PROXY_FALLBACK_TRIED=1
    current="$(docker info --format '{{.HTTPSProxy}}' </dev/null 2>/dev/null)" || return 1
    [[ -z "${current}" ]] || return 1
    if ! { install -d -m 0755 "${dir}" \
            && printf '%s\n' \
                "# Written by the aws-parallelcluster-monitoring installer: the proxy of the" \
                "# Docker daemon, after an image pull that failed without one." \
                "[Service]" \
                "Environment=\"HTTP_PROXY=${MONITORING_HTTP_PROXY}\"" \
                "Environment=\"HTTPS_PROXY=${MONITORING_PROXY}\"" \
                "Environment=\"NO_PROXY=${MONITORING_NO_PROXY}\"" > "${dropin}.new" \
            && chmod 0644 "${dropin}.new" \
            && mv -f "${dropin}.new" "${dropin}"; }; then
        warn "Could not write ${dropin}: the Docker daemon has no proxy"
        return 1
    fi
    if ! { systemctl daemon-reload && systemctl restart docker; }; then
        warn "Could not restart Docker with the proxy of ${dropin}"
        return 1
    fi
    for _ in $(seq 1 60); do
        if docker info </dev/null >/dev/null 2>&1; then
            answers=1
            break
        fi
        sleep 1
    done
    if [[ "${answers}" == 0 ]]; then
        warn "Docker does not answer 60 s after its restart with the proxy of ${dropin}"
    fi
    log "The Docker daemon had no proxy: it now has ${MONITORING_PROXY} (${dropin}), and was restarted"
    return 0
}

# ---------------------------------------------------------------------------
# Pull the images of a Compose file that the node doesn't have, before
# Compose starts the containers:
#   pull_missing_images <compose arguments...>
# with the arguments that name the file and the project, as in
#   pull_missing_images -f compose/head.yml -p monitoring-head
# Compose pulls a missing image when it starts a container, once: a registry
# that doesn't answer, or that refuses an anonymous pull for a while, fails
# the install. Here each missing image is pulled up to 3 times, 15 and 45 s
# apart, with a line before each wait, and Compose then starts the containers
# without a pull. An image that the node has, from a custom AMI or an earlier
# install, is not pulled.
# After a pull that failed, on a cluster whose only way out is a proxy, the
# Docker daemon gets the proxy that the installer knows
# (docker_proxy_fallback, once per run), and the three attempts start again
# at once.
# Returns 1 at the first image that can't be pulled, after one WARN line
# with the image, its registry, the attempts and Docker's last error, and
# with the image in PULL_FAILED_IMAGE. Returns 0 in every other case, also
# when this Compose can't list the images of the file, as a plugin older
# than `config --images` on a custom AMI: Compose then pulls as before.
# ---------------------------------------------------------------------------
pull_missing_images() {
    local images image attempt error waits=(15 45)
    if ! images="$(docker compose "$@" config --images 2>/dev/null)"; then
        log "This Docker Compose can't list the images of the Compose file: it pulls the missing ones itself when it starts the containers"
        return 0
    fi
    # The loop reads the list: Docker gets no stdin, so it can't take lines
    # of it.
    while read -r image; do
        if [[ -z "${image}" ]] || docker image inspect "${image}" </dev/null >/dev/null 2>&1; then
            continue
        fi
        log "Pulling ${image}"
        attempt=1
        while :; do
            # Docker's message on one line: stdout is the image's name.
            if error="$(docker pull -q "${image}" 2>&1 >/dev/null </dev/null)"; then
                continue 2
            fi
            read -r error <<<"${error//$'\n'/ }" || true
            if docker_proxy_fallback; then
                log "Could not pull ${image} (${error}): trying again, through the proxy"
                attempt=1
                continue
            fi
            if [[ "${attempt}" == 3 ]]; then
                break
            fi
            log "Could not pull ${image} (${error}): attempt $((attempt + 1)) of 3 in ${waits[attempt - 1]} s"
            sleep "${waits[attempt - 1]}"
            attempt=$((attempt + 1))
        done
        # shellcheck disable=SC2034  # used by installer/install.sh
        PULL_FAILED_IMAGE="${image}"
        warn "Could not pull ${image} from $(image_registry "${image}") after 3 attempts: ${error}. This node needs HTTPS access to that registry: see 'Network requirements' in README.md"
        return 1
    done <<<"${images}"
    return 0
}

# ---------------------------------------------------------------------------
# Print the ports that a container of the stack listens on, for the
# listeners that containers_stay_up shows: container_ports <container>.
# One port, or two with a space between them. Nothing for Grafana, which
# listens on a Unix socket, and for a container that isn't the stack's.
# ---------------------------------------------------------------------------
container_ports() {
    case "$1" in
        node-exporter)       echo 9100 ;;
        pushgateway)         echo 9091 ;;
        cloudwatch-exporter) echo 9106 ;;
        nvidia-dcgm)         echo 9400 ;;
        prometheus)          echo 9090 ;;
        nginx)               echo "80 443" ;;
    esac
}

# ---------------------------------------------------------------------------
# Print the listeners on the ports of a container of the stack, as ss
# prints them: container_port_listeners <container>. Nothing when nothing
# listens there, and for a container without a port.
# ---------------------------------------------------------------------------
container_port_listeners() {
    local ports
    ports="$(container_ports "$1")"
    [[ -n "${ports}" ]] || return 0
    ss -Hltnp "( sport = :${ports// / or sport = :} )" </dev/null 2>/dev/null || true
}

# ---------------------------------------------------------------------------
# Check that the containers of a Compose project stay up:
#   containers_stay_up <compose project> <seconds> [<container to leave out>]
# docker compose up succeeds once it has started the containers. When a
# container's process then ends, for example because another process holds
# its port, Docker starts it again, in a loop, and in earlier releases the
# install ended with Done. This reads the status and the restart count of each
# container of the project, waits <seconds>, and reads them again.
# A container that isn't running at the second read, or that Docker started
# again in between, is reported on stderr: a line with its name, its status
# and the restarts, the listeners on its port (ss), and its last 20 log
# lines. The ports are those of container_ports.
# One case gets more time. After a start that failed, Docker waits before
# the next one: 0.1 s, then twice as long each time, up to 60 s. A
# container in that wait has the status restarting, and Compose doesn't
# start it. When the count didn't move between the two reads and nothing
# listens on the container's port, the cause of the failed starts may be
# gone, as after an operator stopped the process that held the port and ran
# the installer again. The container's state is then read every 5 s, for up
# to 65 s, until Docker has started it, and <seconds> later it is checked
# as any other. A container whose port another process holds is reported at
# once: its next start fails as the last one did.
# A container that the third argument names is not read: the Pushgateway's,
# on a node where it is off. Compose doesn't touch a container whose
# service's profile isn't active, and the installer removes that one at its
# end (remove_pushgateway_container), whatever state an earlier release or
# run left it in.
# Returns 1 when it reported a container, with one entry per container in
# CONTAINERS_NOT_UP for the caller's own message, as in
#   node-exporter (status restarting, 2 restarts in 10 s; port 9100 is held by node_exporter[1234])
# The entry of the prometheus container ends with its memory limit, when it
# has one, as the other possible cause (prometheus_memory_hint).
# Returns 0 otherwise, with CONTAINERS_NOT_UP empty, and at once when Docker
# lists no container for the project.
# ---------------------------------------------------------------------------
containers_stay_up() {
    local project="$1" seconds="$2" leave_out="${3:-}" names name before="" state now restarts not_up=""
    local status ports listeners holders what verb entry hint
    local waiting="" still started="" waited=0 first count span left
    local state_re='^([a-z]+)/([0-9]+)$'
    CONTAINERS_NOT_UP=""
    names="$(docker ps -a --filter "label=com.docker.compose.project=${project}" --format '{{.Names}}' 2>/dev/null)" \
        || names=""
    # The loops read their lists: Docker gets no stdin, so it can't take
    # lines of them.
    while read -r name; do
        [[ -n "${name}" && "${name}" != "${leave_out}" ]] || continue
        state="$(docker inspect -f '{{.State.Status}}/{{.RestartCount}}' "${name}" </dev/null 2>/dev/null)" \
            || state=""
        [[ "${state}" =~ ${state_re} ]] || state="missing/0"
        before="${before}${name} ${state}"$'\n'
    done <<<"${names}"
    if [[ -z "${before}" ]]; then
        return 0
    fi
    sleep "${seconds}"
    while read -r name state; do
        [[ -n "${name}" ]] || continue
        now="$(docker inspect -f '{{.State.Status}}/{{.RestartCount}}' "${name}" </dev/null 2>/dev/null)" || now=""
        [[ "${now}" =~ ${state_re} ]] || now="missing/${state##*/}"
        restarts=$(( 10#${now##*/} - 10#${state##*/} ))
        # A container that was made again counts from zero.
        if [[ "${restarts}" -lt 0 ]]; then restarts=$(( 10#${now##*/} )); fi
        if [[ "${now%%/*}" == restarting && "${restarts}" == 0 && -z "$(container_port_listeners "${name}")" ]]; then
            # In Docker's wait before its next start, with its port free.
            ports="$(container_ports "${name}")"
            what=""
            if [[ -n "${ports}" ]]; then what=", and nothing listens on port ${ports}"; fi
            if [[ "${ports}" == *" "* ]]; then what=", and nothing listens on ports ${ports// / and }"; fi
            log "The container ${name} is not running yet: Docker waits up to 60 s before it starts a container again whose earlier starts failed${what}. Waiting for Docker to start it, up to 65 s"
            waiting="${waiting}${name} ${state##*/} ${now##*/}"$'\n'
        elif [[ "${now%%/*}" != running || "${restarts}" != 0 ]]; then
            not_up="${not_up}${name} ${now%%/*} ${restarts} ${seconds}"$'\n'
        fi
    done <<<"${before}"
    # The containers in Docker's wait: until Docker has started each, or
    # its start failed again, which moves the count.
    while [[ -n "${waiting}" && "${waited}" -lt 65 ]]; do
        sleep 5
        waited=$((waited + 5))
        still=""
        while read -r name first count; do
            [[ -n "${name}" ]] || continue
            now="$(docker inspect -f '{{.State.Status}}/{{.RestartCount}}' "${name}" </dev/null 2>/dev/null)" || now=""
            if [[ "${now}" == "restarting/${count}" ]]; then
                still="${still}${name} ${first} ${count}"$'\n'
                continue
            fi
            if [[ "${now%%/*}" == running ]]; then
                log "Docker started the container ${name} again, after ${waited} s"
            fi
            started="${started}${name} ${first}"$'\n'
        done <<<"${waiting}"
        waiting="${still}"
    done
    # Those that left the wait are checked as any other: their state again,
    # <seconds> later, with the restarts since the first read.
    if [[ -n "${started}" ]]; then
        sleep "${seconds}"
        span=$((seconds + waited + seconds))
        while read -r name first; do
            [[ -n "${name}" ]] || continue
            now="$(docker inspect -f '{{.State.Status}}/{{.RestartCount}}' "${name}" </dev/null 2>/dev/null)" || now=""
            [[ "${now}" =~ ${state_re} ]] || now="missing/${first}"
            restarts=$(( 10#${now##*/} - 10#${first} ))
            if [[ "${restarts}" -lt 0 ]]; then restarts=$(( 10#${now##*/} )); fi
            if [[ "${now%%/*}" != running || "${restarts}" != 0 ]]; then
                not_up="${not_up}${name} ${now%%/*} ${restarts} ${span}"$'\n'
            fi
        done <<<"${started}"
    fi
    # Docker starts a container again within 60 s. One that it didn't
    # start is reported, with the time that this waited.
    while read -r name first count; do
        [[ -n "${name}" ]] || continue
        not_up="${not_up}${name} restarting 0 $((seconds + waited)) ${waited}"$'\n'
    done <<<"${waiting}"
    # The report comes after every read, so that it ends the output, and is
    # in the lines of the install log that post-install.sh shows on a failure.
    while read -r name status restarts span left; do
        [[ -n "${name}" ]] || continue
        entry="status ${status}, ${restarts} restarts in ${span} s"
        if [[ "${restarts}" == 1 ]]; then entry="status ${status}, 1 restart in ${span} s"; fi
        log "The container ${name} does not stay up: ${entry}" >&2
        ports="$(container_ports "${name}")"
        if [[ -n "${ports}" ]]; then
            what="port ${ports}" verb=is
            if [[ "${ports}" == *" "* ]]; then
                what="ports ${ports// / and }" verb=are
            fi
            listeners="$(container_port_listeners "${name}")"
            if [[ -z "${listeners}" ]]; then
                log "Nothing listens on ${what}, which ${name} needs" >&2
                entry="${entry}; nothing listens on ${what}"
            else
                log "Listeners on ${what}, which ${name} needs:" >&2
                printf '%s\n' "${listeners}" >&2
                # The processes that listen, as name[pid], each once.
                holders="$(grep -o -E '"[^"]+",pid=[0-9]+' <<<"${listeners}" | awk -F '"' '
                    { sub(/^,pid=/, "", $3); process = $2 "[" $3 "]" }
                    !seen[process]++ { list = list (list == "" ? "" : ", ") process }
                    END { print list }')" || holders=""
                if [[ -n "${holders}" ]]; then
                    entry="${entry}; ${what} ${verb} held by ${holders}"
                else
                    entry="${entry}; ${what} ${verb} in use"
                fi
            fi
        fi
        if [[ -n "${left}" ]]; then
            # After the listeners' part with a comma, else as a part of its own.
            if [[ -n "${ports}" ]]; then entry="${entry},"; else entry="${entry};"; fi
            entry="${entry} and Docker did not start the container again in ${left} s"
        fi
        # Prometheus has a memory limit, and logs nothing when the kernel
        # stops it there: the entry names the limit too.
        if [[ "${name}" == prometheus ]]; then
            hint="$(prometheus_memory_hint)"
            entry="${entry}${hint:+; ${hint}}"
        fi
        log "The last 20 log lines of ${name}:" >&2
        docker logs --tail 20 "${name}" </dev/null >&2 || true
        CONTAINERS_NOT_UP="${CONTAINERS_NOT_UP:+${CONTAINERS_NOT_UP}, }${name} (${entry})"
    done <<<"${not_up}"
    [[ -z "${CONTAINERS_NOT_UP}" ]]
}

# ---------------------------------------------------------------------------
# The settings of dcgm-exporter on a GPU node:
#   dcgm_exporter_settings
# installer/install.sh calls it before it starts the containers of a GPU
# compute node. Each of the two settings comes from the environment of
# this run, or else from ${MONITORING_ETC_DIR}/dcgm-exporter.env, where the
# run that was given it saved it: a node lifecycle action of AWS PCS can't
# set a variable, sudo and Systems Manager drop them, and a later run
# without the setting would otherwise undo it.
#   DCGM_EXPORTER_IMAGE (post-install.sh --dcgm-exporter-image=IMAGE)
#       The image to run in place of the one that compose/compute.gpu.yml
#       pins, for example a copy in a private registry. It must be
#       dcgm-exporter 4.9.0 or later: dcgm/counters.csv uses the DCGM 4.7
#       field names. Empty or unset: not given.
#   MONITORING_GPU_PROFILING=off (post-install.sh --no-gpu-profiling)
#       dcgm-exporter doesn't collect its profiling metrics, the counters
#       DCGM_FI_PROF_*. While it collects them, it holds each GPU's
#       performance counters, and NVIDIA's profilers (Nsight Compute, and
#       the GPU metrics of Nsight Systems) fail on the node. The panels
#       that show these metrics then stay empty for the node. on collects
#       them again.
# It exports DCGM_EXPORTER_IMAGE and DCGM_COUNTERS_FILE for Compose, which
# reads both in compose/compute.gpu.yml. The counters file is
# counters.csv, or with profiling off counters-no-profiling.csv, both in
# the tree's dcgm directory. This function writes the second from the
# first, without the lines that start with DCGM_FI_PROF_, at every run, so
# that it follows the file of the release, and only when it would change.
# A change of either setting changes the container's definition, so Compose
# makes the container again.
# A given value that is no image name, or neither on nor off, dies. The
# file is read line by line for its two names, never sourced, and a saved
# line that is no setting gets a warning and is not used. Delete the file
# and run the installer again to go back to the pinned image and to every
# counter.
# ---------------------------------------------------------------------------
dcgm_exporter_settings() {
    local env_file="${MONITORING_ETC_DIR}/dcgm-exporter.env" dir="${MONITORING_HOME}/dcgm"
    local image_re='^[A-Za-z0-9][A-Za-z0-9_./:@-]{0,254}$'
    local image="${DCGM_EXPORTER_IMAGE:-}" profiling="${MONITORING_GPU_PROFILING:-}"
    local saved_image="" saved_profiling="" line content=""
    local given="given to this run, saved in ${env_file}" saved="saved by an earlier run in ${env_file}"
    local image_source="${given}" profiling_source="${given}"
    [[ -z "${image}" || "${image}" =~ ${image_re} ]] \
        || die "Invalid dcgm-exporter image '${image}': use an image name of letters, digits and . _ / : @ -, 255 characters at most, for example nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0"
    case "${profiling}" in
        ""|on|off) ;;
        *) die "MONITORING_GPU_PROFILING must be on or off, not '${profiling}'" ;;
    esac
    if [[ -r "${env_file}" ]]; then
        while IFS= read -r line || [[ -n "${line}" ]]; do
            case "${line}" in
                DCGM_EXPORTER_IMAGE=*)      saved_image="${line#*=}" ;;
                MONITORING_GPU_PROFILING=*) saved_profiling="${line#*=}" ;;
            esac
        done < "${env_file}"
        if [[ -n "${saved_image}" && ! "${saved_image}" =~ ${image_re} ]]; then
            warn "Ignoring the DCGM_EXPORTER_IMAGE line of ${env_file}: it names no image"
            saved_image=""
        fi
        case "${saved_profiling}" in
            ""|on|off) ;;
            *)
                warn "Ignoring the MONITORING_GPU_PROFILING line of ${env_file}: it is neither on nor off"
                saved_profiling="" ;;
        esac
    fi
    if [[ -n "${image}" || -n "${profiling}" ]]; then
        # What this run was given, with what an earlier run saved of the
        # other setting.
        if [[ -z "${image}" ]]; then image="${saved_image}" image_source="${saved}"; fi
        if [[ -z "${profiling}" ]]; then profiling="${saved_profiling}" profiling_source="${saved}"; fi
        if [[ -n "${image}" ]]; then content="DCGM_EXPORTER_IMAGE=${image}"$'\n'; fi
        if [[ -n "${profiling}" ]]; then content="${content}MONITORING_GPU_PROFILING=${profiling}"$'\n'; fi
        if ! { install -d -m 0755 "${MONITORING_ETC_DIR}" \
                && printf '%s' "${content}" > "${env_file}.new" \
                && chmod 0644 "${env_file}.new" \
                && mv -f "${env_file}.new" "${env_file}"; }; then
            die "Could not save the dcgm-exporter settings to ${env_file}"
        fi
    else
        image="${saved_image}" profiling="${saved_profiling}" image_source="${saved}" profiling_source="${saved}"
    fi
    export DCGM_EXPORTER_IMAGE="${image}"
    if [[ -n "${image}" ]]; then
        log "dcgm-exporter image: ${image} (${image_source})"
    fi
    if [[ "${profiling}" == off ]]; then
        if ! { sed '/^DCGM_FI_PROF_/d' "${dir}/counters.csv" > "${dir}/counters-no-profiling.csv.new" \
                && chmod 0644 "${dir}/counters-no-profiling.csv.new"; }; then
            rm -f "${dir}/counters-no-profiling.csv.new"
            die "Could not write ${dir}/counters-no-profiling.csv from ${dir}/counters.csv"
        fi
        # The container reads the file through a bind mount: the same
        # file stays in place.
        if cmp -s "${dir}/counters-no-profiling.csv.new" "${dir}/counters-no-profiling.csv" \
            && [[ "$(stat -c %a "${dir}/counters-no-profiling.csv")" == 644 ]]; then
            rm -f "${dir}/counters-no-profiling.csv.new"
        else
            mv -f "${dir}/counters-no-profiling.csv.new" "${dir}/counters-no-profiling.csv" \
                || die "Could not write ${dir}/counters-no-profiling.csv from ${dir}/counters.csv"
        fi
        export DCGM_COUNTERS_FILE=counters-no-profiling.csv
        log "dcgm-exporter doesn't collect the profiling metrics (DCGM_FI_PROF_*), so that NVIDIA's profilers can use the GPUs' performance counters (${profiling_source})"
    else
        export DCGM_COUNTERS_FILE=counters.csv
        if [[ "${profiling}" == on && "${profiling_source}" == "${given}" ]]; then
            log "dcgm-exporter collects the profiling metrics (DCGM_FI_PROF_*) again (${profiling_source})"
        fi
    fi
}

# ---------------------------------------------------------------------------
# Start the compute-node containers: compose_up_compute <compose file>.
# With post-install.sh --offline (MONITORING_OFFLINE=1), Compose never pulls:
# the images come from the custom AMI, and a pull would contact a registry.
# In the default branch the installer first pulls the images that the node
# doesn't have, with retries (pull_missing_images), and Compose then runs
# the command of earlier releases, unchanged. When an image can't be pulled,
# Compose is not run.
# When the pull or Compose fails, the exporters whose containers don't run
# are the failed components: on a GPU node, dcgm-exporter can fail at start,
# when the NVIDIA runtime's hook runs, while node_exporter runs. "exporters"
# stays when both run.
# After an up that succeeded, the images that it replaced are removed
# (remove_replaced_images). Not in offline mode, where the images are the
# AMI's and nothing is pulled.
# When Compose succeeds, a container that then doesn't stay up
# (containers_stay_up, 3 s between its two reads) is a warning, in the
# output and in syslog, and not a failure: a node whose image runs its own
# node_exporter on port 9100 has worked that way, with that exporter's
# metrics, and failing would keep such nodes from joining the cluster.
# ---------------------------------------------------------------------------
compose_up_compute() {
    local rc=0 name down="" msg old_images=""
    installing_component exporters
    if [[ "${MONITORING_OFFLINE:-0}" == 1 ]]; then
        docker compose -f "$1" -p monitoring-compute up -d --pull never || rc=$?
    elif pull_missing_images -f "$1" -p monitoring-compute; then
        old_images="$(stack_images monitoring-compute)"
        docker compose -f "$1" -p monitoring-compute up -d || rc=$?
    else
        rc=1
    fi
    if [[ "${rc}" == 0 ]]; then
        remove_replaced_images "$1" monitoring-compute "${old_images}"
        if ! containers_stay_up monitoring-compute 3; then
            msg="These containers of the monitoring stack don't stay up: ${CONTAINERS_NOT_UP}. The install goes on. Until they run, this node's metrics are missing, or come from the process that holds the port"
            warn "${msg}"
            logger -t aws-parallelcluster-monitoring -p user.warning -- "${msg}" 2>/dev/null || true
        fi
        return 0
    fi
    while read -r name; do
        if [[ "$(docker inspect -f '{{.State.Running}}' "${name}" 2>/dev/null)" != true ]]; then
            case "${name}" in
                nvidia-dcgm) down="${down} dcgm-exporter" ;;
                *)           down="${down} ${name}" ;;
            esac
        fi
    done < <(sed -n 's/^ *container_name: *//p' "$1")
    if [[ -n "${down}" ]]; then
        # shellcheck disable=SC2086  # container names, without spaces
        installing_component ${down}
    fi
    return "${rc}"
}
