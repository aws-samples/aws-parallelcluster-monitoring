#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Runs in "docker build" (Dockerfile): installs in the operating system's
# container image what an installer run needs before it starts, so that a
# run needs no package repository.
#   base  what the EC2 images have and the installer expects: openssl, tar,
#         gzip, awk, the user tools, find, cmp, python3 and hostname
#   head  base plus jq, which the OS bootstrap installs on head and login
#         nodes, for the runs that skip that bootstrap
# It writes the flavor to PREPARED, which inside.sh reads.
set -euo pipefail
flavor="${1:?usage: prepare.sh base|head}"
PREPARED=/usr/local/libexec/monitoring-installer-test/prepared
# shellcheck disable=SC1091
. /etc/os-release
extra=""
[[ "${flavor}" == head ]] && extra="jq"
case "${ID}:${VERSION_ID}" in
    amzn:2)
        # shellcheck disable=SC2086  # extra is a list of package names
        yum -y -q install openssl tar gzip gawk shadow-utils findutils diffutils python3 hostname ${extra}
        yum clean all ;;
    amzn:*|rhel:*|rocky:*)
        # shellcheck disable=SC2086  # extra is a list of package names
        dnf -y -q install openssl tar gzip gawk shadow-utils findutils diffutils python3 ${extra}
        dnf -y -q install hostname || true
        # The Enterprise Linux 9 container images have curl-minimal, where
        # the EC2 images have curl. The harness covers both kinds of node:
        # the Rocky Linux image gets curl, and Red Hat's keeps curl-minimal,
        # as Amazon Linux 2023 does. The package curl conflicts with
        # curl-minimal, so an OS script that asks for curl fails there, as
        # installer/os/rhel9.sh did while its package list named curl.
        if [[ "${ID}" == rocky ]] && rpm -q curl-minimal >/dev/null 2>&1; then
            dnf -y -q install --allowerasing curl
        fi
        dnf clean all ;;
    ubuntu:*)
        # Ubuntu keeps its own awk (mawk), as its EC2 images do.
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -qq
        # shellcheck disable=SC2086  # extra is a list of package names
        apt-get install -y -qq ca-certificates curl openssl tar gzip hostname python3 ${extra} ;;
    *)
        echo "unsupported test image: ${ID} ${VERSION_ID}" >&2
        exit 1 ;;
esac
echo "${flavor}" > "${PREPARED}"
