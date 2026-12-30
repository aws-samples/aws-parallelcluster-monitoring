#!/bin/bash
# Platform detection (parallelcluster|pcs) in installer/platform/platform.sh
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Main OS-aware installer. post-install.sh runs it on ParallelCluster head
# and compute nodes, AWS PCS login and compute nodes, and Amazon RES
# desktops.
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=installer/common.sh
. "${SCRIPT_DIR}/common.sh"
# A cluster whose only way out is a proxy: the one of the environment, or
# the one that an earlier run saved (monitoring_proxy). Before the first
# request, so that those to the instance metadata service and to the stack
# on 127.0.0.1 stay direct.
monitoring_proxy
# The component that a failure names, for post-install.sh
# --compute-failure=continue (installing_component): the checks of the
# platform, the node and the OS, up to the container runtime.
installing_component installer

# Detect platform (ParallelCluster or PCS) and source its config.
# shellcheck source=installer/platform/platform.sh
. "${SCRIPT_DIR}/platform/platform.sh"
detect_platform

MONITORING_DIR_NAME="aws-parallelcluster-monitoring"
# Derive MONITORING_HOME from where this script actually lives (the extracted
# tree's installer/ dir → its parent), so it works wherever post-install.sh
# extracted it. NOTE: this must be node-LOCAL (post-install.sh uses /opt), never
# the shared /home — see the Stale-file-handle note in post-install.sh.
MONITORING_HOME="$(cd "${SCRIPT_DIR}/.." && pwd)"
export MONITORING_HOME MONITORING_DIR_NAME

log "Platform: ${PLATFORM}"
log "Node type: ${PLATFORM_NODE_TYPE}"
# post-install.sh reads this file when the install fails, to apply
# --compute-failure=continue only on compute nodes. A RES desktop runs the
# compute exporters, but ComputeNodeNotMonitored covers only the
# ec2_instances job, so a failure kept there with node_exporter down would
# show nowhere in monitoring: the desktop is named apart, and its failures
# stay fatal.
if [[ -n "${MONITORING_NODE_TYPE_FILE:-}" ]]; then
    if [[ "${PLATFORM}" == res ]]; then
        printf 'RES desktop\n' > "${MONITORING_NODE_TYPE_FILE}"
    else
        printf '%s\n' "${PLATFORM_NODE_TYPE}" > "${MONITORING_NODE_TYPE_FILE}"
    fi
fi
# An AWS PCS node whose monitoring-role tag is none is left out on purpose:
# nothing is installed, Docker included, and the run succeeds.
if [[ "${PLATFORM_NODE_TYPE}" == none ]]; then
    log "The monitoring-role tag of this node is none: nothing is installed"
    exit 0
fi
# post-install.sh --offline: only compute nodes can boot from what a custom
# AMI holds. Head and login nodes download, install packages and pull images.
if [[ "${MONITORING_OFFLINE:-0}" == 1 ]]; then
    [[ "${PLATFORM_NODE_TYPE}" == compute ]] \
        || die "Offline mode (--offline) supports compute nodes only, and this is a ${PLATFORM_NODE_TYPE} node. Remove --offline from this node's arguments"
    log "Offline mode: using the AMI's container runtime and images; no downloads, package installs or image pulls"
fi
log "Cluster: ${PLATFORM_CLUSTER_NAME}"
log "Monitoring home: ${MONITORING_HOME}"
# post-install.sh --imds-root-only (MONITORING_IMDS_ROOT_ONLY=1) is for AWS
# PCS login nodes, where the head and login branch below applies it. On
# ParallelCluster the cluster configuration has Imds/Secured for the head
# node, and compute nodes and desktops are left as they are.
if [[ "${MONITORING_IMDS_ROOT_ONLY:-0}" == 1 && "${PLATFORM}:${PLATFORM_NODE_TYPE}" != pcs:login ]]; then
    warn "--imds-root-only applies to AWS PCS login nodes only: it changes nothing on this node (platform ${PLATFORM}, node type ${PLATFORM_NODE_TYPE})"
fi

# ---------------------------------------------------------------------------
# 1. Install docker + compose plugin for this OS.
# ---------------------------------------------------------------------------
detect_os
os_script="$(pick_os_script "${SCRIPT_DIR}/os")"
[[ -n "${os_script}" && -r "${os_script}" ]] \
    || die "Unsupported OS: ${OS_ID} ${OS_VERSION_ID}. Supported: amzn2, amzn2023, ubuntu 22.04/24.04/26.04, rhel/rocky/alma/centos-stream 9.x/10.x"

# Fast path: if the container runtime is already baked into the AMI (custom
# AMI) or was installed by a previous run, skip the whole per-OS bootstrap
# (docker install + ~34MB compose plugin download). This is the bulk of a
# compute node's monitoring boot overhead on a pre-baked AMI. `docker start`
# is a no-op if it's already running; it fails harmlessly (|| true) when
# docker isn't installed yet, and we fall through to the OS bootstrap.
installing_component container-runtime
systemctl start docker >/dev/null 2>&1 || true
if docker_runtime_ready; then
    log "Container runtime already present (pre-baked AMI) — skipping OS bootstrap (${os_script##*/})"
    systemctl enable docker >/dev/null 2>&1 || true
    # The skipped OS bootstrap is what installs jq on head/login nodes.
    case "${PLATFORM_NODE_TYPE}" in head|login) ensure_jq ;; esac
elif [[ "${MONITORING_OFFLINE:-0}" == 1 ]]; then
    die "Offline mode: Docker and the Docker Compose plugin aren't usable on this node, and offline mode doesn't install them. Use an AMI built with parallelcluster-setup/build-ami.sh"
else
    log "Running OS bootstrap: ${os_script}"
    # shellcheck disable=SC1090
    . "${os_script}"
fi
# After the bootstrap or the fast path: a failure here only warns.
add_user_to_docker_group

verify_docker

# The cost collector needs python3 3.7 or later: fail before the stack is
# configured when the node can't provide it.
case "${PLATFORM_NODE_TYPE}" in head|login) require_python3 ;; esac

# ---------------------------------------------------------------------------
# 2. Node-type-specific configuration.
# ---------------------------------------------------------------------------
case "${PLATFORM_NODE_TYPE}" in

    head|login)
        log "Configuring HeadNode"

        # Only root and the containers that call AWS (prometheus, grafana,
        # cloudwatch-exporter) may read the instance-role credentials. They get
        # this group through group_add in compose/head.yml, which needs the
        # numeric GID because the group name doesn't exist inside them.
        getent group "${CREDS_GROUP}" >/dev/null || groupadd --system "${CREDS_GROUP}"
        creds_gid="$(getent group "${CREDS_GROUP}" | cut -d: -f3)"
        [[ -n "${creds_gid}" ]] || die "Could not resolve the GID of group ${CREDS_GROUP}"

        # Extract context from chef dna.json and CloudFormation.

        chown "${PLATFORM_USER}:${PLATFORM_USER}" -R "${MONITORING_HOME}"
        # But not nginx's TLS key and certificate, which are root's and
        # stay across runs (install_nginx_tls): give them back at once.
        if [[ -d "${MONITORING_HOME}/nginx/ssl" ]]; then
            chown -R root:root "${MONITORING_HOME}/nginx/ssl"
        fi
        chmod +x "${MONITORING_HOME}/custom-metrics/"*

        # Each script of custom-metrics/ is installed in /usr/local/bin by
        # name, as root, where it is set up (below, and install_efa_collector
        # in common.sh). Earlier releases copied the whole directory there
        # first, with the tree's owner: an in-place upgrade copied back a
        # script that the new release no longer had.

        # The cost collector runs from a systemd timer (install_cost_collector,
        # below). Remove the cron entry and script of older releases.
        remove_legacy_cost_collector

        # The placeholders of the tree. The dashboards take what they show
        # from Prometheus's labels, through Grafana variables: the installer
        # writes nothing into them, but into the Cluster Logs dashboard
        # (configure_logs_dashboard, below). The Region goes into
        # prometheus.yml, cloudwatch-exporter/config.yml and
        # grafana/datasources/datasource.yml.
        # The size cap on Prometheus data (prometheus_retention_size). Read it
        # before prometheus.yml changes, so an invalid value stops the install
        # with the file as the last good run left it.
        prometheus_retention="$(prometheus_retention_size)"
        # The memory limit of the prometheus container
        # (prometheus_memory_limit), read here for the same reason, and
        # while the Prometheus of the last install still runs: an upgrade
        # doesn't put it under a limit that it already exceeds.
        prometheus_memory="$(prometheus_memory_limit)"
        # Whether the Pushgateway runs (pushgateway_choice): off unless
        # --pushgateway=on, or an earlier run, turned it on. Read here for
        # the same reason.
        pushgateway="$(pushgateway_choice)"
        # Pick the right Prometheus config for the platform.
        if [[ "${PLATFORM}" == "pcs" ]]; then
            cp "${MONITORING_HOME}/prometheus/prometheus-pcs.yml" \
               "${MONITORING_HOME}/prometheus/prometheus.yml"
            sed -i "s|__SLURMCTLD_IP__|${PCS_SLURMCTLD_IP}|g"     "${MONITORING_HOME}/prometheus/prometheus.yml"
            sed -i "s|__PCS_CLUSTER_ID__|${PCS_CLUSTER_ID}|g"     "${MONITORING_HOME}/prometheus/prometheus.yml"
            # This login node's compute node group, whose instances EC2 service
            # discovery drops; 'none' (no group) for a login node launched
            # outside PCS. pcs.sh validated the ID.
            sed -i "s|__PCS_LOGIN_NODE_GROUP_ID__|${PCS_NODE_GROUP_ID:-none}|g" "${MONITORING_HOME}/prometheus/prometheus.yml"
            # Login node instance ID for the static scrape target:
            # installer/platform/pcs.sh read it from IMDS, and checked it.
            login_id="${PCS_INSTANCE_ID:-}"
            if [[ -z "${login_id}" ]]; then
                login_id=unknown
                warn "Could not read this instance's ID from IMDS: the series of this login node carry instance_id=\"unknown\" until the installer runs again and reads it"
            fi
            sed -i "s|__LOGIN_INSTANCE_ID__|${login_id}|g"         "${MONITORING_HOME}/prometheus/prometheus.yml"
        else
            sed -i "s|__PC_CLUSTER_NAME__|${PLATFORM_CLUSTER_NAME}|g" "${MONITORING_HOME}/prometheus/prometheus.yml"
            # Slurm metrics: slurmctld's native metrics when it serves them,
            # the Slurm exporter otherwise (docs/slurm-metrics.md). Written
            # before the stack starts; re-runs load it when Prometheus
            # reloads at the end.
            detect_slurm_metrics_source
            set_slurm_scrape_jobs "${MONITORING_HOME}/prometheus/prometheus.yml" \
                "${MONITORING_HOME}/prometheus/scrape-slurm-${SLURM_METRICS_SOURCE}.yml" || {
                warn "${MONITORING_HOME}/prometheus/prometheus.yml has no slurm_metrics block (the lines '  # BEGIN slurm_metrics' and '  # END slurm_metrics'): keeping its Slurm scrape jobs as they are and using the Slurm exporter"
                SLURM_METRICS_SOURCE=exporter
            }
        fi
        # The Pushgateway's scrape job and nginx route, and the Compose
        # profile of its container: all three with the Pushgateway on, none
        # of them otherwise (set_pushgateway). On AWS PCS the file is a new
        # copy of the template; on ParallelCluster an in-place re-run finds
        # the block as the last run left it.
        set_pushgateway "${pushgateway}"
        # nginx's IPv6 listeners, only where the kernel has the IPv6
        # address family: on a kernel without it, as one booted with
        # ipv6.disable=1, nginx can't open them and doesn't start
        # (kernel_has_ipv6_family, nginx_ipv6_listeners). Before the stack
        # starts; a run on a kernel that has the family again restores them.
        if kernel_has_ipv6_family; then nginx_ipv6=on; else nginx_ipv6=off; fi
        nginx_ipv6_listeners "${MONITORING_HOME}/nginx/conf.d/nginx.conf" "${nginx_ipv6}"
        # Amazon RES (Research and Engineering Studio) VDI discovery — opt-in.
        # With a RES environment name, add the res_instances scrape job, so
        # RES desktops populate the RES Node List / Details dashboards. The
        # name is RES_ENVIRONMENT_NAME, or the one that an earlier run saved
        # (res_environment_name), so re-runs and upgrades keep the job
        # without the variable. Each run with a name replaces the job
        # (add_res_scrape_job), with the same name or a new one; a run
        # without one leaves prometheus.yml as it is. Non-RES deployments
        # are completely unchanged. Added BEFORE the region substitution
        # below so the snippet's __AWS_REGION__ is resolved too.
        res_env_name="$(res_environment_name)"
        if [[ -n "${res_env_name}" && -f "${MONITORING_HOME}/prometheus/prometheus-res.yml" ]]; then
            log "RES discovery enabled for environment: ${res_env_name}"
            add_res_scrape_job "${MONITORING_HOME}/prometheus/prometheus.yml" \
                "${MONITORING_HOME}/prometheus/prometheus-res.yml" "${res_env_name}"
        fi
        sed -i "s/__AWS_REGION__/${PLATFORM_REGION}/g"        "${MONITORING_HOME}/prometheus/prometheus.yml"
        sed -i "s/__AWS_REGION__/${PLATFORM_REGION}/g"        "${MONITORING_HOME}/cloudwatch-exporter/config.yml"
        sed -i "s/__AWS_REGION__/${PLATFORM_REGION}/g"        "${MONITORING_HOME}/grafana/datasources/datasource.yml"
        sed -i "s|__MONITORING_HOME__|${MONITORING_HOME}|g" "${MONITORING_HOME}/compose/head.yml"
        sed -i "s|__CREDS_GID__|${creds_gid}|g" "${MONITORING_HOME}/compose/head.yml"
        # The memory limit of the prometheus container, read above. The sed
        # finds the line by its key, where a new tree has the placeholder
        # __PROMETHEUS_MEMORY_LIMIT__ and an in-place re-run the limit of
        # the last run, so every run sets it. No other service of
        # compose/head.yml has such a line.
        if grep -q -E '^ *mem_limit: ' "${MONITORING_HOME}/compose/head.yml"; then
            sed -i -E "s|^( *mem_limit: ).*$|\1${prometheus_memory}|" "${MONITORING_HOME}/compose/head.yml"
            log "Prometheus may use up to ${prometheus_memory%m} MiB of memory"
        else
            warn "compose/head.yml has no mem_limit line; Prometheus's memory has no limit"
        fi
        # Size cap on Prometheus data, read above. The sed keeps the anchor
        # comment, so an in-place re-run sets the cap again.
        if grep -q -E '^ *size: [^ ]+ +# __PROMETHEUS_RETENTION_SIZE__$' "${MONITORING_HOME}/prometheus/prometheus.yml"; then
            sed -i -E "s|^( *size: )[^ ]+( +# __PROMETHEUS_RETENTION_SIZE__)$|\1${prometheus_retention}\2|" \
                "${MONITORING_HOME}/prometheus/prometheus.yml"
            log "Prometheus keeps 15 days of data, or less once it reaches ${prometheus_retention}"
        else
            warn "prometheus.yml has no retention size line; Prometheus data has no size cap"
        fi

        # Deploy platform-specific dashboards alongside the shared ones.
        # The per-platform subdir is named 'pcluster' / 'pcs' (NOT the
        # ${PLATFORM} value, which is 'parallelcluster' / 'pcs') — map it.
        # Grafana provisions the dashboards directory RECURSIVELY, so after
        # copying the platform's *.json up to the root we must remove BOTH
        # the pcs/ and pcluster/ subdirectories — otherwise the copied
        # dashboards exist twice (root + subdir), Grafana sees duplicate
        # UIDs, and refuses to save ANY provisioned dashboard ("the same UID
        # is used more than once" → "no database write permissions because
        # of duplicates"). Removing the active platform's subdir is just as
        # important as removing the other platform's.
        case "${PLATFORM}" in
            parallelcluster) dash_subdir="pcluster" ;;
            pcs)             dash_subdir="pcs" ;;
            *)               dash_subdir="" ;;
        esac
        if [[ -n "${dash_subdir}" && -d "${MONITORING_HOME}/grafana/dashboards/${dash_subdir}" ]]; then
            cp -f "${MONITORING_HOME}/grafana/dashboards/${dash_subdir}/"*.json \
                  "${MONITORING_HOME}/grafana/dashboards/" 2>/dev/null || true
        fi
        rm -rf "${MONITORING_HOME}/grafana/dashboards/pcs" \
               "${MONITORING_HOME}/grafana/dashboards/pcluster"

        # Cluster Logs dashboard (ParallelCluster only): wired to the
        # cluster's CloudWatch log group, or removed when the cluster has
        # none (configure_logs_dashboard in common.sh).
        logs_dash="${MONITORING_HOME}/grafana/dashboards/logs.json"
        if [[ "${PLATFORM}" == "parallelcluster" && -f "${logs_dash}" ]]; then
            configure_logs_dashboard "${logs_dash}" /etc/chef/dna.json
        fi

        # Self-signed TLS key and certificate for nginx, for localhost (SSM
        # port forwarding), the node's host name and its private address.
        # The pair of an earlier run is kept while the node's names and
        # addresses are the same, and both files belong to root
        # (install_nginx_tls in common.sh).
        install_nginx_tls "${MONITORING_HOME}/nginx"

        # -------------------------------------------------------------
        # Grafana admin password: generate random, write to SSM SecureString,
        # set up a systemd timer to materialize it into a mounted file.
        # Idempotent: if the SSM parameter already exists we reuse it (so
        # subsequent runs / updates don't break existing logins).
        # -------------------------------------------------------------
        GRAFANA_SSM_PARAM="/${PLATFORM}/${PLATFORM_CLUSTER_NAME}/grafana/admin-password"
        if aws ssm get-parameter --region "${PLATFORM_REGION}" --name "${GRAFANA_SSM_PARAM}" --with-decryption >/dev/null 2>&1; then
            log "Reusing existing Grafana password in ${GRAFANA_SSM_PARAM}"
        else
            log "Generating new Grafana admin password, storing in ${GRAFANA_SSM_PARAM}"
            # Keep the password out of the trace (see xtrace_suspend), and
            # off every command line: each local account can read the
            # arguments of a running process. The AWS CLI reads the value
            # from a file that only root can read (mktemp creates it with
            # mode 0600), on tmpfs, which is removed right after, also when
            # the call fails. No variable holds the password.
            { xtrace_suspend; } 2>/dev/null
            password_file="$(mktemp -p /run grafana-admin-password.XXXXXX)"
            trap 'rm -f "${password_file}"' EXIT
            openssl rand -hex 16 | tr -d '\n' > "${password_file}"
            aws ssm put-parameter --region "${PLATFORM_REGION}" \
                --name "${GRAFANA_SSM_PARAM}" \
                --type SecureString \
                --value "file://${password_file}" \
                --tags "Key=${PLATFORM}:cluster-name,Value=${PLATFORM_CLUSTER_NAME}" \
                --no-overwrite >/dev/null
            rm -f "${password_file}"
            trap - EXIT
            { xtrace_restore; } 2>/dev/null
        fi

        # Install the Grafana password refresh timer.
        install -m 0755 "${MONITORING_HOME}/custom-metrics/refresh-grafana-password.sh" /usr/local/bin/
        install -m 0644 "${MONITORING_HOME}/systemd/grafana-password-refresh.service" /etc/systemd/system/
        install -m 0644 "${MONITORING_HOME}/systemd/grafana-password-refresh.timer" /etc/systemd/system/
        systemctl daemon-reload
        # Run once immediately so the file exists before Grafana starts.
        /usr/local/bin/refresh-grafana-password.sh
        systemctl enable --now grafana-password-refresh.timer
        log "Grafana password refresh timer active"

        # -------------------------------------------------------------
        # Grafana's root URL and the optional Cognito SSO (cognito/README.md).
        # refresh-grafana-cognito.sh reads the SecureString JSON in
        # /<platform>/<cluster>/grafana/cognito and writes
        # /run/grafana-secrets/cognito.env and, with Cognito, the client
        # secret file. /run is tmpfs, so grafana-cognito-refresh.service
        # runs the script again at every boot. Without the parameter, or
        # when it can't be read, Grafana offers only the local admin login.
        # The script runs in its own process, so the client secret stays out
        # of this script's trace.
        # -------------------------------------------------------------
        COGNITO_SSM_PARAM="/${PLATFORM}/${PLATFORM_CLUSTER_NAME}/grafana/cognito"
        cognito_unit_env=/etc/aws-parallelcluster-monitoring/grafana-cognito.env
        install -d -m 0755 /etc/aws-parallelcluster-monitoring
        printf 'COGNITO_SSM_PARAM=%s\nREGION=%s\n' "${COGNITO_SSM_PARAM}" "${PLATFORM_REGION}" \
            > "${cognito_unit_env}.new"
        chmod 0644 "${cognito_unit_env}.new"
        mv -f "${cognito_unit_env}.new" "${cognito_unit_env}"
        install -m 0755 "${MONITORING_HOME}/custom-metrics/refresh-grafana-cognito.sh" /usr/local/bin/
        install -m 0644 "${MONITORING_HOME}/systemd/grafana-cognito-refresh.service" /etc/systemd/system/
        systemctl daemon-reload
        systemctl enable grafana-cognito-refresh.service
        COGNITO_SSM_PARAM="${COGNITO_SSM_PARAM}" REGION="${PLATFORM_REGION}" \
            /usr/local/bin/refresh-grafana-cognito.sh \
            || warn "Cognito SSO is off: see the error above. Grafana offers only the local admin login"

        # AWS credentials for the containers that call AWS: prometheus (EC2
        # service discovery), grafana (CloudWatch) and cloudwatch-exporter.
        # ParallelCluster's Imds.Secured=true blocks IMDS from non-root
        # processes (including containers). This timer runs as root on the
        # host, fetches the role's credentials from IMDS every 5 minutes, and
        # writes them to /run/prometheus-ec2-creds/process.json, which is
        # bind-mounted into the three containers. Their AWS SDKs read it
        # through credential_process (the configuration that
        # install_aws_config installs) and read it again when the credentials
        # expire, so a new key needs no restart.
        install -m 0755 "${MONITORING_HOME}/custom-metrics/refresh-ec2-credentials.sh" /usr/local/bin/
        install -m 0644 "${MONITORING_HOME}/systemd/prometheus-creds-refresh.service" /etc/systemd/system/
        install -m 0644 "${MONITORING_HOME}/systemd/prometheus-creds-refresh.timer" /etc/systemd/system/
        systemctl daemon-reload
        # Both before the containers start: an AWS SDK that starts without
        # the configuration falls back to IMDS (see compose/aws-config).
        install_aws_config
        /usr/local/bin/refresh-ec2-credentials.sh
        systemctl enable --now prometheus-creds-refresh.timer
        log "EC2 credential refresh timer active"

        # post-install.sh --imds-root-only, on an AWS PCS login node, where
        # every cluster user has an account: only root may reach the instance
        # metadata service, and with it the credentials of the node's role
        # (custom-metrics/imds-root-only.sh). What the stack needs the role
        # for runs as root, and the containers read the file that the timer
        # above writes. The script runs here, so that its messages are in
        # the install log and a rule that can't be put in place fails the
        # install, and its unit runs it again at every boot: the option
        # stays on through later runs without it, until the unit is disabled.
        if [[ "${MONITORING_IMDS_ROOT_ONLY:-0}" == 1 && "${PLATFORM}" == pcs ]]; then
            install -m 0755 "${MONITORING_HOME}/custom-metrics/imds-root-only.sh" /usr/local/bin/monitoring-imds-root-only.sh
            install -m 0644 "${MONITORING_HOME}/systemd/aws-parallelcluster-monitoring-imds.service" /etc/systemd/system/
            systemctl daemon-reload
            /usr/local/bin/monitoring-imds-root-only.sh \
                || die "--imds-root-only: the firewall rule that keeps other users from the instance metadata service is not in place (see the lines above): every account on this node can still use the node's role"
            systemctl enable --now aws-parallelcluster-monitoring-imds.service \
                || die "--imds-root-only: could not enable aws-parallelcluster-monitoring-imds.service: the firewall rule is in place now, and a reboot drops it"
            log "Only root can reach the instance metadata service on this login node (--imds-root-only). To turn that off: sudo systemctl disable --now aws-parallelcluster-monitoring-imds.service"
        fi

        # compose/head.yml gives prometheus, grafana and cloudwatch-exporter
        # the saved proxy (monitoring_proxy) as an env_file, and Compose
        # refuses a file that doesn't exist: a node without a proxy gets an
        # empty one.
        if [[ ! -e "${MONITORING_ETC_DIR}/proxy.env" ]]; then
            install -d -m 0755 "${MONITORING_ETC_DIR}"
            install -m 0644 /dev/null "${MONITORING_ETC_DIR}/proxy.env" \
                || die "Could not create ${MONITORING_ETC_DIR}/proxy.env, which compose/head.yml names"
        fi

        # Start the monitoring stack. Bind-mount source paths are resolved by
        # the __MONITORING_HOME__ substitution above (node-local /opt path), so
        # no compose env file is needed.
        install_grafana_socket_dir
        cd "${MONITORING_HOME}"
        release_web_ports_from_apache2
        release_prometheus_port_from_cockpit
        # The images that the stack's containers run now, before Compose
        # replaces them: what this release no longer runs is removed at the
        # end (remove_replaced_images).
        old_images="$(stack_images monitoring-head)"
        # The images that the node doesn't have, pulled with retries before
        # Compose starts or replaces a container (pull_missing_images). When
        # one can't be pulled, the stack is as the last install left it.
        pull_missing_images -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head \
            || die "The monitoring stack's containers were not started or updated: ${PULL_FAILED_IMAGE} could not be pulled from $(image_registry "${PULL_FAILED_IMAGE}") (see 'Network requirements' in README.md)"
        # nginx first. On an upgrade from a release whose Grafana listens on
        # 127.0.0.1:3000, the new nginx proxies /grafana/ to the socket before
        # Compose stops that Grafana, so nothing forwards to port 3000 once it
        # is free. /grafana/ answers 502 until the new Grafana listens.
        # An nginx container that restarts in a loop, as where nginx couldn't
        # start (on a kernel without the IPv6 address family, up to this
        # release), waits up to 60 s between two starts, and 'up -d' doesn't
        # start it sooner: Compose makes it again, which starts it at once. It
        # holds no port while it waits.
        if [[ "$(docker inspect -f '{{.State.Status}}' nginx 2>/dev/null)" == restarting ]]; then
            log "The nginx container is restarting, as it does when nginx can't start: it is made again, so that it starts now with this run's configuration"
            docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d --force-recreate nginx
        else
            docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d nginx
        fi
        docker compose \
            -f "${MONITORING_HOME}/compose/head.yml" \
            -p monitoring-head up -d
        wait_for_nginx
        reload_nginx
        wait_for_prometheus
        # Compose started every container. One that doesn't stay up, as
        # node-exporter when another exporter holds port 9100, leaves the
        # node without the series of its textfile collectors, the cost and
        # Slurm snapshot series among them: fail, and say which container,
        # which port and which process.
        # With the Pushgateway off, a container of it that an earlier
        # release or run left is not one of them: it is removed below.
        not_checked=""
        if [[ "${pushgateway}" != on ]]; then not_checked=pushgateway; fi
        containers_stay_up monitoring-head 10 "${not_checked}" \
            || die "These containers of the monitoring stack don't stay up: ${CONTAINERS_NOT_UP}. See the listeners on their ports and their last log lines above. When another process holds a container's port, stop it or take it out of the image, and run the installer again"

        # The Slurm snapshot (slurm-snapshot.timer, every 60 s) is the only
        # part of the stack that runs Slurm commands. It feeds the
        # job-to-node mapping (slurm_jobs.prom), the cost collector
        # (snapshot.json, so it is installed before the cost collector) and
        # the Slurm panels (slurm_snapshot.prom). Where the Slurm exporter
        # feeds the panels, the snapshot exports only its own health.
        if [[ "${PLATFORM}" == pcs ]]; then snapshot_source=native; else snapshot_source="${SLURM_METRICS_SOURCE:-exporter}"; fi
        install_slurm_snapshot "${snapshot_source}"

        # EFA hw_counters collector (head/login may itself be EFA-capable,
        # and this keeps the collector list consistent across node types).
        install_efa_collector

        # Slurm metrics source:
        #   - ParallelCluster: native OpenMetrics on slurmctld:6820 when
        #     slurmctld serves them (detect_slurm_metrics_source above); the
        #     Slurm exporter is then removed. Otherwise
        #     rivosinc/prometheus-slurm-exporter (port 9092)
        #   - PCS: native OpenMetrics on slurmctld:6817 (no extra process)
        if [[ "${PLATFORM}" == "parallelcluster" ]]; then
            if [[ "${SLURM_METRICS_SOURCE:-exporter}" == native ]]; then
                remove_slurm_exporter
            else
                install_slurm_exporter
            fi
        fi

        # Cluster cost collector (systemd timer, every 60 s). Prometheus
        # reloads its configuration last (SIGHUP, no restart) so that it
        # loads rules/cost.yml and this run's scrape jobs; a failure there
        # leaves every collector installed.
        if [[ "${pushgateway}" == on ]]; then
            delete_legacy_cost_push_group
        fi
        install_cost_collector
        reload_prometheus_load_rules
        # The Pushgateway is off: remove its container, which Compose leaves
        # alone. After the reloads of nginx and Prometheus, so that no route
        # and no scrape job points at its port once it is free.
        if [[ "${pushgateway}" != on ]]; then
            remove_pushgateway_container
        fi
        # Last: the images that this run replaced, the Pushgateway's among
        # them when it is off. An upgrade otherwise leaves each old image on
        # the disk.
        remove_replaced_images "${MONITORING_HOME}/compose/head.yml" monitoring-head "${old_images}"
        ;;

    compute)
        log "Configuring ComputeFleet node"

        # EFA hw_counters textfile collector. Compute nodes are where EFA
        # hardware lives (p4/p5/hpc6a/c5n/...); writes an empty file and is
        # a no-op on non-EFA instances.
        installing_component efa-collector
        install_efa_collector

        if has_nvidia_gpu; then
            installing_component nvidia-container-toolkit
            if [[ "${MONITORING_OFFLINE:-0}" == 1 ]]; then
                # A GPU AMI from build-ami.sh --type gpu holds the toolkit.
                command -v nvidia-ctk >/dev/null 2>&1 \
                    || die "Offline mode: the NVIDIA Container Toolkit isn't installed on this GPU node. Use an AMI built with parallelcluster-setup/build-ami.sh --type gpu"
                log "NVIDIA GPU detected — offline mode: using the NVIDIA Container Toolkit in the AMI"
            else
                # Installed unless the node has it, from a GPU AMI or an
                # earlier boot: then no download and no package manager.
                log "NVIDIA GPU detected"
                install_nvidia_container_toolkit
            fi
            # Both modes: register the NVIDIA runtime and restart Docker to
            # load it. Both are local.
            nvidia-ctk runtime configure --runtime=docker
            systemctl restart docker

            # compute.gpu.yml's dcgm counters bind-mount resolves via the
            # __MONITORING_HOME__ substitution (node-local /opt path).
            sed -i "s|__MONITORING_HOME__|${MONITORING_HOME}|g" \
                "${MONITORING_HOME}/compose/compute.gpu.yml"
            # The dcgm-exporter image and its counters file, which
            # compute.gpu.yml reads from the environment: those that this
            # run was given (post-install.sh --dcgm-exporter-image and
            # --no-gpu-profiling), or that an earlier run saved
            # (dcgm_exporter_settings). An image must be dcgm-exporter 4.9.0
            # or later, because dcgm/counters.csv uses the DCGM 4.7 field
            # names. Without one, compute.gpu.yml uses its default, 4.10.0
            # (DCGM 4.8.0), which covers B300. See #50.
            installing_component dcgm-exporter
            dcgm_exporter_settings
            compose_up_compute "${MONITORING_HOME}/compose/compute.gpu.yml"
        else
            compose_up_compute "${MONITORING_HOME}/compose/compute.yml"
        fi
        ;;

    *)
        # The platform modules give head, login, compute or none, and none
        # ended the run above.
        die "Unknown node type: ${PLATFORM_NODE_TYPE}"
        ;;
esac

# Final summary: surface the Grafana password location so users know
# how to retrieve it. This is printed AFTER everything is up so it's
# the last thing in the log.
if [[ "${PLATFORM_NODE_TYPE}" == "head" || "${PLATFORM_NODE_TYPE}" == "login" ]]; then
    log "==========================================================="
    log "Grafana admin password is in SSM Parameter Store:"
    log "  ${GRAFANA_SSM_PARAM:-/${PLATFORM}/${PLATFORM_CLUSTER_NAME}/grafana/admin-password}"
    log "Retrieve with:"
    log "  aws ssm get-parameter --region ${PLATFORM_REGION} \\"
    log "    --name /${PLATFORM}/${PLATFORM_CLUSTER_NAME}/grafana/admin-password \\"
    log "    --with-decryption --query Parameter.Value --output text"
    log "==========================================================="
fi
# This install succeeded: delete the record of a failure that an earlier run
# kept (post-install.sh --compute-failure=continue), so the
# MonitoringInstallFailed alert resolves.
if [[ -e "${INSTALL_FAILURE_TEXTFILE}" ]]; then
    rm -f "${INSTALL_FAILURE_TEXTFILE}"
    log "Deleted ${INSTALL_FAILURE_TEXTFILE}: the failure that an earlier install kept is over"
fi
# The version that this node installed, for Prometheus: node_exporter
# exports it from its textfile directory, the Monitoring Health dashboard
# shows it, and the MonitoringVersionSkew alert compares the compute nodes
# with the head or login node.
write_version_metric
log "Done."
