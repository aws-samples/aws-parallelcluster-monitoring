#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# The prepared image of an operating system: its container image (the file
# images) with the tools that the EC2 images have and the installer expects
# (prepare.sh). lib.sh builds it, once per operating system:
#   docker build --build-arg BASE=<image> --target base|head ...
ARG BASE
FROM ${BASE} AS base
COPY prepare.sh /usr/local/libexec/monitoring-installer-test/prepare.sh
RUN bash /usr/local/libexec/monitoring-installer-test/prepare.sh base
FROM base AS head
RUN bash /usr/local/libexec/monitoring-installer-test/prepare.sh head
