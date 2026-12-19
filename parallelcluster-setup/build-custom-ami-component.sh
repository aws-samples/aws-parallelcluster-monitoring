#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# EC2 Image Builder component for aws-parallelcluster-monitoring.
#
# Reference this script as a `script` component from a ParallelCluster
# build-image configuration file (see docs/custom-ami.md). It runs ONCE, at
# AMI build time, and pre-installs everything the monitoring stack would
# otherwise install on every compute node boot:
#   - Docker + the Docker Compose v2 plugin
#   - the node-exporter container image
#   - (GPU AMIs only) the NVIDIA Container Toolkit and the dcgm-exporter image
#
# The goal is to move the slow, network-bound work out of the compute-node
# boot path and into the AMI, so at scale-up the node only starts already
# present containers from already cached images.
#
# It deliberately REUSES the repo's own installer (installer/os/*.sh and the
# pinned image tags in compose/*.yml) so the AMI never drifts from what the
# boot-time installer expects. Bump versions in those files, not here.
#
# Optional environment variables:
#   MONITORING_REF        Git tag/branch to build from. Default: the release
#                         that https://github.com/<repo>/releases/latest
#                         points to at build time; the build fails when
#                         that can't be read
#   MONITORING_REPO_SLUG  GitHub owner/repo (default: aws-samples/aws-parallelcluster-monitoring)
#   DCGM_EXPORTER_IMAGE   Override the dcgm-exporter image to pre-pull (GPU only)
#
# The bake marker: as its last step, the component writes
# /opt/aws-parallelcluster-monitoring/.ami-bake, mode 0644:
#   MONITORING_REF=<the tag or branch it installed, with latest resolved>
#   MONITORING_REPO_SLUG=<owner/repo>
# post-install.sh --offline reads it to boot from this tree without any
# download, and refuses to run without it. It is written after the image
# pre-pull, so it exists only when the tree, the container runtime, the
# images and, on GPU builds, the NVIDIA Container Toolkit are all in place.
# A post-install.sh run without --offline downloads a tree and removes it.

set -euo pipefail

REF="${MONITORING_REF:-latest}"
REPO_SLUG="${MONITORING_REPO_SLUG:-aws-samples/aws-parallelcluster-monitoring}"
MONITORING_DIR_NAME="aws-parallelcluster-monitoring"
MONITORING_HOME="/opt/${MONITORING_DIR_NAME}"
# Download into a private directory that is removed on exit. A fixed /tmp
# path could be pre-created by another local user, who could then block the
# build or replace the tarball before root extracts it.
TARBALL_DIR="$(mktemp -d)"
trap 'rm -rf "${TARBALL_DIR}"' EXIT
TARBALL="${TARBALL_DIR}/${MONITORING_DIR_NAME}-ami.tar.gz"

# Print the tag that https://github.com/<repo>/releases/latest redirects to,
# without the rate-limited GitHub REST API. The same function as
# post-install.sh's, with [build-ami] messages. When the tag can't be read,
# the build fails: an AMI built from another version would not hold the
# release that latest names.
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
    echo "[build-ami] ERROR: could not resolve latest from ${url} (redirect: ${location:-none}); not falling back to another version. Set MONITORING_REF to a release tag to skip this lookup" >&2
    return 1
}

if [[ "${REF}" == "latest" ]]; then
    RESOLVED="$(resolve_latest)" || exit 1
    echo "[build-ami] Resolved 'latest' -> ${RESOLVED} (https://github.com/${REPO_SLUG}/releases/latest)"
    REF="${RESOLVED}"
fi

# Download a file, and try again when the network or the server fails:
#   download <url> <file>
# Up to 4 attempts, 5, 15 and 30 s apart. It returns 0 when the file is
# there, 2 at once when the server answers that the address doesn't exist
# or isn't allowed, and 1 after the fourth attempt, with an ERROR line. The
# same function, word for word, as in installer/common.sh, which describes
# it in full, and in post-install.sh (a unit test compares the three): this
# component runs before the tree exists.
download() {
    local url="$1" file="$2" attempt rc out code
    local waits=(5 15 30) code_re='http_code=([0-9]{3})'
    for attempt in 1 2 3 4; do
        rc=0
        # mv is part of the attempt, so that its error is reported as
        # curl's is. -T: a directory in the file's place is an error.
        out="$(curl -fsSL --connect-timeout 15 --max-time 300 -o "${file}.part" -w 'http_code=%{http_code}' \
            "${url}" 2>&1 && mv -f -T "${file}.part" "${file}" 2>&1)" || rc=$?
        if [[ "${rc}" == 0 ]]; then
            return 0
        fi
        rm -f "${file}.part"
        code=000
        if [[ "${out}" =~ ${code_re} ]]; then code="${BASH_REMATCH[1]}"; fi
        # The error message on one line, without the status that -w printed.
        out="${out//http_code=[0-9][0-9][0-9]/}"
        read -r out <<<"${out//$'\n'/ }" || true
        DOWNLOAD_ERROR="${out:-curl exit status ${rc}}"
        # curl -f exits 22 for an HTTP status of 400 or more.
        if [[ "${rc}" == 22 ]]; then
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

# Fetch the monitoring tree (tag first). The branch is tried only when
# GitHub says that there is no such tag (download returns 2).
mkdir -p "${MONITORING_HOME}"
tag_rc=0
download "https://github.com/${REPO_SLUG}/archive/refs/tags/${REF}.tar.gz" "${TARBALL}" || tag_rc=$?
if [[ "${tag_rc}" == 0 ]]; then
    echo "[build-ami] fetched tag ${REF}"
elif [[ "${tag_rc}" == 2 ]] && download "https://github.com/${REPO_SLUG}/archive/refs/heads/${REF}.tar.gz" "${TARBALL}"; then
    echo "[build-ami] fetched branch ${REF}"
else
    echo "[build-ami] ERROR: could not fetch ${REF} from ${REPO_SLUG}" >&2
    exit 1
fi
tar xzf "${TARBALL}" -C "${MONITORING_HOME}" --strip-components 1
rm -rf "${TARBALL_DIR}"

INSTALLER_DIR="${MONITORING_HOME}/installer"

# The OS install scripts add the build user to the docker group; pick a sane
# default present on ParallelCluster base AMIs.
if [[ -z "${PLATFORM_USER:-}" ]]; then
    for u in ec2-user ubuntu; do
        if id "${u}" >/dev/null 2>&1; then PLATFORM_USER="${u}"; break; fi
    done
fi
export PLATFORM_USER="${PLATFORM_USER:-root}"

# Reuse the repo's shared helpers (log/die/detect_os/pick_os_script/...).
# shellcheck source=/dev/null
. "${INSTALLER_DIR}/common.sh"

# 1. Install Docker + the Compose v2 plugin using the repo's per-OS script.
detect_os
os_script="$(pick_os_script "${INSTALLER_DIR}/os")"
[[ -n "${os_script}" && -r "${os_script}" ]] \
    || die "Unsupported OS for AMI build: ${OS_ID} ${OS_VERSION_ID}"
log "Installing docker + compose plugin via ${os_script}"
# shellcheck source=/dev/null
. "${os_script}"
verify_docker

# 2. Pre-pull the compute-node image(s). `docker compose pull` reads the pinned
#    tags straight from the compose files, so this stays in sync automatically.
if has_nvidia_gpu; then
    log "NVIDIA GPU detected - installing NVIDIA Container Toolkit"
    # Mirrors installer/install.sh's compute branch (replaces nvidia-docker2).
    case "${OS_ID}" in
        amzn|rhel|rocky|almalinux|centos)
            curl -fsSL https://nvidia.github.io/libnvidia-container/stable/rpm/nvidia-container-toolkit.repo \
                -o /etc/yum.repos.d/nvidia-container-toolkit.repo
            (dnf -y install nvidia-container-toolkit 2>/dev/null) \
                || yum -y install nvidia-container-toolkit
            ;;
        ubuntu|debian)
            curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
                -o /usr/share/keyrings/nvidia-container-toolkit-keyring.asc
            curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
                | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.asc] https://#g' \
                > /etc/apt/sources.list.d/nvidia-container-toolkit.list
            apt-get update
            DEBIAN_FRONTEND=noninteractive apt-get install -y nvidia-container-toolkit
            ;;
        *) warn "No NVIDIA toolkit install path for OS '${OS_ID}', skipping" ;;
    esac
    # NOTE: we deliberately do NOT run `nvidia-ctk runtime configure` or restart
    # Docker here. Configuring the nvidia runtime and restarting the daemon on
    # the build instance — where the GPU driver may not be active yet — can
    # leave Docker unable to come back up, which fails the whole build. Baking
    # the toolkit package is enough; installer/install.sh configures the runtime
    # and restarts Docker on the real GPU compute node at boot. Pulling images
    # does not require the nvidia runtime.

    log "Pre-pulling GPU compute images (node-exporter + dcgm-exporter)"
    export DCGM_EXPORTER_IMAGE="${DCGM_EXPORTER_IMAGE:-}"
    # compute.gpu.yml carries a __MONITORING_HOME__ bind-mount placeholder that
    # installer/install.sh substitutes at node boot. Left unsubstituted, Docker
    # Compose reads it as an undefined named volume and refuses to parse the
    # project, so `pull` fails before touching a registry. Substitute it here
    # (harmless: the node re-fetches and re-substitutes at boot).
    sed -i "s|__MONITORING_HOME__|${MONITORING_HOME}|g" "${MONITORING_HOME}/compose/compute.gpu.yml"
    docker compose -f "${MONITORING_HOME}/compose/compute.gpu.yml" pull 2>&1 \
        || die "docker compose pull failed for compose/compute.gpu.yml"
else
    log "No NVIDIA GPU detected - pre-pulling CPU compute image (node-exporter)"
    docker compose -f "${MONITORING_HOME}/compose/compute.yml" pull 2>&1 \
        || die "docker compose pull failed for compose/compute.yml"
fi

# 3. The bake marker (see the header). Last, so that a failed step above
#    leaves none.
printf 'MONITORING_REF=%s\nMONITORING_REPO_SLUG=%s\n' "${REF}" "${REPO_SLUG}" > "${MONITORING_HOME}/.ami-bake"
chmod 0644 "${MONITORING_HOME}/.ami-bake"
log "Wrote the bake marker ${MONITORING_HOME}/.ami-bake: MONITORING_REF=${REF}"

log "Custom AMI pre-installation complete"
