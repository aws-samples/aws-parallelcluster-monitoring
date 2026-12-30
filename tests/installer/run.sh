#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# One run of the installer harness: the real post-install.sh and
# installer/install.sh, run as root in the container of an operating system,
# as a node runs them at boot. Stubs stand in for what a container doesn't
# have (stubs/*): curl for GitHub, IMDS and the stack's own services, and
# aws, docker, systemctl, systemd-tmpfiles, crontab, logger, sleep, ss,
# iptables, ip6tables and modinfo, and in the scenario gpu-options
# nvidia-ctk. A spy records the dnf, yum and apt-get
# calls. inside.sh runs in the container and prints one "PASS|FAIL [group]
# <check>" line per check, plus "# info:" lines. Then promtool, from the
# Prometheus image that the tree's compose/head.yml pins, checks every
# prometheus.yml that the installer rendered.
#
# Usage: tests/installer/run.sh [--ref <git-ref>] <os> <role> <scenario>
#   --ref     test the tree of a commit, branch or tag instead of the working
#             tree. The harness itself is always the one on disk.
#   os        al2023 | al2 | ubuntu2204 | ubuntu2404 | ubuntu2604 | rhel9 |
#             rhel10 | rocky9 | rocky10   (the file images)
#   role      pc-head | pc-compute | pc-gpu | pcs-login | pcs-compute |
#             pcs-gpu | pcsla-login | pcsla-compute | res-desktop
#   scenario  default | prebaked | res-twice | latest-redirect |
#             latest-unresolvable | fail-late | fail-early | fail-dcgm |
#             opts | retention | pushgateway | logs | credentials |
#             slurm-metrics | download-retry | pull-retry | apt-lock |
#             pcs-address | role-tag | stay-up | imds-root-only | proxy |
#             memory | gpu-options | no-inet6 | nginx-reload |
#             bake | offline-boot | baked-default | offline-no-marker |
#             offline-latest | offline-mismatch | offline-head |
#             offline-runtime-down | offline-gpu-no-toolkit |
#             offline-continue
#   inside.sh describes the roles and the scenarios.
#
# The scenarios default, bake, offline-boot, baked-default, fail-dcgm and
# apt-lock install from package repositories, so their container has the
# network.
# Every other run has none (--network none). No run publishes a port, mounts
# the Docker socket or is privileged.
# The container of the scenario no-inet6 runs under the seccomp profile
# no-inet6.json in place of Docker's default one: every socket of the IPv6
# address family fails with EAFNOSUPPORT, as on a kernel booted with
# ipv6.disable=1, and the profile allows every other call. No other run
# has it.
#
# Environment:
#   LOGS_DIR=<dir>       copy the run's outputs there: what each installer
#                        run printed, the install logs, the stubs' call
#                        records and the rendered configs. They hold only
#                        stub values.
#   KEEP_WORK=1          keep the run's work directory
#   HARNESS_CACHE=<dir>  where the two downloads are kept (default:
#                        ${XDG_CACHE_HOME:-~/.cache}/aws-parallelcluster-monitoring-tests)
#   HARNESS_TREE=<file>  test the tree in this tarball, which
#                        HARNESS_TREE_LABEL names. matrix.sh sets both, so
#                        that all its runs test one tree.
#
# Exit status: 0 when every check passes, 1 otherwise, 2 on a setup error.
#
set -euo pipefail

# shellcheck source=tests/installer/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage="usage: run.sh [--ref <git-ref>] <os> <role> <scenario>"
ref=""
if [[ "${1:-}" == --ref ]]; then
    ref="${2:?${usage}}"
    shift 2
fi
[[ $# -eq 3 ]] || { echo "${usage}" >&2; exit 2; }
os="$1" role="$2" scenario="$3"
case "${role}" in
    pc-head|pc-compute|pc-gpu|pcs-login|pcs-compute|pcs-gpu|pcsla-login|pcsla-compute|res-desktop) ;;
    *) harness_error "unknown role '${role}'. ${usage}" ;;
esac
require_host
image="$(os_image "${os}")"
harness_downloads

work="$(mktemp -d)"
name="monitoring-installer-test-$(basename "${work}" | tr -cd 'A-Za-z0-9')"
prepared=""
# shellcheck disable=SC2329  # the EXIT trap calls it
cleanup() {
    docker rm -f "${name}" >/dev/null 2>&1 || true
    if [[ "${KEEP_WORK:-0}" == 1 ]]; then
        echo "# work directory kept: ${work}"
        return 0
    fi
    rm -rf "${work}" 2>/dev/null && return 0
    # The container ended before it gave its files back to this user.
    if [[ -n "${prepared}" ]]; then
        docker run --rm --network none -v "${work}:/w" "${prepared}" chown -R "$(id -u):$(id -g)" /w >/dev/null 2>&1 || true
    fi
    rm -rf "${work}" || true
}
trap cleanup EXIT
mkdir -p "${work}/state"

if [[ -z "${ref}" && -n "${HARNESS_TREE:-}" ]]; then
    cp "${HARNESS_TREE}" "${work}/tree.tar.gz"
    TREE_LABEL="${HARNESS_TREE_LABEL:-${HARNESS_TREE}}"
else
    tree_tarball "${work}/tree.tar.gz" "${ref}"
fi

# A random value that stands in for the Cognito client secret: the aws stub
# gives it to the installer, and the checks look for it in every output.
head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > "${work}/state/canary"
# What the curl and docker stubs answer for the pinned Compose plugin and
# Slurm exporter.
echo "${COMPOSE_URL}" > "${work}/state/compose-url"
echo "${COMPOSE_VERSION}" > "${work}/state/compose-version"
echo "${SLURM_EXPORTER_URL}" > "${work}/state/slurm-exporter-url"

network="$(scenario_network "${scenario}")"
seccomp=()
if [[ "${scenario}" == no-inet6 ]]; then seccomp=(--security-opt "seccomp=${HARNESS_DIR}/no-inet6.json"); fi
prepared="$(ensure_prepared_image "${os}" "$(image_flavor "${role}" "${scenario}")")"
echo "# installer test: tree=${TREE_LABEL} os=${os} image=${image} network=${network} role=${role} scenario=${scenario}"
rc=0
docker run --rm --name "${name}" --label monitoring-installer-test=1 --network "${network}" \
    ${seccomp[@]+"${seccomp[@]}"} -e ROLE="${role}" -e SCENARIO="${scenario}" -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
    -v "${HARNESS_DIR}:/t:ro" -v "${work}:/w" \
    -v "${COMPOSE_FILE}:/cache/docker-compose-linux-x86_64:ro" \
    -v "${SLURM_EXPORTER_FILE}:/cache/prometheus-slurm-exporter_linux_amd64.tar.gz:ro" \
    "${prepared}" bash /t/inside.sh || rc=$?
if [[ "${rc}" != 0 && "${rc}" != 1 && "${rc}" != 2 ]]; then
    echo "SETUP-ERROR the container ended with exit status ${rc}"
    rc=2
fi

# promtool on the configs that the installer rendered. It runs as nobody.
promtool_fails=0
if [[ "${rc}" != 2 && -d "${work}/rendered/rules" ]]; then
    prometheus="$(prometheus_image "${work}/tree.tar.gz")"
    [[ -n "${prometheus}" ]] || harness_error "the tree's compose/head.yml names no image for the prometheus service"
    ensure_image "${prometheus}"
    chmod 755 "${work}/rendered" "${work}/rendered/rules"
    chmod 644 "${work}/rendered/"*.yml "${work}/rendered/rules/"*.yml
    for f in "${work}/rendered/"*.yml; do
        phase="$(basename "${f}" .yml)"
        if out="$(docker run --rm --name "${name}-promtool" --network none --entrypoint promtool \
                -v "${work}/rendered:/etc/prometheus:ro" "${prometheus}" \
                check config "/etc/prometheus/${phase}.yml" 2>&1)"; then
            echo "PASS [promtool] ${phase}: promtool check config on the rendered prometheus.yml"
        else
            echo "FAIL [promtool] ${phase}: promtool check config on the rendered prometheus.yml"
            { grep -E 'FAILED|error|Error' <<<"${out}" || true; } | head -n 3 | sed 's/^/# info: promtool: /'
            promtool_fails=$((promtool_fails + 1))
        fi
    done
    echo "# ${promtool_fails} promtool check(s) failed"
fi

if [[ -n "${LOGS_DIR:-}" ]]; then
    mkdir -p "${LOGS_DIR}"
    find "${work}" -maxdepth 1 -type f \( -name '*.log' -o -name '*.out' -o -name '*.err' \) \
        -exec cp -f {} "${LOGS_DIR}/" \; || true
    cp -Rf "${work}/state" "${LOGS_DIR}/" || true
    # The stand-ins for secrets stay out of the copy.
    rm -f "${LOGS_DIR}/state/canary" "${LOGS_DIR}/state/admin-password" "${LOGS_DIR}/state/cognito.json"
    if [[ -d "${work}/rendered" ]]; then cp -Rf "${work}/rendered" "${LOGS_DIR}/" || true; fi
fi
if [[ "${rc}" == 0 && "${promtool_fails}" != 0 ]]; then
    rc=1
fi
exit "${rc}"
