#!/usr/bin/env bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Smoke test of the head node's stack. It starts the containers of
# compose/head.yml that need no AWS (nginx, Grafana, Prometheus and
# node_exporter, and the Pushgateway where it is on) from this tree,
# rendered as installer/install.sh renders it, and checks that they work
# together, as a local client through nginx: with the ParallelCluster
# layout (pc), with the AWS PCS layout (pcs), and with the ParallelCluster
# layout as post-install.sh --pushgateway=on renders it (pc-pushgateway).
# The first two have the Pushgateway off, which is the default.
#
# Nothing listens on the host. compose/head.yml puts the containers on the
# host network. An override file puts them in one network namespace of
# their own, the nginx container's, which has no interface but loopback
# (network_mode: none), and the checks run from a container that joins it.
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
#   10  no container restarted or exited
#   11  every location of the nginx configuration reaches a service
#   12  no container is on the host network or publishes a port, and the
#       host got no listening socket with the stack
#
# Not covered: cloudwatch-exporter and everything that calls AWS (EC2
# service discovery, the CloudWatch data source, the Cluster Logs
# dashboard), the systemd units, the installer's own rendering (the
# installer harness has it), compute nodes and GPUs.
#
# Usage: .github/ci/smoke-head-stack.sh [LAYOUT]...   (from the repository
# root; default: pc pcs pc-pushgateway). A layout is pc or pcs, and
# pc-pushgateway or pcs-pushgateway for the same with the Pushgateway on.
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
    docker rm -f "$1-client" >/dev/null 2>&1 || true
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
# the steps of installer/install.sh, with the Pushgateway on or off ($3).
render() {
    local platform="$1" tree="$2" pushgateway="$3" subdir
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
# Compose profile, so its lines count only in a layout with it on.
write_override() {
    local project="$1" host="$2" env="$3"
    cat > "${TMP}/${project}/override.yml" <<EOF
services:
  nginx:
    container_name: ${project}-nginx
    network_mode: none
    volumes:
      - '${host}/run/aws-parallelcluster-monitoring/grafana:/run/aws-parallelcluster-monitoring/grafana:ro'
  grafana:
    container_name: ${project}-grafana
    network_mode: 'service:nginx'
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
    env_file: !override
      - '${env}/proxy.env'
    volumes:
      - '${host}/run/prometheus-ec2-creds:/run/prometheus-ec2-creds:ro'
      - '${host}/etc/aws-parallelcluster-monitoring/aws:/etc/aws-parallelcluster-monitoring/aws:ro'
  pushgateway:
    container_name: ${project}-pushgateway
    network_mode: 'service:nginx'
  prometheus-node-exporter:
    container_name: ${project}-node-exporter
    network_mode: 'service:nginx'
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
check_override() {
    local project="$1" left
    compose "${project}" config --format json > "${TMP}/${project}/merged.json"
    left="$(jq -r --arg tmp "${TMP}/" --argjson services "$(printf '%s\n' "${services[@]}" | jq -R . | jq -s .)" '
        .services | to_entries[] | select(.key as $k | $services | index($k) != null)
        | .key as $k | .value
        | (if (.network_mode == "none" or .network_mode == "service:nginx") then empty
           else "\($k): network_mode \(.network_mode)" end),
          (if .ports == null then empty else "\($k): ports" end),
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
    local platform="${1%-pushgateway}" pushgateway=off title
    local listeners_before listeners_up new_listeners on_host project_removed=0 layout_failed=0 service image id try
    local -a node_jobs ids services=("${SERVICES[@]}") containers=("${CONTAINERS[@]}")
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
    echo "== ${title} (project ${project})"
    mkdir -p "${TMP}/${project}" "${env}"
    render "${platform}" "${tree}" "${pushgateway}"
    # What the installer writes for Compose before it starts the stack: the
    # root URL of a node without Cognito (refresh-grafana-cognito.sh), and
    # the empty file of a node without a proxy. On a node they are in
    # /run/grafana-secrets and /etc/aws-parallelcluster-monitoring, where
    # root's Compose reads them. This Compose runs as an ordinary user.
    printf 'GF_SERVER_ROOT_URL=https://localhost:8443/grafana/\n' > "${env}/cognito.env"
    : > "${env}/proxy.env"
    write_override "${project}" "${host}" "${env}"
    check_override "${project}"
    for service in "${services[@]}"; do
        image="$(jq -r --arg s "${service}" '.services[$s].image' "${TMP}/${project}/merged.json")"
        pull_image "${image}"
        if [[ "${service}" == grafana ]]; then HELPER_IMAGE="${image}"; fi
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
    deadline=$((SECONDS + WAIT))

    check 1 "nginx serves the landing page" landing_page
    check 2 "/grafana/api/health answers 200: nginx reaches Grafana's Unix socket" grafana_health
    listeners_up="$(host_listeners)"
    check 3 "the admin signs in with the password file, and Grafana lists the $(find "${tree}/grafana/dashboards" -name '*.json' | wc -l) dashboards of the layout" dashboards_listed
    check 4 "Grafana's log has no provisioning error, and both data sources exist" grafana_provisioned
    check 5 "a query through Grafana's Prometheus data source returns series" query_through_grafana
    check 6 "Prometheus is ready, every rule of prometheus/rules/ is loaded and evaluates without an error, and the configuration loaded" prometheus_loaded
    check 7 "the targets on the node itself are up: ${node_jobs[*]}" targets_up
    if [[ "${pushgateway}" == on ]]; then
        check 8 "/pushgateway/-/ready answers" pushgateway_ready
    else
        check 8 "the Pushgateway is off: /pushgateway/-/ready answers 404, and Prometheus has no target on its port" pushgateway_off
    fi
    check 9 "Prometheus runs under the memory limit of compose/head.yml, ${PROMETHEUS_MEMORY_LIMIT%m} MiB: its Go memory limit is 90% of it" memory_limit
    # The last three look once: waiting would hide a restart.
    deadline=0
    check 10 "no container restarted or exited" containers_stayed_up
    check 11 "every location of the nginx configuration reaches a service" locations_served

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
    check 12 "no container is on the host network or publishes a port, and the host got no listening socket with the stack" off_the_host
}

for tool in docker jq openssl ss; do
    command -v "${tool}" >/dev/null || fail "this script needs docker, jq, openssl and ss: ${tool} is missing"
done
[[ -f compose/head.yml ]] || fail "run this script from the repository root"
[[ $# -gt 0 ]] || set -- pc pcs pc-pushgateway
for layout in "$@"; do
    case "${layout}" in
        pc|pcs|pc-pushgateway|pcs-pushgateway) ;;
        *) fail "usage: $0 [pc|pcs|pc-pushgateway|pcs-pushgateway]..." ;;
    esac
done
"${COMPOSE_CMD[@]}" version
for layout in "$@"; do
    run_layout "${layout}"
done
echo "== ${checks} checks, ${failed} failed"
[[ "${failed}" == 0 ]]
