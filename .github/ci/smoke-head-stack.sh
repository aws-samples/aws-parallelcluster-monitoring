#!/usr/bin/env bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Smoke test of the head node's stack. It starts the containers of
# compose/head.yml that need no AWS (nginx, Grafana, Prometheus and
# node_exporter, and the Pushgateway where it is on) from this tree,
# rendered as installer/install.sh renders it, and checks that they work
# together, through nginx, as a local client and as a client that is not
# local: with the ParallelCluster layout (pc), with the AWS PCS layout
# (pcs), with the ParallelCluster layout as post-install.sh
# --pushgateway=on renders it (pc-pushgateway), with the ParallelCluster
# layout on a node where IPv6 is switched off (pc-noipv6), and with the
# ParallelCluster layout on a kernel without the IPv6 address family
# (pc-noinet6). All but pc-pushgateway have the Pushgateway off, which is
# the default.
#
# Nothing listens on the host. compose/head.yml puts the containers on the
# host network. An override file puts them in one network namespace of
# their own, the nginx container's, which has no interface but loopback
# (network_mode: none), and the checks run from a container that joins it.
# The override sets whether that namespace has IPv6: on, with ::1 on its
# loopback interface, or switched off as net.ipv6.conf.all.disable_ipv6=1
# switches it off on a node, in a layout whose name ends with -noipv6 or
# -noinet6. A layout whose name ends with -noinet6 stands for a kernel
# booted with ipv6.disable=1, which has no IPv6 address family: every
# container of the stack runs under the seccomp profile
# tests/installer/no-inet6.json, under which every socket of the family
# fails with EAFNOSUPPORT, and nginx.conf is rendered as the installer
# renders it there, without its IPv6 listeners (nginx_ipv6_listeners of
# installer/common.sh). A container adds one address of each family to the
# loopback interface, as the node's own: a request to one of them comes
# from it, so nginx sees a client that is not local.
# The override also replaces the host paths under /run, /etc and /var with
# directories of a temporary one, which a container creates with the owners
# and modes that the installer gives them: the test reads and writes
# nothing of a node that runs the stack. The project, its volumes and the
# temporary directory are removed at the end, whatever the result.
#
# Checks, one "ok" or "FAIL" line each, per layout:
#    1  nginx serves the landing page
#    2  /grafana/api/health answers 200: nginx reaches Grafana's Unix socket
#    3  the admin signs in with the password file, and Grafana lists
#       exactly the dashboards of the layout, one per JSON file
#    4  Grafana's log has no provisioning error, and both data sources exist
#    5  a query through Grafana's Prometheus data source returns series
#    6  Prometheus is ready, every rule of prometheus/rules/ is loaded and
#       evaluates without an error, and the configuration loaded
#    7  the targets on the node itself are up
#    8  the Pushgateway is off: /pushgateway/-/ready answers 404, and
#       Prometheus has no target on the Pushgateway's port. In a layout
#       with the Pushgateway on: /pushgateway/-/ready answers 200
#    9  Prometheus runs under the memory limit of compose/head.yml: its Go
#       memory limit is 90% of it
#   10  a local client gets the same answers over IPv4 and over IPv6, at
#       127.0.0.1 and at [::1]: the landing page, the redirect from port
#       80, Grafana's sign-in page, 401 from Grafana's API without a
#       sign-in and its answer to the admin, and Prometheus and the
#       Pushgateway as check 8 has them. Without IPv6: over IPv4, and
#       nothing answers at [::1]
#   11  a client that is not local, at the node's own address of each
#       family, gets the same but for Prometheus and the Pushgateway: 403
#       from /prometheus/, and from /pushgateway/ 403 where the Pushgateway
#       is on and 404 where it is off. Without IPv6: over IPv4
#   12  a reload gives a running nginx the IPv6 listener of port 443, in
#       the same container: what an upgrade from a release without that
#       listener does. Without the IPv6 address family: the installer's
#       reload_nginx of the rendered file takes effect, with new worker
#       processes in the same container, and nginx listens over IPv4 only
#   13  the stack listens on ports 80 and 443 of every IPv4 and IPv6
#       address (nginx), on port 9100 of every address (node_exporter), on
#       127.0.0.1:9090 (Prometheus) and, with the Pushgateway on, on
#       127.0.0.1:9091, and on no other port. Without IPv6 too. Without the
#       IPv6 address family: ports 80, 443 and 9100 of every IPv4 address,
#       and 127.0.0.1:9090
#   14  no container restarted or exited
#   15  every location of the nginx configuration reaches a service
#   16  no container is on the host network or publishes a port, and the
#       host got no listening socket with the stack
#   17  Grafana reports the version that compose/head.yml pins, and has its
#       settings: no usage reports, no update checks, the Secure cookie,
#       Metrics Drilldown at its version as the one preinstalled app, the
#       four other apps off, and HTTP on its socket only. It runs before
#       the stack is removed for check 16
#   18  in a layout with the IPv6 address family, a reload that can't take
#       effect is not taken for one: nginx runs without the IPv6 listener
#       of port 443, as nginx of v3.5 does, and another process holds
#       [::]:443, IPv6 only, in the stack's network namespace (a container
#       of nginx's image that answers nothing there). The installer's
#       reload_nginx of the tree's file fails with its error, and nginx
#       still serves. With that process gone, reload_nginx takes effect,
#       and nginx listens on [::]:443. Check 18 runs after check 12, so
#       that checks 13 and 14 see what it leaves
#   19  the installer's signal for a reload reaches Prometheus:
#       prometheus_sighup of installer/common.sh runs the kill of the
#       prometheus image inside the container (docker exec), with the PID
#       that Docker reports, and Prometheus loads its configuration again
#       in the same process. It runs before check 14, which sees that no
#       container restarted
#   20  Grafana Live is off: Grafana's frontend settings, which its pages
#       read at their start, say liveEnabled false, so no page asks for the
#       websocket of /grafana/api/live/ws, whose upgrade nginx doesn't
#       forward
#
# Not covered: cloudwatch-exporter and everything that calls AWS (EC2
# service discovery, the CloudWatch data source, the Cluster Logs
# dashboard), the systemd units, the installer's own rendering (the
# installer harness has it), and compute nodes and GPUs.
#
# Usage: .github/ci/smoke-head-stack.sh [LAYOUT]...   (from the repository
# root; default: pc pcs pc-pushgateway pc-noipv6 pc-noinet6). A layout is
# pc or pcs, pc-pushgateway or pcs-pushgateway for the same with the
# Pushgateway on, pc-noipv6 or pcs-noipv6 for the same with IPv6 switched
# off, and pc-noinet6 or pcs-noinet6 for the same on a kernel without the
# IPv6 address family.
# Needs docker, jq, openssl and ss. Runs $COMPOSE (default: docker
# compose), as check-configs.sh does. SMOKE_PROJECT names the Compose
# project and its containers (default: monitoring-smoke-<pid>), with the
# layout added. Exit status 1 when a check fails.
set -euo pipefail

# The values of check-configs.sh for the install-time placeholders.
REGION=us-east-1
PC_CLUSTER_NAME=ci-pc
PCS_CLUSTER_ID=pcs_ci00000001
PCS_LOGIN_NODE_GROUP_ID=pcs_ci00000002
SLURMCTLD_IP=10.0.0.10
LOGIN_INSTANCE_ID=i-0123456789abcdef0
CREDS_GID=990
PROMETHEUS_RETENTION_SIZE=12800MB
PROMETHEUS_MEMORY_LIMIT=3910m
RETENTION_LINE_RE='^( *size: )[^ ]+( +# __PROMETHEUS_RETENTION_SIZE__)$'
# Grafana's user in its image, which owns the socket's directory and the
# secrets (systemd/aws-parallelcluster-monitoring-tmpfiles.conf,
# custom-metrics/refresh-grafana-password.sh).
GRAFANA_UID=472
# The services that are started, nginx first: the others join its network
# namespace. cloudwatch-exporter is not started: it calls AWS, and it
# publishes a port. A layout with the Pushgateway on adds its service and
# its container (run_layout).
SERVICES=(nginx grafana prometheus prometheus-node-exporter)
# Their containers, as the override names them after the project.
CONTAINERS=(nginx grafana prometheus node-exporter)
# How long a layout's checks wait, in all, for the stack to come up.
WAIT=180
# The seccomp profile of the layouts without the IPv6 address family, which
# the installer harness's scenario no-inet6 uses too.
NO_INET6_PROFILE="${PWD}/tests/installer/no-inet6.json"
# What stands for the node's own addresses in the stack's network
# namespace, one of each address family (add_node_addresses). Nothing else
# has them: the namespace has no interface but loopback.
NODE_IPV4=10.0.0.11
NODE_IPV6=2001:db8::10
# The error of installer/common.sh's reload_nginx for a reload that didn't
# take effect.
NOT_APPLIED="[monitoring-install][ERROR] nginx did not apply this run's configuration: it still runs the configuration and the certificate that it had before (no new worker process within 10 s of the reload). Its log since the reload is above. When another process holds port 80 or 443, stop it and run the installer again"
# The one warning of Grafana's provisioning that every node has: the tree's
# grafana/alerting holds a README.md, which keeps the directory in place
# and is no provisioning file, and Grafana says that it skips it.
GRAFANA_LOG_ALLOWED='logger=provisioning\.alerting t=[^ ]+ level=warn msg="file has invalid suffix .README\.md. \(\.yaml,\.yml,\.json accepted\), skipping"$'

SMOKE_PROJECT="${SMOKE_PROJECT:-monitoring-smoke-$$}"
read -r -a COMPOSE_CMD <<<"${COMPOSE:-docker compose}"
TMP="$(mktemp -d)"
PROJECTS=()
# The Compose profiles of each project: the Pushgateway's where it is on,
# as set_pushgateway of installer/common.sh exports them for the
# installer's Compose commands.
declare -A PROFILES=()
HELPER_IMAGE=""
failed=0
checks=0

fail() {
    echo "ERROR $*" >&2
    exit 1
}

# Removes what the test created: the projects with their volumes, the
# check containers, and the temporary directory, whose files of other
# owners only a container can delete.
cleanup() {
    local rc=$? project
    trap - EXIT INT TERM
    for project in "${PROJECTS[@]+"${PROJECTS[@]}"}"; do
        remove_project "${project}" >/dev/null 2>&1 || true
    done
    if [[ -n "${HELPER_IMAGE}" ]]; then
        docker run --rm --network none --user 0:0 -v "${TMP}:/t" --entrypoint /bin/sh "${HELPER_IMAGE}" \
            -c 'find /t -mindepth 1 -delete' >/dev/null 2>&1 || true
    fi
    rm -rf "${TMP}" 2>/dev/null || echo "WARN could not remove ${TMP}" >&2
    exit "${rc}"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

compose() { # compose PROJECT ARGS...
    local project="$1"
    shift
    COMPOSE_PROFILES="${PROFILES[${project}]:-}" "${COMPOSE_CMD[@]}" \
        -f "${TMP}/${project}/tree/compose/head.yml" -f "${TMP}/${project}/override.yml" -p "${project}" "$@"
}

remove_project() {
    docker rm -f "$1-client" "$1-addresses" "$1-holder" >/dev/null 2>&1 || true
    [[ -f "${TMP}/$1/override.yml" ]] || return 0
    compose "$1" down --volumes --timeout 10
}

# Pulls an image unless it is present. A registry can refuse an anonymous
# pull for a while, so the pull is tried three times.
pull_image() {
    local try
    docker image inspect "$1" >/dev/null 2>&1 && return 0
    for try in 1 2 3; do
        docker pull -q "$1" >&2 && return 0
        [[ "${try}" == 3 ]] || sleep 20
    done
    fail "could not pull $1"
}

# Every placeholder must be rendered. The anchor comment of the Prometheus
# size line is not a placeholder: install.sh finds the line by it.
no_placeholders() {
    local f
    for f in "$@"; do
        if sed -E "s/${RETENTION_LINE_RE}/\1/" "${f}" | grep -n -E '__[A-Z][A-Z0-9_]*__'; then
            fail "a placeholder is left in the rendered file ${f}, on the line above"
        fi
    done
}

# The tree of a head node (pc) or a login node (pcs) in $2, rendered with
# the steps of installer/install.sh, with the Pushgateway on or off ($3), and
# nginx's IPv6 listeners on or off ($4).
render() {
    local platform="$1" tree="$2" pushgateway="$3" inet6="$4" subdir
    mkdir -p "${tree}/compose"
    cp compose/head.yml "${tree}/compose/head.yml"
    cp -R prometheus grafana nginx www "${tree}/"
    if [[ "${platform}" == pcs ]]; then
        subdir=pcs
        cp "${tree}/prometheus/prometheus-pcs.yml" "${tree}/prometheus/prometheus.yml"
        sed -i -e "s|__SLURMCTLD_IP__|${SLURMCTLD_IP}|g" -e "s|__PCS_CLUSTER_ID__|${PCS_CLUSTER_ID}|g" \
            -e "s|__PCS_LOGIN_NODE_GROUP_ID__|${PCS_LOGIN_NODE_GROUP_ID}|g" \
            -e "s|__LOGIN_INSTANCE_ID__|${LOGIN_INSTANCE_ID}|g" "${tree}/prometheus/prometheus.yml"
    else
        subdir=pcluster
        sed -i "s|__PC_CLUSTER_NAME__|${PC_CLUSTER_NAME}|g" "${tree}/prometheus/prometheus.yml"
    fi
    sed -i "s/__AWS_REGION__/${REGION}/g" "${tree}/prometheus/prometheus.yml" "${tree}/grafana/datasources/datasource.yml"
    grep -q -E "${RETENTION_LINE_RE}" "${tree}/prometheus/prometheus.yml" \
        || fail "${layout}: prometheus.yml has no size line with the # __PROMETHEUS_RETENTION_SIZE__ anchor"
    sed -i -E "s/${RETENTION_LINE_RE}/\1${PROMETHEUS_RETENTION_SIZE}\2/" "${tree}/prometheus/prometheus.yml"
    # The Pushgateway, as set_pushgateway of installer/common.sh turns it
    # on: its scrape job in the pushgateway block of prometheus.yml, and
    # its route in the directory that nginx reads. Off, the block stays
    # empty and the directory without the route, as the tree has them.
    if [[ "${pushgateway}" == on ]]; then
        ( . installer/common.sh \
            && set_scrape_block "${tree}/prometheus/prometheus.yml" pushgateway "${tree}/prometheus/scrape-pushgateway.yml" ) \
            || fail "${layout}: prometheus.yml has no pushgateway block for the job of prometheus/scrape-pushgateway.yml"
        install -m 0644 "${tree}/nginx/pushgateway.location" "${tree}/nginx/conf.d/pushgateway.location"
    fi
    # nginx's IPv6 listeners, as nginx_ipv6_listeners of installer/common.sh
    # leaves them where the kernel has the IPv6 address family, or hasn't.
    ( . installer/common.sh && nginx_ipv6_listeners "${tree}/nginx/conf.d/nginx.conf" "${inet6}" ) >/dev/null \
        || fail "${layout}: nginx_ipv6_listeners could not set the IPv6 listeners of nginx.conf ${inet6}"
    sed -i -e "s|__MONITORING_HOME__|${tree}|g" -e "s|__CREDS_GID__|${CREDS_GID}|g" \
        -e "s|__PROMETHEUS_MEMORY_LIMIT__|${PROMETHEUS_MEMORY_LIMIT}|g" "${tree}/compose/head.yml"
    # The platform's dashboards next to the shared ones, in one directory:
    # Grafana reads the directory recursively, so a dashboard that stayed
    # in its subdirectory too would be there twice, under one UID.
    cp -f "${tree}/grafana/dashboards/${subdir}/"*.json "${tree}/grafana/dashboards/"
    rm -rf "${tree}/grafana/dashboards/pcs" "${tree}/grafana/dashboards/pcluster"
    # The Cluster Logs dashboard, as on a cluster without CloudWatch logs:
    # the installer removes it there, and it reads only CloudWatch.
    rm -f "${tree}/grafana/dashboards/logs.json"
    no_placeholders "${tree}/prometheus/prometheus.yml" "${tree}/compose/head.yml" \
        "${tree}/grafana/datasources/datasource.yml" "${tree}/grafana/dashboards/"*.json "${tree}/nginx/conf.d/"*
    # The containers read these copies as other users than this one.
    chmod -R a+rX "${tree}"
    # The certificate, from the tree's openssl.cnf with the node's names
    # added, and a key that only its owner reads.
    mkdir -p "${tree}/nginx/ssl"
    printf '\nDNS.1=localhost\nIP.1=127.0.0.1\n' >> "${tree}/nginx/openssl.cnf"
    (
        umask 077
        openssl req -new -x509 -nodes -newkey rsa:2048 -days 1 -keyout "${tree}/nginx/ssl/nginx.key" \
            -out "${tree}/nginx/ssl/nginx.crt" -config "${tree}/nginx/openssl.cnf" >/dev/null 2>&1
    ) || fail "${layout}: openssl could not create the certificate from nginx/openssl.cnf"
    chmod 0644 "${tree}/nginx/ssl/nginx.crt"
}

# What stands in for the node's /run, /etc and /var in $1, created by a
# container, as root, with the owners and modes of a node: the directory of
# Grafana's socket, the admin password (stdin), the directory of the AWS
# credentials, which stays empty, the containers' AWS configuration and
# node_exporter's textfile directory.
make_host_dirs() {
    mkdir -p "$1"
    docker run --rm -i --network none --user 0:0 -v "$1:/h" -v "${PWD}/compose/aws-config:/aws-config:ro" \
        --entrypoint /bin/sh "${HELPER_IMAGE}" -c "
            set -e
            umask 022
            mkdir -p /h/run/aws-parallelcluster-monitoring /h/etc/aws-parallelcluster-monitoring/aws \
                /h/var/lib/prometheus/node-exporter
            install -d -m 0755 -o ${GRAFANA_UID} -g ${GRAFANA_UID} /h/run/aws-parallelcluster-monitoring/grafana
            install -d -m 0750 -o ${GRAFANA_UID} -g ${GRAFANA_UID} /h/run/grafana-secrets
            install -d -m 0750 -o 0 -g ${CREDS_GID} /h/run/prometheus-ec2-creds
            cat > /h/run/grafana-secrets/admin-password
            chown ${GRAFANA_UID}:${GRAFANA_UID} /h/run/grafana-secrets/admin-password
            chmod 0640 /h/run/grafana-secrets/admin-password
            install -m 0644 /aws-config /h/etc/aws-parallelcluster-monitoring/aws/config"
}

# The override of compose/head.yml. Compose merges it by service: a scalar
# replaces the file's, a volume replaces the one with the same path in the
# container, and !override replaces a list. The Pushgateway's service has a
# Compose profile, so its lines count only in a layout with it on. $4 is
# the value of net.ipv6.conf.all.disable_ipv6 in the stack's network
# namespace, 0 or 1: without it, a namespace that has no network gets IPv6
# or not by the version of Docker. $5, when it is set, is the security_opt
# entry of every started service: the seccomp profile of a kernel without
# the IPv6 address family.
write_override() {
    local project="$1" host="$2" env="$3" disable_ipv6="$4" seccomp="${5:-}" security=""
    if [[ -n "${seccomp}" ]]; then
        security="    security_opt:
      - '${seccomp}'"
    fi
    cat > "${TMP}/${project}/override.yml" <<EOF
services:
  nginx:
    container_name: ${project}-nginx
    network_mode: none
${security}
    sysctls:
      net.ipv6.conf.all.disable_ipv6: '${disable_ipv6}'
    volumes:
      - '${host}/run/aws-parallelcluster-monitoring/grafana:/run/aws-parallelcluster-monitoring/grafana:ro'
  grafana:
    container_name: ${project}-grafana
    network_mode: 'service:nginx'
${security}
    env_file: !override
      - '${env}/cognito.env'
      - '${env}/proxy.env'
    volumes:
      - '${host}/run/grafana-secrets:/run/grafana-secrets:ro'
      - '${host}/run/prometheus-ec2-creds:/run/prometheus-ec2-creds:ro'
      - '${host}/etc/aws-parallelcluster-monitoring/aws:/etc/aws-parallelcluster-monitoring/aws:ro'
      - '${host}/run/aws-parallelcluster-monitoring/grafana:/run/aws-parallelcluster-monitoring/grafana'
  prometheus:
    container_name: ${project}-prometheus
    network_mode: 'service:nginx'
${security}
    env_file: !override
      - '${env}/proxy.env'
    volumes:
      - '${host}/run/prometheus-ec2-creds:/run/prometheus-ec2-creds:ro'
      - '${host}/etc/aws-parallelcluster-monitoring/aws:/etc/aws-parallelcluster-monitoring/aws:ro'
  pushgateway:
    container_name: ${project}-pushgateway
    network_mode: 'service:nginx'
${security}
  prometheus-node-exporter:
    container_name: ${project}-node-exporter
    network_mode: 'service:nginx'
${security}
    volumes:
      - '${host}/var/lib/prometheus/node-exporter:/textfile:ro'
  # Not started. Compose reads every service's env_file, so this one names
  # a file that exists too.
  cloudwatch-exporter:
    container_name: ${project}-cloudwatch-exporter
    env_file: !override
      - '${env}/proxy.env'
EOF
}

# Stops unless the merged configuration keeps the started services off the
# host: a private network namespace, no published port, and no host path
# but the temporary directory and node_exporter's read-only view of /. A
# new mount or env_file of compose/head.yml needs a line in write_override.
# $2 is the one security_opt entry that every started service has, in a
# layout without the IPv6 address family; no other is accepted.
check_override() {
    local project="$1" seccomp="${2:-}" left
    compose "${project}" config --format json > "${TMP}/${project}/merged.json"
    left="$(jq -r --arg tmp "${TMP}/" --arg seccomp "${seccomp}" \
            --argjson services "$(printf '%s\n' "${services[@]}" | jq -R . | jq -s .)" '
        .services | to_entries[] | select(.key as $k | $services | index($k) != null)
        | .key as $k | .value
        | (if (.network_mode == "none" or .network_mode == "service:nginx") then empty
           else "\($k): network_mode \(.network_mode)" end),
          (if .ports == null then empty else "\($k): ports" end),
          (if (.security_opt // []) == (if $seccomp == "" then [] else [$seccomp] end) then empty
           else "\($k): security_opt \(.security_opt // [] | join(" "))" end),
          ((.volumes // [])[] | select(.type == "bind" and (.source | startswith($tmp) | not)
                                       and ((.source == "/" and .read_only == true) | not))
           | "\($k): host path \(.source)")' "${TMP}/${project}/merged.json")"
    [[ -z "${left}" ]] || fail "the override of this script doesn't keep these off the host (see write_override): ${left//$'\n'/, }"
}

# --- requests, as a local client of nginx ---------------------------------

http_get() { # the body of https://127.0.0.1$1; fails on an HTTP error
    docker exec "${client}" curl -fsk --max-time 10 "https://127.0.0.1$1"
}

http_status() {
    docker exec "${client}" curl -sk --max-time 10 -o /dev/null -w '%{http_code}' "https://127.0.0.1$1" || true
}

grafana_api() { # the same for a path of Grafana's API, signed in as admin
    printf 'user = "admin:%s"\n' "${password}" \
        | docker exec -i "${client}" curl -fsk --max-time 10 -K - "https://127.0.0.1/grafana$1"
}

# poll COMMAND...: runs the command every 2 s until it succeeds or the
# layout's time is up, and then once more.
poll() {
    until "$@"; do
        (( SECONDS < deadline )) || return 1
        sleep 2
    done
}

# check NUMBER DESCRIPTION COMMAND...: one ok or FAIL line. The command
# says why it fails in DETAIL.
check() {
    local n="$1" what="$2"
    shift 2
    DETAIL=""
    checks=$((checks + 1))
    if poll "$@"; then
        printf 'ok   %s %2d: %s\n' "${layout}" "${n}" "${what}"
    else
        printf 'FAIL %s %2d: %s%s\n' "${layout}" "${n}" "${what}" "${DETAIL:+: ${DETAIL}}"
        failed=$((failed + 1))
        layout_failed=1
    fi
}

landing_page() {
    # The line that wait_for_nginx of installer/common.sh waits for.
    grep -q '<title>HPC Cluster Monitoring</title>' <<<"$(http_get / 2>/dev/null)" && return 0
    DETAIL="https://127.0.0.1/ answers HTTP $(http_status /), without the title of www/index.html"
    return 1
}

grafana_health() {
    local status
    status="$(http_status /grafana/api/health)"
    [[ "${status}" == 200 && "$(http_get /grafana/api/health 2>/dev/null | jq -r .database 2>/dev/null)" == ok ]] && return 0
    DETAIL="HTTP ${status}"
    return 1
}

dashboards_listed() {
    local expected listed status
    expected="$(jq -r .uid "${tree}/grafana/dashboards/"*.json | sort)"
    if ! listed="$(grafana_api '/api/search?type=dash-db&limit=5000' 2>/dev/null | jq -r '.[].uid' 2>/dev/null | sort)"; then
        status="$(printf 'user = "admin:%s"\n' "${password}" \
            | docker exec -i "${client}" curl -sk --max-time 10 -K - -o /dev/null -w '%{http_code}' \
                'https://127.0.0.1/grafana/api/search?type=dash-db' || true)"
        DETAIL="the request as admin answers HTTP ${status}"
        return 1
    fi
    [[ "${listed}" == "${expected}" ]] && return 0
    DETAIL="Grafana lists $(grep -c . <<<"${listed}" || true) dashboards, and the layout has $(grep -c . <<<"${expected}") files"
    DETAIL+="; the UIDs that differ: $(comm -3 <(printf '%s\n' "${expected}") <(printf '%s\n' "${listed}") | tr -d '\t' | paste -s -d ' ')"
    return 1
}

grafana_provisioned() {
    local errors sources
    errors="$(docker logs "${project}-grafana" 2>&1 | grep -E 'logger=provisioning' | grep -E 'level=(error|warn)' \
        | grep -v -E "${GRAFANA_LOG_ALLOWED}" || true)"
    if [[ -n "${errors}" ]]; then
        DETAIL="$(grep -c . <<<"${errors}") lines of Grafana's log, the first: $(head -n 1 <<<"${errors}")"
        return 1
    fi
    sources="$(grafana_api /api/datasources 2>/dev/null | jq -r '[.[] | "\(.name):\(.type)"] | sort | join(" ")' 2>/dev/null)" || sources=""
    [[ "${sources}" == "cloudwatch:cloudwatch prometheus:prometheus" ]] && return 0
    DETAIL="the data sources are '${sources}'"
    return 1
}

query_through_grafana() {
    local uid n
    uid="$(grafana_api /api/datasources/name/prometheus 2>/dev/null | jq -r .uid 2>/dev/null)" || uid=""
    n="$(grafana_api "/api/datasources/proxy/uid/${uid}/api/v1/query?query=up" 2>/dev/null \
        | jq -r 'select(.status == "success") | .data.result | length' 2>/dev/null)" || n=""
    [[ "${n}" =~ ^[1-9][0-9]*$ ]] && return 0
    DETAIL="the query up returns '${n:-no answer}' series"
    return 1
}

# The running Grafana against the grafana service of compose/head.yml, as
# Compose merged it: the version that Grafana reports against the image's
# tag, where Grafana writes +security-NN for a tag's -security-NN, and the
# settings that Grafana reports to its admin against the values that the
# service's environment gives them. Grafana reports each value as text.
grafana_runs_its_pin() {
    local want got expected settings
    want="$(jq -r '.services.grafana.image' "${TMP}/${project}/merged.json" | sed -E 's|^[^:]+:([^@]+)@.*$|\1|; s|-security-|+security-|')"
    got="$(http_get /grafana/api/health 2>/dev/null | jq -r .version 2>/dev/null)" || got=""
    if [[ "${got}" != "${want}" ]]; then
        DETAIL="Grafana reports '${got}', and compose/head.yml pins ${want}"
        return 1
    fi
    expected="$(jq -c '.services.grafana.environment | {reporting: "false", updates: "false", plugin_updates: "false",
        cookie: "true", auto_update: "false", protocol: "socket", preinstall: .GF_PLUGINS_PREINSTALL,
        disabled: .GF_PLUGINS_DISABLE_PLUGINS, socket: .GF_SERVER_SOCKET}' "${TMP}/${project}/merged.json")"
    settings="$(grafana_api /api/admin/settings 2>/dev/null | jq -c '{reporting: .analytics.reporting_enabled,
        updates: .analytics.check_for_updates, plugin_updates: .analytics.check_for_plugin_updates,
        cookie: .security.cookie_secure, auto_update: .plugins.preinstall_auto_update, protocol: .server.protocol,
        preinstall: .plugins.preinstall, disabled: .plugins.disable_plugins, socket: .server.socket}' 2>/dev/null)" || settings=""
    [[ -n "${settings}" && "${settings}" == "${expected}" ]] && return 0
    DETAIL="Grafana's settings are ${settings:-not readable}, and compose/head.yml gives ${expected}"
    return 1
}

prometheus_loaded() {
    local expected rules reload
    grep -q 'Prometheus Server is Ready' <<<"$(http_get /prometheus/-/ready 2>/dev/null)" \
        || { DETAIL="/prometheus/-/ready answers HTTP $(http_status /prometheus/-/ready)"; return 1; }
    expected="$(cat "${tree}/prometheus/rules/"*.yml | grep -c -E '^ *- (record|alert): ')"
    rules="$(http_get /prometheus/api/v1/rules 2>/dev/null \
        | jq -r '[.data.groups[].rules[]] | "\(length) \([.[] | select(.health != "ok")] | length) \([.[] | select(.health == "err") | .name] | join(","))"' 2>/dev/null)" || rules=""
    if [[ "${rules}" != "${expected} 0 " ]]; then
        DETAIL="prometheus/rules/ has ${expected} rules, and Prometheus reports '${rules}' (rules, not evaluated or failed, failed)"
        return 1
    fi
    reload="$(http_get /prometheus/api/v1/status/runtimeinfo 2>/dev/null | jq -r .data.reloadConfigSuccess 2>/dev/null)" || reload=""
    [[ "${reload}" == true ]] && return 0
    DETAIL="reloadConfigSuccess is '${reload}'"
    return 1
}

targets_up() {
    local health
    health="$(http_get '/prometheus/api/v1/targets?state=active' 2>/dev/null | jq -r --arg jobs "${node_jobs[*]}" '
        [.data.activeTargets[] | select(.labels.job as $j | $jobs | split(" ") | index($j) != null)
         | "\(.labels.job)=\(.health)"] | sort | join(" ")' 2>/dev/null)" || health=""
    [[ "${health}" == "$(printf '%s=up\n' "${node_jobs[@]}" | sort | paste -s -d ' ')" ]] && return 0
    DETAIL="${health:-no answer}"
    return 1
}

pushgateway_ready() {
    local status
    status="$(http_status /pushgateway/-/ready)"
    [[ "${status}" == 200 ]] && return 0
    DETAIL="HTTP ${status}"
    return 1
}

# With the Pushgateway off, nothing of the stack listens on 127.0.0.1:9091,
# where any local account could: nginx has no route to that port, and
# Prometheus no target on it.
pushgateway_off() {
    local status targets
    status="$(http_status /pushgateway/-/ready)"
    if [[ "${status}" != 404 ]]; then
        DETAIL="/pushgateway/-/ready answers HTTP ${status}, not 404"
        return 1
    fi
    targets="$(http_get '/prometheus/api/v1/targets?state=active' 2>/dev/null | jq -r 'select(.status == "success")
        | [.data.activeTargets[] | select(.labels.job == "pushgateway" or (.scrapeUrl | test(":9091/"))) | .scrapeUrl]
        | "targets: " + join(" ")' 2>/dev/null)" || targets=""
    [[ "${targets}" == "targets: " ]] && return 0
    DETAIL="Prometheus's targets on the Pushgateway's port: ${targets:-no answer}"
    return 1
}

memory_limit() {
    local bytes limit gomemlimit
    bytes=$(( ${PROMETHEUS_MEMORY_LIMIT%m} * 1048576 ))
    limit="$(docker inspect -f '{{.HostConfig.Memory}}' "${project}-prometheus" 2>/dev/null)" || limit=""
    gomemlimit="$(http_get /prometheus/api/v1/status/runtimeinfo 2>/dev/null | jq -r .data.GOMEMLIMIT 2>/dev/null)" || gomemlimit=""
    [[ "${limit}" == "${bytes}" && "${gomemlimit}" == "$(( bytes * 9 / 10 ))" ]] && return 0
    DETAIL="the container's limit is ${limit:-?} bytes and GOMEMLIMIT ${gomemlimit:-?}, not ${bytes} and $(( bytes * 9 / 10 ))"
    return 1
}

# answers HOST: what nginx answers at an address of the stack's network
# namespace, one line per request: the scheme, the path, the HTTP status
# (000 without an answer) and, for a redirect, where it leads, with HOST
# for the address. The last request is the only one with a sign-in.
answers() {
    local host="$1" request scheme path status redirect
    for request in 'https /' 'http /grafana/' 'https /grafana/' 'https /grafana/login' \
                   'https /grafana/api/dashboards/home' 'https /prometheus/-/ready' 'https /pushgateway/-/ready'; do
        read -r scheme path <<<"${request}"
        status="" redirect=""
        read -r status redirect < <(docker exec "${client}" curl -sk --max-time 10 -o /dev/null \
            -w '%{http_code} %{redirect_url}\n' "${scheme}://${host}${path}" 2>/dev/null) || true
        case "${redirect}" in
            "https://${host}/"*) redirect="https://HOST${redirect#"https://${host}"}" ;;
        esac
        printf '%s %s -> %s\n' "${scheme}" "${path}" "${status:-000}${redirect:+ ${redirect}}"
    done
    status="$(printf 'user = "admin:%s"\n' "${password}" | docker exec -i "${client}" curl -sk --max-time 10 -K - \
        -o /dev/null -w '%{http_code}' "https://${host}/grafana/api/org" 2>/dev/null)" || true
    printf 'https /grafana/api/org as admin -> %s\n' "${status:-000}"
}

# What nginx answers to a local client ($1 = local: the node itself and SSM
# port forwarding) and to any other ($1 = remote), as answers prints it.
# Only Prometheus and the Pushgateway differ: nginx serves them to local
# clients only, and has no route to the Pushgateway while it is off.
expected_answers() {
    local prometheus=403 pushgateway_ready=404
    if [[ "$1" == local ]]; then prometheus=200; fi
    if [[ "${pushgateway}" == on ]]; then
        pushgateway_ready=403
        if [[ "$1" == local ]]; then pushgateway_ready=200; fi
    fi
    printf '%s\n' 'https / -> 200' \
        'http /grafana/ -> 301 https://HOST/grafana/' \
        'https /grafana/ -> 302 https://HOST/grafana/login' \
        'https /grafana/login -> 200' \
        'https /grafana/api/dashboards/home -> 401' \
        "https /prometheus/-/ready -> ${prometheus}" \
        "https /pushgateway/-/ready -> ${pushgateway_ready}" \
        'https /grafana/api/org as admin -> 200'
}

# answers_as KIND HOST...: at each address, nginx answers as it answers
# that kind of client.
answers_as() {
    local kind="$1" host expected got want have
    shift
    expected="$(expected_answers "${kind}")"
    for host in "$@"; do
        got="$(answers "${host}")"
        [[ "${got}" == "${expected}" ]] && continue
        DETAIL="at ${host}:"
        while IFS='|' read -r want have; do
            [[ "${want}" == "${have}" ]] || DETAIL+=" '${have}', not '${want}';"
        done < <(paste -d '|' <(printf '%s\n' "${expected}") <(printf '%s\n' "${got}"))
        DETAIL="${DETAIL%;}"
        return 1
    done
}

local_client() {
    local status
    answers_as local "${local_hosts[@]}" || return 1
    [[ "${ipv6}" == on ]] && return 0
    # What the layout stands for: no address answers over IPv6.
    status="$(docker exec "${client}" curl -sk --max-time 10 -o /dev/null -w '%{http_code}' 'https://[::1]/' 2>/dev/null)" || true
    [[ "${status:-000}" == 000 ]] && return 0
    DETAIL="https://[::1]/ answers HTTP ${status} in a layout without IPv6"
    return 1
}

remote_client() {
    answers_as remote "${node_hosts[@]}"
}

# The TCP and UDP sockets that listen in the stack's network namespace, as
# "<protocol> <address>:<port>", sorted, on one line.
listeners() {
    docker exec "${client}" netstat -ltun 2>/dev/null | awk '$1 == "tcp" || $1 == "udp" { print $1, $4 }' \
        | LC_ALL=C sort | paste -s -d ',' | sed 's/,/, /g'
}

# What the stack listens on, as listeners prints it. nginx: ports 80 and
# 443 of every address, with one socket for IPv4 and one for IPv6.
# node_exporter: port 9100 of every address, with one socket for both.
# Prometheus and the Pushgateway: 127.0.0.1. Grafana listens on a Unix
# socket, and nothing on a UDP port. A new listener needs a line here.
stack_listeners() {
    local -a sockets=('tcp 0.0.0.0:80' 'tcp :::80' 'tcp 0.0.0.0:443' 'tcp :::443' 'tcp :::9100' 'tcp 127.0.0.1:9090')
    # Without the IPv6 address family: no IPv6 socket, so node_exporter
    # listens on port 9100 of every IPv4 address.
    if [[ "${inet6}" == off ]]; then
        sockets=('tcp 0.0.0.0:80' 'tcp 0.0.0.0:443' 'tcp 0.0.0.0:9100' 'tcp 127.0.0.1:9090')
    fi
    if [[ "${pushgateway}" == on ]]; then sockets+=('tcp 127.0.0.1:9091'); fi
    printf '%s\n' "${sockets[@]}" | LC_ALL=C sort | paste -s -d ',' | sed 's/,/, /g'
}

listeners_as_listed() {
    local found
    found="$(listeners)"
    [[ "${found}" == "$(stack_listeners)" ]] && return 0
    DETAIL="it listens on ${found:-nothing}"
    return 1
}

# ipv6_https_listener yes|no: waits up to 10 s until nginx has, or no
# longer has, the IPv6 listener of port 443.
ipv6_https_listener() {
    local have _
    for _ in $(seq 1 20); do
        have=no
        if [[ ", $(listeners)," == *', tcp :::443,'* ]]; then have=yes; fi
        [[ "${have}" == "$1" ]] && return 0
        sleep 0.5
    done
    return 1
}

# reload_nginx_with FILE: puts FILE in place of the tree's nginx.conf, as a
# new file under that name, which is what the tar of an upgrade does, and
# reloads nginx with the command of reload_nginx in installer/common.sh.
reload_nginx_with() {
    cp "$1" "${tree}/nginx/nginx.conf.new" && chmod a+r "${tree}/nginx/nginx.conf.new" \
        && mv -f "${tree}/nginx/nginx.conf.new" "${tree}/nginx/conf.d/nginx.conf" \
        && docker exec "${project}-nginx" nginx -s reload >/dev/null 2>&1
}

# An upgrade puts the release's nginx.conf in the directory that the
# running nginx reads, and the installer reloads nginx: the container is
# not recreated. So a reload must open the IPv6 listener of port 443 on an
# nginx that runs without it, as the nginx of every release up to v3.5
# does. The check takes the listener away, with the tree's file less that
# listen line and a reload, and reloads the tree's file again.
upgrade_by_reload() {
    local current="${TMP}/${project}/nginx-current.conf" earlier="${TMP}/${project}/nginx-earlier.conf"
    local started rc=0
    started="$(docker inspect -f '{{.State.StartedAt}}' "${project}-nginx" 2>/dev/null)" || started=""
    cp "${tree}/nginx/conf.d/nginx.conf" "${current}"
    sed '/^ *listen \[::\]:443 ssl;$/d' "${current}" > "${earlier}"
    if ! reload_nginx_with "${earlier}" || ! ipv6_https_listener no; then
        DETAIL="a reload without the IPv6 listener of port 443 left nginx listening on $(listeners)"
        rc=1
    fi
    if ! reload_nginx_with "${current}"; then
        DETAIL="nginx did not reload the tree's nginx.conf"
        rc=1
    elif [[ "${rc}" == 0 ]] && ! ipv6_https_listener yes; then
        DETAIL="after the reload with the tree's nginx.conf, nginx has no IPv6 listener on port 443: the stack listens on $(listeners)"
        rc=1
    fi
    [[ "${rc}" == 0 ]] || return 1
    if [[ -z "${started}" || "$(docker inspect -f '{{.State.StartedAt}}' "${project}-nginx" 2>/dev/null)" != "${started}" ]]; then
        DETAIL="the nginx container is not the one that started with the stack"
        return 1
    fi
    # The listener serves: a local client gets its answers there.
    answers_as local "${local_hosts[@]}"
}

# nginx_conf_back FILE: puts FILE in place of the tree's nginx.conf, as
# reload_nginx_with does, without a reload.
nginx_conf_back() {
    cp "$1" "${tree}/nginx/nginx.conf.new" && chmod a+r "${tree}/nginx/nginx.conf.new" \
        && mv -f "${tree}/nginx/nginx.conf.new" "${tree}/nginx/conf.d/nginx.conf"
}

# installer_reload_nginx OUT: the installer's reload_nginx on the stack's
# nginx, with its output in OUT.
installer_reload_nginx() {
    local capture="$1"
    ( . installer/common.sh && reload_nginx "${project}-nginx" ) > "${capture}" 2>&1
}

# Check 12 without the IPv6 address family: the installer's reload of the
# rendered file takes effect, in the same container, and nginx listens over
# IPv4 only.
reload_ipv4_only() {
    local started out="${TMP}/${project}/reload.out"
    started="$(docker inspect -f '{{.State.StartedAt}}' "${project}-nginx" 2>/dev/null)" || started=""
    if ! installer_reload_nginx "${out}"; then
        DETAIL="reload_nginx failed: $(grep -m 1 -F '[ERROR]' "${out}" || tail -n 1 "${out}")"
        return 1
    fi
    if ! grep -q -x -F '[monitoring-install] nginx reloaded its configuration and certificate' "${out}"; then
        DETAIL="reload_nginx printed: $(tr '\n' ' ' < "${out}")"
        return 1
    fi
    if [[ -z "${started}" || "$(docker inspect -f '{{.State.StartedAt}}' "${project}-nginx" 2>/dev/null)" != "${started}" ]]; then
        DETAIL="the nginx container is not the one that started with the stack"
        return 1
    fi
    if [[ ", $(listeners)," == *', tcp :::'* ]]; then
        DETAIL="the stack listens over IPv6: $(listeners)"
        return 1
    fi
    answers_as local "${local_hosts[@]}"
}

# Check 18: a reload that can't take effect, because another process holds
# [::]:443 while nginx runs without that listener, is reported, and nginx
# serves on; once the port is free, the reload takes effect. The other
# process is a container of nginx's image in the stack's network namespace,
# which has no interface but loopback: it listens on [::]:443, IPv6 only, and
# closes every connection without an answer.
reload_that_cannot_take_effect() {
    local current="${TMP}/${project}/nginx-current.conf" earlier="${TMP}/${project}/nginx-earlier.conf"
    local holder="${project}-holder" out="${TMP}/${project}/reload-held.out" started rc=0
    started="$(docker inspect -f '{{.State.StartedAt}}' "${project}-nginx" 2>/dev/null)" || started=""
    cp "${tree}/nginx/conf.d/nginx.conf" "${current}"
    sed '/^ *listen \[::\]:443 ssl;$/d' "${current}" > "${earlier}"
    if ! reload_nginx_with "${earlier}" || ! ipv6_https_listener no; then
        DETAIL="a reload without the IPv6 listener of port 443 left nginx listening on $(listeners)"
        return 1
    fi
    printf 'events {}\nhttp { server { listen [::]:443; return 444; } }\n' > "${TMP}/${project}/holder.conf"
    chmod a+r "${TMP}/${project}/holder.conf"
    if ! docker run -d --name "${holder}" --network "container:${project}-nginx" \
            -v "${TMP}/${project}/holder.conf:/etc/nginx/holder.conf:ro" --entrypoint nginx "${nginx_image}" \
            -c /etc/nginx/holder.conf -g 'daemon off;' >/dev/null || ! ipv6_https_listener yes; then
        DETAIL="no process of the holder's container listens on [::]:443: $(listeners)"
        rc=1
    fi
    if [[ "${rc}" == 0 ]]; then
        nginx_conf_back "${current}"
        if installer_reload_nginx "${out}"; then
            DETAIL="reload_nginx succeeded while another process holds [::]:443: $(tr '\n' ' ' < "${out}")"
            rc=1
        elif ! grep -q -x -F "${NOT_APPLIED}" "${out}"; then
            DETAIL="reload_nginx failed without its error: $(tail -n 1 "${out}")"
            rc=1
        elif ! landing_page; then
            DETAIL="after the reload that can't take effect, ${DETAIL}"
            rc=1
        fi
    fi
    docker rm -f "${holder}" >/dev/null 2>&1 || true
    if [[ "${rc}" != 0 ]]; then
        # The later checks then find nginx as it was before this one.
        reload_nginx_with "${current}" && ipv6_https_listener yes || true
        return 1
    fi
    if ! ipv6_https_listener no; then
        DETAIL="the holder's [::]:443 is still there: $(listeners)"
        return 1
    fi
    if ! installer_reload_nginx "${out}" || ! ipv6_https_listener yes; then
        DETAIL="with [::]:443 free, reload_nginx printed '$(tail -n 1 "${out}")', and the stack listens on $(listeners)"
        return 1
    fi
    if [[ -z "${started}" || "$(docker inspect -f '{{.State.StartedAt}}' "${project}-nginx" 2>/dev/null)" != "${started}" ]]; then
        DETAIL="the nginx container is not the one that started with the stack"
        return 1
    fi
    answers_as local "${local_hosts[@]}"
}

# Check 20: with Grafana Live on, Grafana's pages ask for a websocket at
# /grafana/api/live/ws, and nginx answers 400: it forwards no upgrade. The
# frontend settings, which the pages read when they start, say whether
# they ask: liveEnabled. Only a signed-in user reads them.
grafana_live_off() {
    local live
    live="$(grafana_api /api/frontend/settings 2>/dev/null | jq -r '.liveEnabled' 2>/dev/null)" || live=""
    [[ "${live}" == false ]] && return 0
    DETAIL="liveEnabled is '${live}' in Grafana's frontend settings"
    return 1
}
# Check 19: the installer's signal for a reload, with the real image. The
# installer harness has a stand-in for the container's process and a stub
# of docker; here prometheus_sighup runs the image's own kill in the
# container, which shares the host's PID namespace as compose/head.yml
# gives it (pid: host), so the PID that Docker reports is the one that the
# kill gets. Prometheus then loads its configuration again: lastConfigTime,
# which has a resolution of one second, moves on, and the container's
# process is the same one.
prometheus_reloads() {
    local before after="" process capture="${TMP}/${project}/sighup.out" rc=0 _
    before="$(http_get /prometheus/api/v1/status/runtimeinfo 2>/dev/null | jq -r '.data.lastConfigTime // empty' 2>/dev/null)" || before=""
    process="$(docker inspect -f '{{.State.Pid}} {{.State.StartedAt}}' "${project}-prometheus" 2>/dev/null)" || process=""
    if [[ -z "${before}" || -z "${process}" ]]; then
        DETAIL="before the signal, lastConfigTime is '${before}' and the container's process '${process}'"
        return 1
    fi
    sleep 1
    ( . installer/common.sh && prometheus_sighup "${project}-prometheus" ) > "${capture}" 2>&1 || rc=$?
    if [[ "${rc}" != 0 ]]; then
        DETAIL="prometheus_sighup exited with status ${rc}: $(tr '\n' ' ' < "${capture}")"
        return 1
    fi
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        after="$(http_get /prometheus/api/v1/status/runtimeinfo 2>/dev/null \
            | jq -r 'select(.data.reloadConfigSuccess == true) | .data.lastConfigTime // empty' 2>/dev/null)" || after=""
        [[ -n "${after}" && "${after}" != "${before}" ]] && break
        sleep 1
    done
    if [[ -z "${after}" || "${after}" == "${before}" ]]; then
        DETAIL="10 s after the signal, lastConfigTime is '${after}', and it was '${before}' before: Prometheus did not load its configuration again"
        return 1
    fi
    [[ "$(docker inspect -f '{{.State.Pid}} {{.State.StartedAt}}' "${project}-prometheus" 2>/dev/null)" == "${process}" ]] && return 0
    DETAIL="the container's process was '${process}' before the signal and is another one now: Prometheus restarted"
    return 1
}

# Gives the stack's network namespace the addresses that stand for the
# node's own: a container joins the namespace as root, with the capability
# to change its interfaces, adds them to the loopback interface, and ends.
# A namespace without IPv6 takes no IPv6 address.
add_node_addresses() {
    local commands="ip addr add ${NODE_IPV4}/32 dev lo"
    if [[ "${ipv6}" == on ]]; then commands+=" && ip -6 addr add ${NODE_IPV6}/128 dev lo"; fi
    docker rm -f "${project}-addresses" >/dev/null 2>&1 || true
    docker run --rm --name "${project}-addresses" --network "container:${project}-nginx" --cap-add NET_ADMIN \
        --user 0:0 --entrypoint /bin/sh "${HELPER_IMAGE}" -c "${commands}"
}

locations_served() {
    local location status bad=""
    while read -r location; do
        status="$(http_status "${location}")"
        case "${status}" in 000|502|503|504) bad+=" ${location} (HTTP ${status})" ;; esac
    done < <(sed -n -E 's/^ *location +(\/[^ ]*) *\{.*$/\1/p' "${tree}/nginx/conf.d/"*)
    [[ -z "${bad}" ]] && return 0
    DETAIL="nothing serves${bad}"
    return 1
}

containers_stayed_up() {
    local name state bad=""
    for name in "${containers[@]}"; do
        state="$(docker inspect -f '{{.State.Status}}/{{.RestartCount}}' "${project}-${name}" 2>/dev/null)" || state=missing
        [[ "${state}" == running/0 ]] || bad+=" ${name} (${state})"
    done
    [[ -z "${bad}" ]] && return 0
    DETAIL="status/restarts:${bad}"
    return 1
}

host_listeners() { ss -Hltn | awk '{print $4}' | sort -u; }

# No container of the project may share the host's network or publish a
# port, and the host's listening sockets are compared. A socket counts as
# the stack's when the host got it with the stack and lost it with it: it
# wasn't there before the start, it was there once the stack was up and at
# the end of the checks, and it is gone once the project is removed. Other
# programs open and close sockets on a developer's machine meanwhile.
off_the_host() {
    local stack_listeners
    if [[ -n "${on_host}" ]]; then
        DETAIL="${on_host}"
        return 1
    fi
    if [[ "${project_removed}" != 1 ]]; then
        DETAIL="the project ${project} could not be removed, so its listening sockets can't be told from others"
        return 1
    fi
    stack_listeners="$(comm -23 <(printf '%s\n' "${new_listeners}") <(host_listeners) | paste -s -d ' ')"
    [[ -z "${stack_listeners}" ]] && return 0
    DETAIL="the host listened on ${stack_listeners} while the stack ran, and not before or after"
    return 1
}

show_containers() {
    local name
    echo "-- ${layout}: the containers, and the last lines of their logs"
    compose "${project}" ps -a || true
    for name in "${containers[@]}"; do
        echo "-- ${project}-${name}"
        docker logs --tail 25 "${project}-${name}" 2>&1 || true
    done
}

run_layout() {
    local layout="$1" project="${SMOKE_PROJECT}-$1" tree host env client password deadline
    local platform="${1%-*}" pushgateway=off ipv6=on inet6=on seccomp="" nginx_image title
    local listeners_before listeners_up new_listeners on_host project_removed=0 layout_failed=0 service image id try
    local -a node_jobs ids services=("${SERVICES[@]}") containers=("${CONTAINERS[@]}")
    # The addresses of a local client, and those of a client that is not.
    local -a local_hosts=(127.0.0.1 '[::1]') node_hosts=("${NODE_IPV4}" "[${NODE_IPV6}]")
    tree="${TMP}/${project}/tree"
    host="${TMP}/${project}/host"
    env="${TMP}/${project}/env"
    client="${project}-client"
    if [[ "${platform}" == pcs ]]; then
        node_jobs=(login_node prometheus_server)
        title="AWS PCS layout"
    else
        node_jobs=(prometheus_server)
        title="ParallelCluster layout"
    fi
    if [[ "${layout}" == *-pushgateway ]]; then
        pushgateway=on
        PROFILES["${project}"]=pushgateway
        services+=(pushgateway)
        containers+=(pushgateway)
        node_jobs+=(pushgateway)
        title+=" with the Pushgateway on"
    fi
    if [[ "${layout}" == *-noipv6 ]]; then
        ipv6=off
        local_hosts=(127.0.0.1)
        node_hosts=("${NODE_IPV4}")
        title+=" on a node where IPv6 is switched off"
    fi
    if [[ "${layout}" == *-noinet6 ]]; then
        ipv6=off inet6=off seccomp="seccomp=${NO_INET6_PROFILE}"
        local_hosts=(127.0.0.1)
        node_hosts=("${NODE_IPV4}")
        title+=" on a kernel without the IPv6 address family"
    fi
    echo "== ${title} (project ${project})"
    mkdir -p "${TMP}/${project}" "${env}"
    render "${platform}" "${tree}" "${pushgateway}" "${inet6}"
    # What the installer writes for Compose before it starts the stack: the
    # root URL of a node without Cognito (refresh-grafana-cognito.sh), and
    # the empty file of a node without a proxy. On a node they are in
    # /run/grafana-secrets and /etc/aws-parallelcluster-monitoring, where
    # root's Compose reads them. This Compose runs as an ordinary user.
    printf 'GF_SERVER_ROOT_URL=https://localhost:8443/grafana/\n' > "${env}/cognito.env"
    : > "${env}/proxy.env"
    if [[ "${ipv6}" == on ]]; then
        write_override "${project}" "${host}" "${env}" 0
    else
        write_override "${project}" "${host}" "${env}" 1 "${seccomp}"
    fi
    check_override "${project}" "${seccomp}"
    for service in "${services[@]}"; do
        image="$(jq -r --arg s "${service}" '.services[$s].image' "${TMP}/${project}/merged.json")"
        pull_image "${image}"
        if [[ "${service}" == grafana ]]; then HELPER_IMAGE="${image}"; fi
        if [[ "${service}" == nginx ]]; then nginx_image="${image}"; fi
    done
    password="$(openssl rand -hex 16)"
    printf '%s' "${password}" | make_host_dirs "${host}"

    listeners_before="$(host_listeners)"
    PROJECTS+=("${project}")
    if ! compose "${project}" up -d --pull never "${services[@]}"; then
        show_containers
        fail "${layout}: docker compose could not start the stack"
    fi
    # The client of the checks, in the stack's network namespace.
    for try in 1 2 3 4 5; do
        docker run -d --name "${client}" --network "container:${project}-nginx" --entrypoint /bin/sleep \
            "${HELPER_IMAGE}" 3600 >/dev/null 2>&1 && break
        docker rm -f "${client}" >/dev/null 2>&1 || true
        if [[ "${try}" == 5 ]]; then
            show_containers
            fail "${layout}: no container can join the network namespace of ${project}-nginx: nginx doesn't stay up"
        fi
        sleep 2
    done
    if ! add_node_addresses; then
        show_containers
        fail "${layout}: no container could add the node's addresses to the network namespace of ${project}-nginx"
    fi
    deadline=$((SECONDS + WAIT))

    check 1 "nginx serves the landing page" landing_page
    check 2 "/grafana/api/health answers 200: nginx reaches Grafana's Unix socket" grafana_health
    listeners_up="$(host_listeners)"
    check 3 "the admin signs in with the password file, and Grafana lists the $(find "${tree}/grafana/dashboards" -name '*.json' | wc -l) dashboards of the layout" dashboards_listed
    check 4 "Grafana's log has no provisioning error, and both data sources exist" grafana_provisioned
    check 20 "Grafana Live is off: the frontend settings say liveEnabled false, so no page asks for the websocket that nginx doesn't forward" grafana_live_off
    check 5 "a query through Grafana's Prometheus data source returns series" query_through_grafana
    check 6 "Prometheus is ready, every rule of prometheus/rules/ is loaded and evaluates without an error, and the configuration loaded" prometheus_loaded
    check 7 "the targets on the node itself are up: ${node_jobs[*]}" targets_up
    if [[ "${pushgateway}" == on ]]; then
        check 8 "/pushgateway/-/ready answers" pushgateway_ready
    else
        check 8 "the Pushgateway is off: /pushgateway/-/ready answers 404, and Prometheus has no target on its port" pushgateway_off
    fi
    check 9 "Prometheus runs under the memory limit of compose/head.yml, ${PROMETHEUS_MEMORY_LIMIT%m} MiB: its Go memory limit is 90% of it" memory_limit
    # The checks from here on look once. The stack is up by now, the reload
    # of check 12 changes what nginx runs, and waiting would hide a restart.
    deadline=0
    if [[ "${ipv6}" == on ]]; then
        check 10 "a local client gets the same answers over IPv4 and over IPv6, at ${local_hosts[*]}" local_client
    else
        check 10 "a local client gets its answers over IPv4, at ${local_hosts[*]}, and nothing answers at [::1]" local_client
    fi
    check 11 "a client that is not local gets them too, but 403 from Prometheus and from a Pushgateway that is on, at ${node_hosts[*]}" remote_client
    if [[ "${inet6}" == on ]]; then
        check 12 "a reload gives a running nginx the IPv6 listener of port 443, in the same container" upgrade_by_reload
        check 18 "a reload that can't take effect, as when another process holds [::]:443, fails with the installer's error while nginx serves on, and takes effect once the port is free" reload_that_cannot_take_effect
    else
        check 12 "a reload of the rendered file takes effect: new worker processes, the same container, IPv4 listeners only" reload_ipv4_only
    fi
    check 19 "the installer's signal reloads Prometheus: the image's kill, run inside the container, and the same process afterwards" prometheus_reloads
    check 13 "the stack listens on $(stack_listeners), and on no other port" listeners_as_listed
    check 14 "no container restarted or exited" containers_stayed_up
    check 15 "every location of the nginx configuration reaches a service" locations_served
    check 17 "Grafana runs the version that compose/head.yml pins, with its settings: no usage reports, no update checks, the Secure cookie, Metrics Drilldown at its version, the four other apps off, HTTP on its socket only" grafana_runs_its_pin

    on_host=""
    mapfile -t ids < <(compose "${project}" ps -a -q)
    for id in "${client}" "${ids[@]}"; do
        on_host+="$(docker inspect -f '{{.Name}} {{.HostConfig.NetworkMode}} {{len .HostConfig.PortBindings}}' "${id}" \
            | awk '($2 != "none" && $2 !~ /^container:/) || $3 != 0 { printf "%s has the network mode %s and %s published ports; ", $1, $2, $3 }')"
    done
    [[ ${#ids[@]} -eq ${#services[@]} ]] || on_host+="the project has ${#ids[@]} containers, not ${#services[@]}; "
    new_listeners="$(comm -12 <(printf '%s\n' "${listeners_up}") <(host_listeners) \
        | comm -13 <(printf '%s\n' "${listeners_before}") -)"
    if [[ "${layout_failed}" == 1 ]]; then show_containers; fi
    if remove_project "${project}" >/dev/null 2>&1; then project_removed=1; fi
    check 16 "no container is on the host network or publishes a port, and the host got no listening socket with the stack" off_the_host
}

for tool in docker jq openssl ss; do
    command -v "${tool}" >/dev/null || fail "this script needs docker, jq, openssl and ss: ${tool} is missing"
done
[[ -f compose/head.yml ]] || fail "run this script from the repository root"
[[ $# -gt 0 ]] || set -- pc pcs pc-pushgateway pc-noipv6 pc-noinet6
for layout in "$@"; do
    case "${layout}" in
        pc|pcs|pc-pushgateway|pcs-pushgateway|pc-noipv6|pcs-noipv6|pc-noinet6|pcs-noinet6) ;;
        *) fail "usage: $0 [pc|pcs|pc-pushgateway|pcs-pushgateway|pc-noipv6|pcs-noipv6|pc-noinet6|pcs-noinet6]..." ;;
    esac
done
"${COMPOSE_CMD[@]}" version
for layout in "$@"; do
    run_layout "${layout}"
done
echo "== ${checks} checks, ${failed} failed"
[[ "${failed}" == 0 ]]
