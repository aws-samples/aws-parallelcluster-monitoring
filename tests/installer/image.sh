#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Builds the prepared image of an operating system unless it is present,
# and prints its tag, and nothing else, on stdout.
#
# Usage: tests/installer/image.sh <os> <base|head>
#   os    a name in the file images, for example al2
#   base  the operating system's image with the tools that its EC2 images
#         have (prepare.sh)
#   head  base plus jq and bc
#
# CI runs the unit tests in "image.sh al2 head", which has bash 4.2,
# gawk 4.0, Python 3.7 and jq.
#
# Exit status: 0, or 2 on a setup error.
#
set -euo pipefail

# shellcheck source=tests/installer/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 2 ]] || { echo "usage: image.sh <os> <base|head>" >&2; exit 2; }
require_host
ensure_prepared_image "$1" "$2"
