#!/bin/bash
: "${COMPOSE_PLUGIN_VERSION:?}"  # from installer/common.sh, which installer/install.sh sources first
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
# Amazon Linux 2023 package installation.
set -euo pipefail

log "Installing docker on Amazon Linux 2023"

# AL2023 ships curl-minimal by default; requesting the full `curl` package
# triggers a conflict. Use --allowerasing so dnf replaces curl-minimal.
dnf -y install --allowerasing docker jq tar gzip

# AL2023 does not ship docker-compose-plugin in its default repos yet.
# Install the plugin binary (idempotent: skips the download if the pinned
# version is already present, e.g. baked into a custom AMI).
install_compose_plugin_binary

systemctl enable docker
systemctl start docker
