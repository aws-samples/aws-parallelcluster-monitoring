#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Shared by run.sh, matrix.sh and image.sh, which source it: where the
# repository is, the tree under test, the image of each operating system
# and its second registry (the file images), the two files that the
# installer downloads from GitHub releases, and the prepared images
# (Dockerfile, prepare.sh).
#
# A setup error prints "ERROR: ..." on stderr and exits 2.

HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HARNESS_DIR}/../.." && pwd)"

harness_error() {
    echo "ERROR: $*" >&2
    exit 2
}

# The harness's downloads and images are for x86_64 Linux, and it starts
# containers.
require_host() {
    [[ "$(uname -s) $(uname -m)" == "Linux x86_64" ]] \
        || harness_error "the installer harness runs on x86_64 Linux hosts only; this is $(uname -s) $(uname -m)"
    docker version --format '{{.Server.Version}}' >/dev/null 2>&1 \
        || harness_error "the installer harness needs Docker, and 'docker version' reaches no daemon"
}

# image_line <os>: the line of an operating system in the file images.
image_line() {
    local line
    line="$(awk -v os="$1" '$1 == os { print; exit }' "${HARNESS_DIR}/images")"
    [[ -n "${line}" ]] \
        || harness_error "unknown operating system '$1'; tests/installer/images has: $(awk '/^[a-z]/ { printf "%s%s", sep, $1; sep = " " }' "${HARNESS_DIR}/images")"
    echo "${line}"
}

# os_image <os>: the image of an operating system.
os_image() {
    local line
    line="$(image_line "$1")" || exit 2
    awk '{ print $2 }' <<<"${line}"
}

# os_image_second <os>: the same image, by its digest, in its second
# repository, which is in another registry: <repository>@sha256:<digest>.
os_image_second() {
    local line
    line="$(image_line "$1")" || exit 2
    awk 'NF >= 3 { print $3 "@" substr($2, index($2, "@") + 1) }' <<<"${line}"
}

# scenario_network <scenario>: bridge for the scenarios that install from
# package repositories, none for every other one.
scenario_network() {
    case "$1" in
        default|bake|offline-boot|baked-default|fail-dcgm|apt-lock) echo bridge ;;
        *) echo none ;;
    esac
}

# image_flavor <role> <scenario>: the prepared image that a run starts from.
# head, which has jq, for the head and login roles in the scenarios that
# skip the OS bootstrap, which installs it; base for every other run.
image_flavor() {
    case "$1" in
        pc-head|pcs-login|pcsla-login)
            if [[ "$(scenario_network "$2")" == none ]]; then echo head; else echo base; fi ;;
        *) echo base ;;
    esac
}

# The value of a `readonly NAME="value"` line of installer/common.sh.
pinned_in_common_sh() {
    sed -n "s/^readonly $1=\"\(.*\)\"\$/\1/p" "${REPO_ROOT}/installer/common.sh"
}

# The value of NAME in the env block of .github/workflows/ci.yml.
pinned_in_ci_yml() {
    sed -n -E "s/^  $1: *([^ ]+) *\$/\1/p" "${REPO_ROOT}/.github/workflows/ci.yml"
}

# fetch_download <url> <sha256> <file>: downloads the URL to the file, unless
# the file is there with that checksum. Through a temporary file and a
# rename, so that a run never reads a partial file.
fetch_download() {
    local url="$1" sum="$2" file="$3" tmp
    if [[ -s "${file}" ]] && echo "${sum}  ${file}" | sha256sum -c --status - 2>/dev/null; then
        return 0
    fi
    mkdir -p "$(dirname "${file}")" || harness_error "could not create $(dirname "${file}")"
    tmp="$(mktemp "${file}.XXXXXX")" || harness_error "could not write in $(dirname "${file}")"
    if ! curl -fsSL --retry 3 --max-time 300 -o "${tmp}" "${url}"; then
        rm -f "${tmp}"
        harness_error "could not download ${url}"
    fi
    if ! echo "${sum}  ${tmp}" | sha256sum -c --status -; then
        rm -f "${tmp}"
        harness_error "${url}: SHA-256 mismatch with the pinned checksum ${sum}"
    fi
    chmod 0644 "${tmp}"
    mv -f "${tmp}" "${file}"
}

# The two files that the installer downloads from GitHub releases, at the
# versions and with the checksums that the repository pins, in a cache
# outside the tree. The curl stub serves them, so a run downloads neither.
# Sets COMPOSE_VERSION, COMPOSE_URL, COMPOSE_FILE, SLURM_EXPORTER_URL and
# SLURM_EXPORTER_FILE.
harness_downloads() {
    local cache ci_version sum repo version
    cache="${HARNESS_CACHE:-${XDG_CACHE_HOME:-${HOME}/.cache}/aws-parallelcluster-monitoring-tests}"
    # Docker Compose: the version in installer/common.sh, the checksum in
    # the CI workflow, which pins the same version for its own checks.
    COMPOSE_VERSION="$(pinned_in_common_sh COMPOSE_PLUGIN_VERSION)"
    ci_version="$(pinned_in_ci_yml COMPOSE_VERSION)"
    sum="$(pinned_in_ci_yml COMPOSE_SHA256)"
    [[ -n "${COMPOSE_VERSION}" && "${COMPOSE_VERSION}" == "${ci_version}" && -n "${sum}" ]] \
        || harness_error "installer/common.sh installs Compose ${COMPOSE_VERSION:-?}, and .github/workflows/ci.yml pins ${ci_version:-?}: update COMPOSE_VERSION and COMPOSE_SHA256 there"
    COMPOSE_URL="https://github.com/docker/compose/releases/download/${COMPOSE_VERSION}/docker-compose-linux-x86_64"
    COMPOSE_FILE="${cache}/docker-compose-${COMPOSE_VERSION}-linux-x86_64"
    fetch_download "${COMPOSE_URL}" "${sum}" "${COMPOSE_FILE}"
    # The Slurm exporter: version and checksum in installer/common.sh.
    repo="$(pinned_in_common_sh SLURM_EXPORTER_REPO)"
    version="$(pinned_in_common_sh SLURM_EXPORTER_VERSION)"
    sum="$(pinned_in_common_sh SLURM_EXPORTER_SHA256_AMD64)"
    [[ -n "${repo}" && -n "${version}" && -n "${sum}" ]] \
        || harness_error "installer/common.sh doesn't pin the Slurm exporter as the harness expects (SLURM_EXPORTER_REPO, SLURM_EXPORTER_VERSION, SLURM_EXPORTER_SHA256_AMD64)"
    SLURM_EXPORTER_URL="https://github.com/${repo}/releases/download/v${version}/prometheus-slurm-exporter_linux_amd64.tar.gz"
    SLURM_EXPORTER_FILE="${cache}/prometheus-slurm-exporter-${version}_linux_amd64.tar.gz"
    fetch_download "${SLURM_EXPORTER_URL}" "${sum}" "${SLURM_EXPORTER_FILE}"
}

# tree_tarball <file> [<git-ref>]: writes the tree under test as a tarball
# whose top directory is tree/, as GitHub's tag tarballs have one, and sets
# TREE_LABEL. Without a ref it is the working tree: the tracked files and
# the untracked ones that git doesn't ignore, as they are on disk, less
# what git archive leaves out of a release's archive, which is what a node
# downloads: each path that .gitattributes marks export-ignore, and
# everything below such a directory. With a ref, git archive itself.
# shellcheck disable=SC2034  # TREE_LABEL is for the scripts that source this file
tree_tarball() {
    local file="$1" ref="${2:-}" list f d value
    local -A ignored=()
    if [[ -n "${ref}" ]]; then
        git -C "${REPO_ROOT}" archive --format=tar.gz --prefix=tree/ "${ref}" > "${file}" \
            || harness_error "could not archive '${ref}'"
        TREE_LABEL="${ref} ($(git -C "${REPO_ROOT}" rev-parse --short "${ref}^{commit}"))"
        return 0
    fi
    list="$(mktemp)"
    # The files, and their directories before them. Owners and modes as in
    # a git archive: root, and no write access for others.
    ( cd "${REPO_ROOT}" && git ls-files -co --exclude-standard -z ) | while IFS= read -r -d '' f; do
        [[ -e "${REPO_ROOT}/${f}" || -L "${REPO_ROOT}/${f}" ]] || continue
        d="${f}"
        while [[ "${d}" == */* ]]; do
            d="${d%/*}"
            printf '%s\0' "${d}"
        done
        printf '%s\0' "${f}"
    done | LC_ALL=C sort -z -u > "${list}"
    # check-attr -z prints "<path> NUL export-ignore NUL <value> NUL" per path.
    while IFS= read -r -d '' f && IFS= read -r -d '' _ && IFS= read -r -d '' value; do
        if [[ "${value}" == set ]]; then ignored["${f}"]=1; fi
    done < <(cd "${REPO_ROOT}" && git check-attr -z --stdin export-ignore < "${list}")
    if [[ ${#ignored[@]} -gt 0 ]]; then
        while IFS= read -r -d '' f; do
            d="${f}"
            while [[ -z "${ignored["${d}"]:-}" && "${d}" == */* ]]; do d="${d%/*}"; done
            [[ -n "${ignored["${d}"]:-}" ]] || printf '%s\0' "${f}"
        done < "${list}" > "${list}.kept"
        mv -f "${list}.kept" "${list}"
    fi
    if [[ ! -s "${list}" ]] || ! tar -C "${REPO_ROOT}" --null --no-recursion -T "${list}" \
            --transform 'flags=r;s,^,tree/,' --owner=0 --group=0 --numeric-owner --mode='a+rX,ug+w,o-w' \
            -czf "${file}"; then
        rm -f "${list}"
        harness_error "could not archive the working tree of ${REPO_ROOT} (is it a git checkout?)"
    fi
    rm -f "${list}"
    TREE_LABEL="working tree on $(git -C "${REPO_ROOT}" rev-parse --short HEAD), $(git -C "${REPO_ROOT}" status --porcelain | wc -l) changed paths"
}

# prometheus_image <tree tarball>: the image that the tree's compose/head.yml
# pins for the prometheus service. run.sh runs its promtool on the configs
# that the installer rendered. The file is read whole first: an awk that
# exits early would end a pipe from tar with SIGPIPE.
prometheus_image() {
    local head
    head="$(tar -xzf "$1" -O tree/compose/head.yml 2>/dev/null)" || return 0
    awk '
        $0 == "  prometheus:" { found = 1; next }
        found && /^([^ #]|  [^ #])/ { exit }
        found && $1 == "image:" { gsub(/["\047]/, "", $2); print $2; exit }' <<<"${head}"
}

# pulled_image <image> [<image>]: prints the first of the images that is
# present, after pulling one when none is. Two images are one image, by its
# digest, in the repositories of two registries. A registry can refuse an
# anonymous pull, and go on refusing for longer than a run can wait, so a
# pull that fails goes on to the next registry at once. Every registry is
# tried three times.
pulled_image() {
    local image try
    for image in "$@"; do
        if docker image inspect "${image}" >/dev/null 2>&1; then
            echo "${image}"
            return 0
        fi
    done
    for try in 1 2 3; do
        for image in "$@"; do
            if docker pull -q "${image}" >&2; then
                echo "${image}"
                return 0
            fi
        done
        [[ "${try}" == 3 ]] || sleep 20
    done
    harness_error "could not pull $1${2:+, or $2}"
}

# ensure_image <image>: pulls the image unless it is present, in three
# tries. Prints nothing but an error.
ensure_image() {
    pulled_image "$1" >/dev/null
}

# prepared_image <os> <base|head>: the tag of the prepared image. It names
# what the image is built from, so a change to the operating system's image
# in the file images, to the Dockerfile or to prepare.sh gives a new tag. The
# registry that served the image is not part of it.
prepared_image() {
    local os="$1" flavor="$2" image hash
    image="$(os_image "${os}")" || exit 2
    hash="$( { echo "${os} ${image}"; cat "${HARNESS_DIR}/Dockerfile" "${HARNESS_DIR}/prepare.sh"; } | sha256sum | cut -c 1-12)"
    echo "monitoring-installer-test:${os}-${flavor}-${hash}"
}

# ensure_prepared_image <os> <base|head>: builds the prepared image unless
# its tag is present, and prints the tag on stdout. It pulls the operating
# system's image first, from its second registry when the first refuses
# (pulled_image), and builds from the one that the pull left, so that the
# build needs nothing from a registry that refused. The build installs
# packages, so it needs the network, and it is tried three times.
ensure_prepared_image() {
    local os="$1" flavor="$2" image second tag log try
    case "${flavor}" in
        base|head) ;;
        *) harness_error "unknown image flavor '${flavor}': base or head" ;;
    esac
    image="$(os_image "${os}")" || exit 2
    tag="$(prepared_image "${os}" "${flavor}")" || exit 2
    if ! docker image inspect "${tag}" >/dev/null 2>&1; then
        second="$(os_image_second "${os}")" || exit 2
        image="$(pulled_image "${image}" ${second:+"${second}"})" || exit 2
        log="$(mktemp)"
        for try in 1 2 3; do
            if docker build --build-arg "BASE=${image}" --target "${flavor}" --label monitoring-installer-test=1 \
                    -t "${tag}" -f "${HARNESS_DIR}/Dockerfile" "${HARNESS_DIR}" > "${log}" 2>&1; then
                break
            fi
            if [[ "${try}" == 3 ]]; then
                tail -n 40 "${log}" >&2
                rm -f "${log}"
                harness_error "could not build ${tag} from ${image}"
            fi
            sleep 20
        done
        rm -f "${log}"
    fi
    echo "${tag}"
}
