#!/usr/bin/env bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# What a node boot with "latest" depends on at GitHub, checked with
# post-install.sh's own functions: resolve_latest reads the release tag
# from the redirect of https://github.com/<repo>/releases/latest, and
# fetch_tarball downloads that tag's tarball, through download. The
# installer harness (tests/installer) stubs GitHub. This check asks GitHub
# itself: the redirect names a release tag, the tag's tarball is at the URL
# that post-install.sh builds, and it extracts with one top directory, as
# post-install.sh extracts it.
#
# Usage: .github/ci/check-release-download.sh   (from the repository root)
# Needs curl, tar and the network.
set -euo pipefail

TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

fail() {
    echo "ERROR $*" >&2
    exit 1
}

# The definition of a function of post-install.sh: from its "name() {" line
# to the "}" line that closes it.
function_of() {
    sed -n "/^$1() {\$/,/^}\$/p" post-install.sh | grep . || fail "post-install.sh has no function $1"
}

definitions="$(function_of resolve_latest)" || exit 1
eval "${definitions}"
definitions="$(function_of download)" || exit 1
eval "${definitions}"
definitions="$(function_of fetch_tarball)" || exit 1
eval "${definitions}"

# The variables that the functions read.
REPO_SLUG="$(sed -n '/^REPO_SLUG=/{s///p;q;}' post-install.sh)"
[[ -n "${REPO_SLUG}" ]] || fail "post-install.sh has no default REPO_SLUG"
REF="$(resolve_latest)" || fail "post-install.sh's resolve_latest could not read the latest release of ${REPO_SLUG}"
echo "latest release of ${REPO_SLUG}: ${REF}"
[[ "${REF}" =~ ^v[0-9]+(\.[0-9]+)*$ ]] || fail "'${REF}' doesn't look like a release tag"

TARBALL="${TMP}/tree.tar.gz"
fetched="$(fetch_tarball)" || fail "post-install.sh's fetch_tarball could not download ${REF}"
echo "${fetched}"
[[ "${fetched}" == "fetched tag: "* ]] || fail "${REF} was not downloaded as a tag"

# As post-install.sh extracts it.
mkdir "${TMP}/tree"
tar xzf "${TARBALL}" -C "${TMP}/tree" --strip-components 1
for f in post-install.sh installer/install.sh installer/common.sh compose/head.yml; do
    [[ -s "${TMP}/tree/${f}" ]] || fail "the ${REF} tarball has no ${f}"
done
echo "the ${REF} tarball extracts as post-install.sh expects: $(find "${TMP}/tree" -type f | wc -l) files"
