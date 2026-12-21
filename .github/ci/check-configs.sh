#!/usr/bin/env bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Static checks of the configuration files that installer/install.sh
# deploys, run with the images that compose/head.yml pins:
#
#   prometheus   promtool check config on prometheus.yml and
#                prometheus-pcs.yml, each rendered as install.sh renders it,
#                with and without the RES snippet, on prometheus.yml with
#                the native Slurm scrape jobs, and on both with the
#                Pushgateway's scrape job; promtool check rules on
#                prometheus/rules/; promtool test rules on every rule unit
#                test file; promtool check rules on the dashboards' queries
#   compose      docker compose config on the rendered compose files, with
#                and without the Pushgateway's profile, and the head node's
#                listen addresses, Grafana's Unix socket, its outbound
#                connections, apps and session cookie, Prometheus's
#                configuration mount and memory limit, credential-group
#                grants, how the containers that call AWS get credentials
#                and the saved proxy, log rotation, the image pins, which
#                services share the host's PID namespace, and the image and
#                the counters file of dcgm-exporter with and without the
#                installer's two options for GPU nodes
#   nginx        nginx -T on nginx/conf.d, without and with the
#                Pushgateway's route, and check-nginx-proxy.py on its
#                output: nginx listens on ports 80 and 443 of the node's
#                IPv4 and IPv6 addresses, port 443 with TLS, and on nothing
#                else, and every proxy_pass target is the listen address or
#                the Unix socket of a service in the matching rendering of
#                compose/head.yml
#   cloudwatch   cloudwatch-exporter --check-config on the rendered config
#
# Usage: .github/ci/check-configs.sh CHECK...   (from the repository root)
# Needs docker. The compose and nginx checks run $COMPOSE (default: docker
# compose).
set -euo pipefail

TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT
# Values for the install-time placeholders.
REGION=us-east-1
PC_CLUSTER_NAME=ci-pc
PCS_CLUSTER_ID=pcs_ci00000001
# The login node's compute node group (install.sh writes 'none' without one).
PCS_LOGIN_NODE_GROUP_ID=pcs_ci00000002
SLURMCTLD_IP=10.0.0.10
LOGIN_INSTANCE_ID=i-0123456789abcdef0
RES_ENVIRONMENT_NAME=ci-res
MONITORING_HOME=/opt/aws-parallelcluster-monitoring
CREDS_GID=990
# The size cap on Prometheus data, as install.sh computes it for a 50 GiB
# disk (a quarter, in MiB).
PROMETHEUS_RETENTION_SIZE=12800MB
# The memory limit of the prometheus container, as install.sh computes it
# for a node with 8 GiB (half of its MemTotal, in MiB).
PROMETHEUS_MEMORY_LIMIT=3910m
# A dcgm-exporter image that post-install.sh --dcgm-exporter-image names.
DCGM_IMAGE_OPTION=registry.example.com/monitoring/dcgm-exporter:4.7.0-4.9.0
# install.sh finds the size line by this anchor comment, which stays in the
# rendered prometheus.yml so that the next run can set the cap again.
RETENTION_LINE_RE='^( *size: )[^ ]+( +# __PROMETHEUS_RETENTION_SIZE__)$'

fail() {
    echo "ERROR $*" >&2
    exit 1
}

# The image that compose/head.yml pins for a service, pulled unless it's
# present. A registry can refuse an anonymous pull for a while, so the pull
# is tried three times.
image_of() {
    local image try
    image="$(awk -v svc="  $1:" '
        $0 == svc { found = 1; next }
        found && /^([^ #]|  [^ #])/ { exit }
        found && $1 == "image:" { gsub(/["\047]/, "", $2); print $2; exit }' compose/head.yml)"
    [[ -n "${image}" ]] || fail "no image for service $1 in compose/head.yml"
    if ! docker image inspect "${image}" >/dev/null 2>&1; then
        for try in 1 2 3; do
            docker pull -q "${image}" >&2 && break
            [[ "${try}" == 3 ]] && fail "could not pull ${image}"
            sleep 20
        done
    fi
    echo "${image}"
}

# Every placeholder must be rendered. The anchor comment of the Prometheus
# size line is not a placeholder (see RETENTION_LINE_RE).
no_placeholders() {
    local f
    for f in "$@"; do
        if sed -E "s/${RETENTION_LINE_RE}/\1/" "${f}" | grep -n -E '__[A-Z][A-Z0-9_]*__'; then
            fail "a placeholder is left in the rendered file ${f}, on the line above"
        fi
    done
}

check_prometheus() {
    local image platform res f n out rc
    local -a promtool tests
    image="$(image_of prometheus)"
    echo "== promtool from ${image}"
    # The configs load their rule files from /etc/prometheus/rules:
    # compose/head.yml mounts the prometheus directory at /etc/prometheus.
    promtool=(docker run --rm --network none --user "$(id -u):$(id -g)"
              -v "${PWD}:/repo:ro" -v "${TMP}:/tmp/ci:ro"
              -v "${PWD}/prometheus/rules:/etc/prometheus/rules:ro"
              -w /repo --entrypoint promtool "${image}")
    "${promtool[@]}" --version

    # The order of install.sh: platform placeholders, then the RES snippet,
    # then the region, then the size cap.
    for platform in pc pcs; do
        for res in "" -res; do
            f="${TMP}/${platform}${res}.yml"
            if [[ "${platform}" == pc ]]; then
                sed "s|__PC_CLUSTER_NAME__|${PC_CLUSTER_NAME}|g" prometheus/prometheus.yml > "${f}"
            else
                sed -e "s|__SLURMCTLD_IP__|${SLURMCTLD_IP}|g" -e "s|__PCS_CLUSTER_ID__|${PCS_CLUSTER_ID}|g" \
                    -e "s|__PCS_LOGIN_NODE_GROUP_ID__|${PCS_LOGIN_NODE_GROUP_ID}|g" \
                    -e "s|__LOGIN_INSTANCE_ID__|${LOGIN_INSTANCE_ID}|g" prometheus/prometheus-pcs.yml > "${f}"
            fi
            if [[ -n "${res}" ]]; then
                sed "s|__RES_ENVIRONMENT_NAME__|${RES_ENVIRONMENT_NAME}|g" prometheus/prometheus-res.yml >> "${f}"
            fi
            sed -i "s/__AWS_REGION__/${REGION}/g" "${f}"
            grep -q -E "${RETENTION_LINE_RE}" "${f}" \
                || fail "${platform}${res}: no size line with the # __PROMETHEUS_RETENTION_SIZE__ anchor, so install.sh would set no size cap"
            sed -i -E "s/${RETENTION_LINE_RE}/\1${PROMETHEUS_RETENTION_SIZE}\2/" "${f}"
            no_placeholders "${f}"
            # The Pushgateway is off by default, and nothing of the stack
            # then listens on its port, where any local account could.
            if grep -q -E "job_name: *'?pushgateway|127\.0\.0\.1:9091" <<<"$(grep -v '^ *#' "${f}")"; then
                fail "${platform}${res}: the default rendering scrapes the Pushgateway, which is off by default"
            fi
            echo "== promtool check config: ${platform}${res:+ with the RES snippet}"
            "${promtool[@]}" check config "/tmp/ci/${f##*/}"
        done
    done

    # With post-install.sh --pushgateway=on, install.sh puts the job of
    # prometheus/scrape-pushgateway.yml in the pushgateway block
    # (set_pushgateway, through set_scrape_block).
    for platform in pc pcs; do
        f="${TMP}/${platform}-pushgateway.yml"
        cp "${TMP}/${platform}-res.yml" "${f}"
        ( . installer/common.sh && set_scrape_block "${f}" pushgateway prometheus/scrape-pushgateway.yml ) \
            || fail "${platform}-pushgateway: set_scrape_block found no pushgateway block in the rendered prometheus.yml"
        grep -q "job_name: 'pushgateway'" "${f}" \
            || fail "${platform}-pushgateway: the rendered file has no pushgateway scrape job"
        no_placeholders "${f}"
        echo "== promtool check config: ${platform} with the Pushgateway's scrape job and the RES snippet"
        "${promtool[@]}" check config "/tmp/ci/${f##*/}"
    done

    # ParallelCluster with slurmctld's native metrics: install.sh replaces
    # the Slurm scrape jobs of prometheus.yml with those of
    # prometheus/scrape-slurm-native.yml (set_slurm_scrape_jobs).
    f="${TMP}/pc-native.yml"
    cp "${TMP}/pc-res.yml" "${f}"
    ( . installer/common.sh && set_slurm_scrape_jobs "${f}" prometheus/scrape-slurm-native.yml ) \
        || fail "pc-native: set_slurm_scrape_jobs found no slurm_metrics block in the rendered prometheus.yml"
    grep -q "job_name: 'slurm_openmetrics_jobs_users_accts'" "${f}" \
        || fail "pc-native: the rendered file has no native Slurm scrape jobs"
    no_placeholders "${f}"
    echo "== promtool check config: pc with the native Slurm scrape jobs and the RES snippet"
    "${promtool[@]}" check config "/tmp/ci/${f##*/}"

    echo "== promtool check rules prometheus/rules/*.yml"
    "${promtool[@]}" check rules prometheus/rules/*.yml

    mapfile -t tests < <(git grep -l -E '^tests:' -- '*.yml' '*.yaml')
    [[ ${#tests[@]} -gt 0 ]] || fail "no rule unit test files found"
    echo "== promtool test rules ${tests[*]}"
    "${promtool[@]}" test rules "${tests[@]}"

    echo "== promtool check rules on the dashboards' queries"
    n="$(python3 .github/ci/dashboard-promql.py "${TMP}/dashboards.yml")"
    rc=0
    out="$("${promtool[@]}" check rules /tmp/ci/dashboards.yml 2>&1)" || rc=$?
    printf '%s\n' "${out}"
    if [[ "${rc}" != 0 ]]; then
        # Show the dashboard and panel of each rejected query.
        grep -o -E 'dashboard:[0-9]+' <<<"${out}" | sort -u | while read -r rule; do
            grep -B 1 -A 1 -F "record: \"${rule}\"" "${TMP}/dashboards.yml"
        done
        fail "promtool rejected a dashboard query"
    fi
    grep -q -F "SUCCESS: ${n} rules found" <<<"${out}" || fail "expected ${n} dashboard queries in promtool's output"
}

# render_compose NAME [OUT [PROFILES]]: render compose/NAME.yml as install.sh
# does, to ${TMP}/NAME.yml, and write what docker compose config makes of it
# to ${TMP}/OUT.json (default: NAME.json), with COMPOSE_PROFILES set to
# PROFILES (default: none), as install.sh exports it.
render_compose() {
    local out="${2:-$1}" profiles="${3:-}"
    local -a compose
    read -r -a compose <<<"${COMPOSE:-docker compose}"
    sed -e "s|__MONITORING_HOME__|${MONITORING_HOME}|g" -e "s|__CREDS_GID__|${CREDS_GID}|g" \
        -e "s|__PROMETHEUS_MEMORY_LIMIT__|${PROMETHEUS_MEMORY_LIMIT}|g" \
        "compose/$1.yml" > "${TMP}/$1.yml"
    no_placeholders "${TMP}/$1.yml"
    echo "== docker compose config: compose/$1.yml${profiles:+ with COMPOSE_PROFILES=${profiles}}"
    # install.sh exports DCGM_EXPORTER_IMAGE, empty unless the node was
    # given an image, and DCGM_COUNTERS_FILE (dcgm_exporter_settings in
    # installer/common.sh): here, a node without either option.
    # head.yml's env_file exists only on the node, so environment files
    # aren't read.
    COMPOSE_PROFILES="${profiles}" DCGM_EXPORTER_IMAGE="" DCGM_COUNTERS_FILE=counters.csv \
        "${compose[@]}" -f "${TMP}/$1.yml" -p ci config \
        --no-env-resolution --format json > "${TMP}/${out}.json"
}

check_compose() {
    local f
    local -a compose
    read -r -a compose <<<"${COMPOSE:-docker compose}"
    "${compose[@]}" version
    for f in head compute compute.gpu; do
        render_compose "${f}"
    done
    # The head node with the Pushgateway on (post-install.sh --pushgateway=on).
    render_compose head head-pushgateway pushgateway
    # compose/compute.gpu.yml twice more: without the two variables, as the
    # AMI build runs Compose, and for a node whose install got
    # --dcgm-exporter-image and --no-gpu-profiling.
    env -u DCGM_EXPORTER_IMAGE -u DCGM_COUNTERS_FILE "${compose[@]}" -f "${TMP}/compute.gpu.yml" -p ci config \
        --no-env-resolution --format json > "${TMP}/compute.gpu-unset.json"
    DCGM_EXPORTER_IMAGE="${DCGM_IMAGE_OPTION}" DCGM_COUNTERS_FILE=counters-no-profiling.csv \
        "${compose[@]}" -f "${TMP}/compute.gpu.yml" -p ci config \
        --no-env-resolution --format json > "${TMP}/compute.gpu-options.json"
    expect() { # expect FILE DESCRIPTION JQ-FILTER: the filter must print true
        if [[ "$(jq -r "$3" "${TMP}/$1.json")" == true ]]; then
            echo "ok   $1: $2"
        else
            fail "$1: $2"
        fi
    }
    echo "== head node: listen addresses, the credentials group and AWS credentials"
    expect head "prometheus listens on 127.0.0.1:9090" \
        '.services.prometheus.command | index("--web.listen-address=127.0.0.1:9090") != null'
    expect head "prometheus answers no cross-origin request (an empty --web.cors.origin)" \
        '.services.prometheus.command | index("--web.cors.origin=") != null'
    # Off by default: without its profile, Compose has no such service.
    expect head "the Pushgateway is not a service unless its profile is active" \
        '.services | has("pushgateway") | not'
    expect head-pushgateway "the Pushgateway is a service with the profile pushgateway, and no other service has a profile" \
        '[.services | to_entries[] | select(.value.profiles != null) | {key, profiles: .value.profiles}]
         == [{"key":"pushgateway","profiles":["pushgateway"]}]'
    expect head-pushgateway "pushgateway listens on 127.0.0.1:9091" \
        '.services.pushgateway.command | index("--web.listen-address=127.0.0.1:9091") != null'
    # No user: the image's, uid 472, owns the socket's directory.
    expect head "grafana serves HTTP only on its Unix socket and publishes no port" \
        '.services.grafana | .environment.GF_SERVER_PROTOCOL == "socket"
         and .environment.GF_SERVER_SOCKET == "/run/aws-parallelcluster-monitoring/grafana/grafana.sock"
         and (.environment | has("GF_SERVER_HTTP_ADDR") or has("GF_SERVER_HTTP_PORT") | not)
         and .ports == null and .user == null'
    # docker compose config writes each $ of compose/head.yml's entrypoint
    # as $$, as the file does. Docker gets a single $.
    # shellcheck disable=SC2016  # the $ are the entrypoint's, for jq to compare
    expect head "grafana removes a stale socket, then starts as its image does" \
        '.services.grafana.entrypoint == ["/bin/sh","-c","rm -f \"$${GF_SERVER_SOCKET:?}\" && exec /run.sh \"$$@\"","grafana-entrypoint"]'
    # Unless these settings say otherwise, Grafana reports its usage to
    # stats.grafana.org, asks grafana.com for newer versions every 10
    # minutes, and downloads five app plugins at whatever version is
    # current. nginx serves Grafana over HTTPS only, so its session cookie
    # is Secure.
    expect head "grafana sends no usage report" \
        '.services.grafana.environment.GF_ANALYTICS_REPORTING_ENABLED == "false"'
    expect head "grafana checks for no newer Grafana version" \
        '.services.grafana.environment.GF_ANALYTICS_CHECK_FOR_UPDATES == "false"'
    expect head "grafana checks for no newer plugin version" \
        '.services.grafana.environment.GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES == "false"'
    expect head "grafana doesn't update the plugins that its image bundles" \
        '.services.grafana.environment.GF_PLUGINS_PREINSTALL_AUTO_UPDATE == "false"'
    expect head "grafana preinstalls one app, Metrics Drilldown, at a fixed version" \
        '.services.grafana.environment.GF_PLUGINS_PREINSTALL | test("^grafana-metricsdrilldown-app@[0-9]+\\.[0-9]+\\.[0-9]+$")'
    expect head "grafana loads none of the four other apps" \
        '.services.grafana.environment.GF_PLUGINS_DISABLE_PLUGINS == "grafana-advisor-app,grafana-exploretraces-app,grafana-lokiexplore-app,grafana-pyroscope-app"'
    expect head "grafana's session cookie is Secure" \
        '.services.grafana.environment.GF_SECURITY_COOKIE_SECURE == "true"'
    # A directory, not prometheus.yml alone: the installer's reload must see
    # the files that tar and sed -i replace.
    expect head "prometheus reads the install tree's prometheus directory, read-only" \
        '[.services.prometheus.volumes[] | select(.target | startswith("/etc/prometheus")) | {source, target, read_only}]
         == [{"source":"/opt/aws-parallelcluster-monitoring/prometheus","target":"/etc/prometheus","read_only":true}]'
    # Without a limit Prometheus can take all of the node's memory, and the
    # kernel then chooses what to stop. Compose gives the limit in bytes.
    # install.sh sets it on the one mem_limit line of the file, so no other
    # service has one.
    expect head "the prometheus service, and only it, has a memory limit: ${PROMETHEUS_MEMORY_LIMIT%m} MiB" \
        "[.services | to_entries[] | select(.value.mem_limit != null) | {(.key): .value.mem_limit}]
         == [{\"prometheus\": \"$((${PROMETHEUS_MEMORY_LIMIT%m} * 1048576))\"}]"
    expect head "cloudwatch-exporter is published on 127.0.0.1:9106 only, off the host network" \
        '(.services["cloudwatch-exporter"].ports | map({host_ip, target, published})) == [{"host_ip":"127.0.0.1","target":9106,"published":"9106"}] and .services["cloudwatch-exporter"].network_mode == null'
    # A directory, not config.yml alone: the container must see the file that
    # the installer's tar and sed -i replace. The exporter reads the file
    # when it starts, so a release that changes config.yml alone must also
    # restart the container: the installer doesn't.
    expect head "cloudwatch-exporter reads the install tree's cloudwatch-exporter directory, read-only" \
        '[.services["cloudwatch-exporter"].volumes[] | select(.target | startswith("/config")) | {source, target, read_only}]
         == [{"source":"/opt/aws-parallelcluster-monitoring/cloudwatch-exporter","target":"/config","read_only":true}]'
    # /run/grafana-secrets is root:472, 0750: the image's user, uid 472 with
    # the primary group 0, reads it through this group.
    expect head "grafana, and no other service, gets the group of its secrets directory (472)" \
        "[.services | to_entries[] | select((.value.group_add // []) | index(\"472\") != null) | .key] == [\"grafana\"]
         and (.services.grafana.group_add | sort) == ([\"472\",\"${CREDS_GID}\"] | sort)"
    for f in head head-pushgateway; do
        expect "${f}" "only cloudwatch-exporter, grafana and prometheus get the credentials group" \
            "[.services | to_entries[] | select((.value.group_add // []) | index(\"${CREDS_GID}\") != null) | .key] | sort == [\"cloudwatch-exporter\",\"grafana\",\"prometheus\"]"
    done
    # credential_process re-reads the credentials when they expire, so a new
    # key needs no restart (refresh-ec2-credentials.sh restarts nothing).
    expect head "cloudwatch-exporter, grafana and prometheus read AWS credentials only through credential_process" \
        '([.services | to_entries[] | select((.value.environment // {}).AWS_CONFIG_FILE != null) | .key] | sort == ["cloudwatch-exporter","grafana","prometheus"])
         and ([.services["cloudwatch-exporter","grafana","prometheus"]
               | .environment.AWS_CONFIG_FILE == "/etc/aws-parallelcluster-monitoring/aws/config"
                 and .environment.AWS_SHARED_CREDENTIALS_FILE == "/nonexistent"
                 and ((.volumes // []) | any(.type == "bind" and .source == "/etc/aws-parallelcluster-monitoring/aws"
                                             and .target == "/etc/aws-parallelcluster-monitoring/aws" and .read_only == true))]
              | all)'
    # The proxy that the installer saved, for a cluster whose only way out
    # is one (monitoring_proxy in installer/common.sh): the three services
    # that call AWS get it, as an env_file. No other service does: each of
    # them talks to the node itself.
    expect head "the services that get the credentials group, and only they, get the saved proxy as an env_file" \
        "([.services | to_entries[] | select((.value.group_add // []) | index(\"${CREDS_GID}\") != null) | .key] | sort) as \$aws
         | (\$aws | length) == 3
           and ([.services | to_entries[]
                 | select((.value.env_file // []) | map(.path) | index(\"/etc/aws-parallelcluster-monitoring/proxy.env\") != null)
                 | .key] | sort) == \$aws"
    for f in head head-pushgateway; do
        expect "${f}" "no service reads the static credentials file or takes keys from its environment" \
            '[.services[] | (.environment // {}) | to_entries[]
              | select(.value == "/run/prometheus-ec2-creds/credentials"
                       or (.key | test("^AWS_(ACCESS_KEY_ID|SECRET_ACCESS_KEY|SESSION_TOKEN)$")))] == []'
    done
    expect compute.gpu "the default dcgm-exporter image is pinned by digest" \
        '.services["dcgm-exporter"].image | test("@sha256:[0-9a-f]{64}$")'
    # The counters file of dcgm-exporter. The container mounts the install
    # tree's dcgm directory, read-only, and its command names the file in
    # it, which the installer gives in DCGM_COUNTERS_FILE: every counter,
    # or without the profiling metrics.
    local mount='[.services["dcgm-exporter"].volumes[] | {type, source, target, read_only}]
         == [{"type":"bind","source":"/opt/aws-parallelcluster-monitoring/dcgm","target":"/etc/aws-parallelcluster-monitoring/dcgm","read_only":true}]'
    local counters='.services["dcgm-exporter"].command == ["-f", "/etc/aws-parallelcluster-monitoring/dcgm/COUNTERS"]'
    expect compute.gpu "dcgm-exporter mounts the install tree's dcgm directory, read-only" "${mount}"
    expect compute.gpu "dcgm-exporter reads dcgm/counters.csv of that directory" "${counters/COUNTERS/counters.csv}"
    expect compute.gpu-options "with --no-gpu-profiling, dcgm-exporter reads dcgm/counters-no-profiling.csv" \
        "${counters/COUNTERS/counters-no-profiling.csv}"
    expect compute.gpu-options "with --dcgm-exporter-image, dcgm-exporter runs that image" \
        ".services[\"dcgm-exporter\"].image == \"${DCGM_IMAGE_OPTION}\""
    # The image and the command are all that the options change, and
    # without the variables Compose renders what it renders for a node
    # without the options.
    cmp -s "${TMP}/compute.gpu.json" "${TMP}/compute.gpu-unset.json" \
        || fail "compute.gpu: without DCGM_EXPORTER_IMAGE and DCGM_COUNTERS_FILE, Compose renders another file than with an empty image and counters.csv"
    echo "ok   compute.gpu: without the two variables, as in the AMI build, Compose renders the same file"
    [[ "$(jq -S 'del(.services["dcgm-exporter"].image, .services["dcgm-exporter"].command)' "${TMP}/compute.gpu.json")" \
        == "$(jq -S 'del(.services["dcgm-exporter"].image, .services["dcgm-exporter"].command)' "${TMP}/compute.gpu-options.json")" ]] \
        || fail "compute.gpu: the two options change more than the image and the counters file of dcgm-exporter"
    echo "ok   compute.gpu: the two options change the image and the counters file of dcgm-exporter, and nothing else"
    # Compose pulls an image only when the node doesn't have it. A tag that
    # moves, as nginx:1.30-alpine did, leaves a node at the image of its
    # first install through every upgrade, and a tag can be pushed again
    # with other content. So every image names an exact version and its
    # digest: an upgrade then ends with the images that the release names.
    expect head "nginx is pinned by patch release and by digest" \
        '.services.nginx.image | test("^nginx:[0-9]+\\.[0-9]+\\.[0-9]+-alpine@sha256:[0-9a-f]{64}$")'
    # Docker's default log driver never rotates, and the logs are on the
    # node's root volume.
    for f in head head-pushgateway compute compute.gpu; do
        expect "${f}" "every container's log is rotated: json-file, at most three files of 10 MB" \
            '[.services[].logging == {"driver":"json-file","options":{"max-size":"10m","max-file":"3"}}]
             | length > 0 and all'
    done
    for f in head head-pushgateway compute compute.gpu; do
        expect "${f}" "every image names an exact version and its digest" \
            '[.services[].image
              | test(":v?[0-9]+\\.[0-9]+\\.[0-9]+([-.][0-9A-Za-z.-]+)?@sha256:[0-9a-f]{64}$")]
             | length > 0 and all'
    done
    # A container in the host's PID namespace sees every process of the
    # node. node_exporter's own instructions run it there; the other
    # services are there too, and nothing records why. These lists are the
    # services that have pid: host today. A new service gets the host's PID
    # namespace only with a change here, and a service that leaves it is
    # taken off its list.
    pid_host() { # pid_host FILE SERVICE...: exactly these services have pid: host
        local f="$1"
        shift
        expect "${f}" "the services in the host's PID namespace are $*, and no other" \
            "[.services | to_entries[] | select(.value.pid == \"host\") | .key] | sort
             == (\"$*\" | split(\" \") | sort)"
    }
    pid_host head cloudwatch-exporter grafana nginx prometheus prometheus-node-exporter
    pid_host head-pushgateway cloudwatch-exporter grafana nginx prometheus prometheus-node-exporter pushgateway
    pid_host compute prometheus-node-exporter
    pid_host compute.gpu dcgm-exporter prometheus-node-exporter
}

check_nginx() {
    local image state conf
    image="$(image_of nginx)"
    mkdir -p "${TMP}/ssl"
    # install.sh generates the certificate at install.
    openssl req -new -x509 -nodes -newkey rsa:2048 -days 1 -subj /CN=localhost \
        -keyout "${TMP}/ssl/nginx.key" -out "${TMP}/ssl/nginx.crt" 2>/dev/null
    # The compose check renders head.yml when it runs first.
    [[ -f "${TMP}/head.json" ]] || render_compose head
    [[ -f "${TMP}/head-pushgateway.json" ]] || render_compose head head-pushgateway pushgateway
    # Twice: nginx/conf.d as it is, against the default rendering of
    # compose/head.yml, which has no Pushgateway; and with
    # nginx/pushgateway.location in it, as install.sh puts it there for
    # post-install.sh --pushgateway=on, against the rendering with the
    # Pushgateway's profile. A route to the Pushgateway's port in the first
    # fails: no service listens there.
    for state in head head-pushgateway; do
        conf="${TMP}/conf.d-${state}"
        mkdir -p "${conf}"
        cp nginx/conf.d/*.conf "${conf}/"
        if [[ "${state}" == head-pushgateway ]]; then
            cp nginx/pushgateway.location "${conf}/"
        fi
        # nginx reads its configuration as root, and the files are copies.
        chmod -R a+rX "${TMP}"
        # nginx -T tests the configuration as nginx -t does, then prints
        # every file that nginx loads. Without NGINX_ENTRYPOINT_QUIET_LOGS
        # the image's entrypoint prints its own lines first.
        echo "== nginx -T on ${image}: nginx/conf.d$([[ "${state}" == head ]] || echo ' with pushgateway.location')"
        docker run --rm --network none -e NGINX_ENTRYPOINT_QUIET_LOGS=1 \
            -v "${conf}:/etc/nginx/conf.d:ro" -v "${TMP}/ssl:/etc/ssl:ro" \
            "${image}" nginx -T > "${TMP}/nginx-${state}.dump"
        echo "== nginx listeners, and proxy_pass targets: services of compose/head.yml$([[ "${state}" == head ]] || echo ' with the Pushgateway on')"
        python3 .github/ci/check-nginx-proxy.py "${TMP}/nginx-${state}.dump" "${TMP}/${state}.json"
    done
    # nginx.conf includes the location file inside its HTTPS server.
    grep -q -F 'proxy_pass http://127.0.0.1:9091/;' "${TMP}/nginx-head-pushgateway.dump" \
        || fail "nginx: with pushgateway.location in conf.d, nginx loads no route to the Pushgateway"
}

check_cloudwatch() {
    local image out
    image="$(image_of cloudwatch-exporter)"
    sed "s/__AWS_REGION__/${REGION}/g" cloudwatch-exporter/config.yml > "${TMP}/cloudwatch.yml"
    no_placeholders "${TMP}/cloudwatch.yml"
    chmod a+r "${TMP}/cloudwatch.yml"
    echo "== cloudwatch-exporter --check-config on ${image}"
    out="$(docker run --rm --network none -v "${TMP}/cloudwatch.yml:/config/config.yml:ro" \
        --entrypoint java "${image}" -jar /cloudwatch_exporter.jar --check-config /config/config.yml 2>&1)"
    printf '%s\n' "${out}"
    [[ "$(tail -n 1 <<<"${out}")" == OK ]] || fail "cloudwatch-exporter rejected cloudwatch-exporter/config.yml"
}

[[ $# -gt 0 ]] || fail "usage: $0 prometheus|compose|nginx|cloudwatch..."
for check in "$@"; do
    case "${check}" in
        prometheus|compose|nginx|cloudwatch) "check_${check}" ;;
        *) fail "unknown check ${check}" ;;
    esac
done
