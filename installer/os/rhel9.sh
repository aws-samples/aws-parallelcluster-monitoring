#!/bin/bash
: "${OS_ID:?}" "${OS_VERSION_ID:?}"  # from detect_os (installer/common.sh)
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
# crypto engine" when gnupg2 isn't fully configured (issue #41). The key is
# downloaded first, with the retries of download (common.sh), into a
# directory that only root can write, and rpm imports the file. When the
# download or the import fails, the install stops, as on Enterprise Linux
# 10 (rhel10.sh). Up to v3.4.4 this script then turned gpgcheck off for
# Docker's repository, so dnf installed Docker's packages, which run as
# root, without checking their signatures.
docker_key_dir="$(mktemp -d)"
if ! download https://download.docker.com/linux/centos/gpg "${docker_key_dir}/docker.gpg"; then
    rm -rf "${docker_key_dir}"
    die "Could not download Docker's GPG key from https://download.docker.com/linux/centos/gpg: ${DOWNLOAD_ERROR}"
fi
if ! rpm --import "${docker_key_dir}/docker.gpg"; then
    rm -rf "${docker_key_dir}"
    die "Could not import the key of Docker's repository; the install stops instead of installing Docker without signature checks"
fi
rm -rf "${docker_key_dir}"

# Not curl: the node has curl or curl-minimal, and the package curl
# conflicts with curl-minimal.
dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin \
               jq tar

systemctl enable docker
systemctl start docker
