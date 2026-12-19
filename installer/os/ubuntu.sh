#!/bin/bash
: "${OS_VERSION_ID:?}" "${PLATFORM_USER:?}"  # from detect_os (installer/common.sh) and installer/platform/
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
# Ubuntu 22.04, 24.04 and 26.04 LTS: Docker CE and the Compose plugin from
# Docker's apt repository.
set -euo pipefail

log "Installing docker on Ubuntu ${OS_VERSION_ID}"
export DEBIAN_FRONTEND=noninteractive

# apt_get (installer/common.sh) waits for the apt and dpkg locks instead of
# failing: on a node booted from an AMI more than a day old,
# apt-daily-upgrade.timer (Persistent) starts unattended-upgrades in the
# first minutes after boot, while this script runs.
apt_get update
apt_get install -y ca-certificates curl gnupg jq bc

install -m 0755 -d /etc/apt/keyrings
download https://download.docker.com/linux/ubuntu/gpg /etc/apt/keyrings/docker.asc \
    || die "Could not download Docker's GPG key from https://download.docker.com/linux/ubuntu/gpg: ${DOWNLOAD_ERROR}"
chmod a+r /etc/apt/keyrings/docker.asc

# shellcheck disable=SC1091
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list

apt_get update
apt_get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

systemctl enable docker
systemctl start docker
usermod -a -G docker "${PLATFORM_USER}"
