#!/bin/bash
# shellcheck disable=SC2154  # PLATFORM_USER from installer/platform/platform.sh
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
# RHEL 9 / Rocky 9 / Alma 9 / CentOS Stream 9.
set -euo pipefail

log "Installing docker on ${OS_ID} ${OS_VERSION_ID}"
# RHEL 9 uses the upstream docker-ce repo; podman-docker is NOT a drop-in
# replacement for what we need (compose plugin, custom runtimes for GPU).
dnf -y install dnf-plugins-core

dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo

# Import Docker's GPG key via rpm --import before dnf verifies packages.
# This bypasses GPGME, which can fail on some RHEL 9 AMIs with "Invalid
# crypto engine" when gnupg2 isn't fully configured (issue #41). The import
# downloads the key, so it is tried three times, 5 s apart. When it still
# fails, the install stops, as on Enterprise Linux 10 (rhel10.sh). Up to
# v3.4.4 this script then turned gpgcheck off for Docker's repository, so
# dnf installed Docker's packages, which run as root, without checking
# their signatures.
import_docker_repository_key() {
    local attempt
    for attempt in 1 2 3; do
        if rpm --import https://download.docker.com/linux/centos/gpg; then
            return 0
        fi
        if [[ "${attempt}" -lt 3 ]]; then
            sleep 5
        fi
    done
    return 1
}
import_docker_repository_key \
    || die "Could not import the key of Docker's repository; the install stops instead of installing Docker without signature checks"

dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin \
               jq bc curl tar

systemctl enable docker
systemctl start docker
usermod -a -G docker "${PLATFORM_USER}"
