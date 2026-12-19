#!/bin/bash
: "${OS_ID:?}" "${OS_VERSION_ID:?}"  # from detect_os (installer/common.sh)
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
# RHEL 10 / Rocky 10 / Alma 10 / CentOS Stream 10.
set -euo pipefail

log "Installing docker on ${OS_ID} ${OS_VERSION_ID}"
# Same upstream docker-ce repo as RHEL 9 (download.docker.com has el10
# builds); podman-docker is NOT a drop-in replacement for what we need
# (compose plugin, custom runtimes for GPU).
dnf -y install dnf-plugins-core

dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo

# Import Docker's GPG key before dnf verifies packages, as rhel9.sh does.
# Unlike rhel9.sh there is no fallback that turns gpgcheck off: that works
# around a GPGME failure on some RHEL 9 AMIs (issue #41), and EL10's rpm
# verifies signatures with rpm-sequoia. A failed import fails the install.
# The key is downloaded first, with the retries of download (common.sh),
# into a directory that only root can write, and rpm imports the file.
docker_key_dir="$(mktemp -d)"
if ! download https://download.docker.com/linux/centos/gpg "${docker_key_dir}/docker.gpg"; then
    rm -rf "${docker_key_dir}"
    die "Could not download Docker's GPG key from https://download.docker.com/linux/centos/gpg: ${DOWNLOAD_ERROR}"
fi
rpm --import "${docker_key_dir}/docker.gpg"
rm -rf "${docker_key_dir}"

# Docker's iptables rules need netfilter modules (xt_conntrack, xt_addrtype,
# nft_compat, br_netfilter, ...) that EL10 ships in kernel-modules-extra.
# iptables-nft, a docker-ce dependency, only recommends that package, so dnf
# picks the newest build in the repositories. When that build belongs to a
# newer kernel than the running one, dnf also installs that kernel, the
# running kernel still lacks the modules, and dockerd fails to start until a
# reboot. Install the build that matches the running kernel first.
if ! modinfo xt_conntrack >/dev/null 2>&1; then
    dnf -y install "kernel-modules-extra-$(uname -r)"
fi

# Not curl: the node has curl or curl-minimal, and the package curl
# conflicts with curl-minimal.
dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin \
               jq tar

systemctl enable docker
systemctl start docker
