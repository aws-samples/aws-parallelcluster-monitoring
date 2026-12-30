#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Runs a set of installer runs (run.sh), several at a time, and sums them up.
#
# Usage: tests/installer/matrix.sh [--ref <git-ref>] [--jobs <n>] [--list] [pr|network|full]
#   pr       The runs that need no network: every scenario with a pre-baked
#            container runtime, on Amazon Linux 2023, Amazon Linux 2 and
#            Ubuntu 24.04. The default. CI runs it on every pull request.
#   network  The runs that install from package repositories: the OS
#            bootstrap on every supported operating system, the AMI bake and
#            the boots from a baked AMI, the NVIDIA Container Toolkit, and
#            Ubuntu's bootstrap while another process holds the apt locks.
#   full     Both. CI runs it weekly, and when the installer or the harness
#            changes.
#   --ref    test the tree of a commit, branch or tag instead of the working
#            tree
#   --jobs   the number of runs at a time (default: the number of CPUs)
#   --list   print the runs of the set, one "<os> <role> <scenario>" per
#            line, and exit
#
# Before the first run it fetches the two downloads, pulls the Prometheus
# image and builds the prepared image of each operating system, which needs
# the network also for the set pr. The runs of pr then have none.
#
# The results go to HARNESS_RESULTS (default: a new temporary directory):
#   <os>-<role>-<scenario>.txt    the output of the run
#   logs/<os>-<role>-<scenario>/  what the run captured (run.sh, LOGS_DIR)
#   SUMMARY.txt                   a "PASS|FAIL <run> (...)" line per run, and
#                                 the totals
# It prints a line per run as it ends, then, for each failed run, its failed
# checks, the reason and the last 30 lines of its last install log, and then
# SUMMARY.txt, whose last line is "# <passed>/<all> runs passed".
#
# Exit status: 0 when every run passes, 1 otherwise, 2 on a setup error.
#
set -euo pipefail

# shellcheck source=tests/installer/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# <os> <role> <scenario>...
PR_SET='
al2023     pc-head       prebaked res-twice retention pushgateway fail-late fail-early offline-head logs credentials slurm-metrics
al2023     pc-head       download-retry pull-retry stay-up imds-root-only proxy memory no-inet6 nginx-reload
al2023     pc-compute    prebaked latest-redirect latest-unresolvable fail-late fail-early download-retry pull-retry
al2023     pc-compute    stay-up proxy
al2023     pc-compute    offline-no-marker offline-latest offline-mismatch offline-runtime-down offline-continue
al2023     pc-gpu        offline-gpu-no-toolkit gpu-options
al2023     pcs-login     prebaked res-twice retention pushgateway fail-late credentials
al2023     pcs-login     pcs-address role-tag stay-up imds-root-only memory no-inet6
al2023     pcs-compute   prebaked fail-late fail-early imds-root-only
al2023     pcs-gpu       gpu-options
al2023     pcsla-login   prebaked latest-redirect res-twice retention fail-late
al2023     pcsla-login   pcs-address imds-root-only proxy
al2023     pcsla-compute prebaked latest-unresolvable fail-late fail-early
al2023     res-desktop   prebaked fail-late fail-early proxy
al2        pc-head       prebaked retention memory no-inet6
al2        pc-compute    latest-redirect fail-late opts offline-mismatch download-retry
ubuntu2404 pc-head       slurm-metrics
ubuntu2404 pcs-login     prebaked credentials
ubuntu2404 pc-compute    fail-late
'
NETWORK_SET='
al2023     pc-head       default
al2023     pc-compute    default bake offline-boot baked-default
al2023     pc-gpu        default bake offline-boot baked-default fail-dcgm
al2023     pcs-login     default
al2023     pcs-compute   default
al2023     pcsla-login   default
al2023     pcsla-compute default
al2023     res-desktop   default
al2        pc-head       default
ubuntu2204 pc-head       default
ubuntu2204 pc-compute    apt-lock
ubuntu2404 pc-head       default
ubuntu2404 pc-gpu        default
ubuntu2404 pc-compute    apt-lock
ubuntu2604 pcs-login     default
ubuntu2604 pc-compute    apt-lock
rhel9      pc-head       default
rhel10     pcs-login     default
rocky9     pc-compute    default
rocky9     res-desktop   default
rocky10    pcs-login     default
'
# runs_of <set>: one "<os> <role> <scenario>" line per run.
runs_of() {
    local os role scenarios scenario
    while read -r os role scenarios; do
        for scenario in ${scenarios}; do
            echo "${os} ${role} ${scenario}"
        done
    done <<<"$1"
}

usage="usage: matrix.sh [--ref <git-ref>] [--jobs <n>] [--list] [pr|network|full]"
ref="" jobs="" list=0 set_name=pr
while [[ $# -gt 0 ]]; do
    case "$1" in
        --ref)  ref="${2:?${usage}}"; shift 2 ;;
        --jobs) jobs="${2:?${usage}}"; shift 2 ;;
        --list) list=1; shift ;;
        pr|network|full) set_name="$1"; shift ;;
        *) echo "${usage}" >&2; exit 2 ;;
    esac
done
case "${set_name}" in
    pr)      mapfile -t runs < <(runs_of "${PR_SET}") ;;
    network) mapfile -t runs < <(runs_of "${NETWORK_SET}") ;;
    full)    mapfile -t runs < <(runs_of "${PR_SET}"; runs_of "${NETWORK_SET}") ;;
esac
if [[ "${list}" == 1 ]]; then
    printf '%s\n' "${runs[@]}"
    exit 0
fi
[[ -n "${jobs}" ]] || jobs="$(nproc)"
[[ "${jobs}" =~ ^[1-9][0-9]*$ ]] || harness_error "--jobs takes a number, not '${jobs}'"
require_host

out="${HARNESS_RESULTS:-$(mktemp -d "${TMPDIR:-/tmp}/installer-matrix.XXXXXX")}"
mkdir -p "${out}/logs"
trap 'rm -f "${out}/tree.tar.gz"' EXIT
started="$(date -u +%FT%TZ)"
t0=${SECONDS}

# Once for all runs: the downloads, the tree under test, the Prometheus
# image for promtool, and the prepared images, an operating system per job.
harness_downloads
tree_tarball "${out}/tree.tar.gz" "${ref}"
export HARNESS_TREE="${out}/tree.tar.gz" HARNESS_TREE_LABEL="${TREE_LABEL}"
prometheus="$(prometheus_image "${HARNESS_TREE}")"
[[ -n "${prometheus}" ]] || harness_error "the tree's compose/head.yml names no image for the prometheus service"
ensure_image "${prometheus}"
echo "# installer matrix: set=${set_name}, ${#runs[@]} runs, ${jobs} at a time; tree=${TREE_LABEL}; results in ${out}" >&2
# "<os> <flavor>..." per operating system.
images="$(for run in "${runs[@]}"; do
    read -r os role scenario <<<"${run}"
    echo "${os} $(image_flavor "${role}" "${scenario}")"
done | sort -u | awk '{ flavors[$1] = flavors[$1] " " $2 } END { for (os in flavors) print os flavors[os] }')"
# shellcheck disable=SC2016  # the script is for the bash that xargs starts
xargs -P "${jobs}" -L 1 bash -c 'for flavor in "${@:2}"; do "$0" "$1" "${flavor}" >/dev/null || exit 255; done' \
    "${HARNESS_DIR}/image.sh" <<<"${images}" \
    || harness_error "could not build the prepared images"
prepared=$((SECONDS - t0))

# The runs. Each writes its output to a file and its exit status and run
# time to another, and prints one line when it ends.
export MATRIX_OUT="${out}"
# shellcheck disable=SC2016  # the script is for the bash that xargs starts
printf '%s\n' "${runs[@]}" | xargs -P "${jobs}" -L 1 bash -c '
    name="$1-$2-$3" start=${SECONDS} rc=0
    LOGS_DIR="${MATRIX_OUT}/logs/${name}" "$0" "$1" "$2" "$3" > "${MATRIX_OUT}/${name}.txt" 2>&1 || rc=$?
    echo "${rc} $((SECONDS - start))" > "${MATRIX_OUT}/${name}.result"
    if [[ "${rc}" == 0 ]]; then
        echo "PASS ${name} ($((SECONDS - start)) s)" >&2
    else
        echo "FAIL ${name} (exit status ${rc}, $((SECONDS - start)) s)" >&2
    fi
' "${HARNESS_DIR}/run.sh" || true

lines=() failed=() npass=0 nchecks=0 nfailed=0
for run in "${runs[@]}"; do
    read -r os role scenario <<<"${run}"
    name="${os}-${role}-${scenario}"
    f="${out}/${name}.txt"
    rc=2 secs="?"
    if [[ -r "${out}/${name}.result" ]]; then read -r rc secs < "${out}/${name}.result"; fi
    p="$(grep -c '^PASS ' "${f}" 2>/dev/null || true)"
    n="$(grep -c '^FAIL ' "${f}" 2>/dev/null || true)"
    p="${p:-0}" n="${n:-0}"
    nchecks=$((nchecks + p + n))
    nfailed=$((nfailed + n))
    if [[ "${rc}" == 0 ]]; then
        lines+=("PASS ${name} (${p} checks, ${secs} s)")
        npass=$((npass + 1))
    else
        reason="$(grep -m1 -E '^# info: failure: |^SETUP-ERROR |^ERROR: ' "${f}" 2>/dev/null | sed 's/^# info: //' || true)"
        lines+=("FAIL ${name} (${n} of $((p + n)) checks failed, exit status ${rc}, ${secs} s)${reason:+; ${reason}}")
        failed+=("${name}")
    fi
done
{
    echo "# installer matrix: set=${set_name} tree=${TREE_LABEL} jobs=${jobs} started=${started} finished=$(date -u +%FT%TZ) (preparation ${prepared} s, runs $((SECONDS - t0 - prepared)) s)"
    printf '%s\n' "${lines[@]}"
    echo "# ${nchecks} checks, ${nfailed} failed"
    echo "# ${npass}/${#runs[@]} runs passed"
} > "${out}/SUMMARY.txt"

if [[ ${#failed[@]} -gt 0 ]]; then
    for name in "${failed[@]}"; do
        echo "## ${name}: failed checks"
        grep -E '^FAIL |^SETUP-ERROR |^ERROR: |^# info: (failure|promtool)' "${out}/${name}.txt" | sed 's/^/    /' || true
        log="$(find "${out}/logs/${name}" -maxdepth 1 -name '*-install.log' -printf '%T@ %p\n' 2>/dev/null \
            | sort -n | tail -n 1 | cut -d' ' -f2-)"
        if [[ -n "${log}" ]]; then
            echo "## ${name}: the last 30 lines of ${log##*/}"
            tail -n 30 "${log}" | sed 's/^/    /'
        fi
    done
fi
echo "# results: ${out}"
cat "${out}/SUMMARY.txt"
[[ "${npass}" == "${#runs[@]}" ]]
