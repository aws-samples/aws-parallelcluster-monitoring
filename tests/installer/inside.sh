#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Runs inside the container that run.sh starts. It sets the node up as the
# role says, runs the scenario, and prints one "PASS|FAIL [group] <check>"
# line per check, plus "# info: ..." lines. Exit status: 0 when every check
# passes, 1 otherwise, 2 on a setup error ("SETUP-ERROR ...").
#
# ROLE and SCENARIO come from run.sh. /t is tests/installer (read-only),
# /cache holds the Compose binary and the Slurm exporter tarball that the
# installer downloads (read-only), and /w is the run's work directory:
#   tree.tar.gz    the tree under test. The curl stub serves it as the
#                  tarball of the tag localtest, which releases/latest
#                  redirects to.
#   state/         the stubs' switches and call records (see stubs/*)
#   <label>.out, <label>.err, <label>-install.log
#                  what each run of post-install.sh or install.sh printed,
#                  and its install log
#   rendered/      the prometheus.yml that the installer rendered, saved
#                  after an install, next to the tree's rules: run.sh runs
#                  promtool on each
#
# Roles:
#   pc-head, pc-compute, pc-gpu
#       AWS ParallelCluster. /etc/parallelcluster/cfnconfig names the node
#       type (HeadNode, ComputeFleet), the cluster localtest and the user,
#       and /etc/chef/dna.json the cluster's log group. No instance tags.
#       pc-gpu has /dev/nvidia0.
#   pcs-login, pcs-compute, pcs-gpu
#       AWS PCS with a launch template. The identity comes from the instance
#       tags in IMDS: pcs-cluster-id and monitoring-role=login on the login
#       node, the aws:pcs:* tags on compute nodes. pcs-gpu has /dev/nvidia0.
#   pcsla-login, pcsla-compute
#       AWS PCS in standard configuration. post-install.sh runs as a node
#       lifecycle action: PCS_CLUSTER_ID and PCS_COMPUTE_NODE_GROUP_ID in the
#       environment, no instance tags, and on pcsla-login the documented
#       '--role login' first in the arguments.
#   res-desktop
#       An Amazon RES desktop: no instance tags, and RES_ENVIRONMENT_NAME=res-a
#       in the environment.
#
# After every install, the role's checks include the version that the node
# installed, localtest, the tag that the curl stub serves: post-install.sh
# records it in the tree (.installed-ref), and the installer exports it for
# Prometheus in node_exporter's textfile directory (monitoring_version.prom,
# root, 0644).
#
# After every install on a head or login role, the role's checks include how
# the installer starts and reloads the stack (stack_checks): nginx starts
# before the rest, with the tree's nginx.conf and its IPv6 listeners (but in
# the scenario no-inet6), nginx and Prometheus reload without a restart, the
# reload of nginx gave it new worker processes, no
# container is restarted, killed, stopped or removed (but the Pushgateway's,
# through Compose, while the Pushgateway is off, which is the default), and
# the node has Grafana's socket directory, the containers' AWS configuration
# and credentials, and the Slurm snapshot. Neither the Cognito client secret
# nor the Grafana admin password may be in any output, the admin password
# reaches the AWS CLI in a root-only file and never on a command line, and
# what post-install.sh prints holds no line of the installer's shell trace,
# which is in the install log only, and there up to the installer's last
# command.
#
# At the end of every scenario: post-install.sh gives the bash that runs the
# installer BASH_XTRACEFD=3, for that trace, and that bash keeps the
# variable from the processes that the installer starts. So no captured
# output or install log holds a shell's "invalid value for trace file
# descriptor", and no docker call found the variable in its environment
# (the docker stub records the ones that do).
#
# Scenarios. "Pre-baked runtime" (state/fake-runtime): the docker stub
# answers as Docker and the Compose plugin do on an AMI that has them, so the
# installer skips the OS bootstrap, and the run needs no network.
#   default              Any role. First boot with the real OS bootstrap
#                        (dnf, yum or apt-get, Docker, the Compose plugin, and
#                        the NVIDIA Container Toolkit on the gpu roles), then
#                        a post-install.sh re-run through the fast path,
#                        with no package-manager call: on the gpu roles the
#                        toolkit is there, and is not installed again.
#                        Needs the network.
#   prebaked             Any role but the gpu ones. Pre-baked runtime. A first
#                        boot and a post-install.sh re-run, both through the
#                        fast path: the role's checks after each, and no
#                        package-manager call. On the re-run of pcsla-compute
#                        the role comes from the identity that the first run
#                        saved. On the head and login roles, the re-run
#                        finds a script in the tree's custom-metrics/ that
#                        the release doesn't have, as an in-place upgrade
#                        leaves one: it is not copied to /usr/local/bin,
#                        which holds the six files that the installer
#                        installs by name, each owned by root.
#   res-twice            pc-head, pcs-login, pcsla-login. Pre-baked runtime.
#                        A first boot without RES, then install.sh re-runs
#                        with RES_ENVIRONMENT_NAME=res-a, =res-b and without
#                        it, then a post-install.sh re-run with res-b. After
#                        each run: the number of res_instances jobs and the
#                        name they filter on. The installer saves the name
#                        (res_environment_name in installer/common.sh), so
#                        also: res.env after each run with the variable;
#                        the run without it keeps the job for res-b on
#                        every platform, and so does a last post-install.sh
#                        re-run without it. The scenario fails on v3.4.3
#                        and earlier, which didn't save the name.
#   latest-redirect      Any role. Pre-baked runtime. post-install.sh latest
#                        resolves the tag from the releases/latest redirect
#                        and installs it, with no REST API or branch request.
#   latest-unresolvable  Any role. As latest-redirect, with state/latest-down:
#                        the install fails with the lookup error after 3
#                        attempts, requests no tarball and leaves /opt alone.
#                        Then the same with --compute-failure=continue: kept
#                        (rc 0, WARN line) on pc-compute, whose cfnconfig names
#                        the node; fatal elsewhere.
#   fail-late            Any role but the gpu ones. Pre-baked runtime, with
#                        state/fail-compose-up: the installer fails after it
#                        identified the node. Without --compute-failure=continue
#                        the exit status is non-zero. With it, compute roles
#                        exit 0 (role from the node-type file) with the banner,
#                        the log tail, the WARN line and a logger call, and
#                        the head and login roles and res-desktop exit
#                        non-zero with the 'compute nodes only' line.
#                        A kept failure writes the failure record
#                        (/var/lib/prometheus/node-exporter/monitoring_install.prom,
#                        component node-exporter: the stub runs no container),
#                        and a re-run without the stub switch succeeds and
#                        deletes it.
#   fail-early           pc-compute, pcs-compute, pcsla-compute, pc-head,
#                        res-desktop. Pre-baked runtime, ref nosuchref
#                        (tarball 404): the failure comes before the
#                        installer runs. pc-compute with the option exits 0
#                        (role from cfnconfig, component download); every
#                        other role stays non-zero.
#   fail-dcgm            pc-gpu. Pre-baked runtime, the default GPU path (the
#                        real NVIDIA toolkit install, so it needs the network),
#                        with state/fail-dcgm-start: Compose fails because
#                        dcgm-exporter can't start, while node-exporter runs.
#                        Fatal without the option; with it, kept, and the
#                        record names dcgm-exporter only; a re-run without
#                        the switch deletes the record.
#   opts                 pc-compute (on al2 it runs under bash 4.2).
#                        Pre-baked runtime. Argument parsing: no arguments, an
#                        empty ref, a third positional (WARN), options before
#                        the ref, --role in every position, and unknown
#                        options, sizes, memory limits, proxy addresses
#                        and image names (exit 2, nothing fetched).
#   retention            pc-head, pcs-login, pcsla-login. Pre-baked runtime.
#                        The size cap on Prometheus data: the first boot
#                        renders the default (a quarter of /var/lib/docker's
#                        file system, in MiB); PROMETHEUS_RETENTION_SIZE=20GB
#                        on an install.sh re-run renders 20GB and saves it; a
#                        re-run without it and a post-install.sh re-run keep
#                        20GB; --prometheus-retention-size=16GB renders 16GB;
#                        20G in install.sh's environment fails before compose
#                        up; 20G on a post-install.sh run (option or
#                        environment) exits 2 before any download, and the
#                        installed tree, /usr/local/bin and the rendered files
#                        stay as they were; removing prometheus.env and
#                        re-running restores the default.
#   pushgateway          pc-head, pcs-login, pcsla-login. Pre-baked runtime.
#                        The Pushgateway, off by default. After the first
#                        boot, prometheus.yml has no pushgateway job, nginx
#                        no route to it, and Compose removes its container
#                        after the stack's 'up -d'. PUSHGATEWAY=on on an
#                        install.sh re-run adds the job with both drop rules
#                        and the route, removes nothing and saves the choice;
#                        a re-run without the variable and a post-install.sh
#                        re-run keep it on; --pushgateway=off turns it off
#                        again; --pushgateway=maybe exits 2 before any
#                        download; PUSHGATEWAY=maybe in install.sh's
#                        environment fails before compose up.
#   logs                 pc-head. Pre-baked runtime. The Cluster Logs
#                        dashboard, in four installs: in the aws-us-gov
#                        partition (its 7 Logs panels name the log group's ARN
#                        in that partition, and none names the aws
#                        partition); with CloudWatch logs off (NONE and
#                        "false" in dna.json: the dashboard is not installed);
#                        with logs on in the aws partition; and with STS down
#                        (not installed).
#   credentials          pc-head, pcs-login, pcsla-login. Pre-baked runtime.
#                        The containers' AWS credentials. After the boot,
#                        process.json holds the role's key. After the key
#                        rotates, refresh-ec2-credentials.sh writes the new
#                        key and calls neither docker nor systemctl. With
#                        IMDS down, it fails and leaves the file as it was.
#   slurm-metrics        pc-head. Pre-baked runtime. The Slurm metrics source:
#                        the Slurm exporter at the first boot; an install.sh
#                        re-run that doesn't restart it; native metrics once
#                        slurmctld serves them (state/native-metrics: five
#                        slurm_openmetrics jobs, and the exporter's unit and
#                        binary are removed); and the exporter again once it
#                        no longer does.
#   download-retry       pc-head, pc-compute (on al2 it runs under bash 4.2).
#                        Pre-baked runtime. Downloads that fail (download in
#                        post-install.sh and installer/common.sh). With
#                        state/flaky-downloads at 1 and then at 3, each
#                        download from GitHub, the tag's tarball and on
#                        pc-head the Slurm exporter, is requested again
#                        after 5 s, and after 5, 15 and 30 s, and the
#                        install succeeds. With state/downloads-down: four
#                        requests for the tag's tarball, then the error with
#                        the address, the attempts and curl's message, no
#                        request for a branch, and the installed tree as it
#                        was; with --compute-failure=continue the failure is
#                        kept on pc-compute (component download) and fatal on
#                        pc-head. On pc-head, also with only the Slurm
#                        exporter down: the installer fails with that error.
#                        A run without the switch then succeeds.
#   pull-retry           pc-head, pc-compute. Pre-baked runtime, on a node
#                        without the stack's images (state/images-missing).
#                        With state/flaky-pull at 1 and then at 2, the
#                        installer pulls each image of its Compose file
#                        again after 15 s, and after 15 and 45 s, before
#                        Compose starts the containers, and the install
#                        succeeds. A re-run on the node that now has the
#                        images pulls nothing. With state/pull-down: three
#                        pulls of the first image, one WARN line with the
#                        image, its registry, the attempts and Docker's
#                        message, and no 'compose … up'; the failure is
#                        fatal on pc-head, with the ERROR line that names
#                        the registry, and with --compute-failure=continue
#                        it is kept on pc-compute (component node-exporter).
#                        A run without the switch then succeeds.
#   apt-lock             pc-compute on the Ubuntu images. A first boot with
#                        the real OS bootstrap, while another process holds
#                        the two locks that apt-get needs, taken with
#                        fcntl as apt takes them. It gives each one back
#                        on what the install log shows, not after a time,
#                        so that a slow machine meets both locks as a fast
#                        one does: /var/lib/apt/lists/lock once the
#                        installer has said that apt-get update met it,
#                        and /var/lib/dpkg/lock-frontend 3 s after apt-get
#                        install has said that it waits for it. The install
#                        waits for both and ends with Done.: apt-get update
#                        is run again after 10 s (state/real-sleep: the
#                        sleep stub really waits), and apt-get install
#                        waits by itself. Needs the network.
#   pcs-address          pcs-login, pcsla-login. Pre-baked runtime. The
#                        address of the Slurm controller, which Prometheus
#                        on a login node scrapes (installer/platform/pcs.sh).
#                        A first boot on a cluster with IPv4 networking: one
#                        call to the PCS API, and five targets
#                        '10.0.0.10:6817'. Then, with state/slurmctld-address:
#                        ipv6, a cluster with IPv6 networking, whose
#                        privateIpAddress is empty: a second call, for the
#                        ipv6Address, five targets '[2001:db8::10]:6817',
#                        and a file that promtool accepts; empty and none,
#                        an API that gives no address: the install fails
#                        with the cluster and both answers, before any
#                        package-manager or docker call. A run without the
#                        switch then succeeds. The login node's own scrape
#                        target carries the instance ID that pcs.sh read
#                        from IMDS, with one request for it in the first
#                        boot; when IMDS doesn't give it
#                        (state/instance-id-down), the target carries
#                        instance_id: unknown, and the install warns.
#   role-tag             pcs-login. Pre-baked runtime. The monitoring-role
#                        tag of an AWS PCS node with a launch template
#                        (state/role-tag sets what IMDS gives). Login and
#                        head, which are none of login, compute and none:
#                        the install fails with the value and the three
#                        names, also with --compute-failure=continue, and
#                        makes no package-manager, docker or systemctl
#                        call. none, the tag that leaves a node out: exit
#                        status 0 with one line, no Done., nothing
#                        installed and none of those calls. Then the tag
#                        login: the stack is installed.
#   stay-up              pc-head, pcs-login, pc-compute. Pre-baked runtime.
#                        A container that Compose started and that doesn't
#                        stay up (state/crash-loop: node-exporter, as when
#                        another exporter holds port 9100, which
#                        state/listeners shows). On the head and login
#                        roles the install fails, also with
#                        --compute-failure=continue, and names the
#                        container, its status and restarts, its port and
#                        the process that holds it, after the listener's
#                        line and the container's last log lines. On
#                        pc-compute the install succeeds, with those lines,
#                        one WARN line and the same text in a logger call,
#                        and no failure record. Then the other process
#                        is gone, and the installer runs while Docker
#                        still waits before the container's next start
#                        (state/restart-wait: restarting at both reads,
#                        with the same count, and no listener): the
#                        install reads the container every 5 s until
#                        Docker has started it, checks it once more, and
#                        ends with Done., without a warning. A run without
#                        the switch then succeeds too. Every other
#                        scenario runs the same check, on containers that
#                        stay up: two reads of each, 10 s apart on a head
#                        or login node and 3 s on a compute node.
#   no-inet6             pc-head, pcs-login. Pre-baked runtime. A kernel
#                        without the IPv6 address family, as one booted with
#                        ipv6.disable=1: run.sh gives this scenario's
#                        container the seccomp profile no-inet6.json, under
#                        which every socket of the family fails with
#                        EAFNOSUPPORT. The first boot ends with Done., logs
#                        that nginx listens on ports 80 and 443 over IPv4
#                        only, and leaves nginx.conf with its two IPv6
#                        listen lines as comments, and two listen lines.
#                        Then an upgrade of a node whose nginx restarts in
#                        a loop (state/nginx-restarting), as nginx of every
#                        earlier release does there: a post-install.sh
#                        re-run reads nginx's state, logs why it makes the
#                        container again, runs 'up -d --force-recreate
#                        nginx' before the stack's 'up -d', and ends with
#                        Done., with the same nginx.conf.
#   nginx-reload         pc-head. Pre-baked runtime. A reload of nginx that
#                        doesn't take effect (state/nginx-reload-ignored: its
#                        workers stay, and it logs that it could not bind a
#                        listener), as when another process holds one of
#                        the new configuration's: the install fails, after
#                        nginx's log since the reload, without its access
#                        log, and the listeners on ports 80 and 443, with
#                        the error that says so, and before Prometheus's
#                        reload. nginx's workers were read 22 times, 0.5 s
#                        apart after the reload. Then without the switch:
#                        Done., and no wait.
#   imds-root-only       pcs-login, pcsla-login, pc-head, pcs-compute.
#                        Pre-baked runtime. post-install.sh
#                        --imds-root-only. On the AWS PCS login roles the
#                        installer puts custom-metrics/imds-root-only.sh in
#                        /usr/local/bin as monitoring-imds-root-only.sh
#                        (root, 0755) and its unit in /etc/systemd/system
#                        (root, 0644), runs the script, which adds the rule
#                        for IMDS with iptables and with ip6tables (stubs
#                        that keep the chain), enables the unit and logs
#                        one line, before it starts the stack. A second run
#                        with the option adds no rule. A run without it
#                        leaves the unit enabled and calls neither command.
#                        The unit's stop command deletes both rules. On
#                        pc-head and pcs-compute the option changes
#                        nothing: one WARN line, no file, no call.
#   proxy                pc-head, pc-compute, pcsla-login, res-desktop.
#                        Pre-baked runtime. A cluster whose only way out is
#                        a proxy. A first boot with
#                        HTTPS_PROXY=http://proxy.example.com:3128 and
#                        NO_PROXY=10.0.0.11 in the environment, as
#                        ParallelCluster gives a custom action the cluster's
#                        proxy: the installer saves the six proxy variables
#                        in /etc/aws-parallelcluster-monitoring/proxy.env
#                        (root, 0644), with localhost, 127.0.0.1 and
#                        169.254.169.254 after NO_PROXY's own entry, and
#                        every request of curl to 127.0.0.1 and to the
#                        instance metadata service has its host in no_proxy
#                        (state/curl-no-proxy). On the head and login
#                        roles, Compose accepts the rendered head.yml, in
#                        which prometheus, grafana and cloudwatch-exporter,
#                        and no other service, name the file and get its
#                        variables; each EC2 service discovery of the
#                        rendered prometheus.yml takes the proxy from the
#                        environment; and three units read the file. A
#                        re-run of install.sh and one of post-install.sh
#                        without the variable name the saved proxy and
#                        don't write the file again. A proxy that answers
#                        a download itself (state/proxy-status): after its
#                        503, once for each download from GitHub, the tag's
#                        tarball and on pc-head the Slurm exporter are
#                        requested again after 5 s, and the install
#                        succeeds; with its 503 for every request, four
#                        requests for the tag's tarball, then the error
#                        with the address, the attempts and the proxy's
#                        status; with its 403, one request and that error
#                        at once. Neither asks for a branch, and the
#                        installed tree stays as it was. On a node without the
#                        file, --proxy=http://proxy.example.com:3128 with
#                        no variable saves the same proxy. With
#                        state/images-missing and state/pull-needs-proxy, a
#                        Docker daemon that reaches no registry without the
#                        proxy: after the first pull that fails, the
#                        installer writes the daemon's drop-in, restarts
#                        Docker once, pulls that image again at once and
#                        the others once, and ends with Done. A boot
#                        without any proxy, whose pulls fail once: the head
#                        and login roles have the file, empty, the other
#                        roles have none, and Docker is neither asked for
#                        its proxy nor restarted. A boot with a proxy
#                        address that holds a user name and a password: one
#                        WARN line, nothing saved, no drop-in, and the
#                        password in no captured output, install log,
#                        record of a stub or file of the node.
#   memory               pc-head, pcs-login, pcsla-login. Pre-baked runtime.
#                        The memory limit of the prometheus container
#                        (mem_limit in compose/head.yml). The first boot
#                        renders the default, half of the node's memory in
#                        MiB, and Compose gives it to the prometheus
#                        service alone; PROMETHEUS_MEMORY_LIMIT=3GB on an
#                        install.sh re-run renders 3072m and saves it; a
#                        re-run without it and a post-install.sh re-run keep
#                        it; --prometheus-memory-limit=2048MB renders 2048m;
#                        3G in install.sh's environment fails before compose
#                        up; 3G on a post-install.sh run (option or
#                        environment) exits 2 before any download, and the
#                        node stays as it was; removing
#                        prometheus-memory.env and re-running restores the
#                        default. Then the upgrade of a node whose
#                        prometheus container has no limit, as one of an
#                        earlier release (state/prometheus-memory: 0). When
#                        Prometheus reports half of the default as its
#                        resident memory (state/prometheus-rss), the default
#                        applies. With nine tenths of it, the limit is the
#                        node's whole memory, saved, with one WARN line that
#                        gives both numbers, and a later run keeps it
#                        without asking Prometheus.
#   gpu-options          pc-gpu, pcs-gpu. Pre-baked runtime, and the NVIDIA
#                        Container Toolkit of a GPU AMI (stubs/nvidia-ctk-stub,
#                        on PATH as nvidia-ctk for this scenario only), so
#                        the run needs no network. The settings of
#                        dcgm-exporter. A first boot without an option:
#                        Compose gets an empty DCGM_EXPORTER_IMAGE and
#                        DCGM_COUNTERS_FILE=counters.csv
#                        (state/compose-up-env, which the docker stub
#                        writes), so the pinned image and every counter,
#                        and nothing is saved. A run with
#                        --dcgm-exporter-image=IMAGE and --no-gpu-profiling:
#                        the installer saves both in
#                        /etc/aws-parallelcluster-monitoring/dcgm-exporter.env
#                        (root, 0644), writes dcgm/counters-no-profiling.csv,
#                        which is dcgm/counters.csv without its ten
#                        DCGM_FI_PROF_ lines, checks that the node has the
#                        image, and gives Compose both; Compose then runs
#                        that image with that file as its counters. A
#                        post-install.sh re-run and an install.sh re-run
#                        without the options keep both, and write the file
#                        again in the new tree. MONITORING_GPU_PROFILING=on
#                        on an install.sh re-run brings every counter back
#                        and keeps the image. Removing the saved file
#                        brings the defaults back. An image name that is
#                        none stops an install.sh re-run before Compose
#                        runs, and exits 2 before any download on a
#                        post-install.sh run.
#
# --offline and the AMI bake marker. bake, offline-boot and baked-default
# run the AMI build component
# (parallelcluster-setup/build-custom-ami-component.sh) as EC2 Image Builder
# does, with the real OS install (and the NVIDIA toolkit on pc-gpu), so they
# need the network, like default. The other offline-* scenarios stage the
# baked state without the network (stage_bake: the tree in /opt and the
# marker in the format that bake checks), with the pre-baked runtime. Every
# offline boot runs with state/offline-network: curl to anything but
# 127.0.0.1 and IMDS, dnf, yum, apt-get and compose pull all fail and are
# recorded.
#   bake                 pc-compute, pc-gpu. A bake whose image pre-pull fails
#                        (state/fail-compose-pull) fails and leaves no marker;
#                        then a bake with latest writes .ami-bake, mode 0644,
#                        with the resolved tag, as the last line before
#                        'Custom AMI pre-installation complete'.
#   offline-boot         pc-compute, pc-gpu. A bake (MONITORING_REF=localtest),
#                        then post-install.sh --offline and localtest --offline:
#                        rc 0, no curl or package-manager call, no pull,
#                        compose up -d --pull never; on pc-gpu, nvidia-ctk
#                        runtime configure and a Docker restart. Compose
#                        accepts that command line. The version that the
#                        node exports for Prometheus is the bake marker's:
#                        post-install.sh records none with --offline, and
#                        removes the one that an earlier download left.
#                        On pc-gpu, a third boot with --offline and
#                        --dcgm-exporter-image=IMAGE, as for an AMI that was
#                        built with another image: Compose gets that image
#                        with --pull never, the installer pulls and looks
#                        for none, and saves the image.
#   baked-default        pc-compute, pc-gpu. A bake, then post-install.sh
#                        localtest without --offline: it downloads the tree,
#                        removes the marker and runs the compose command
#                        without --pull. No package-manager call: on pc-gpu
#                        the AMI holds the toolkit, so its repository file
#                        isn't downloaded and no package is installed. A
#                        later --offline run finds no marker.
#   offline-no-marker    pc-compute. --offline with no tree, with a tree from a
#                        default run (no marker) and with a marker but no
#                        installer: each fails before any download, naming
#                        the missing file.
#   offline-latest       pc-compute. Staged bake. 'latest --offline' and
#                        '--offline latest' fail with the latest message.
#   offline-mismatch     pc-compute. Staged bake. 'v9.9 --offline' fails with
#                        the version message.
#   offline-head         pc-head. Staged bake. --offline fails in the installer
#                        with 'compute nodes only', also with
#                        --compute-failure=continue.
#   offline-runtime-down pc-compute. Staged bake, state/runtime-down. --offline
#                        fails before the OS bootstrap: no package-manager call.
#                        With --compute-failure=continue it exits 0 with the
#                        WARN line (an installer refusal kept on compute).
#   offline-gpu-no-toolkit
#                        pc-gpu. Staged bake, no nvidia-ctk. --offline fails at
#                        the toolkit check, with no download.
#   offline-continue     pc-compute. No marker. '--offline
#                        --compute-failure=continue' exits 0 with the WARN line.
#
set -uo pipefail

S=/w/state
LOG=/var/log/parallelcluster-monitoring-install.log
TREE=/opt/aws-parallelcluster-monitoring
SLUG=aws-samples/aws-parallelcluster-monitoring
fails=0

pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; fails=$((fails + 1)); }
finish() { local rc=$?; chown -R "${HOST_UID:-0}:${HOST_GID:-0}" /w 2>/dev/null || true; exit "${rc}"; }
trap finish EXIT
setup_error() { echo "SETUP-ERROR $*"; exit 2; }

check() { # check <label> <command...>; PASS when the command succeeds
    local label="$1"
    shift
    if "$@" >/dev/null 2>&1; then pass "${label}"; else fail "${label}"; fi
}
check_not() { # check_not <label> <command...>; PASS when the command fails
    local label="$1"
    shift
    if "$@" >/dev/null 2>&1; then fail "${label}"; else pass "${label}"; fi
}
check_eq() { # check_eq <label> <got> <want>
    if [[ "$2" == "$3" ]]; then pass "$1: $2"; else fail "$1: $2 (want $3)"; fi
}
has_line() { grep -q -x -F -- "$1" "$2" 2>/dev/null; }   # has_line <whole line> <file>
has_text() { grep -q -F -- "$1" "$2" 2>/dev/null; }      # has_text <fixed string> <file>
count_text() { grep -c -F -- "$1" "$2" 2>/dev/null || true; }
ends_done() { [[ "$(tail -n 1 "$1" 2>/dev/null)" == "[monitoring-install] Done." ]]; }
failure_reason() { # failure_reason <file...>; the first line naming the reason
    # Prefer the message itself over the bash -x trace line that precedes it.
    local all
    all="$(grep -h -E 'ERROR|Unsupported OS|invalid user|FAILED' "$@" 2>/dev/null)"
    { grep -v -E '^\++ ' <<<"${all}"; printf '%s\n' "${all}"; } | grep -m1 .
}
check_rc() { # check_rc <label> <rc> <captured file...>
    local label="$1" rc="$2"
    shift 2
    if [[ "${rc}" == 0 ]]; then
        pass "${label} rc: 0"
    else
        fail "${label} rc: ${rc} (want 0)"
        echo "# info: failure: $(failure_reason "$@" "${LOG}")"
    fi
}
compose_config() { docker compose -f "$1" config -q; }   # through the stub
# The size cap on Prometheus data. The anchor comment stays in prometheus.yml
# by design.
ENVF=/etc/aws-parallelcluster-monitoring/prometheus.env
# The record of a failure kept by --compute-failure=continue.
FAILURE_PROM=/var/lib/prometheus/node-exporter/monitoring_install.prom
DELETED_LINE="[monitoring-install] Deleted ${FAILURE_PROM}: the failure that an earlier install kept is over"
# tree_digest <dir>: paths, types, modes, owners, mtimes and file contents.
tree_digest() {
    { find "$1" -printf '%P %y %m %u %g %T@\n' | LC_ALL=C sort
      find "$1" -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum; } | sha256sum | cut -d' ' -f1
}
RETENTION_ANCHOR_RE='^ *size: [^ ]+ +# __PROMETHEUS_RETENTION_SIZE__$'
placeholder_left() { grep -q -E '__[A-Z][A-Z_]*__' <<<"$(grep -v -E "${RETENTION_ANCHOR_RE}" "$1")"; }
retention_size() { # the value on the anchored size line of the rendered prometheus.yml
    sed -n -E 's/^ *size: ([^ ]+) +# __PROMETHEUS_RETENTION_SIZE__$/\1/p' "${TREE}/prometheus/prometheus.yml"
}
retention_time() { sed -n -E 's/^      time: ([^ ]+)$/\1/p' "${TREE}/prometheus/prometheus.yml"; }

# post_install <label> <args...>: runs post-install.sh as the node does.
# stdout and stderr go to /w/<label>.out and /w/<label>.err, the install log
# is copied to /w/<label>-install.log, and rc holds the exit status.
# The pcsla-* roles run it as a PCS node lifecycle action does: with
# PCS_CLUSTER_ID and PCS_COMPUTE_NODE_GROUP_ID in the environment, and on
# pcsla-login with the README's '--role login' first. res-desktop passes
# RES_ENVIRONMENT_NAME, as the README's RES step 2 says to.
post_install() {
    local label="$1"
    shift
    rm -f "${LOG}"
    case "${ROLE}" in
        pcsla-login)
            PCS_CLUSTER_ID="${PCS_CLUSTER}" PCS_COMPUTE_NODE_GROUP_ID="${LA_GROUP}" \
                bash /w/post-install.sh --role login "$@" > "/w/${label}.out" 2> "/w/${label}.err" ;;
        pcsla-compute)
            PCS_CLUSTER_ID="${PCS_CLUSTER}" PCS_COMPUTE_NODE_GROUP_ID="${LA_GROUP}" \
                bash /w/post-install.sh "$@" > "/w/${label}.out" 2> "/w/${label}.err" ;;
        res-desktop)
            RES_ENVIRONMENT_NAME=res-a bash /w/post-install.sh "$@" > "/w/${label}.out" 2> "/w/${label}.err" ;;
        *)
            bash /w/post-install.sh "$@" > "/w/${label}.out" 2> "/w/${label}.err" ;;
    esac
    rc=$?
    last_label="${label}"
    if [[ -f "${LOG}" ]]; then cp -f "${LOG}" "/w/${label}-install.log"; fi
}
# The label of the last post_install run, for the checks of what it printed.
last_label=""
# no_trace <file...>: no line of a shell trace (bash -x) is in the files.
no_trace() { ! grep -q -E '^\++ ' "$@" 2>/dev/null; }
# last_output_line <install log>: the last line that the installer printed,
# which is the log's last line that isn't one of its trace.
last_output_line() { grep -v -E '^\++ ' "$1" 2>/dev/null | tail -n 1; }
# trace_checks: at the end of every scenario. post-install.sh starts the
# bash that runs the installer with BASH_XTRACEFD=3 in its environment, so
# that the trace goes to the install log, and that bash takes the variable
# out of its environment (export -n) before it reads install.sh. A bash that
# finds the variable in its environment and has no descriptor 3 prints
# "BASH_XTRACEFD: 3: invalid value for trace file descriptor" on its
# standard error. rpm closes the descriptor before it runs a package's
# scriptlet, and /bin/sh is bash on Amazon Linux, RHEL and Rocky Linux: with
# the variable in the installer's environment, each scriptlet of the OS
# bootstrap prints that line into the installer's output, and so into the
# tail that a failed install prints. The runs with a pre-baked runtime
# install no package, so there the docker stub tells: it records each call
# that finds the variable in its environment (state/xtracefd-calls).
trace_checks() {
    check_not "[common] no captured output or install log has a shell's 'invalid value for trace file descriptor'" \
        grep -r -q -F --include='*.out' --include='*.err' --include='*.log' -- 'invalid value for trace file descriptor' /w
    check "[common] no docker call found BASH_XTRACEFD in its environment" test ! -s "${S}/xtracefd-calls"
}
# installer <label>: re-runs install.sh in place, as the README shows
# (sudo [RES_ENVIRONMENT_NAME=...] bash .../installer/install.sh). Output in
# /w/<label>.out, rc holds the exit status.
installer() {
    bash "${TREE}/installer/install.sh" > "/w/$1.out" 2>&1
    rc=$?
}
# save_config <label>: keeps the rendered prometheus.yml for run.sh's promtool.
save_config() {
    mkdir -p /w/rendered
    [[ -d /w/rendered/rules ]] || cp -R "${TREE}/prometheus/rules" /w/rendered/rules
    cp -f "${TREE}/prometheus/prometheus.yml" "/w/rendered/$1.yml"
}

# shellcheck disable=SC1091
. /etc/os-release
echo "# container: ${PRETTY_NAME:-${ID} ${VERSION_ID}}, bash ${BASH_VERSION}, role ${ROLE}, scenario ${SCENARIO}"

case "${ROLE}" in
    pc-head)     platform=parallelcluster node_type=head ;;
    pc-compute)  platform=parallelcluster node_type=compute ;;
    pc-gpu)      platform=parallelcluster node_type=compute ;;
    pcs-login)   platform=pcs node_type=login ;;
    pcs-compute) platform=pcs node_type=compute ;;
    pcs-gpu)     platform=pcs node_type=compute ;;
    pcsla-login)   platform=pcs node_type=login ;;
    pcsla-compute) platform=pcs node_type=compute ;;
    res-desktop)   platform=res node_type=compute ;;
    *) setup_error "unknown role ${ROLE}" ;;
esac
# The lifecycle action's environment (pcsla-*): the cluster and this node's
# compute node group, as the PCS agent exports them.
PCS_CLUSTER=pcs_localtest0001
LA_GROUP=pcs_ng_lacpu0001
LA_ROLE_SOURCE=default
if [[ "${ROLE}" == pcsla-login ]]; then LA_GROUP=pcs_ng_lalogin01 LA_ROLE_SOURCE=--role; fi
monitoring_node=0
[[ "${node_type}" == head || "${node_type}" == login ]] && monitoring_node=1
# Whether the kernel has the IPv6 address family: 0 in the scenario no-inet6.
kernel_inet6=1

case "${SCENARIO}" in
    default) fake_runtime=0 ;;
    res-twice)
        [[ "${monitoring_node}" == 1 ]] || setup_error "res-twice needs a head or login role"
        fake_runtime=1 ;;
    latest-redirect|latest-unresolvable) fake_runtime=1 ;;
    prebaked)
        [[ "${ROLE}" != *-gpu ]] || setup_error "prebaked doesn't take the gpu roles"
        fake_runtime=1 ;;
    logs|credentials|slurm-metrics)
        [[ "${ROLE}" == pc-head || ( "${SCENARIO}" == credentials && "${monitoring_node}" == 1 ) ]] \
            || setup_error "${SCENARIO} needs pc-head (credentials: a head or login role)"
        fake_runtime=1 ;;
    fail-late)
        [[ "${ROLE}" != *-gpu ]] || setup_error "fail-late doesn't take the gpu roles"
        fake_runtime=1 ;;
    fail-dcgm)
        [[ "${ROLE}" == pc-gpu ]] || setup_error "fail-dcgm needs pc-gpu"
        fake_runtime=1 ;;
    fail-early)
        [[ "${ROLE}" == pc-compute || "${ROLE}" == pcs-compute || "${ROLE}" == pc-head \
           || "${ROLE}" == pcsla-compute || "${ROLE}" == res-desktop ]] \
            || setup_error "fail-early needs pc-compute, pcs-compute, pc-head, pcsla-compute or res-desktop"
        fake_runtime=1 ;;
    opts)
        [[ "${ROLE}" == pc-compute ]] || setup_error "opts needs pc-compute"
        fake_runtime=1 ;;
    retention|memory|pushgateway)
        [[ "${monitoring_node}" == 1 ]] || setup_error "${SCENARIO} needs a head or login role"
        fake_runtime=1 ;;
    apt-lock)
        [[ "${ID}" == ubuntu && "${ROLE}" == pc-compute ]] || setup_error "apt-lock needs pc-compute on an Ubuntu image"
        fake_runtime=0 ;;
    download-retry|pull-retry)
        [[ "${ROLE}" == pc-head || "${ROLE}" == pc-compute ]] || setup_error "${SCENARIO} needs pc-head or pc-compute"
        fake_runtime=1 ;;
    pcs-address)
        [[ "${ROLE}" == pcs-login || "${ROLE}" == pcsla-login ]] || setup_error "pcs-address needs pcs-login or pcsla-login"
        fake_runtime=1 ;;
    role-tag)
        [[ "${ROLE}" == pcs-login ]] || setup_error "role-tag needs pcs-login"
        fake_runtime=1 ;;
    stay-up)
        [[ "${ROLE}" == pc-head || "${ROLE}" == pcs-login || "${ROLE}" == pc-compute ]] \
            || setup_error "stay-up needs pc-head, pcs-login or pc-compute"
        fake_runtime=1 ;;
    no-inet6)
        [[ "${ROLE}" == pc-head || "${ROLE}" == pcs-login ]] || setup_error "no-inet6 needs pc-head or pcs-login"
        kernel_inet6=0 fake_runtime=1 ;;
    nginx-reload)
        [[ "${ROLE}" == pc-head ]] || setup_error "nginx-reload needs pc-head"
        fake_runtime=1 ;;
    imds-root-only)
        [[ "${ROLE}" == pcs-login || "${ROLE}" == pcsla-login || "${ROLE}" == pc-head || "${ROLE}" == pcs-compute ]] \
            || setup_error "imds-root-only needs pcs-login, pcsla-login, pc-head or pcs-compute"
        fake_runtime=1 ;;
    proxy)
        [[ "${ROLE}" == pc-head || "${ROLE}" == pc-compute || "${ROLE}" == pcsla-login || "${ROLE}" == res-desktop ]] \
            || setup_error "proxy needs pc-head, pc-compute, pcsla-login or res-desktop"
        fake_runtime=1 ;;
    gpu-options)
        [[ "${ROLE}" == pc-gpu || "${ROLE}" == pcs-gpu ]] || setup_error "gpu-options needs pc-gpu or pcs-gpu"
        fake_runtime=1 ;;
    bake|offline-boot|baked-default)
        [[ "${ROLE}" == pc-compute || "${ROLE}" == pc-gpu ]] || setup_error "${SCENARIO} needs pc-compute or pc-gpu"
        fake_runtime=0 ;;
    offline-no-marker|offline-latest|offline-mismatch|offline-runtime-down|offline-continue)
        [[ "${ROLE}" == pc-compute ]] || setup_error "${SCENARIO} needs pc-compute"
        fake_runtime=1 ;;
    offline-head)
        [[ "${ROLE}" == pc-head ]] || setup_error "offline-head needs pc-head"
        fake_runtime=1 ;;
    offline-gpu-no-toolkit)
        [[ "${ROLE}" == pc-gpu ]] || setup_error "offline-gpu-no-toolkit needs pc-gpu"
        fake_runtime=1 ;;
    *) setup_error "unknown scenario ${SCENARIO}" ;;
esac
# The compute compose file of this role.
compute_compose=compute.yml
[[ "${ROLE}" == *-gpu ]] && compute_compose=compute.gpu.yml

# ---------------------------------------------------------------------------
# Setup. The prepared image (prepare.sh) has what the EC2 images have and the
# installer expects. With the real bootstrap it has no docker and no jq: the
# bootstrap installs them. With the pre-baked runtime, head and login roles
# need the image that has jq, which the fast path would otherwise install.
# ---------------------------------------------------------------------------
PREPARED=/usr/local/libexec/monitoring-installer-test/prepared
[[ -r "${PREPARED}" ]] || setup_error "this is not a prepared image: start the run with run.sh"
if [[ "${fake_runtime}" == 1 && "${monitoring_node}" == 1 ]]; then
    command -v jq >/dev/null 2>&1 || setup_error "the prepared image has no jq: this run needs the head flavor"
elif command -v jq >/dev/null 2>&1; then
    setup_error "the prepared image has jq: this run needs the base flavor"
fi

case "${ID}" in
    amzn|rhel) user=ec2-user ;;
    rocky)     user=rocky ;;
    ubuntu)    user=ubuntu ;;
esac
id "${user}" >/dev/null 2>&1 || useradd -m "${user}"

# Expected OS script, hard-coded (not taken from pick_os_script).
case "${ID}:${VERSION_ID}" in
    rhel:10*|rocky:10*) expected=rhel10.sh ;;
    rhel:9*|rocky:9*)   expected=rhel9.sh ;;
    ubuntu:26.04)       expected=ubuntu.sh ;;
    ubuntu:24.04)       expected=ubuntu.sh ;;
    ubuntu:22.04)       expected=ubuntu.sh ;;
    amzn:2023)          expected=alinux2023.sh ;;
    amzn:2)             expected=alinux2.sh ;;
    *) setup_error "no expected OS script for ${ID}:${VERSION_ID}" ;;
esac
echo "# info: user ${user}, expected OS script ${expected}, runtime $([[ ${fake_runtime} == 1 ]] && echo pre-baked || echo 'real bootstrap')"

# What a node with systemd has: the unit and tmpfiles.d directories.
mkdir -p /etc/systemd/system /etc/tmpfiles.d /var/lib/docker
# The default cap install.sh must render: the stub docker names
# /var/lib/docker as the Docker root; df here is the real one.
docker_root_bytes="$(df -P -B1 /var/lib/docker | awk 'NR==2 {print $2}')"
DEFAULT_CAP="$((docker_root_bytes / 4 / 1048576))MB"
echo "# info: /var/lib/docker file system: ${docker_root_bytes} bytes, default cap ${DEFAULT_CAP}"
case "${ROLE}" in
    pc-*)
        # ParallelCluster: cfnconfig, and the cluster's log group in dna.json
        # (the Cluster Logs dashboard).
        cfn_node_type=ComputeFleet
        [[ "${ROLE}" == pc-head ]] && cfn_node_type=HeadNode
        mkdir -p /etc/parallelcluster /etc/chef
        cat > /etc/parallelcluster/cfnconfig <<CFN
stack_name=localtest
cfn_node_type=${cfn_node_type}
cfn_cluster_user=${user}
cfn_region=us-east-1
CFN
        echo '{"cluster": {"log_group_name": "/aws/parallelcluster/localtest-202611270000"}}' > /etc/chef/dna.json
        ;;
esac
# The curl stub serves the IMDS instance tags of this role (none on pc-*).
echo "${ROLE}" > "${S}/role"
# GPU node: has_nvidia_gpu accepts /dev/nvidia0 (the host has no NVIDIA PCI device).
[[ "${ROLE}" == *-gpu ]] && touch /dev/nvidia0
if [[ "${fake_runtime}" == 1 ]]; then
    touch "${S}/fake-runtime"
    # A node that has Docker has its group.
    getent group docker >/dev/null || groupadd --system docker
fi
# The docker stub runs this binary for "docker compose ... config".
install -D -m 0755 /cache/docker-compose-linux-x86_64 /usr/local/libexec/monitoring-installer-test/docker-compose \
    || setup_error "could not install the Compose binary"

# ParallelCluster and the PCS user data download post-install.sh on their
# own; take it from the tree.
tar -xzf /w/tree.tar.gz -O tree/post-install.sh > /w/post-install.sh \
    || setup_error "no post-install.sh in the tree"
# EC2 Image Builder downloads the AMI build component the same way.
tar -xzf /w/tree.tar.gz -O tree/parallelcluster-setup/build-custom-ami-component.sh > /w/component.sh \
    || setup_error "no parallelcluster-setup/build-custom-ami-component.sh in the tree"

# The package-manager spy stands in front of the package managers that the
# image has, and only those: amazon-linux-extras, for one, runs dnf when it
# finds one on PATH.
SPIES=/usr/local/libexec/monitoring-installer-test/spies
mkdir -p "${SPIES}"
for pm in dnf yum apt-get; do
    if command -v "${pm}" >/dev/null 2>&1; then ln -sf /t/stubs/pkg-spy "${SPIES}/${pm}"; fi
done
export PATH="${SPIES}:/t/stubs:${PATH}"
: > "${S}/pkg-calls"

# first_line <fixed string> <file>: the number of the first line that is
# exactly the string, or nothing.
first_line() { grep -n -x -F -- "$1" "$2" 2>/dev/null | head -n 1 | cut -d: -f1; }
# same_content <file> <file>: both are readable and hold the same bytes.
same_content() { [[ -r "$1" && -r "$2" && "$(sha256sum < "$1")" == "$(sha256sum < "$2")" ]]; }
GRAFANA_SOCKET_DIR=/run/aws-parallelcluster-monitoring/grafana
CREDS_DIR=/run/prometheus-ec2-creds
SNAPSHOT_ENV=/etc/aws-parallelcluster-monitoring/slurm-snapshot.env
# The version that the node installed, for Prometheus.
VERSION_PROM=/var/lib/prometheus/node-exporter/monitoring_version.prom
# version_checks <label>: node_exporter's textfile directory holds the
# version localtest in a file that node_exporter, as nobody, can read, and
# the install log (in ${LOG}) names it.
version_checks() {
    check_eq "$1 ${VERSION_PROM}: the series" "$(grep -v '^#' "${VERSION_PROM}" 2>/dev/null)" \
        'aws_parallelcluster_monitoring_info{version="localtest"} 1'
    check_eq "$1 ${VERSION_PROM}: owner, group and mode" "$(stat -c '%u:%g %a' "${VERSION_PROM}" 2>/dev/null)" "0:0 644"
    check_eq "$1 files next to it that the write left" \
        "$(find "${VERSION_PROM%/*}" -maxdepth 1 -name "${VERSION_PROM##*/}.*" 2>/dev/null | wc -l)" 0
    check "$1 log has 'Monitoring version of this node: localtest (${VERSION_PROM}, for Prometheus)'" \
        has_line "[monitoring-install] Monitoring version of this node: localtest (${VERSION_PROM}, for Prometheus)" "${LOG}"
}
# The Pushgateway choice that the installer saves (pushgateway_choice).
PUSHGATEWAY_ENV=/etc/aws-parallelcluster-monitoring/pushgateway.env
PUSHGATEWAY_RM="docker compose -f ${TREE}/compose/head.yml -p monitoring-head rm --stop --force pushgateway"
# What the installer logs about nginx's listeners (nginx_ipv6_listeners),
# and the comment that its IPv6 listen lines get on a kernel without the
# IPv6 address family.
LISTENS_BOTH='[monitoring-install] nginx listens on ports 80 and 443 over IPv4 and IPv6'
LISTENS_IPV4="[monitoring-install] This node's kernel has no IPv6 address family (booted with ipv6.disable=1, for example): nginx listens on ports 80 and 443 over IPv4 only"
NO_INET6_MARK=' # no IPv6 address family on this node (nginx_ipv6_listeners)'
UP_NGINX="docker compose -f ${TREE}/compose/head.yml -p monitoring-head up -d nginx"
UP_NGINX_AGAIN="docker compose -f ${TREE}/compose/head.yml -p monitoring-head up -d --force-recreate nginx"
NGINX_TOP='docker top nginx -eo pid,args'
# ipv4_only_conf: the tree's nginx.conf with its two IPv6 listen lines as
# comments, as nginx_ipv6_listeners off leaves it.
ipv4_only_conf() {
    tar -xzf /w/tree.tar.gz -O tree/nginx/conf.d/nginx.conf | awk -v mark="${NO_INET6_MARK}" '
        $0 == "  listen [::]:80 default_server;" || $0 == "  listen [::]:443 ssl;" { $0 = "  #" substr($0, 3) mark }
        { print }'
}
# nginx_conf_is tree|ipv4-only: the installed nginx.conf holds those bytes.
nginx_conf_is() {
    local want
    if [[ "$1" == tree ]]; then
        want="$(tar -xzf /w/tree.tar.gz -O tree/nginx/conf.d/nginx.conf | sha256sum)"
    else
        want="$(ipv4_only_conf | sha256sum)"
    fi
    [[ -r "${TREE}/nginx/conf.d/nginx.conf" && "$(sha256sum < "${TREE}/nginx/conf.d/nginx.conf")" == "${want}" ]]
}
# Checks of the head and login stack after an install (log in ${LOG}): how
# the installer starts nginx, reloads nginx and Prometheus, and what it
# leaves on the node for Grafana's socket, the containers' AWS credentials
# and the Slurm snapshot.
stack_checks() {
    local up_nginx up_all reload removed listed f calls="${S}/docker-calls"
    # nginx's 'up -d', in either of the installer's forms: the second for a
    # container that restarts in a loop (scenario no-inet6).
    up_nginx="$(first_line "${UP_NGINX}" "${calls}")"
    [[ -n "${up_nginx}" ]] || up_nginx="$(first_line "${UP_NGINX_AGAIN}" "${calls}")"
    listed="$(first_line "docker ps -a --no-trunc --filter label=com.docker.compose.project=monitoring-head --format {{.Image}}" "${calls}")"
    check "[${node_type}] docker-calls: the images of the stack's containers are listed before the first 'up -d'" \
        test -n "${listed}" -a "${listed:-0}" -lt "${up_nginx:-0}"
    check_not "[${node_type}] docker-calls has no prune, 'rmi' or forced 'image rm'" \
        grep -q -E '^docker ((image|system|container|volume) prune|rmi|image rm (-f|--force))( |$)' "${calls}"
    up_all="$(first_line "docker compose -f ${TREE}/compose/head.yml -p monitoring-head up -d" "${calls}")"
    reload="$(first_line "docker exec nginx nginx -s reload" "${calls}")"
    check "[${node_type}] docker-calls: 'up -d nginx' comes before the 'up -d' of the whole stack" \
        test -n "${up_nginx}" -a -n "${up_all}" -a "${up_nginx:-0}" -lt "${up_all:-0}"
    check "[${node_type}] docker-calls: 'exec nginx nginx -s reload' comes after the stack's 'up -d'" \
        test -n "${reload}" -a "${reload:-0}" -gt "${up_all:-0}"
    check "[${node_type}] log has 'nginx reloaded its configuration and certificate'" \
        has_text '[monitoring-install] nginx reloaded its configuration and certificate' "${LOG}"
    # The reload took effect: the installer read nginx's worker processes
    # before and after it (reload_nginx).
    check "[${node_type}] docker-calls: '${NGINX_TOP}' comes before 'exec nginx nginx -s reload', and again after it" \
        bash -c "grep -x -F -e '${NGINX_TOP}' -e 'docker exec nginx nginx -s reload' '${calls}' | tr '\n' ';' | grep -q -F '${NGINX_TOP};docker exec nginx nginx -s reload;${NGINX_TOP};'"
    # nginx's IPv6 listeners: those of the tree where the kernel has the
    # IPv6 address family, and none where it hasn't.
    if [[ "${kernel_inet6}" == 1 ]]; then
        check "[${node_type}] nginx/conf.d/nginx.conf is the tree's, byte for byte" nginx_conf_is tree
        check "[${node_type}] log has '${LISTENS_BOTH}'" has_line "${LISTENS_BOTH}" "${LOG}"
    else
        check "[${node_type}] nginx/conf.d/nginx.conf is the tree's with its two IPv6 listen lines as comments" \
            nginx_conf_is ipv4-only
        check "[${node_type}] log has '${LISTENS_IPV4}'" has_line "${LISTENS_IPV4}" "${LOG}"
    fi
    if [[ ! -f "${S}/nginx-restarting" ]]; then
        check_not "[${node_type}] docker-calls has no '--force-recreate'" grep -q -F -e '--force-recreate' "${calls}"
    fi
    check "[${node_type}] log has 'Prometheus reloaded its configuration (SIGHUP), without a restart'" \
        has_text '[monitoring-install] Prometheus reloaded its configuration (SIGHUP), without a restart' "${LOG}"
    # The SIGHUP came from inside the prometheus container, where docker exec
    # runs the image's kill (prometheus_sighup): the kernel can refuse a
    # signal from the installer's own shell to a process of a container, as
    # AppArmor did on Ubuntu when Run Command had started the installer.
    check "[${node_type}] docker-calls has 'docker exec prometheus kill -s HUP' with the PID that docker inspect printed" \
        grep -q -x -F "docker exec prometheus kill -s HUP $(cat "${S}/prometheus.pid" 2>/dev/null)" "${calls}"
    check_eq "[${node_type}] the SIGHUPs that the prometheus stand-in got, and those that docker exec sent" \
        "$(wc -l < "${S}/prometheus-hups" 2>/dev/null)" "$(wc -l < "${S}/prometheus-exec-hups" 2>/dev/null)"
    # The Pushgateway is off unless a run turned it on (scenario
    # pushgateway): no scrape job, no nginx route, and its container is
    # removed once nginx and Prometheus run without them.
    if [[ ! -e "${PUSHGATEWAY_ENV}" ]]; then
        check_eq "[${node_type}] prometheus.yml: pushgateway scrape jobs (off by default)" \
            "$(count_text "job_name: 'pushgateway'" "${TREE}/prometheus/prometheus.yml")" 0
        check "[${node_type}] no nginx/conf.d/pushgateway.location (off by default)" \
            test ! -e "${TREE}/nginx/conf.d/pushgateway.location"
        removed="$(first_line "${PUSHGATEWAY_RM}" "${calls}")"
        check "[${node_type}] docker-calls: 'compose … rm --stop --force pushgateway' comes after the stack's 'up -d'" \
            test -n "${removed}" -a "${removed:-0}" -gt "${up_all:-0}"
        check_not "[${node_type}] curl-calls has no request to the Pushgateway's port" \
            grep -q -F 'http://127.0.0.1:9091/' "${S}/curl-calls"
    fi
    check_not "[${node_type}] docker-calls has no 'docker restart'" grep -q -E '^docker restart( |$)' "${calls}"
    check_not "[${node_type}] docker-calls has no 'docker kill', 'stop' or 'rm'" grep -q -E '^docker (kill|stop|rm)( |$)' "${calls}"
    check "[${node_type}] no container was signaled with 'docker kill' (Docker would not start it again at boot)" \
        test ! -s "${S}/docker-kill"
    # nginx's TLS key and certificate are root's.
    check_eq "[${node_type}] nginx/ssl: owner, group and mode" \
        "$(stat -c '%u:%g %a' "${TREE}/nginx/ssl" 2>/dev/null)" "0:0 755"
    check_eq "[${node_type}] nginx/ssl/nginx.key: owner, group and mode" \
        "$(stat -c '%u:%g %a' "${TREE}/nginx/ssl/nginx.key" 2>/dev/null)" "0:0 600"
    check_eq "[${node_type}] nginx/ssl/nginx.crt: owner, group and mode" \
        "$(stat -c '%u:%g %a' "${TREE}/nginx/ssl/nginx.crt" 2>/dev/null)" "0:0 644"
    check "[${node_type}] nginx/openssl.cnf is the tree's template (the installer doesn't append to it)" \
        bash -c "tar -xzf /w/tree.tar.gz -O tree/nginx/openssl.cnf | cmp -s - '${TREE}/nginx/openssl.cnf'"
    check_eq "[${node_type}] /etc/tmpfiles.d/aws-parallelcluster-monitoring.conf mode" \
        "$(stat -c %a /etc/tmpfiles.d/aws-parallelcluster-monitoring.conf 2>/dev/null)" 644
    check_eq "[${node_type}] ${GRAFANA_SOCKET_DIR}: owner, group and mode" \
        "$(stat -c '%u:%g %a' "${GRAFANA_SOCKET_DIR}" 2>/dev/null)" "472:472 755"
    check_eq "[${node_type}] ${GRAFANA_SOCKET_DIR%/*}: owner, group and mode" \
        "$(stat -c '%u:%g %a' "${GRAFANA_SOCKET_DIR%/*}" 2>/dev/null)" "0:0 755"
    check_eq "[${node_type}] /etc/aws-parallelcluster-monitoring/aws/config: owner, group and mode" \
        "$(stat -c '%u:%g %a' /etc/aws-parallelcluster-monitoring/aws/config 2>/dev/null)" "0:0 644"
    check "[${node_type}] /etc/aws-parallelcluster-monitoring/aws/config is compose/aws-config" \
        same_content "${TREE}/compose/aws-config" /etc/aws-parallelcluster-monitoring/aws/config
    check_eq "[${node_type}] ${CREDS_DIR}: group and mode" "$(stat -c '%G %a' "${CREDS_DIR}" 2>/dev/null)" "monitoring-creds 750"
    check_eq "[${node_type}] ${CREDS_DIR}/process.json: group and mode" \
        "$(stat -c '%G %a' "${CREDS_DIR}/process.json" 2>/dev/null)" "monitoring-creds 640"
    check "[${node_type}] ${CREDS_DIR}/process.json holds the role's key in the credential_process format" \
        jq -e '.Version == 1 and (.AccessKeyId | startswith("ASIAKEY")) and (.SessionToken | length > 0) and (.Expiration | length > 0)' "${CREDS_DIR}/process.json"
    check "[${node_type}] /usr/local/bin/slurm-snapshot is installed" test -x /usr/local/bin/slurm-snapshot
    check "[${node_type}] systemctl-calls has 'enable --now slurm-snapshot.timer'" \
        has_line 'systemctl enable --now slurm-snapshot.timer' "${S}/systemctl-calls"
    check "[${node_type}] ${SNAPSHOT_ENV} names the platform" has_line "PLATFORM=${platform}" "${SNAPSHOT_ENV}"
    check_not "[${node_type}] log has no 'No Slurm snapshot yet'" has_text 'No Slurm snapshot yet' "${LOG}"
    check_eq "[secrets] the first admin password reached the AWS CLI in a file: its owner, mode and path, once" \
        "$(sed -E 's|^(0:0 600 /run/grafana-admin-password)\.[A-Za-z0-9]{6}$|\1.XXXXXX|' "${S}/password-file" 2>/dev/null)" \
        "0:0 600 /run/grafana-admin-password.XXXXXX"
    check_eq "[secrets] files of that kind left in /run" "$(find /run -maxdepth 1 -name 'grafana-admin-password.*' | wc -l)" 0
    check_eq "[secrets] /run/grafana-secrets: owner, group and mode" \
        "$(stat -c '%u:%g %a' /run/grafana-secrets 2>/dev/null)" "0:472 750"
    for f in admin-password cognito.env cognito-client-secret; do
        check_eq "[secrets] /run/grafana-secrets/${f}: owner, group and mode" \
            "$(stat -c '%u:%g %a' "/run/grafana-secrets/${f}" 2>/dev/null)" "0:472 640"
    done
    check_eq "[secrets] files in /run/grafana-secrets" "$(find /run/grafana-secrets -mindepth 1 | LC_ALL=C sort | tr '\n' ' ')" \
        "/run/grafana-secrets/admin-password /run/grafana-secrets/cognito-client-secret /run/grafana-secrets/cognito.env "
    check "[secrets] ${CREDS_DIR} holds process.json and no static credentials file" \
        test "$(find "${CREDS_DIR}" -mindepth 1 | tr '\n' ' ')" = "${CREDS_DIR}/process.json "
    check_not "[secrets] the Cognito client secret is in no captured output or install log" \
        grep -r -q -F --include='*.out' --include='*.err' --include='*.log' -- "$(cat "${S}/canary")" /w "${LOG}"
    check_not "[secrets] the Grafana admin password is in no captured output or install log" \
        grep -r -q -F --include='*.out' --include='*.err' --include='*.log' -- "$(cat "${S}/admin-password")" /w "${LOG}"
}
# Role checks after a first boot (log in ${LOG}).
role_checks() {
    check "[${platform}] log has 'Platform: ${platform}'" has_text "[monitoring-install] Platform: ${platform}" "${LOG}"
    check "[${platform}] log has 'Node type: ${node_type}'" has_text "[monitoring-install] Node type: ${node_type}" "${LOG}"
    check_not "[common] log has no '[monitoring-install][ERROR]' line" has_text '[monitoring-install][ERROR]' "${LOG}"
    check_eq "[common] ${TREE}/.installed-ref: the version that post-install.sh downloaded" \
        "$(cat "${TREE}/.installed-ref" 2>/dev/null)" localtest
    version_checks "[common]"
    # The installer's trace goes to the install log, which only root can
    # read, and not to what post-install.sh prints: on a node, that ends in
    # cfn-init.log and CloudWatch Logs, or in the lifecycle action's log.
    check "[common] what post-install.sh printed has no line of the installer's trace" \
        no_trace "/w/${last_label}.out" "/w/${last_label}.err"
    check "[common] the install log has the installer's trace" grep -q -E '^\+ ' "${LOG}"
    # It goes there to the end: the installer's shell keeps tracing to the
    # log after it took BASH_XTRACEFD out of its environment (trace_checks).
    check "[common] the install log has the trace of the installer's last command ('+ log Done.')" \
        has_text '+ log Done.' "${LOG}"
    check "[common] post-install.sh printed the installer's output ('[monitoring-install] Done.' last)" \
        ends_done "/w/${last_label}.out"
    if [[ "${ROLE}" == pcsla-* ]]; then
        check "[pcsla] log has 'PCS identity from node lifecycle action: cluster ${PCS_CLUSTER}, node group ${LA_GROUP}, role ${node_type} (${LA_ROLE_SOURCE})'" \
            has_text "[monitoring-install] PCS identity from node lifecycle action: cluster ${PCS_CLUSTER}, node group ${LA_GROUP}, role ${node_type} (${LA_ROLE_SOURCE})" "${LOG}"
    fi
    local f limited
    case "${ROLE}" in
        pc-head|pcs-login|pcsla-login)
            if [[ "${ROLE}" == pc-head ]]; then
                check "[head] prometheus.yml filters on the cluster name localtest" \
                    has_text "values: ['localtest']" "${TREE}/prometheus/prometheus.yml"
                check_eq "[head] prometheus.yml: scrape configs of the head node's own node_exporter (ec2_instances_head_node)" \
                    "$(count_text "job_name: 'ec2_instances_head_node'" "${TREE}/prometheus/prometheus.yml")" 1
                check "[head] log has 'Verified SHA-256 of prometheus-slurm-exporter_linux_amd64.tar.gz'" \
                    has_text 'Verified SHA-256 of prometheus-slurm-exporter_linux_amd64.tar.gz' "${LOG}"
                check "[head] /usr/bin/prometheus-slurm-exporter is installed" test -x /usr/bin/prometheus-slurm-exporter
                check "[head] systemctl-calls has 'restart slurm_exporter'" \
                    has_line 'systemctl restart slurm_exporter' "${S}/systemctl-calls"
            else
                check "[login] prometheus.yml has the slurmctld IP 10.0.0.10" \
                    has_text "'10.0.0.10:6817'" "${TREE}/prometheus/prometheus.yml"
                check "[login] prometheus.yml has the cluster ID pcs_localtest0001" \
                    has_text "'pcs_localtest0001'" "${TREE}/prometheus/prometheus.yml"
                check_eq "[login] prometheus.yml: ec2_instances_head_node scrape configs (ParallelCluster only)" \
                    "$(count_text "job_name: 'ec2_instances_head_node'" "${TREE}/prometheus/prometheus.yml")" 0
            fi
            for f in prometheus/prometheus.yml cloudwatch-exporter/config.yml \
                     grafana/datasources/datasource.yml compose/head.yml; do
                check_not "[${node_type}] no __PLACEHOLDER__ left in ${f} (the retention anchor comment aside)" \
                    placeholder_left "${TREE}/${f}"
            done
            # One limit of each kind per job that scrapes compute nodes or
            # RES desktops, and nowhere else.
            limited="$(grep -c -E "^  - job_name: '(ec2|res)_instances'$" "${TREE}/prometheus/prometheus.yml" || true)"
            check_eq "[${node_type}] prometheus.yml: 'sample_limit: 50000' lines, for ${limited} job(s) with untrusted targets" \
                "$(grep -c -E '^ *sample_limit:' "${TREE}/prometheus/prometheus.yml" || true) $(grep -c -x -F '    sample_limit: 50000' "${TREE}/prometheus/prometheus.yml" || true)" \
                "${limited} ${limited}"
            check_eq "[${node_type}] prometheus.yml: 'body_size_limit: 10MB' lines, for ${limited} job(s) with untrusted targets" \
                "$(grep -c -E '^ *body_size_limit:' "${TREE}/prometheus/prometheus.yml" || true) $(grep -c -x -F '    body_size_limit: 10MB' "${TREE}/prometheus/prometheus.yml" || true)" \
                "${limited} ${limited}"
            check_eq "[${node_type}] prometheus.yml retention time" "$(retention_time)" 15d
            if [[ ! -e "${ENVF}" ]]; then
                check_eq "[${node_type}] prometheus.yml retention size (default: a quarter of the Docker root's file system)" \
                    "$(retention_size)" "${DEFAULT_CAP}"
                check "[${node_type}] log has 'Prometheus keeps 15 days of data, or less once it reaches ${DEFAULT_CAP}'" \
                    has_text "[monitoring-install] Prometheus keeps 15 days of data, or less once it reaches ${DEFAULT_CAP}" "${LOG}"
            fi
            check "[${node_type}] docker-calls has 'compose -f …/compose/head.yml -p monitoring-head up -d'" \
                has_line "docker compose -f ${TREE}/compose/head.yml -p monitoring-head up -d" "${S}/docker-calls"
            stack_checks
            check "[${node_type}] compose config -q on compose/head.yml" compose_config "${TREE}/compose/head.yml"
            check "[${node_type}] the tree has grafana/plugins and grafana/alerting, which Grafana reads at every start" \
                test -d "${TREE}/grafana/plugins" -a -d "${TREE}/grafana/alerting"
            check "[${node_type}] log has 'Prometheus loaded the cluster_cost recording rules'" \
                has_text 'Prometheus loaded the cluster_cost recording rules' "${LOG}"
            check "[${node_type}] systemctl-calls has 'enable --now cluster-cost.timer'" \
                has_line 'systemctl enable --now cluster-cost.timer' "${S}/systemctl-calls"
            check_eq "[${node_type}] install log mode" "$(stat -c %a "${LOG}" 2>/dev/null)" 600
            check "[${node_type}] /run/grafana-secrets/admin-password holds the stored password" \
                bash -c "[[ \"\$(sha256sum < /run/grafana-secrets/admin-password)\" == \"\$(sha256sum < '${S}/admin-password')\" ]]"
            ;;
        pc-compute|pcs-compute|pcsla-compute|res-desktop)
            check "[compute] docker-calls has 'compose -f …/compose/compute.yml -p monitoring-compute up -d'" \
                has_line "docker compose -f ${TREE}/compose/compute.yml -p monitoring-compute up -d" "${S}/docker-calls"
            check "[compute] compose config -q on compose/compute.yml" compose_config "${TREE}/compose/compute.yml"
            check_not "[compute] log has no 'NVIDIA GPU detected'" has_text 'NVIDIA GPU detected' "${LOG}"
            check "[compute] no aws call" test ! -s "${S}/aws-calls"
            ;;
        pc-gpu|pcs-gpu)
            check "[gpu] log has 'NVIDIA GPU detected'" has_text 'NVIDIA GPU detected' "${LOG}"
            check "[gpu] systemctl-calls has 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
            check_not "[gpu] compose/compute.gpu.yml has no __MONITORING_HOME__" \
                has_text '__MONITORING_HOME__' "${TREE}/compose/compute.gpu.yml"
            check "[gpu] docker-calls has 'compose -f …/compose/compute.gpu.yml -p monitoring-compute up -d'" \
                has_line "docker compose -f ${TREE}/compose/compute.gpu.yml -p monitoring-compute up -d" "${S}/docker-calls"
            check "[gpu] compose config -q on compose/compute.gpu.yml" compose_config "${TREE}/compose/compute.gpu.yml"
            check "[gpu] no aws call" test ! -s "${S}/aws-calls"
            ;;
    esac
}

# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------
scenario_default() {
    # Phase 1: first boot, real OS bootstrap.
    post_install boot localtest
    check_rc "[boot] first run: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[boot] first run: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[os] log has 'Running OS bootstrap: ${TREE}/installer/os/${expected}'" \
        has_text "Running OS bootstrap: ${TREE}/installer/os/${expected}" "${LOG}"
    local dv cv toolkit="n/a" owner
    dv="$(docker --version 2>/dev/null)"
    cv="$(docker compose version --short 2>/dev/null)"
    check "[os] docker --version works" test -n "${dv}"
    check "[os] docker compose version --short works" test -n "${cv}"
    echo "# info: docker: ${dv:-none}; compose: ${cv:-none}"
    check "[os] jq is on PATH" command -v jq
    # No script uses bc. curl is on every node before the installer runs,
    # and on images with curl-minimal the package curl conflicts with it.
    check_not "[os] no dnf, yum or apt-get call names the package bc or curl" \
        grep -q -E ' (bc|curl)( |$)' "${S}/pkg-calls"
    if [[ "${ID}" == amzn ]]; then
        # Amazon Linux has no package of the Compose plugin: the installer
        # downloads the binary and installs it only when its SHA-256 is the
        # pinned one.
        check "[os] log has 'Verified SHA-256 of docker-compose-linux-x86_64'" \
            has_text '[monitoring-install] Verified SHA-256 of docker-compose-linux-x86_64' "${LOG}"
    fi
    owner="$(stat -c %U "${TREE}" 2>/dev/null)"
    check_eq "[user] owner of the monitoring tree" "${owner:-none}" "${user}"
    check "[user] ${user} is in the docker group" bash -c "id -nG '${user}' | tr ' ' '\n' | grep -qx docker"
    check_not "[user] log has no '[WARN] Could not add … to the docker group'" \
        has_text '[monitoring-install][WARN] Could not add' "${LOG}"
    role_checks
    if [[ "${ROLE}" == *-gpu ]]; then
        toolkit="$(nvidia-ctk --version 2>/dev/null | head -n 1)"
        check "[gpu] nvidia-ctk --version works" test -n "${toolkit}"
        check "[gpu] /etc/docker/daemon.json registers the nvidia runtime" jq -e '.runtimes.nvidia' /etc/docker/daemon.json
        echo "# info: toolkit: ${toolkit:-none}"
    fi
    [[ "${monitoring_node}" == 1 ]] && save_config default-boot
    echo "# info: package-manager calls in the first run: $(wc -l < "${S}/pkg-calls")"

    # Phase 2: re-run through the fast path (Docker and Compose now present).
    : > "${S}/pkg-calls"
    post_install rerun localtest
    check_rc "[rerun] post-install" "${rc}" /w/rerun.out /w/rerun.err
    check "[rerun] install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[rerun] log has 'skipping OS bootstrap (${expected})'" has_text "skipping OS bootstrap (${expected})" "${LOG}"
    check_eq "[rerun] dnf, yum and apt-get calls" "$(wc -l < "${S}/pkg-calls")" 0
    if [[ "${ROLE}" == *-gpu ]]; then
        # The first boot installed the toolkit: the node keeps it.
        check "[rerun] log has 'nvidia-container-toolkit is already installed (${toolkit}): not installing it again'" \
            has_line "[monitoring-install] nvidia-container-toolkit is already installed (${toolkit}): not installing it again" "${LOG}"
        check_not "[rerun] log has no 'Installing nvidia-container-toolkit'" has_text 'Installing nvidia-container-toolkit' "${LOG}"
        check "[rerun] systemctl-calls has 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
    fi
    [[ "${monitoring_node}" == 1 ]] && save_config default-rerun
}

# res_state <label> <jobs> <name>: the res_instances jobs in prometheus.yml
# and the RES environment they filter on (two filters per job: 9100, 9400).
res_state() {
    local label="$1" want_jobs="$2" want_name="$3" f="${TREE}/prometheus/prometheus.yml" n
    check_eq "[res] ${label}: res_instances jobs" "$(count_text "job_name: 'res_instances'" "${f}")" "${want_jobs}"
    check_eq "[res] ${label}: ec2_instances jobs" "$(count_text "job_name: 'ec2_instances'" "${f}")" 1
    for n in res-a res-b; do
        if [[ "${n}" == "${want_name}" ]]; then
            check_eq "[res] ${label}: filters on res:EnvironmentName=${n}" "$(count_text "values: ['${n}']" "${f}")" 2
        else
            check_eq "[res] ${label}: filters on res:EnvironmentName=${n}" "$(count_text "values: ['${n}']" "${f}")" 0
        fi
    done
    check_not "[res] ${label}: no __RES_ENVIRONMENT_NAME__ or __AWS_REGION__ left" \
        grep -q -E '__RES_ENVIRONMENT_NAME__|__AWS_REGION__' "${f}"
    save_config "res-${label}"
}

scenario_res_twice() {
    local env_file=/etc/aws-parallelcluster-monitoring/res.env
    unset RES_ENVIRONMENT_NAME
    post_install boot localtest
    check_rc "[boot] post-install" "${rc}" /w/boot.out /w/boot.err
    check "[boot] install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[boot] log has 'skipping OS bootstrap (${expected})'" has_text "skipping OS bootstrap (${expected})" "${LOG}"
    role_checks
    res_state boot 0 none
    check "[res] boot: no ${env_file}" test ! -e "${env_file}"
    export RES_ENVIRONMENT_NAME=res-a
    installer res-a
    check_rc "[res] res-a: install.sh" "${rc}" /w/res-a.out
    check "[res] res-a: output ends with '[monitoring-install] Done.'" ends_done /w/res-a.out
    check "[res] res-a: output has 'RES discovery enabled for environment: res-a'" \
        has_text 'RES discovery enabled for environment: res-a' /w/res-a.out
    res_state res-a 1 res-a
    res_saved res-a res-a
    export RES_ENVIRONMENT_NAME=res-b
    installer res-b
    check_rc "[res] res-b: install.sh" "${rc}" /w/res-b.out
    check "[res] res-b: output ends with '[monitoring-install] Done.'" ends_done /w/res-b.out
    res_state res-b 1 res-b
    res_saved res-b res-b
    unset RES_ENVIRONMENT_NAME
    installer none
    check_rc "[res] no variable: install.sh" "${rc}" /w/none.out
    check "[res] no variable: output ends with '[monitoring-install] Done.'" ends_done /w/none.out
    # The installer saved the name, so the run without the variable keeps
    # the job, also on PCS, where every run starts from prometheus-pcs.yml.
    check "[res] no variable: output has 'RES discovery enabled for environment: res-b'" \
        has_text 'RES discovery enabled for environment: res-b' /w/none.out
    res_state none 1 res-b
    res_saved none res-b
    export RES_ENVIRONMENT_NAME=res-b
    post_install upgrade localtest
    unset RES_ENVIRONMENT_NAME
    check_rc "[res] post-install.sh re-run with res-b" "${rc}" /w/upgrade.out /w/upgrade.err
    check "[res] post-install.sh re-run: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    res_state upgrade 1 res-b
    # The upgrade of the release notes, which doesn't pass the variable.
    post_install upgrade-none localtest
    check_rc "[res] post-install.sh re-run without the variable" "${rc}" /w/upgrade-none.out /w/upgrade-none.err
    check "[res] post-install.sh re-run without the variable: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    res_state upgrade-none 1 res-b
    res_saved upgrade-none res-b
}
# res_saved <label> <name>: the RES environment name that the installer saved.
res_saved() {
    local env_file=/etc/aws-parallelcluster-monitoring/res.env
    check_eq "[res] $1: ${env_file} owner, group and mode" "$(stat -c '%u:%g %a' "${env_file}" 2>/dev/null)" "0:0 644"
    check_eq "[res] $1: ${env_file}" "$(cat "${env_file}" 2>/dev/null)" "RES_ENVIRONMENT_NAME=$2"
}
latest_url="https://github.com/${SLUG}/releases/latest"
api_and_branch_checks() { # api_and_branch_checks <label>
    check_not "[latest] $1: no successful api.github.com call" \
        grep -q -E '^curl [A-Z]+ https://api\.github\.com/.* rc=0$' "${S}/curl-calls"
    check_not "[latest] $1: no api.github.com request" grep -q -F 'https://api.github.com/' "${S}/curl-calls"
    check_not "[latest] $1: no refs/heads/ request" grep -q -F '/archive/refs/heads/' "${S}/curl-calls"
}

scenario_latest_redirect() {
    post_install latest latest
    check_rc "[latest] post-install.sh latest" "${rc}" /w/latest.out /w/latest.err
    check "[latest] output has 'Resolved 'latest' → localtest (${latest_url})'" \
        has_line "Resolved 'latest' → localtest (${latest_url})" /w/latest.out
    check "[latest] curl-calls has 'GET ${latest_url} rc=0'" has_line "curl GET ${latest_url} rc=0" "${S}/curl-calls"
    check "[latest] fetched the tag tarball refs/tags/localtest.tar.gz" \
        has_line "curl GET https://github.com/${SLUG}/archive/refs/tags/localtest.tar.gz rc=0" "${S}/curl-calls"
    api_and_branch_checks latest
    check "[latest] install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    echo "# info: GitHub requests: $(grep -c -E 'https://(api\.)?github\.com/' "${S}/curl-calls" || true)"
}

scenario_latest_unresolvable() {
    touch "${S}/latest-down"
    : > "${S}/sleep-calls"
    post_install unresolvable latest
    if [[ "${rc}" != 0 ]]; then pass "[latest] unresolvable: rc ${rc} (want != 0)"; else fail "[latest] unresolvable: rc 0 (want != 0)"; fi
    check "[latest] unresolvable: stderr has 'ERROR: could not resolve latest from ${latest_url}'" \
        has_text "ERROR: could not resolve latest from ${latest_url}" /w/unresolvable.err
    check "[latest] unresolvable: stderr has 'not falling back to another version'" \
        has_text 'not falling back to another version' /w/unresolvable.err
    check_eq "[latest] unresolvable: attempts on ${latest_url}" "$(count_text "curl GET ${latest_url} rc=7" "${S}/curl-calls")" 3
    check_eq "[latest] unresolvable: sleeps between the attempts" "$(tr '\n' ' ' < "${S}/sleep-calls")" "sleep 5 sleep 10 "
    check_not "[latest] unresolvable: no tarball request" grep -q -F '/archive/' "${S}/curl-calls"
    api_and_branch_checks unresolvable
    check "[latest] unresolvable: ${TREE} doesn't exist" test ! -e "${TREE}"
    check "[latest] unresolvable: no install log" test ! -e "${LOG}"
    echo "# info: stderr: $(grep -m1 -F 'could not resolve' /w/unresolvable.err || head -n 1 /w/unresolvable.err)"

    # The failed lookup with --compute-failure=continue: the node installs
    # nothing, and the failure is kept only where the node is known to be a
    # compute node before any download.
    : > "${S}/curl-calls"
    : > "${S}/logger-calls"
    post_install unresolvable-continue latest --compute-failure=continue
    if [[ "${ROLE}" == pc-compute || "${ROLE}" == pc-gpu ]]; then
        expect_kept unresolvable-continue 0 download
    elif [[ "${platform}" == pcs || "${platform}" == res ]]; then
        expect_fatal unresolvable-continue 0 "not identified"
    else
        expect_fatal unresolvable-continue 0 "${node_type}"
    fi
    check "[latest] unresolvable-continue: stderr has 'ERROR: could not resolve latest from ${latest_url}'" \
        has_text "ERROR: could not resolve latest from ${latest_url}" /w/unresolvable-continue.err
    check_not "[latest] unresolvable-continue: no tarball request" grep -q -F '/archive/' "${S}/curl-calls"
    api_and_branch_checks unresolvable-continue
    check "[latest] unresolvable-continue: ${TREE} doesn't exist" test ! -e "${TREE}"
}

# ---------------------------------------------------------------------------
# --compute-failure
# ---------------------------------------------------------------------------
BANNER_RULE="============================================================="
TAIL_LINE="last 80 lines of the installer's output (the full trace is in ${LOG}):"
warn_line() { # warn_line <rc> <components, ", "-separated> <installer ran: 0|1>: the WARN line of a kept compute failure
    local see="See ${LOG}."
    # The line names the install log only when the installer ran.
    if [[ "${3:-1}" != 1 ]]; then
        see="The installer didn't run, so ${LOG} doesn't cover this run: see the error that post-install.sh printed before this line."
    fi
    echo "WARN: monitoring install failed with exit $1 on this compute node (component: $2); continuing because of --compute-failure=continue. ${FAILURE_PROM} records it as aws_parallelcluster_monitoring_install_failed: Prometheus on the head or login node raises MonitoringInstallFailed while this node's node_exporter answers, and ComputeNodeNotMonitored after 15 minutes when it doesn't. The next install that succeeds deletes the file. ${see}"
}
# failure_record <components, ", "-separated>: what FAILURE_PROM must hold.
failure_record() {
    local c nl=$'\n'
    echo "# HELP aws_parallelcluster_monitoring_install_failed The monitoring install failed in this component, and post-install.sh --compute-failure=continue kept the node."
    echo "# TYPE aws_parallelcluster_monitoring_install_failed gauge"
    while read -r c; do
        echo "aws_parallelcluster_monitoring_install_failed{component=\"${c}\"} 1"
    done <<<"${1//, /${nl}}"
}
record_is() { [[ -f "${FAILURE_PROM}" && "$(cat "${FAILURE_PROM}")" == "$(failure_record "$1")" ]]; }
# record_checks <label> <components>: the record a kept failure writes.
record_checks() {
    check "[cf] $1: ${FAILURE_PROM} holds the HELP and TYPE lines and one series per component ($2)" record_is "$2"
    check_eq "[cf] $1: ${FAILURE_PROM} mode" "$(stat -c %a "${FAILURE_PROM}" 2>/dev/null)" 644
    check_eq "[cf] $1: temporary files left next to it" "$(find "${FAILURE_PROM%/*}" -name "${FAILURE_PROM##*/}.*" | wc -l)" 0
}
# record_cleared <label> <rc> <out> <err>: a later install succeeded and
# deleted the record.
record_cleared() {
    check_rc "[cf] $1: post-install" "$2" "$3" "$4"
    check "[cf] $1: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[cf] $1: ${FAILURE_PROM} is gone" test ! -e "${FAILURE_PROM}"
    check "[cf] $1: install log has '${DELETED_LINE}'" has_line "${DELETED_LINE}" "${LOG}"
}
only_line() { # only_line <role text>
    echo "--compute-failure=continue applies to compute nodes only (this node: $1); the failure is fatal"
}
workdirs_left() { find /tmp -maxdepth 1 -name 'tmp.*' -type d 2>/dev/null | wc -l; }
check_rc_nonzero() { # check_rc_nonzero <label> <rc>
    if [[ "$2" != 0 ]]; then pass "$1 rc: $2 (want != 0)"; else fail "$1 rc: 0 (want != 0)"; fi
}
# The exit status of the failure itself: the installer's (fail-late) or
# post-install.sh's own (fail-early), read from the FAILED line.
failed_rc() { sed -n 's/^monitoring install FAILED with exit \([0-9]*\)$/\1/p' "$1" | head -n 1; }

# expect_kept <label> <installer ran: 0|1> <components, ", "-separated>:
# rc 0, banner, tail, WARN, logger, and the failure record.
expect_kept() {
    local l="$1" ran="$2" comps="${3:-}" frc
    local err="/w/${l}.err"
    check_rc "[cf] ${l}: post-install" "${rc}" "/w/${l}.out" "${err}"
    frc="$(failed_rc "${err}")"
    check "[cf] ${l}: stderr has 'monitoring install FAILED with exit <n>' (n=${frc:-none})" test -n "${frc}"
    check "[cf] ${l}: stderr has the banner rule" has_line "${BANNER_RULE}" "${err}"
    if [[ "${ran}" == 1 ]]; then
        check "[cf] ${l}: stderr has '${TAIL_LINE}'" has_line "${TAIL_LINE}" "${err}"
        check "[cf] ${l}: stderr has the tail of the installer's output (its last line)" \
            has_line "$(last_output_line "/w/${l}-install.log")" "${err}"
        check "[cf] ${l}: stderr has no line of the installer's trace" no_trace "${err}"
    else
        check_not "[cf] ${l}: stderr has no '${TAIL_LINE}' (the installer didn't run)" has_line "${TAIL_LINE}" "${err}"
    fi
    check "[cf] ${l}: stderr has the WARN line" has_line "$(warn_line "${frc:-1}" "${comps}" "${ran}")" "${err}"
    check "[cf] ${l}: logger-calls has the WARN line" \
        has_line "logger -t aws-parallelcluster-monitoring -p user.warning -- $(warn_line "${frc:-1}" "${comps}" "${ran}")" "${S}/logger-calls"
    if [[ "${ran}" != 1 ]]; then
        check_not "[cf] ${l}: the WARN line doesn't send to the install log (the installer didn't run)" has_text "See ${LOG}." "${err}"
    fi
    check_not "[cf] ${l}: stderr has no 'compute nodes only' line" has_text 'applies to compute nodes only' "${err}"
    check_eq "[cf] ${l}: post-install.sh work dirs left in /tmp" "$(workdirs_left)" 0
    record_checks "${l}" "${comps}"
}
# expect_fatal <label> <installer ran: 0|1> [role text]: rc != 0, banner, no
# WARN, no logger call; with a role text, the 'compute nodes only' line.
expect_fatal() {
    local l="$1" ran="$2" who="${3:-}" err="/w/$1.err"
    check_rc_nonzero "[cf] ${l}: post-install" "${rc}"
    check "[cf] ${l}: stderr has 'monitoring install FAILED with exit ${rc}'" \
        has_line "monitoring install FAILED with exit ${rc}" "${err}"
    if [[ "${ran}" == 1 ]]; then
        check "[cf] ${l}: stderr has '${TAIL_LINE}'" has_line "${TAIL_LINE}" "${err}"
        check "[cf] ${l}: stderr has the tail of the installer's output (its last line)" \
            has_line "$(last_output_line "/w/${l}-install.log")" "${err}"
        check "[cf] ${l}: neither stdout nor stderr has a line of the installer's trace" no_trace "/w/${l}.out" "${err}"
    else
        check_not "[cf] ${l}: stderr has no '${TAIL_LINE}'" has_line "${TAIL_LINE}" "${err}"
    fi
    check_not "[cf] ${l}: stderr has no WARN line" has_text 'WARN: monitoring install failed' "${err}"
    check "[cf] ${l}: no logger call" test ! -s "${S}/logger-calls"
    if [[ -n "${who}" ]]; then
        check "[cf] ${l}: stderr has '$(only_line "${who}")'" has_line "$(only_line "${who}")" "${err}"
    else
        check_not "[cf] ${l}: stderr has no 'compute nodes only' line" has_text 'applies to compute nodes only' "${err}"
    fi
    check_eq "[cf] ${l}: post-install.sh work dirs left in /tmp" "$(workdirs_left)" 0
    # Every scenario runs its fatal cases before any kept one.
    check "[cf] ${l}: no ${FAILURE_PROM}" test ! -e "${FAILURE_PROM}"
}

scenario_fail_late() {
    touch "${S}/fail-compose-up"
    : > "${S}/logger-calls"
    post_install default-policy localtest
    expect_fatal default-policy 1
    check "[cf] default-policy: install log has 'Node type: ${node_type}'" \
        has_text "[monitoring-install] Node type: ${node_type}" /w/default-policy-install.log
    : > "${S}/logger-calls"
    post_install continue localtest --compute-failure=continue
    if [[ "${ROLE}" == res-desktop ]]; then
        expect_fatal continue 1 "RES desktop"
    elif [[ "${node_type}" == compute ]]; then
        expect_kept continue 1 node-exporter
        check "[cf] continue: stderr has the compose up error" has_text 'stub: fail-compose-up' /w/continue.err
    else
        expect_fatal continue 1 "${node_type}"
    fi
    echo "# info: continue run: rc ${rc}; $(grep -m1 -E '^WARN:|applies to compute nodes only' /w/continue.err || echo 'no WARN or compute-only line')"
    # The cause is gone: the next install succeeds and deletes the record.
    if [[ "${node_type}" == compute && "${ROLE}" != res-desktop ]]; then
        rm -f "${S}/fail-compose-up"
        post_install fixed localtest --compute-failure=continue
        record_cleared fixed "${rc}" /w/fixed.out /w/fixed.err
    fi
}

scenario_fail_dcgm() {
    touch "${S}/fail-dcgm-start"
    : > "${S}/logger-calls"
    post_install dcgm-default localtest
    expect_fatal dcgm-default 1
    check "[cf] dcgm-default: stderr has the dcgm-exporter start error" has_text 'stub: fail-dcgm-start' /w/dcgm-default.err
    check "[cf] dcgm-default: the default GPU path ran ('Installing nvidia-container-toolkit')" \
        has_line '[monitoring-install] Installing nvidia-container-toolkit' /w/dcgm-default-install.log
    : > "${S}/logger-calls"
    : > "${S}/docker-calls"
    post_install dcgm-continue localtest --compute-failure=continue
    expect_kept dcgm-continue 1 dcgm-exporter
    check "[cf] dcgm-continue: docker-calls has the compute.gpu.yml compose up" \
        has_line "docker compose -f ${TREE}/compose/compute.gpu.yml -p monitoring-compute up -d" "${S}/docker-calls"
    check "[cf] dcgm-continue: docker-calls has 'inspect -f {{.State.Running}} node-exporter'" \
        has_line 'docker inspect -f {{.State.Running}} node-exporter' "${S}/docker-calls"
    check "[cf] dcgm-continue: docker-calls has 'inspect -f {{.State.Running}} nvidia-dcgm'" \
        has_line 'docker inspect -f {{.State.Running}} nvidia-dcgm' "${S}/docker-calls"
    rm -f "${S}/fail-dcgm-start"
    : > "${S}/docker-calls"
    post_install dcgm-fixed localtest --compute-failure=continue
    record_cleared dcgm-fixed "${rc}" /w/dcgm-fixed.out /w/dcgm-fixed.err
    check_not "[cf] dcgm-fixed: no 'inspect -f {{.State.Running}}' call after a compose up that succeeded" \
        grep -q -F 'docker inspect -f {{.State.Running}} ' "${S}/docker-calls"
    check_eq "[cf] dcgm-fixed: reads of the two containers' status and restart count" \
        "$(grep -c -E '^docker inspect -f \{\{\.State\.Status\}\}/\{\{\.RestartCount\}\} (node-exporter|nvidia-dcgm)$' "${S}/docker-calls" || true)" 4
}

scenario_fail_early() {
    : > "${S}/logger-calls"
    local who="${node_type}"
    [[ "${platform}" == pcs || "${platform}" == res ]] && who="not identified"
    if [[ "${ROLE}" == pc-compute ]]; then
        post_install early-default nosuchref
        expect_fatal early-default 0
        check "[cf] early-default: stderr has 'ERROR: could not fetch nosuchref'" \
            has_text 'ERROR: could not fetch nosuchref' /w/early-default.err
        check "[cf] early-default: stderr names the tag's and the branch's address, each asked once" \
            grep -q -E "^ERROR: no tag and no branch nosuchref: https://github\.com/${SLUG}/archive/refs/tags/nosuchref\.tar\.gz \(.*\) and https://github\.com/${SLUG}/archive/refs/heads/nosuchref\.tar\.gz \(.*\) were each asked once\$" /w/early-default.err
        : > "${S}/logger-calls"
    fi
    post_install early-continue nosuchref --compute-failure=continue
    if [[ "${ROLE}" == pc-compute ]]; then
        expect_kept early-continue 0 download
    else
        expect_fatal early-continue 0 "${who}"
    fi
    check "[cf] early-continue: no install log" test ! -e "${LOG}"
    echo "# info: early-continue run: rc ${rc}; $(grep -m1 -E '^WARN:|applies to compute nodes only' /w/early-continue.err || echo 'no WARN or compute-only line')"
}

# The options that the unknown-option message lists.
OPTIONS_LIST="Options: --role login|compute, --compute-failure=continue, --prometheus-retention-size=SIZE, --offline, --pushgateway=on|off, --imds-root-only, --proxy=URL, --prometheus-memory-limit=SIZE, --dcgm-exporter-image=IMAGE, --no-gpu-profiling"
fetched_localtest() { has_line "curl GET https://github.com/${SLUG}/archive/refs/tags/localtest.tar.gz rc=0" "${S}/curl-calls"; }
# role_refused <label> <value>: --role with a bad value exits 2 before any
# download, with its message and the usage line.
role_refused() {
    check_eq "[opts] $1: rc" "${rc}" 2
    check "[opts] $1: stderr has \"ERROR: --role must be login or compute, not '$2'\"" \
        has_line "ERROR: --role must be login or compute, not '$2'" "/w/$1.err"
    check "[opts] $1: stderr has 'Usage: post-install.sh [ref] [repo_slug] [options]. ${OPTIONS_LIST}'" \
        has_line "Usage: post-install.sh [ref] [repo_slug] [options]. ${OPTIONS_LIST}" "/w/$1.err"
    check "[opts] $1: no curl call" test ! -s "${S}/curl-calls"
}
# --role: '--role X' and '--role=X' anywhere, the value not counted as a
# positional argument.
opts_role() {
    : > "${S}/curl-calls"
    post_install role-two --role compute localtest --compute-failure=continue
    check_rc "[opts] '--role compute localtest --compute-failure=continue'" "${rc}" /w/role-two.out /w/role-two.err
    check "[opts] role-two: fetched localtest (the role's value isn't the version)" fetched_localtest
    check_not "[opts] role-two: no 'ignoring extra argument' WARN" has_text 'ignoring extra argument' /w/role-two.err
    check "[opts] role-two: install log ends with Done." ends_done "${LOG}"
    : > "${S}/curl-calls"
    post_install role-eq localtest --role=compute
    check_rc "[opts] 'localtest --role=compute'" "${rc}" /w/role-eq.out /w/role-eq.err
    check "[opts] role-eq: fetched localtest" fetched_localtest
    : > "${S}/curl-calls"
    post_install role-last localtest "${SLUG}" --role compute
    check_rc "[opts] 'localtest <slug> --role compute'" "${rc}" /w/role-last.out /w/role-last.err
    check_not "[opts] role-last: no 'ignoring extra argument' WARN (the value isn't a third positional)" \
        has_text 'ignoring extra argument' /w/role-last.err
    check "[opts] role-last: fetched localtest from ${SLUG}" fetched_localtest
    : > "${S}/curl-calls"
    post_install role-missing --role
    role_refused role-missing ""
    post_install role-bad --role admin localtest
    role_refused role-bad admin
    post_install role-eq-bad localtest --role=head
    role_refused role-eq-bad head
    post_install role-option --role --offline
    role_refused role-option --offline
}
scenario_opts() {
    local err
    : > "${S}/curl-calls"
    : > "${S}/logger-calls"
    for opt in --bogus --compute-failure=maybe --compute-failure --prometheus-retention-size= --prometheus-retention-size --offline=yes --pushgateway --pushgateway= --imds-root-only=yes --proxy --proxy= \
               --prometheus-memory-limit --prometheus-memory-limit= --dcgm-exporter-image --dcgm-exporter-image= --no-gpu-profiling=yes; do
        post_install unknown localtest "${opt}"
        err=/w/unknown.err
        check_eq "[opts] '${opt}': rc" "${rc}" 2
        check "[opts] '${opt}': stderr has \"ERROR: unknown option '${opt}'. ${OPTIONS_LIST}\"" \
            has_line "ERROR: unknown option '${opt}'. ${OPTIONS_LIST}" "${err}"
    done
    # A size that isn't valid stops post-install.sh on every node, this
    # compute node included, before any download.
    post_install badsize localtest --prometheus-retention-size=20G
    check_eq "[opts] '--prometheus-retention-size=20G': rc" "${rc}" 2
    check "[opts] '--prometheus-retention-size=20G': stderr has 'ERROR: ${bad_msg}'" \
        has_line "ERROR: ${bad_msg}" /w/badsize.err
    PROMETHEUS_RETENTION_SIZE=0GB post_install badsize-env localtest
    check_eq "[opts] PROMETHEUS_RETENTION_SIZE=0GB: rc" "${rc}" 2
    check "[opts] PROMETHEUS_RETENTION_SIZE=0GB: stderr names '0GB'" \
        has_line "ERROR: Invalid Prometheus retention size '0GB': use a whole number followed by B, KB, MB, GB, TB, PB or EB, for example 20GB" /w/badsize-env.err
    # So does a Pushgateway choice other than on or off.
    post_install badpush localtest --pushgateway=maybe
    check_eq "[opts] '--pushgateway=maybe': rc" "${rc}" 2
    check "[opts] '--pushgateway=maybe': stderr has \"ERROR: --pushgateway must be on or off, not 'maybe'\"" \
        has_line "ERROR: --pushgateway must be on or off, not 'maybe'" /w/badpush.err
    PUSHGATEWAY=yes post_install badpush-env localtest
    check_eq "[opts] PUSHGATEWAY=yes: rc" "${rc}" 2
    check "[opts] PUSHGATEWAY=yes: stderr names 'yes'" \
        has_line "ERROR: --pushgateway must be on or off, not 'yes'" /w/badpush-env.err
    # So does a proxy address that isn't one.
    post_install badproxy localtest --proxy=proxy.example.com:3128
    check_eq "[opts] '--proxy=proxy.example.com:3128': rc" "${rc}" 2
    check "[opts] '--proxy=proxy.example.com:3128': stderr has \"ERROR: Invalid proxy address 'proxy.example.com:3128': …\"" \
        has_line "ERROR: Invalid proxy address 'proxy.example.com:3128': use http://<host>[:<port>] or https://<host>[:<port>], for example http://proxy.example.com:3128" /w/badproxy.err
    # Nor does a memory limit that isn't one.
    post_install badmemory localtest --prometheus-memory-limit=6G
    check_eq "[opts] '--prometheus-memory-limit=6G': rc" "${rc}" 2
    check "[opts] '--prometheus-memory-limit=6G': stderr has \"ERROR: Invalid Prometheus memory limit '6G': …\"" \
        has_line "ERROR: Invalid Prometheus memory limit '6G': use a whole number followed by MB or GB, for example 6GB" /w/badmemory.err
    PROMETHEUS_MEMORY_LIMIT=0GB post_install badmemory-env localtest
    check_eq "[opts] PROMETHEUS_MEMORY_LIMIT=0GB: rc" "${rc}" 2
    check "[opts] PROMETHEUS_MEMORY_LIMIT=0GB: stderr names '0GB'" \
        has_line "ERROR: Invalid Prometheus memory limit '0GB': use a whole number followed by MB or GB, for example 6GB" /w/badmemory-env.err
    # Nor does an image name that isn't one, or a profiling switch that is
    # neither on nor off, on this node without a GPU.
    post_install badimage localtest '--dcgm-exporter-image=bad image'
    check_eq "[opts] '--dcgm-exporter-image=bad image': rc" "${rc}" 2
    check "[opts] '--dcgm-exporter-image=bad image': stderr has \"ERROR: Invalid dcgm-exporter image 'bad image': …\"" \
        has_line "ERROR: Invalid dcgm-exporter image 'bad image': use an image name of letters, digits and . _ / : @ -, 255 characters at most, for example nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0" /w/badimage.err
    MONITORING_GPU_PROFILING=of post_install badprofiling localtest
    check_eq "[opts] MONITORING_GPU_PROFILING=of: rc" "${rc}" 2
    check "[opts] MONITORING_GPU_PROFILING=of: stderr has \"ERROR: MONITORING_GPU_PROFILING must be on or off, not 'of'\"" \
        has_line "ERROR: MONITORING_GPU_PROFILING must be on or off, not 'of'" /w/badprofiling.err
    check "[opts] unknown options: no curl call" test ! -s "${S}/curl-calls"
    check "[opts] unknown options: ${TREE} doesn't exist" test ! -e "${TREE}"
    check "[opts] unknown options: no install log" test ! -e "${LOG}"
    check_eq "[opts] unknown options: work dirs left in /tmp" "$(workdirs_left)" 0

    post_install noargs
    check_rc "[opts] no arguments" "${rc}" /w/noargs.out /w/noargs.err
    check "[opts] no arguments: resolved latest" has_line "Resolved 'latest' → localtest (${latest_url})" /w/noargs.out
    check "[opts] no arguments: install log ends with Done." ends_done "${LOG}"

    post_install empty ""
    check_rc "[opts] empty ref" "${rc}" /w/empty.out /w/empty.err
    check "[opts] empty ref: resolved latest" has_line "Resolved 'latest' → localtest (${latest_url})" /w/empty.out
    check "[opts] empty ref: install log ends with Done." ends_done "${LOG}"

    : > "${S}/curl-calls"
    post_install third localtest "" extra
    check_rc "[opts] third positional" "${rc}" /w/third.out /w/third.err
    check "[opts] third positional: stderr has \"WARN: ignoring extra argument 'extra'\"" \
        has_line "WARN: ignoring extra argument 'extra'" /w/third.err
    check "[opts] third positional: empty repo_slug fetches from ${SLUG}" \
        has_line "curl GET https://github.com/${SLUG}/archive/refs/tags/localtest.tar.gz rc=0" "${S}/curl-calls"
    check_not "[opts] third positional: no latest lookup" has_text '/releases/latest' "${S}/curl-calls"
    check "[opts] third positional: install log ends with Done." ends_done "${LOG}"

    : > "${S}/curl-calls"
    post_install optfirst --compute-failure=continue localtest
    check_rc "[opts] option before the ref" "${rc}" /w/optfirst.out /w/optfirst.err
    check "[opts] option before the ref: fetched localtest" \
        has_line "curl GET https://github.com/${SLUG}/archive/refs/tags/localtest.tar.gz rc=0" "${S}/curl-calls"
    check_not "[opts] option before the ref: no WARN or banner on success" grep -q -E 'WARN|FAILED' /w/optfirst.err
    check "[opts] option before the ref: install log ends with Done." ends_done "${LOG}"

    post_install failopt localtest --compute-failure=fail
    check_rc "[opts] --compute-failure=fail" "${rc}" /w/failopt.out /w/failopt.err
    # A compute node takes a valid Pushgateway choice and ignores it.
    post_install pushon localtest --pushgateway=on
    check_rc "[opts] --pushgateway=on on a compute node" "${rc}" /w/pushon.out /w/pushon.err
    check "[opts] --pushgateway=on on a compute node: install log ends with Done." ends_done "${LOG}"
    check "[opts] --pushgateway=on on a compute node: no ${PUSHGATEWAY_ENV}" test ! -e "${PUSHGATEWAY_ENV}"
    check "[opts] no logger call on success" test ! -s "${S}/logger-calls"
    check_eq "[opts] work dirs left in /tmp after the successful runs" "$(workdirs_left)" 0
    opts_role
    check_eq "[opts] work dirs left in /tmp after the --role runs" "$(workdirs_left)" 0
}

# ---------------------------------------------------------------------------
# --prometheus-retention-size / PROMETHEUS_RETENTION_SIZE
# ---------------------------------------------------------------------------
# cap_state <label> <want size> <want saved value|none> [output file]
cap_state() {
    local l="$1" want="$2" saved="$3" out="${4:-${LOG}}"
    check_eq "[retention] ${l}: rendered size" "$(retention_size)" "${want}"
    check_eq "[retention] ${l}: rendered time" "$(retention_time)" 15d
    check_eq "[retention] ${l}: anchored size lines" "$(grep -c -E "${RETENTION_ANCHOR_RE}" "${TREE}/prometheus/prometheus.yml" || true)" 1
    check "[retention] ${l}: output has 'Prometheus keeps 15 days of data, or less once it reaches ${want}'" \
        has_text "[monitoring-install] Prometheus keeps 15 days of data, or less once it reaches ${want}" "${out}"
    if [[ "${saved}" == none ]]; then
        check "[retention] ${l}: no ${ENVF}" test ! -e "${ENVF}"
    else
        check_eq "[retention] ${l}: ${ENVF}" "$(cat "${ENVF}" 2>/dev/null)" "PROMETHEUS_RETENTION_SIZE=${saved}"
        check_eq "[retention] ${l}: ${ENVF} mode" "$(stat -c %a "${ENVF}" 2>/dev/null)" 644
    fi
    check_not "[retention] ${l}: no warning about a missing retention size line" has_text 'has no retention size line' "${out}"
    save_config "retention-${l}"
}
# Nothing reached compose up or a Prometheus restart since docker-calls was emptied.
no_stack_change() {
    check_not "[retention] $1: no 'compose … up' call" grep -q -E '^docker compose .* up( |$)' "${S}/docker-calls"
    check_not "[retention] $1: no 'docker restart' call" grep -q -E '^docker restart ' "${S}/docker-calls"
}
bad_msg="Invalid Prometheus retention size '20G': use a whole number followed by B, KB, MB, GB, TB, PB or EB, for example 20GB"
# refused_before_download <label> [env] <args...>: post-install.sh with 20G,
# as the option or with 'env' as PROMETHEUS_RETENTION_SIZE, exits 2
# before any download, and the node is as the last good run left it: the
# tree with its rendered files, /usr/local/bin, prometheus.env, the stack.
refused_before_download() {
    local l="$1" tree_before bin_before f
    shift
    tree_before="$(tree_digest "${TREE}")"
    bin_before="$(tree_digest /usr/local/bin)"
    : > "${S}/curl-calls"
    : > "${S}/docker-calls"
    if [[ "$1" == env ]]; then
        shift
        PROMETHEUS_RETENTION_SIZE=20G post_install "${l}" "$@"
    else
        post_install "${l}" "$@"
    fi
    check_eq "[retention] ${l}: post-install.sh rc" "${rc}" 2
    check "[retention] ${l}: stderr has 'ERROR: ${bad_msg}'" has_line "ERROR: ${bad_msg}" "/w/${l}.err"
    check_not "[retention] ${l}: no FAILED banner (it stops before the EXIT trap is set)" has_text 'monitoring install FAILED' "/w/${l}.err"
    check "[retention] ${l}: no curl call (nothing downloaded)" test ! -s "${S}/curl-calls"
    check "[retention] ${l}: no install log written" test ! -e "${LOG}"
    check_eq "[retention] ${l}: ${TREE} unchanged (paths, modes, owners, mtimes, contents)" "$(tree_digest "${TREE}")" "${tree_before}"
    check_eq "[retention] ${l}: /usr/local/bin unchanged" "$(tree_digest /usr/local/bin)" "${bin_before}"
    check_eq "[retention] ${l}: rendered size unchanged" "$(retention_size)" 16GB
    for f in prometheus/prometheus.yml cloudwatch-exporter/config.yml \
             grafana/datasources/datasource.yml compose/head.yml; do
        check_not "[retention] ${l}: ${f} still rendered (no __PLACEHOLDER__ but the anchor)" placeholder_left "${TREE}/${f}"
    done
    check_eq "[retention] ${l}: ${ENVF} unchanged" "$(cat "${ENVF}" 2>/dev/null)" "PROMETHEUS_RETENTION_SIZE=16GB"
    check_eq "[retention] ${l}: work dirs left in /tmp" "$(workdirs_left)" 0
    no_stack_change "${l}"
}
scenario_retention() {
    unset PROMETHEUS_RETENTION_SIZE
    post_install boot localtest
    check_rc "[retention] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[retention] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    cap_state boot "${DEFAULT_CAP}" none

    PROMETHEUS_RETENTION_SIZE=20GB installer env20
    check_rc "[retention] env20: install.sh" "${rc}" /w/env20.out
    check "[retention] env20: output ends with '[monitoring-install] Done.'" ends_done /w/env20.out
    cap_state env20 20GB 20GB /w/env20.out

    installer keep
    check_rc "[retention] keep: install.sh without the variable" "${rc}" /w/keep.out
    cap_state keep 20GB 20GB /w/keep.out

    post_install reextract localtest
    check_rc "[retention] reextract: post-install.sh re-run" "${rc}" /w/reextract.out /w/reextract.err
    check "[retention] reextract: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    cap_state reextract 20GB 20GB

    post_install opt16 localtest --prometheus-retention-size=16GB
    check_rc "[retention] opt16: post-install.sh --prometheus-retention-size=16GB" "${rc}" /w/opt16.out /w/opt16.err
    check "[retention] opt16: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    cap_state opt16 16GB 16GB

    : > "${S}/docker-calls"
    PROMETHEUS_RETENTION_SIZE=20G installer bad-env
    check_rc_nonzero "[retention] bad-env: install.sh with PROMETHEUS_RETENTION_SIZE=20G" "${rc}"
    check "[retention] bad-env: output has '[monitoring-install][ERROR] ${bad_msg}'" \
        has_line "[monitoring-install][ERROR] ${bad_msg}" /w/bad-env.out
    check_eq "[retention] bad-env: ${ENVF} unchanged" "$(cat "${ENVF}" 2>/dev/null)" "PROMETHEUS_RETENTION_SIZE=16GB"
    check_eq "[retention] bad-env: rendered size unchanged" "$(retention_size)" 16GB
    no_stack_change bad-env

    : > "${S}/docker-calls"
    refused_before_download bad-opt localtest --prometheus-retention-size=20G
    refused_before_download bad-env-post-install env localtest

    rm -f "${ENVF}"
    installer reset
    check_rc "[retention] reset: install.sh after removing ${ENVF}" "${rc}" /w/reset.out
    check "[retention] reset: output ends with '[monitoring-install] Done.'" ends_done /w/reset.out
    cap_state reset "${DEFAULT_CAP}" none /w/reset.out
}

# ---------------------------------------------------------------------------
# --prometheus-memory-limit / PROMETHEUS_MEMORY_LIMIT
# ---------------------------------------------------------------------------
MEMF=/etc/aws-parallelcluster-monitoring/prometheus-memory.env
# The node's memory, and the two limits that install.sh must compute from
# it: half of it and the whole, in MiB.
mem_total_kb="$(awk '$1 == "MemTotal:" { print $2 }' /proc/meminfo)"
HALF_MIB=$((mem_total_kb / 2 / 1024))
WHOLE_MIB=$((mem_total_kb / 1024))
bad_memory_msg="Invalid Prometheus memory limit '3G': use a whole number followed by MB or GB, for example 6GB"
NO_LIMIT_WARN='[monitoring-install][WARN] Prometheus has run without a memory limit'
# The value of every mem_limit line of the rendered compose/head.yml.
memory_limit() { sed -n -E 's/^ *mem_limit: //p' "${TREE}/compose/head.yml"; }
# memory_state <label> <want MiB> <want saved value|none> [output file]
memory_state() {
    local l="$1" want="$2" saved="$3" out="${4:-${LOG}}"
    check_eq "[memory] ${l}: mem_limit of compose/head.yml" "$(memory_limit)" "${want}m"
    check_eq "[memory] ${l}: the services that Compose gives a memory limit, and the limit in bytes" \
        "$(/usr/local/libexec/monitoring-installer-test/docker-compose -f "${TREE}/compose/head.yml" config --no-env-resolution --format json 2>/dev/null \
            | jq -r '[.services | to_entries[] | select(.value.mem_limit != null) | "\(.key) \(.value.mem_limit)"] | join("; ")')" \
        "prometheus $((want * 1048576))"
    check "[memory] ${l}: output has 'Prometheus may use up to ${want} MiB of memory'" \
        has_line "[monitoring-install] Prometheus may use up to ${want} MiB of memory" "${out}"
    if [[ "${saved}" == none ]]; then
        check "[memory] ${l}: no ${MEMF}" test ! -e "${MEMF}"
    else
        check_eq "[memory] ${l}: ${MEMF}" "$(cat "${MEMF}" 2>/dev/null)" "PROMETHEUS_MEMORY_LIMIT=${saved}"
        check_eq "[memory] ${l}: ${MEMF}: owner, group and mode" "$(stat -c '%u:%g %a' "${MEMF}" 2>/dev/null)" "0:0 644"
    fi
    check_not "[memory] ${l}: no warning about a missing mem_limit line" has_text 'has no mem_limit line' "${out}"
}
# memory_refused <label> [env] <args...>: post-install.sh with 3G, as the
# option or with 'env' as PROMETHEUS_MEMORY_LIMIT, exits 2 before any
# download, and the node is as the last good run left it: the tree with its
# rendered files, /usr/local/bin, prometheus-memory.env, the stack.
memory_refused() {
    local l="$1" tree_before bin_before
    shift
    tree_before="$(tree_digest "${TREE}")"
    bin_before="$(tree_digest /usr/local/bin)"
    : > "${S}/curl-calls"
    : > "${S}/docker-calls"
    if [[ "$1" == env ]]; then
        shift
        PROMETHEUS_MEMORY_LIMIT=3G post_install "${l}" "$@"
    else
        post_install "${l}" "$@"
    fi
    check_eq "[memory] ${l}: post-install.sh rc" "${rc}" 2
    check "[memory] ${l}: stderr has 'ERROR: ${bad_memory_msg}'" has_line "ERROR: ${bad_memory_msg}" "/w/${l}.err"
    check_not "[memory] ${l}: no FAILED banner (it stops before the EXIT trap is set)" has_text 'monitoring install FAILED' "/w/${l}.err"
    check "[memory] ${l}: no curl call (nothing downloaded)" test ! -s "${S}/curl-calls"
    check "[memory] ${l}: no docker call" test ! -s "${S}/docker-calls"
    check "[memory] ${l}: no install log written" test ! -e "${LOG}"
    check_eq "[memory] ${l}: ${TREE} unchanged (paths, modes, owners, mtimes, contents)" "$(tree_digest "${TREE}")" "${tree_before}"
    check_eq "[memory] ${l}: /usr/local/bin unchanged" "$(tree_digest /usr/local/bin)" "${bin_before}"
    check_eq "[memory] ${l}: mem_limit unchanged" "$(memory_limit)" 2048m
    check_eq "[memory] ${l}: ${MEMF} unchanged" "$(cat "${MEMF}" 2>/dev/null)" "PROMETHEUS_MEMORY_LIMIT=2048MB"
    check_eq "[memory] ${l}: work dirs left in /tmp" "$(workdirs_left)" 0
}
scenario_memory() {
    local rss_mib want
    unset PROMETHEUS_MEMORY_LIMIT
    echo "# info: MemTotal: ${mem_total_kb} kB; half of it ${HALF_MIB} MiB, the whole ${WHOLE_MIB} MiB"
    post_install boot localtest
    check_rc "[memory] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[memory] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    memory_state boot "${HALF_MIB}" none
    # A new node has no prometheus container: Docker says so, and
    # Prometheus is not asked what it uses.
    check "[memory] boot: docker-calls has 'inspect -f {{.HostConfig.Memory}} prometheus'" \
        has_line 'docker inspect -f {{.HostConfig.Memory}} prometheus' "${S}/docker-calls"
    check_not "[memory] boot: no request for Prometheus's own metrics" has_text 'http://127.0.0.1:9090/metrics ' "${S}/curl-calls"

    PROMETHEUS_MEMORY_LIMIT=3GB installer env3
    check_rc "[memory] env3: install.sh" "${rc}" /w/env3.out
    check "[memory] env3: output ends with '[monitoring-install] Done.'" ends_done /w/env3.out
    memory_state env3 3072 3GB /w/env3.out

    installer keep
    check_rc "[memory] keep: install.sh without the variable" "${rc}" /w/keep.out
    memory_state keep 3072 3GB /w/keep.out

    post_install reextract localtest
    check_rc "[memory] reextract: post-install.sh re-run" "${rc}" /w/reextract.out /w/reextract.err
    check "[memory] reextract: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    memory_state reextract 3072 3GB

    post_install opt localtest --prometheus-memory-limit=2048MB
    check_rc "[memory] opt: post-install.sh --prometheus-memory-limit=2048MB" "${rc}" /w/opt.out /w/opt.err
    check "[memory] opt: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    memory_state opt 2048 2048MB

    : > "${S}/docker-calls"
    PROMETHEUS_MEMORY_LIMIT=3G installer bad-env
    check_rc_nonzero "[memory] bad-env: install.sh with PROMETHEUS_MEMORY_LIMIT=3G" "${rc}"
    check "[memory] bad-env: output has '[monitoring-install][ERROR] ${bad_memory_msg}'" \
        has_line "[monitoring-install][ERROR] ${bad_memory_msg}" /w/bad-env.out
    check_eq "[memory] bad-env: ${MEMF} unchanged" "$(cat "${MEMF}" 2>/dev/null)" "PROMETHEUS_MEMORY_LIMIT=2048MB"
    check_eq "[memory] bad-env: mem_limit unchanged" "$(memory_limit)" 2048m
    check_not "[memory] bad-env: no 'compose … up' call" grep -q -E '^docker compose .* up( |$)' "${S}/docker-calls"

    memory_refused bad-opt localtest --prometheus-memory-limit=3G
    memory_refused bad-env-post-install env localtest

    rm -f "${MEMF}"
    installer reset
    check_rc "[memory] reset: install.sh after removing ${MEMF}" "${rc}" /w/reset.out
    check "[memory] reset: output ends with '[monitoring-install] Done.'" ends_done /w/reset.out
    memory_state reset "${HALF_MIB}" none /w/reset.out

    # The upgrade of a node whose prometheus container has no limit, as one
    # that an earlier release started, and whose Prometheus uses half of the
    # default limit: the default applies.
    echo 0 > "${S}/prometheus-memory"
    printf '%.15e\n' "$((HALF_MIB * 1048576 / 2))" > "${S}/prometheus-rss"
    : > "${S}/curl-calls"
    post_install small localtest
    check_rc "[memory] small: post-install" "${rc}" /w/small.out /w/small.err
    check "[memory] small: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    memory_state small "${HALF_MIB}" none
    check "[memory] small: Prometheus was asked for its own metrics" \
        has_line 'curl GET http://127.0.0.1:9090/metrics rc=0' "${S}/curl-calls"
    check_not "[memory] small: install log has no WARN line about a Prometheus without a limit" has_text "${NO_LIMIT_WARN}" "${LOG}"

    # The same node with a Prometheus that uses nine tenths of the default
    # limit: the upgrade doesn't put it under a limit that it exceeds.
    rss_mib=$((HALF_MIB * 9 / 10))
    printf '%.15e\n' "$((rss_mib * 1048576))" > "${S}/prometheus-rss"
    echo "# info: Prometheus reports process_resident_memory_bytes $(cat "${S}/prometheus-rss")"
    post_install upgrade localtest
    check_rc "[memory] upgrade: post-install" "${rc}" /w/upgrade.out /w/upgrade.err
    check "[memory] upgrade: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    memory_state upgrade "${WHOLE_MIB}" "${WHOLE_MIB}MB"
    want="${NO_LIMIT_WARN} and uses ${rss_mib} MiB, more than 80% of the default limit of ${HALF_MIB} MiB (half of this node's memory). So that this run doesn't put it under a limit that stops it, its limit is this node's whole memory, ${WHOLE_MIB} MiB, saved in ${MEMF}: for Prometheus, nothing changes. To set another limit, run post-install.sh with --prometheus-memory-limit=SIZE or install.sh with PROMETHEUS_MEMORY_LIMIT=SIZE: see 'Prometheus memory use' in README.md"
    check "[memory] upgrade: install log has '[WARN] Prometheus has run without a memory limit and uses ${rss_mib} MiB, more than 80% of the default limit of ${HALF_MIB} MiB … its limit is this node's whole memory, ${WHOLE_MIB} MiB …'" \
        has_line "${want}" "${LOG}"
    check_eq "[memory] upgrade: WARN lines about a Prometheus without a limit" "$(grep -c -F -- "${NO_LIMIT_WARN}" "${LOG}" || true)" 1

    # The container that the upgrade made has the limit. A later run keeps
    # the saved one, and asks neither Docker nor Prometheus.
    echo "$((WHOLE_MIB * 1048576))" > "${S}/prometheus-memory"
    : > "${S}/curl-calls"
    : > "${S}/docker-calls"
    installer after
    check_rc "[memory] after: install.sh" "${rc}" /w/after.out
    check "[memory] after: output ends with '[monitoring-install] Done.'" ends_done /w/after.out
    memory_state after "${WHOLE_MIB}" "${WHOLE_MIB}MB" /w/after.out
    check_not "[memory] after: output has no WARN line about a Prometheus without a limit" has_text "${NO_LIMIT_WARN}" /w/after.out
    check_not "[memory] after: no request for Prometheus's own metrics" has_text 'http://127.0.0.1:9090/metrics ' "${S}/curl-calls"
    check_not "[memory] after: docker-calls has no 'inspect -f {{.HostConfig.Memory}} prometheus'" \
        has_text '{{.HostConfig.Memory}}' "${S}/docker-calls"
    rm -f "${S}/prometheus-memory" "${S}/prometheus-rss"
}

# ---------------------------------------------------------------------------
# --pushgateway / PUSHGATEWAY
# ---------------------------------------------------------------------------
# pushgateway_state <label> <on|off> [output file]: what the last install
# left for the Pushgateway. docker-calls and curl-calls hold that run only.
pushgateway_state() {
    local l="$1" want="$2" out="${3:-${LOG}}" cfg="${TREE}/prometheus/prometheus.yml"
    local location="${TREE}/nginx/conf.d/pushgateway.location" calls="${S}/docker-calls" up_all reload removed
    up_all="$(first_line "docker compose -f ${TREE}/compose/head.yml -p monitoring-head up -d" "${calls}")"
    reload="$(first_line "docker exec nginx nginx -s reload" "${calls}")"
    removed="$(first_line "${PUSHGATEWAY_RM}" "${calls}")"
    check "[pushgateway] ${l}: docker-calls has the stack's 'up -d'" test -n "${up_all}"
    check_eq "[pushgateway] ${l}: BEGIN and END pushgateway lines in prometheus.yml" \
        "$(grep -c -x -E '  # (BEGIN|END) pushgateway' "${cfg}" || true)" 2
    if [[ "${want}" == on ]]; then
        check_eq "[pushgateway] ${l}: pushgateway jobs in prometheus.yml" "$(count_text "job_name: 'pushgateway'" "${cfg}")" 1
        check_eq "[pushgateway] ${l}: drop rules between the BEGIN and END lines" \
            "$(sed -n '/^  # BEGIN pushgateway$/,/^  # END pushgateway$/p' "${cfg}" | grep -c -x -F '        action: drop' || true)" 2
        check "[pushgateway] ${l}: the job scrapes 127.0.0.1:9091" has_line "      - targets: ['127.0.0.1:9091']" "${cfg}"
        check "[pushgateway] ${l}: nginx/conf.d/pushgateway.location is nginx/pushgateway.location" \
            same_content "${TREE}/nginx/pushgateway.location" "${location}"
        check_eq "[pushgateway] ${l}: its mode" "$(stat -c %a "${location}" 2>/dev/null)" 644
        check "[pushgateway] ${l}: output has 'Pushgateway: on'" has_line '[monitoring-install] Pushgateway: on' "${out}"
        check "[pushgateway] ${l}: the container is not removed" test -z "${removed}"
        check "[pushgateway] ${l}: curl-calls has the DELETE of the legacy push group, which needs the Pushgateway" \
            has_line 'curl DELETE http://127.0.0.1:9091/metrics/job/cost rc=0' "${S}/curl-calls"
    else
        check_eq "[pushgateway] ${l}: pushgateway jobs in prometheus.yml" "$(count_text "job_name: 'pushgateway'" "${cfg}")" 0
        check_not "[pushgateway] ${l}: prometheus.yml names port 9091 nowhere outside its comments" \
            grep -q -F '9091' <<<"$(grep -v -E '^ *#' "${cfg}")"
        check "[pushgateway] ${l}: no nginx/conf.d/pushgateway.location" test ! -e "${location}"
        check "[pushgateway] ${l}: output has 'Pushgateway: off (post-install.sh --pushgateway=on turns it on)'" \
            has_line '[monitoring-install] Pushgateway: off (post-install.sh --pushgateway=on turns it on)' "${out}"
        check "[pushgateway] ${l}: 'compose … rm --stop --force pushgateway' comes after the stack's 'up -d' and nginx's reload" \
            test -n "${removed}" -a -n "${reload}" -a "${removed:-0}" -gt "${up_all:-0}" -a "${removed:-0}" -gt "${reload:-0}"
        check_not "[pushgateway] ${l}: curl-calls has no request to the Pushgateway's port" \
            grep -q -F 'http://127.0.0.1:9091/' "${S}/curl-calls"
    fi
    check_not "[pushgateway] ${l}: no 'docker rm', 'stop' or 'kill' of a container by name" \
        grep -q -E '^docker (kill|stop|rm)( |$)' "${calls}"
    # The check of the containers after 'up -d' (containers_stay_up) reads
    # the Pushgateway's container where it runs. Where it is off, a
    # container of an earlier run is left out: it is removed at the end.
    check_eq "[pushgateway] ${l}: reads of the pushgateway container's status and restart count" \
        "$(grep -c -x -F 'docker inspect -f {{.State.Status}}/{{.RestartCount}} pushgateway' "${calls}" || true)" \
        "$([[ "${want}" == on ]] && echo 2 || echo 0)"
    save_config "pushgateway-${l}"
}
# pushgateway_saved <label> <on|off>: the choice that the installer saved.
pushgateway_saved() {
    check_eq "[pushgateway] $1: ${PUSHGATEWAY_ENV} owner, group and mode" \
        "$(stat -c '%u:%g %a' "${PUSHGATEWAY_ENV}" 2>/dev/null)" "0:0 644"
    check_eq "[pushgateway] $1: ${PUSHGATEWAY_ENV}" "$(cat "${PUSHGATEWAY_ENV}" 2>/dev/null)" "PUSHGATEWAY=$2"
}
pushgateway_reset_calls() { : > "${S}/docker-calls"; : > "${S}/curl-calls"; }
scenario_pushgateway() {
    local before
    unset PUSHGATEWAY
    pushgateway_reset_calls
    post_install boot localtest
    check_rc "[pushgateway] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[pushgateway] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    pushgateway_state boot off
    check "[pushgateway] boot: no ${PUSHGATEWAY_ENV} (nothing was chosen)" test ! -e "${PUSHGATEWAY_ENV}"

    # Turned on in place, as the README shows.
    pushgateway_reset_calls
    PUSHGATEWAY=on installer on
    check_rc "[pushgateway] on: install.sh with PUSHGATEWAY=on" "${rc}" /w/on.out
    check "[pushgateway] on: output ends with '[monitoring-install] Done.'" ends_done /w/on.out
    pushgateway_state on on /w/on.out
    pushgateway_saved on on

    # Later runs keep it on: an install.sh re-run, and a post-install.sh
    # re-run, which installs a new tree, as an upgrade does.
    pushgateway_reset_calls
    installer keep
    check_rc "[pushgateway] keep: install.sh without the variable" "${rc}" /w/keep.out
    pushgateway_state keep on /w/keep.out
    pushgateway_saved keep on
    pushgateway_reset_calls
    post_install upgrade localtest
    check_rc "[pushgateway] upgrade: post-install.sh re-run without the option" "${rc}" /w/upgrade.out /w/upgrade.err
    check "[pushgateway] upgrade: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    pushgateway_state upgrade on
    pushgateway_saved upgrade on

    # Off again, with the option.
    pushgateway_reset_calls
    post_install off localtest --pushgateway=off
    check_rc "[pushgateway] off: post-install.sh --pushgateway=off" "${rc}" /w/off.out /w/off.err
    check "[pushgateway] off: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    pushgateway_state off off
    pushgateway_saved off off

    # Another value stops post-install.sh before any download.
    before="$(tree_digest "${TREE}")"
    pushgateway_reset_calls
    post_install bad-opt localtest --pushgateway=maybe
    check_eq "[pushgateway] bad-opt: post-install.sh --pushgateway=maybe rc" "${rc}" 2
    check "[pushgateway] bad-opt: stderr has \"ERROR: --pushgateway must be on or off, not 'maybe'\"" \
        has_line "ERROR: --pushgateway must be on or off, not 'maybe'" /w/bad-opt.err
    check "[pushgateway] bad-opt: no curl call (nothing downloaded)" test ! -s "${S}/curl-calls"
    check "[pushgateway] bad-opt: no docker call" test ! -s "${S}/docker-calls"
    check "[pushgateway] bad-opt: no install log written" test ! -e "${LOG}"
    check_eq "[pushgateway] bad-opt: ${TREE} unchanged (paths, modes, owners, mtimes, contents)" "$(tree_digest "${TREE}")" "${before}"
    pushgateway_saved bad-opt off

    # And install.sh, in place, before it changes prometheus.yml or the stack.
    before="$(sha256sum < "${TREE}/prometheus/prometheus.yml")"
    pushgateway_reset_calls
    PUSHGATEWAY=maybe installer bad-env
    check_rc_nonzero "[pushgateway] bad-env: install.sh with PUSHGATEWAY=maybe" "${rc}"
    check "[pushgateway] bad-env: output has \"[monitoring-install][ERROR] Invalid PUSHGATEWAY value 'maybe': use on or off\"" \
        has_line "[monitoring-install][ERROR] Invalid PUSHGATEWAY value 'maybe': use on or off" /w/bad-env.out
    check_not "[pushgateway] bad-env: no 'compose … up' call" grep -q -E '^docker compose .* up( |$)' "${S}/docker-calls"
    check_eq "[pushgateway] bad-env: prometheus.yml unchanged" "$(sha256sum < "${TREE}/prometheus/prometheus.yml")" "${before}"
    pushgateway_saved bad-env off
}

# ---------------------------------------------------------------------------
# --offline and the AMI bake marker
# ---------------------------------------------------------------------------
MARKER="${TREE}/.ami-bake"
want_marker() { printf 'MONITORING_REF=localtest\nMONITORING_REPO_SLUG=%s\n' "${SLUG}"; }
# The marker holds exactly want_marker's bytes.
marker_as_baked() { [[ -r "${MARKER}" && "$(sha256sum < "${MARKER}")" == "$(want_marker | sha256sum)" ]]; }
no_marker_msg() { # no_marker_msg <missing file>
    echo "ERROR: offline mode needs the monitoring tree that parallelcluster-setup/build-ami.sh bakes into the AMI; $1 not found"
}
OFFLINE_LINE="Offline mode: using localtest baked into this AMI (${TREE}); no download"
OFFLINE_LOG="[monitoring-install] Offline mode: using the AMI's container runtime and images; no downloads, package installs or image pulls"
LATEST_MSG="ERROR: offline mode can't resolve latest (it needs GitHub); this AMI holds localtest: pass that version or none"
MISMATCH_MSG="ERROR: Args ask for v9.9, but this AMI holds localtest: rebuild the AMI or change Args"
HEAD_MSG="[monitoring-install][ERROR] Offline mode (--offline) supports compute nodes only, and this is a head node. Remove --offline from this node's arguments"
RUNTIME_MSG="[monitoring-install][ERROR] Offline mode: Docker and the Docker Compose plugin aren't usable on this node, and offline mode doesn't install them. Use an AMI built with parallelcluster-setup/build-ami.sh"
TOOLKIT_MSG="[monitoring-install][ERROR] Offline mode: the NVIDIA Container Toolkit isn't installed on this GPU node. Use an AMI built with parallelcluster-setup/build-ami.sh --type gpu"
COMPOSE_UP_LINE="docker compose -f ${TREE}/compose/${compute_compose} -p monitoring-compute up -d"
reset_calls() { : > "${S}/curl-calls"; : > "${S}/pkg-calls"; : > "${S}/docker-calls"; : > "${S}/systemctl-calls"; }

# bake <label> [VAR=value...]: runs the AMI build component as EC2 Image
# Builder does (root, bash), with the given environment. Output in
# /w/<label>.out and /w/<label>.err; rc holds the exit status.
bake() {
    local label="$1"
    shift
    env "$@" bash /w/component.sh > "/w/${label}.out" 2> "/w/${label}.err"
    rc=$?
}
# bake_checks <label>: the bake succeeded and wrote the marker last.
bake_checks() {
    local l="$1"
    check_rc "[bake] ${l}: component" "${rc}" "/w/${l}.out" "/w/${l}.err"
    check_eq "[bake] ${l}: last output line" "$(tail -n 1 "/w/${l}.out")" "[monitoring-install] Custom AMI pre-installation complete"
    check_eq "[bake] ${l}: the line before it" "$(tail -n 2 "/w/${l}.out" | head -n 1)" \
        "[monitoring-install] Wrote the bake marker ${MARKER}: MONITORING_REF=localtest"
    check "[bake] ${l}: ${MARKER} is exactly 'MONITORING_REF=localtest' and 'MONITORING_REPO_SLUG=${SLUG}'" \
        marker_as_baked
    check_eq "[bake] ${l}: ${MARKER} mode" "$(stat -c %a "${MARKER}" 2>/dev/null)" 644
    check "[bake] ${l}: docker-calls has the image pre-pull 'compose -f …/compose/${compute_compose} pull'" \
        has_line "docker compose -f ${TREE}/compose/${compute_compose} pull" "${S}/docker-calls"
    check "[bake] ${l}: the real Docker CLI is installed" test -x /usr/bin/docker
    check "[bake] ${l}: the Compose plugin is installed" test -x /usr/libexec/docker/cli-plugins/docker-compose
    if [[ "${ROLE}" == pc-gpu ]]; then
        check "[bake] ${l}: nvidia-ctk is installed" command -v nvidia-ctk
        check "[bake] ${l}: pkg-calls has 'dnf -y install nvidia-container-toolkit'" \
            has_line 'dnf -y install nvidia-container-toolkit' "${S}/pkg-calls"
        check_not "[bake] ${l}: /etc/docker/daemon.json has no nvidia runtime (the component doesn't configure it)" \
            jq -e '.runtimes.nvidia' /etc/docker/daemon.json
    fi
}
# stage_bake: the state an AMI from build-ami.sh leaves, without the network:
# the tree in ${TREE} and the marker in the format bake checks. With
# state/fake-runtime, the docker stub stands in for the baked runtime.
stage_bake() {
    mkdir -p "${TREE}"
    tar -xzf /w/tree.tar.gz -C "${TREE}" --strip-components 1 || setup_error "could not stage the tree in ${TREE}"
    want_marker > "${MARKER}"
    chmod 0644 "${MARKER}"
}
# expect_refused_early <label> <message>: post-install.sh refused --offline
# before the installer ran.
expect_refused_early() {
    local l="$1" msg="$2" err="/w/$1.err"
    check_rc_nonzero "[offline] ${l}: post-install" "${rc}"
    check "[offline] ${l}: stderr has '${msg}'" has_line "${msg}" "${err}"
    check "[offline] ${l}: stderr has 'monitoring install FAILED with exit ${rc}'" \
        has_line "monitoring install FAILED with exit ${rc}" "${err}"
    check_not "[offline] ${l}: stderr has no '${TAIL_LINE}' (the installer didn't run)" has_line "${TAIL_LINE}" "${err}"
    check "[offline] ${l}: no install log" test ! -e "${LOG}"
    check "[offline] ${l}: no curl call" test ! -s "${S}/curl-calls"
    check "[offline] ${l}: no dnf, yum or apt-get call" test ! -s "${S}/pkg-calls"
    check_eq "[offline] ${l}: work dirs left in /tmp" "$(workdirs_left)" 0
}
# expect_refused_late <label> <message>: installer/install.sh refused it.
expect_refused_late() {
    local l="$1" msg="$2" err="/w/$1.err"
    check_rc_nonzero "[offline] ${l}: post-install" "${rc}"
    check "[offline] ${l}: output has '${OFFLINE_LINE}'" has_line "${OFFLINE_LINE}" "/w/${l}.out"
    check "[offline] ${l}: install log has '${msg}'" has_line "${msg}" "/w/${l}-install.log"
    check "[offline] ${l}: stderr has 'monitoring install FAILED with exit ${rc}'" \
        has_line "monitoring install FAILED with exit ${rc}" "${err}"
    check "[offline] ${l}: stderr has '${TAIL_LINE}'" has_line "${TAIL_LINE}" "${err}"
    check "[offline] ${l}: no curl call" test ! -s "${S}/curl-calls"
    check "[offline] ${l}: no dnf, yum or apt-get call" test ! -s "${S}/pkg-calls"
    check_not "[offline] ${l}: no 'compose … up' call" grep -q -E '^docker compose .* up( |$)' "${S}/docker-calls"
    check_eq "[offline] ${l}: work dirs left in /tmp" "$(workdirs_left)" 0
}
# offline_boot_checks <label>: a successful offline boot on a baked AMI.
offline_boot_checks() {
    local l="$1"
    check_rc "[offline] ${l}: post-install" "${rc}" "/w/${l}.out" "/w/${l}.err"
    check "[offline] ${l}: output has '${OFFLINE_LINE}'" has_line "${OFFLINE_LINE}" "/w/${l}.out"
    check "[offline] ${l}: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[offline] ${l}: log has '${OFFLINE_LOG}'" has_line "${OFFLINE_LOG}" "${LOG}"
    check "[offline] ${l}: log has 'skipping OS bootstrap (${expected})'" has_text "skipping OS bootstrap (${expected})" "${LOG}"
    check "[offline] ${l}: no curl call" test ! -s "${S}/curl-calls"
    check "[offline] ${l}: no dnf, yum or apt-get call" test ! -s "${S}/pkg-calls"
    check_not "[offline] ${l}: the trace runs no curl, dnf, yum or apt-get" grep -q -E '^\++ (curl|dnf|yum|apt-get) ' "${LOG}"
    check "[offline] ${l}: docker-calls has '${COMPOSE_UP_LINE} --pull never'" \
        has_line "${COMPOSE_UP_LINE} --pull never" "${S}/docker-calls"
    check_eq "[offline] ${l}: compose up calls" "$(grep -c -E '^docker compose .* up( |$)' "${S}/docker-calls" || true)" 1
    check_not "[offline] ${l}: no pull in docker-calls" grep -q -E '(^| )pull( |$)' "${S}/docker-calls"
    check "[offline] ${l}: ${MARKER} is unchanged" marker_as_baked
    # The version of a baked tree is the marker's.
    check "[offline] ${l}: no ${TREE}/.installed-ref" test ! -e "${TREE}/.installed-ref"
    version_checks "[offline] ${l}:"
    check_eq "[offline] ${l}: owner of the monitoring tree" "$(stat -c %U "${TREE}" 2>/dev/null)" "${user}"
    check "[offline] ${l}: no aws call" test ! -s "${S}/aws-calls"
    check_eq "[offline] ${l}: work dirs left in /tmp" "$(workdirs_left)" 0
    if [[ "${ROLE}" == pc-gpu ]]; then
        check "[offline] ${l}: log has 'NVIDIA GPU detected — offline mode: using the NVIDIA Container Toolkit in the AMI'" \
            has_text 'NVIDIA GPU detected — offline mode: using the NVIDIA Container Toolkit in the AMI' "${LOG}"
        check_not "[offline] ${l}: log has no 'Installing nvidia-container-toolkit'" has_text 'Installing nvidia-container-toolkit' "${LOG}"
        check "[offline] ${l}: /etc/docker/daemon.json registers the nvidia runtime (nvidia-ctk runtime configure ran)" \
            jq -e '.runtimes.nvidia' /etc/docker/daemon.json
        check "[offline] ${l}: systemctl-calls has 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
        check_not "[offline] ${l}: compose/compute.gpu.yml has no __MONITORING_HOME__" \
            has_text '__MONITORING_HOME__' "${TREE}/compose/compute.gpu.yml"
    else
        check_not "[offline] ${l}: log has no 'NVIDIA GPU detected'" has_text 'NVIDIA GPU detected' "${LOG}"
        check_not "[offline] ${l}: systemctl-calls has no 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
    fi
}

scenario_bake() {
    touch "${S}/fail-compose-pull"
    bake bake-fail MONITORING_REF=localtest
    rm -f "${S}/fail-compose-pull"
    check_rc_nonzero "[bake] bake-fail: component with a failing image pre-pull" "${rc}"
    check "[bake] bake-fail: stderr has 'docker compose pull failed for compose/${compute_compose}'" \
        has_line "[monitoring-install][ERROR] docker compose pull failed for compose/${compute_compose}" /w/bake-fail.err
    check "[bake] bake-fail: no ${MARKER} (it is written last)" test ! -e "${MARKER}"
    check "[bake] bake-fail: the tree is in ${TREE}" test -r "${TREE}/installer/install.sh"
    : > "${S}/docker-calls"
    bake bake
    bake_checks bake
    check "[bake] bake: output has \"[build-ami] Resolved 'latest' -> localtest (${latest_url})\"" \
        has_line "[build-ami] Resolved 'latest' -> localtest (${latest_url})" /w/bake.out
    check "[bake] bake: output has '[build-ami] fetched tag localtest'" has_line '[build-ami] fetched tag localtest' /w/bake.out
    echo "# info: package-manager calls in the two bakes: $(wc -l < "${S}/pkg-calls")"
}

scenario_offline_boot() {
    bake bake MONITORING_REF=localtest
    bake_checks bake
    touch "${S}/offline-network"
    reset_calls
    post_install offline --offline
    offline_boot_checks offline
    reset_calls
    # A ref that an earlier download recorded in the tree, before the AMI
    # build replaced it: it is not the baked tree's.
    echo v0.0 > "${TREE}/.installed-ref"
    post_install offline-ref localtest --offline
    offline_boot_checks offline-ref
    if [[ "${ROLE}" == pc-gpu ]]; then
        # An AMI that was built with another dcgm-exporter image holds that
        # image only, and the queue names it next to --offline
        # (docs/custom-ami.md): Compose gets the image, nothing is pulled
        # or looked for, and the node keeps the image for later boots.
        reset_calls
        post_install offline-image --offline "--dcgm-exporter-image=${GPU_IMAGE}"
        offline_boot_checks offline-image
        check_eq "[offline] offline-image: what 'compose … up -d --pull never' got" \
            "$(tail -n 1 "${S}/compose-up-env" 2>/dev/null)" \
            "monitoring-compute DCGM_EXPORTER_IMAGE=${GPU_IMAGE} DCGM_COUNTERS_FILE=counters.csv"
        check "[offline] offline-image: log has 'dcgm-exporter image: ${GPU_IMAGE} (given to this run, saved in ${DCGMF})'" \
            has_line "[monitoring-install] dcgm-exporter image: ${GPU_IMAGE} (given to this run, saved in ${DCGMF})" "${LOG}"
        check_eq "[offline] offline-image: ${DCGMF}" "$(tr '\n' ';' < "${DCGMF}" 2>/dev/null)" "DCGM_EXPORTER_IMAGE=${GPU_IMAGE};"
        check_eq "[offline] offline-image: ${DCGMF}: owner, group and mode" "$(stat -c '%u:%g %a' "${DCGMF}" 2>/dev/null)" "0:0 644"
        check_not "[offline] offline-image: no 'image inspect' in docker-calls (offline, the installer looks for no image)" \
            grep -q -E '^docker image inspect ' "${S}/docker-calls"
    fi
    # The pinned Compose parses the offline command line: it only fails to
    # reach a daemon. A bad --pull value or flag fails before that.
    local out
    out="$(DOCKER_HOST=unix:///nonexistent.sock /usr/libexec/docker/cli-plugins/docker-compose \
        -f "${TREE}/compose/${compute_compose}" -p monitoring-compute up -d --pull never 2>&1)"
    check "[offline] Compose accepts 'up -d --pull never' (it fails only at the daemon connection)" \
        grep -q -F 'failed to connect to the docker API' <<<"${out}"
    echo "# info: compose without a daemon: ${out}"
}

scenario_baked_default() {
    bake bake MONITORING_REF=localtest
    bake_checks bake
    reset_calls
    post_install baked localtest
    check_rc "[baked-default] post-install.sh localtest" "${rc}" /w/baked.out /w/baked.err
    check "[baked-default] install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[baked-default] fetched the tag tarball refs/tags/localtest.tar.gz" \
        has_line "curl GET https://github.com/${SLUG}/archive/refs/tags/localtest.tar.gz rc=0" "${S}/curl-calls"
    check "[baked-default] no ${MARKER}: the downloaded tree replaced the baked one" test ! -e "${MARKER}"
    check_eq "[baked-default] ${TREE}/.installed-ref: the version that post-install.sh downloaded" \
        "$(cat "${TREE}/.installed-ref" 2>/dev/null)" localtest
    version_checks "[baked-default]"
    check "[baked-default] log has 'skipping OS bootstrap (${expected})'" has_text "skipping OS bootstrap (${expected})" "${LOG}"
    check_not "[baked-default] log has no 'Offline mode'" has_text 'Offline mode' "${LOG}"
    check "[baked-default] docker-calls has '${COMPOSE_UP_LINE}', the command of v3.0" has_line "${COMPOSE_UP_LINE}" "${S}/docker-calls"
    check_not "[baked-default] docker-calls has no '--pull never'" has_text '--pull never' "${S}/docker-calls"
    check_eq "[baked-default] dnf, yum and apt-get calls" "$(wc -l < "${S}/pkg-calls")" 0
    if [[ "${ROLE}" == pc-gpu ]]; then
        # The AMI holds the toolkit: the boot installs nothing, and still
        # registers the NVIDIA runtime.
        check "[baked-default] log has 'nvidia-container-toolkit is already installed (…): not installing it again'" \
            grep -q -E '^\[monitoring-install\] nvidia-container-toolkit is already installed \(.+\): not installing it again$' "${LOG}"
        check_not "[baked-default] log has no 'Installing nvidia-container-toolkit'" has_text 'Installing nvidia-container-toolkit' "${LOG}"
        check_not "[baked-default] curl-calls has no request to nvidia.github.io" has_text 'https://nvidia.github.io/' "${S}/curl-calls"
        check "[baked-default] /etc/docker/daemon.json registers the nvidia runtime" jq -e '.runtimes.nvidia' /etc/docker/daemon.json
        check "[baked-default] systemctl-calls has 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
    fi
    touch "${S}/offline-network"
    reset_calls
    post_install after-default --offline
    expect_refused_early after-default "$(no_marker_msg "${MARKER}")"
}

scenario_offline_no_marker() {
    touch "${S}/offline-network"
    reset_calls
    post_install no-tree --offline
    expect_refused_early no-tree "$(no_marker_msg "${MARKER}")"
    check "[offline] no-tree: ${TREE} doesn't exist" test ! -e "${TREE}"
    # A tree without the marker: from an AMI of an earlier release, or a
    # tree that a default run downloaded.
    rm -f "${S}/offline-network"
    post_install online localtest
    check_rc "[offline] online: post-install.sh localtest" "${rc}" /w/online.out /w/online.err
    check "[offline] online: no ${MARKER}" test ! -e "${MARKER}"
    touch "${S}/offline-network"
    reset_calls
    post_install tree-no-marker --offline
    expect_refused_early tree-no-marker "$(no_marker_msg "${MARKER}")"
    want_marker > "${MARKER}"
    rm -f "${TREE}/installer/install.sh"
    post_install no-installer --offline
    expect_refused_early no-installer "$(no_marker_msg "${TREE}/installer/install.sh")"
}

scenario_offline_latest() {
    stage_bake
    touch "${S}/offline-network"
    reset_calls
    post_install latest-offline latest --offline
    expect_refused_early latest-offline "${LATEST_MSG}"
    check_not "[offline] latest-offline: no 'Resolved' line" has_text "Resolved 'latest'" /w/latest-offline.out
    post_install latest-first --offline latest
    expect_refused_early latest-first "${LATEST_MSG}"
    check "[offline] latest: ${MARKER} is unchanged" marker_as_baked
}

scenario_offline_mismatch() {
    stage_bake
    touch "${S}/offline-network"
    reset_calls
    post_install mismatch v9.9 --offline
    expect_refused_early mismatch "${MISMATCH_MSG}"
    check "[offline] mismatch: ${MARKER} is unchanged" marker_as_baked
}

scenario_offline_head() {
    stage_bake
    touch "${S}/offline-network"
    reset_calls
    : > "${S}/logger-calls"
    post_install head-offline --offline
    expect_refused_late head-offline "${HEAD_MSG}"
    check "[offline] head-offline: install log has 'Node type: head'" \
        has_text '[monitoring-install] Node type: head' /w/head-offline-install.log
    post_install head-continue --offline --compute-failure=continue
    expect_refused_late head-continue "${HEAD_MSG}"
    check "[offline] head-continue: stderr has '$(only_line head)'" has_line "$(only_line head)" /w/head-continue.err
    check "[offline] head-continue: no logger call" test ! -s "${S}/logger-calls"
}

scenario_offline_runtime_down() {
    stage_bake
    touch "${S}/offline-network" "${S}/runtime-down"
    reset_calls
    post_install runtime-down --offline
    expect_refused_late runtime-down "${RUNTIME_MSG}"
    check "[offline] runtime-down: log has '${OFFLINE_LOG}'" has_line "${OFFLINE_LOG}" /w/runtime-down-install.log
    check_not "[offline] runtime-down: log has no 'Running OS bootstrap'" has_text 'Running OS bootstrap' /w/runtime-down-install.log
    # An installer refusal on a compute node, kept by --compute-failure=continue.
    reset_calls
    : > "${S}/logger-calls"
    post_install runtime-continue --offline --compute-failure=continue
    check_rc "[offline] runtime-continue: post-install.sh --offline --compute-failure=continue" "${rc}" \
        /w/runtime-continue.out /w/runtime-continue.err
    check "[offline] runtime-continue: stderr has 'monitoring install FAILED with exit 1'" \
        has_line 'monitoring install FAILED with exit 1' /w/runtime-continue.err
    check "[offline] runtime-continue: stderr has '${TAIL_LINE}'" has_line "${TAIL_LINE}" /w/runtime-continue.err
    check "[offline] runtime-continue: stderr has the refusal (log tail)" has_line "${RUNTIME_MSG}" /w/runtime-continue.err
    check "[offline] runtime-continue: stderr has the WARN line" has_line "$(warn_line 1 container-runtime 1)" /w/runtime-continue.err
    check "[offline] runtime-continue: logger-calls has the WARN line" \
        has_line "logger -t aws-parallelcluster-monitoring -p user.warning -- $(warn_line 1 container-runtime 1)" "${S}/logger-calls"
    record_checks runtime-continue container-runtime
    check "[offline] runtime-continue: no dnf, yum or apt-get call" test ! -s "${S}/pkg-calls"
    check "[offline] runtime-continue: no curl call" test ! -s "${S}/curl-calls"
    check_eq "[offline] runtime-continue: work dirs left in /tmp" "$(workdirs_left)" 0
}

scenario_offline_gpu_no_toolkit() {
    command -v nvidia-ctk >/dev/null 2>&1 && setup_error "nvidia-ctk is on PATH; this scenario needs a node without it"
    stage_bake
    touch "${S}/offline-network"
    reset_calls
    post_install no-toolkit --offline
    expect_refused_late no-toolkit "${TOOLKIT_MSG}"
    check "[offline] no-toolkit: log has 'skipping OS bootstrap (${expected})'" \
        has_text "skipping OS bootstrap (${expected})" /w/no-toolkit-install.log
    check_not "[offline] no-toolkit: systemctl-calls has no 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
}

scenario_offline_continue() {
    touch "${S}/offline-network"
    reset_calls
    : > "${S}/logger-calls"
    post_install cont --offline --compute-failure=continue
    expect_kept cont 0 baked-tree
    check "[offline] cont: stderr has '$(no_marker_msg "${MARKER}")'" has_line "$(no_marker_msg "${MARKER}")" /w/cont.err
    check "[offline] cont: no curl call" test ! -s "${S}/curl-calls"
    check "[offline] cont: no install log" test ! -e "${LOG}"
}

# ---------------------------------------------------------------------------
# The Cluster Logs dashboard (ParallelCluster head node)
# ---------------------------------------------------------------------------
LOG_GROUP=/aws/parallelcluster/localtest-202611270000
LOGS_DASH="${TREE}/grafana/dashboards/logs.json"
# logs_wired <label> <partition>: the dashboard names the cluster's log
# group, with the ARN in that partition.
logs_wired() {
    local l="$1" arn="arn:$2:logs:us-east-1:123456789012:log-group:${LOG_GROUP}:*"
    check_rc "[logs] ${l}: post-install" "${rc}" "/w/${l}.out" "/w/${l}.err"
    check "[logs] ${l}: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[logs] ${l}: log has 'Cluster Logs dashboard wired to ${LOG_GROUP}'" \
        has_text "[monitoring-install] Cluster Logs dashboard wired to ${LOG_GROUP}" "${LOG}"
    check_eq "[logs] ${l}: panels of logs.json that name ${arn}" "$(count_text "\"arn\": \"${arn}\"" "${LOGS_DASH}")" 7
    check_eq "[logs] ${l}: panels of logs.json that name the log group" "$(count_text "\"name\": \"${LOG_GROUP}\"" "${LOGS_DASH}")" 7
    check_not "[logs] ${l}: no __PLACEHOLDER__ left in logs.json" grep -q -E '__[A-Z][A-Z_]*__' "${LOGS_DASH}"
}
# logs_removed <label>: the cluster has no log group, or its ARN can't be
# built: the dashboard is not installed.
logs_removed() {
    local l="$1"
    check_rc "[logs] ${l}: post-install" "${rc}" "/w/${l}.out" "/w/${l}.err"
    check "[logs] ${l}: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[logs] ${l}: logs.json is not installed" test ! -e "${LOGS_DASH}"
    check_not "[logs] ${l}: log has no 'Cluster Logs dashboard wired to'" has_text 'Cluster Logs dashboard wired to' "${LOG}"
    check "[logs] ${l}: the other dashboards are installed" test -r "${TREE}/grafana/dashboards/ParallelCluster.json"
}
scenario_logs() {
    # A Region of another partition: the ARN names the partition of the
    # role's own ARN.
    echo aws-us-gov > "${S}/partition"
    post_install gov localtest
    logs_wired gov aws-us-gov
    check_not "[logs] gov: logs.json has no arn:aws:logs" has_text 'arn:aws:logs:' "${LOGS_DASH}"
    rm -f "${S}/partition"
    # CloudWatch logs off: ParallelCluster writes NONE and "false".
    echo '{"cluster": {"log_group_name": "NONE", "cw_logging_enabled": "false"}}' > /etc/chef/dna.json
    post_install off localtest
    logs_removed off
    # Logs on, in the aws partition.
    echo "{\"cluster\": {\"log_group_name\": \"${LOG_GROUP}\", \"cw_logging_enabled\": \"true\"}}" > /etc/chef/dna.json
    post_install on localtest
    logs_wired on aws
    # The partition and the account can't be read.
    touch "${S}/sts-down"
    post_install sts-down localtest
    logs_removed sts-down
}
# ---------------------------------------------------------------------------
# The containers' AWS credentials (head and login nodes)
# ---------------------------------------------------------------------------
scenario_credentials() {
    local p="${CREDS_DIR}/process.json" before
    post_install boot localtest
    check_rc "[creds] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[creds] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    check_eq "[creds] boot: key in process.json" "$(jq -r .AccessKeyId "${p}" 2>/dev/null)" ASIAKEYONE
    # The role's key rotates: the timer's next run writes the new key, and
    # restarts nothing.
    touch "${S}/rotated-credentials"
    : > "${S}/docker-calls"
    : > "${S}/systemctl-calls"
    # A node that an earlier release set up also has the second copy of the
    # key, which nothing reads.
    printf '[default]\naws_access_key_id = ASIAKEYONE\n' > "${CREDS_DIR}/credentials"
    /usr/local/bin/refresh-ec2-credentials.sh > /w/rotation.out 2>&1
    rc=$?
    check_rc "[creds] rotation: refresh-ec2-credentials.sh" "${rc}" /w/rotation.out
    check_eq "[creds] rotation: key in process.json" "$(jq -r .AccessKeyId "${p}" 2>/dev/null)" ASIAKEYTWO
    check_eq "[creds] rotation: process.json group and mode" "$(stat -c '%G %a' "${p}" 2>/dev/null)" "monitoring-creds 640"
    check "[creds] rotation: the static credentials file, as v3.4.4 and earlier wrote it, is deleted" \
        test ! -e "${CREDS_DIR}/credentials"
    check_not "[creds] rotation: no 'docker restart', 'kill', 'stop' or 'compose' call" \
        grep -q -E '^docker (restart|kill|stop|rm|compose)( |$)' "${S}/docker-calls"
    check "[creds] rotation: no systemctl call" test ! -s "${S}/systemctl-calls"
    # IMDS doesn't answer: the files of the last good run stay.
    touch "${S}/imds-credentials-down"
    before="$(sha256sum < "${p}")"
    /usr/local/bin/refresh-ec2-credentials.sh > /w/imds-down.out 2>&1
    rc=$?
    check_rc_nonzero "[creds] imds-down: refresh-ec2-credentials.sh" "${rc}"
    check_eq "[creds] imds-down: process.json unchanged" "$(sha256sum < "${p}")" "${before}"
}
# ---------------------------------------------------------------------------
# The Slurm metrics source of a ParallelCluster head node
# ---------------------------------------------------------------------------
SLURM_UNIT=/etc/systemd/system/slurm_exporter.service
SLURM_BIN=/usr/bin/prometheus-slurm-exporter
# slurm_source <label> <exporter|native> [output file]
slurm_source() {
    local l="$1" want="$2" out="${3:-${LOG}}" cfg="${TREE}/prometheus/prometheus.yml"
    check "[slurm] ${l}: output has 'Slurm metrics source: ${want} ('" has_text "[monitoring-install] Slurm metrics source: ${want} (" "${out}"
    check "[slurm] ${l}: ${SNAPSHOT_ENV} has SLURM_METRICS_SOURCE=${want}" has_line "SLURM_METRICS_SOURCE=${want}" "${SNAPSHOT_ENV}"
    if [[ "${want}" == native ]]; then
        check_eq "[slurm] ${l}: slurm_openmetrics* jobs in prometheus.yml" "$(grep -c -E "^  - job_name: 'slurm_openmetrics" "${cfg}" || true)" 5
        check_eq "[slurm] ${l}: slurm_exporter jobs in prometheus.yml" "$(count_text "job_name: 'slurm_exporter'" "${cfg}")" 0
        check "[slurm] ${l}: no Slurm exporter unit or binary" test ! -e "${SLURM_UNIT}" -a ! -e "${SLURM_BIN}"
    else
        check_eq "[slurm] ${l}: slurm_exporter jobs in prometheus.yml" "$(count_text "job_name: 'slurm_exporter'" "${cfg}")" 1
        check_eq "[slurm] ${l}: slurm_openmetrics* jobs in prometheus.yml" "$(grep -c -E "^  - job_name: 'slurm_openmetrics" "${cfg}" || true)" 0
        check "[slurm] ${l}: the Slurm exporter unit and binary are installed" test -r "${SLURM_UNIT}" -a -x "${SLURM_BIN}"
    fi
    check_eq "[slurm] ${l}: BEGIN and END slurm_metrics lines" \
        "$(grep -c -x -E '  # (BEGIN|END) slurm_metrics' "${cfg}" || true)" 2
    save_config "slurm-${l}"
}
scenario_slurm_metrics() {
    post_install boot localtest
    check_rc "[slurm] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[slurm] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    slurm_source boot exporter
    # Nothing changed: the exporter keeps running.
    : > "${S}/systemctl-calls"
    installer rerun
    check_rc "[slurm] rerun: install.sh" "${rc}" /w/rerun.out
    check "[slurm] rerun: output has 'slurm_exporter runs the installed binary and unit: not restarted'" \
        has_text '[monitoring-install] slurm_exporter runs the installed binary and unit: not restarted' /w/rerun.out
    check_not "[slurm] rerun: systemctl-calls has no 'restart slurm_exporter'" has_line 'systemctl restart slurm_exporter' "${S}/systemctl-calls"
    slurm_source rerun exporter /w/rerun.out
    # slurmctld now serves its own metrics.
    touch "${S}/native-metrics"
    post_install native localtest
    check_rc "[slurm] native: post-install" "${rc}" /w/native.out /w/native.err
    check "[slurm] native: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    slurm_source native native
    check "[slurm] native: log has 'Removed the Slurm exporter'" has_text '[monitoring-install] Removed the Slurm exporter' "${LOG}"
    check "[slurm] native: systemctl-calls has 'disable --now slurm_exporter.service'" \
        has_line 'systemctl disable --now slurm_exporter.service' "${S}/systemctl-calls"
    # And no longer does.
    rm -f "${S}/native-metrics"
    post_install back localtest
    check_rc "[slurm] back: post-install" "${rc}" /w/back.out /w/back.err
    slurm_source back exporter
}
# ---------------------------------------------------------------------------
# Downloads that fail first, or keep failing
# ---------------------------------------------------------------------------
TAG_TARBALL="https://github.com/${SLUG}/archive/refs/tags/localtest.tar.gz"
# What the curl stub prints for a request that gets no answer.
NO_ROUTE="curl: (7) Failed to connect to github.com port 443 after 0 ms: Couldn't connect to server (stub)"
# requests <address> <exit status>: the requests for an address that ended
# with that exit status, in curl-calls.
requests() { count_text "curl GET $1 rc=$2" "${S}/curl-calls"; }
# retry_lines <label> <address> <file> <failures>: the file has one line per
# failed request that another one followed, with the attempt and the wait,
# and no line for a later attempt.
retry_lines() {
    local l="$1" url="$2" file="$3" n="$4" attempt=1 wait line
    for wait in 5 15 30; do
        attempt=$((attempt + 1))
        line="WARN: could not download ${url} (${NO_ROUTE}): attempt ${attempt} of 4 in ${wait} s"
        if [[ "${attempt}" -le $((n + 1)) ]]; then
            check "[download] ${l}: ${url##*/}: '... attempt ${attempt} of 4 in ${wait} s'" has_line "${line}" "${file}"
        else
            check_not "[download] ${l}: ${url##*/}: no line for attempt ${attempt}" has_line "${line}" "${file}"
        fi
    done
}
# retried <label> <address> <file> <failures>: the download failed that many
# times, and the request after them got the file.
retried() {
    check_eq "[download] $1: ${2##*/}: requests that failed" "$(requests "$2" 7)" "$4"
    check_eq "[download] $1: ${2##*/}: requests that succeeded" "$(requests "$2" 0)" 1
    retry_lines "$@"
}
# gave_up <label> <address> <file>: four requests, then the error.
gave_up() {
    check_eq "[download] $1: ${2##*/}: requests that failed" "$(requests "$2" 7)" 4
    check_eq "[download] $1: ${2##*/}: requests that succeeded" "$(requests "$2" 0)" 0
    retry_lines "$1" "$2" "$3" 3
    check "[download] $1: ${2##*/}: 'ERROR: could not download … after 4 attempts: ${NO_ROUTE}'" \
        has_line "ERROR: could not download $2 after 4 attempts: ${NO_ROUTE}" "$3"
}
scenario_download_retry() {
    local n exporter tree_before
    exporter="$(cat "${S}/slurm-exporter-url")"
    # The network drops once for each download, then three times.
    for n in 1 3; do
        echo "${n}" > "${S}/flaky-downloads"
        : > "${S}/curl-calls"
        : > "${S}/sleep-calls"
        post_install "flaky${n}" localtest
        check_rc "[download] flaky${n}: post-install" "${rc}" "/w/flaky${n}.out" "/w/flaky${n}.err"
        check "[download] flaky${n}: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
        retried "flaky${n}" "${TAG_TARBALL}" "/w/flaky${n}.err" "${n}"
        check_not "[download] flaky${n}: no refs/heads/ request" grep -q -F '/archive/refs/heads/' "${S}/curl-calls"
        if [[ "${ROLE}" == pc-head ]]; then
            retried "flaky${n}" "${exporter}" "${LOG}" "${n}"
        else
            # A compute node waits for nothing else but its container,
            # 3 s between the two reads of its state.
            check_eq "[download] flaky${n}: sleeps" "$(tr '\n' ' ' < "${S}/sleep-calls")" \
                "$([[ "${n}" == 1 ]] && echo 'sleep 5 sleep 3 ' || echo 'sleep 5 sleep 15 sleep 30 sleep 3 ')"
        fi
    done
    role_checks
    rm -f "${S}/flaky-downloads"

    # GitHub can't be reached: the install fails after four attempts, and
    # doesn't take the tag for a branch.
    touch "${S}/downloads-down"
    tree_before="$(tree_digest "${TREE}")"
    : > "${S}/curl-calls"
    : > "${S}/sleep-calls"
    : > "${S}/logger-calls"
    post_install down localtest
    expect_fatal down 0
    gave_up down "${TAG_TARBALL}" /w/down.err
    check_eq "[download] down: sleeps between the attempts" "$(tr '\n' ' ' < "${S}/sleep-calls")" "sleep 5 sleep 15 sleep 30 "
    check_not "[download] down: no refs/heads/ request" grep -q -F '/archive/refs/heads/' "${S}/curl-calls"
    check "[download] down: stderr has 'ERROR: could not fetch localtest from ${SLUG}'" \
        has_line "ERROR: could not fetch localtest from ${SLUG}" /w/down.err
    check_eq "[download] down: ${TREE} unchanged (paths, modes, owners, mtimes, contents)" "$(tree_digest "${TREE}")" "${tree_before}"
    check "[download] down: no install log" test ! -e "${LOG}"
    : > "${S}/curl-calls"
    : > "${S}/logger-calls"
    post_install down-continue localtest --compute-failure=continue
    if [[ "${ROLE}" == pc-compute ]]; then
        expect_kept down-continue 0 download
    else
        expect_fatal down-continue 0 "${node_type}"
    fi
    gave_up down-continue "${TAG_TARBALL}" /w/down-continue.err

    if [[ "${ROLE}" == pc-head ]]; then
        # Only the Slurm exporter can't be downloaded: the installer runs,
        # and fails there.
        echo prometheus-slurm-exporter > "${S}/downloads-down"
        : > "${S}/curl-calls"
        : > "${S}/logger-calls"
        post_install exporter-down localtest
        expect_fatal exporter-down 1
        gave_up exporter-down "${exporter}" /w/exporter-down-install.log
        check "[download] exporter-down: install log has '[monitoring-install][ERROR] Could not download the Slurm exporter from …: ${NO_ROUTE}'" \
            has_line "[monitoring-install][ERROR] Could not download the Slurm exporter from ${exporter}: ${NO_ROUTE}" \
            /w/exporter-down-install.log
        check_eq "[download] exporter-down: temporary directories left in /tmp" "$(workdirs_left)" 0
    fi

    # GitHub answers again.
    rm -f "${S}/downloads-down"
    post_install recovered localtest --compute-failure=continue
    if [[ "${ROLE}" == pc-compute ]]; then
        record_cleared recovered "${rc}" /w/recovered.out /w/recovered.err
    else
        check_rc "[download] recovered: post-install" "${rc}" /w/recovered.out /w/recovered.err
        check "[download] recovered: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    fi
}
# ---------------------------------------------------------------------------
# Image pulls that fail first, or keep failing
# ---------------------------------------------------------------------------
# What the docker stub prints for a pull that fails.
PULL_ERROR='Error response from daemon: Get "https://registry-1.docker.io/v2/": net/http: request canceled while waiting for connection (Client.Timeout exceeded while awaiting headers) (stub)'
NETWORK_HINT="This node needs HTTPS access to that registry: see 'Network requirements' in README.md"
pulls_of() { grep -c -x -F -- "docker pull -q $1" "${S}/docker-calls" 2>/dev/null || true; }
all_pulls() { grep -c -E '^docker pull ' "${S}/docker-calls" 2>/dev/null || true; }
# registry_of <image>: where Docker pulls it from, as the installer names it.
registry_of() {
    case "$1" in
        quay.io/*) echo quay.io ;;
        nvcr.io/*) echo nvcr.io ;;
        *)         echo "Docker Hub (registry-1.docker.io)" ;;
    esac
}
scenario_pull_retry() {
    local file="${TREE}/compose/${compute_compose}" images image n first last_pull first_up
    [[ "${monitoring_node}" == 1 ]] && file="${TREE}/compose/head.yml"
    touch "${S}/images-missing"
    # Each pull fails once, then twice.
    for n in 1 2; do
        echo "${n}" > "${S}/flaky-pull"
        rm -f "${S}/pulled-images" "${S}/pull-attempts"
        : > "${S}/docker-calls"
        : > "${S}/sleep-calls"
        post_install "flaky${n}" localtest
        check_rc "[pull] flaky${n}: post-install" "${rc}" "/w/flaky${n}.out" "/w/flaky${n}.err"
        check "[pull] flaky${n}: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
        # The images of the rendered file, from the pinned Compose itself.
        images="$(/usr/local/libexec/monitoring-installer-test/docker-compose -f "${file}" config --images 2>/dev/null)"
        # Five on a head node: the Pushgateway is off, so Compose doesn't
        # list its image, and the installer doesn't pull it.
        check_eq "[pull] flaky${n}: images of ${file##*/}" "$(grep -c . <<<"${images}")" \
            "$([[ "${monitoring_node}" == 1 ]] && echo 5 || echo 1)"
        while read -r image; do
            check_eq "[pull] flaky${n}: pulls of ${image}" "$(pulls_of "${image}")" "$((n + 1))"
            check "[pull] flaky${n}: ${image}: '... attempt 2 of 3 in 15 s'" \
                has_line "[monitoring-install] Could not pull ${image} (${PULL_ERROR}): attempt 2 of 3 in 15 s" "${LOG}"
            if [[ "${n}" == 2 ]]; then
                check "[pull] flaky${n}: ${image}: '... attempt 3 of 3 in 45 s'" \
                    has_line "[monitoring-install] Could not pull ${image} (${PULL_ERROR}): attempt 3 of 3 in 45 s" "${LOG}"
            fi
        done <<<"${images}"
        check_not "[pull] flaky${n}: no '[WARN] Could not pull' line" has_text '[monitoring-install][WARN] Could not pull' "${LOG}"
        last_pull="$(grep -n -E '^docker pull ' "${S}/docker-calls" | tail -n 1 | cut -d: -f1)"
        first_up="$(grep -n -E '^docker compose .* up( |$)' "${S}/docker-calls" | head -n 1 | cut -d: -f1)"
        check "[pull] flaky${n}: every pull comes before the first 'compose … up'" \
            test -n "${last_pull}" -a -n "${first_up}" -a "${last_pull:-0}" -lt "${first_up:-0}"
        if [[ "${monitoring_node}" != 1 ]]; then
            # A compute node waits for nothing else but its container,
            # 3 s between the two reads of its state.
            check_eq "[pull] flaky${n}: sleeps" "$(tr '\n' ' ' < "${S}/sleep-calls")" \
                "$([[ "${n}" == 1 ]] && echo 'sleep 15 sleep 3 ' || echo 'sleep 15 sleep 45 sleep 3 ')"
        fi
    done
    role_checks
    rm -f "${S}/flaky-pull"

    # The node now has the images: a re-run asks Docker for each, and pulls
    # none.
    : > "${S}/docker-calls"
    post_install present localtest
    check_rc "[pull] present: post-install" "${rc}" /w/present.out /w/present.err
    check "[pull] present: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[pull] present: 'docker image inspect' calls" \
        "$(grep -c -E '^docker image inspect ' "${S}/docker-calls" || true)" "$(grep -c . <<<"${images}")"
    check_eq "[pull] present: pulls" "$(all_pulls)" 0

    # The registry can't be reached, and the node has no image. Compose
    # lists the images in no fixed order: the first one that the installer
    # asks for is the one that fails.
    rm -f "${S}/pulled-images" "${S}/pull-attempts"
    touch "${S}/pull-down"
    : > "${S}/docker-calls"
    : > "${S}/sleep-calls"
    : > "${S}/logger-calls"
    post_install down localtest
    expect_fatal down 1
    first="$(sed -n 's/^docker pull -q //p' "${S}/docker-calls" | head -n 1)"
    check "[pull] down: the image that was pulled is one of ${file##*/} (${first:-none})" \
        grep -q -x -F -- "${first:-none}" <<<"${images}"
    check_eq "[pull] down: pulls of ${first}" "$(pulls_of "${first}")" 3
    check_eq "[pull] down: pulls in all (it stops at the first image)" "$(all_pulls)" 3
    check "[pull] down: install log has '[WARN] Could not pull ${first} from $(registry_of "${first}") after 3 attempts: …'" \
        has_line "[monitoring-install][WARN] Could not pull ${first} from $(registry_of "${first}") after 3 attempts: ${PULL_ERROR}. ${NETWORK_HINT}" \
        /w/down-install.log
    check_not "[pull] down: no 'compose … up' call" grep -q -E '^docker compose .* up( |$)' "${S}/docker-calls"
    if [[ "${monitoring_node}" == 1 ]]; then
        check "[pull] down: install log has '[ERROR] The monitoring stack's containers were not started or updated: …'" \
            has_line "[monitoring-install][ERROR] The monitoring stack's containers were not started or updated: ${first} could not be pulled from $(registry_of "${first}") (see 'Network requirements' in README.md)" \
            /w/down-install.log
    else
        check_eq "[pull] down: sleeps between the attempts" "$(tr '\n' ' ' < "${S}/sleep-calls")" "sleep 15 sleep 45 "
    fi
    : > "${S}/docker-calls"
    : > "${S}/logger-calls"
    post_install down-continue localtest --compute-failure=continue
    if [[ "${node_type}" == compute ]]; then
        expect_kept down-continue 1 node-exporter
    else
        expect_fatal down-continue 1 "${node_type}"
    fi
    check_not "[pull] down-continue: no 'compose … up' call" grep -q -E '^docker compose .* up( |$)' "${S}/docker-calls"

    # The registry answers again.
    rm -f "${S}/pull-down"
    : > "${S}/docker-calls"
    post_install recovered localtest --compute-failure=continue
    if [[ "${node_type}" == compute ]]; then
        record_cleared recovered "${rc}" /w/recovered.out /w/recovered.err
    else
        check_rc "[pull] recovered: post-install" "${rc}" /w/recovered.out /w/recovered.err
        check "[pull] recovered: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    fi
    check_eq "[pull] recovered: pulls" "$(all_pulls)" "$(grep -c . <<<"${images}")"
}
# ---------------------------------------------------------------------------
# Ubuntu: another process holds the locks of apt and dpkg
# ---------------------------------------------------------------------------
scenario_apt_lock() {
    local holder=/w/apt-lock-holder.py holder_pid holder_rc _ lists_line
    # The other process: unattended-upgrades or apt-daily on a node. It
    # takes the locks as apt does, and says in /w/apt-lock-holder.out when
    # it gave each one back, and why.
    cat > "${holder}" <<'HOLDER'
import fcntl
import os
import sys
import time

state, log = sys.argv[1], sys.argv[2]
LISTS = "/var/lib/apt/lists/lock"
FRONTEND = "/var/lib/dpkg/lock-frontend"
# What the install log has once the installer has met a lock: its own line
# before it runs apt-get again, and the line of an apt-get install that
# waits.
LISTS_MET = ("apt-get update: another apt or dpkg process holds a lock (Could not get lock %s." % LISTS).encode()
FRONTEND_WAITS = ("Waiting for cache lock: Could not get lock %s." % FRONTEND).encode()
FRONTEND_FAILED = ("apt-get install: another apt or dpkg process holds a lock (Could not get lock %s." % FRONTEND).encode()


def take(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o640)
    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def install_log():
    try:
        with open(log, "rb") as f:
            return f.read()
    except OSError:
        return b""


def give_back(fd, path, why):
    os.close(fd)
    print("gave back %s after %d s: %s" % (path, time.time() - start, why), flush=True)


lists = take(LISTS)
frontend = take(FRONTEND)
start = time.time()
open(os.path.join(state, "apt-locks-held"), "w").close()
# Each lock is given back on what the install log shows, and not after a
# time: however slow the machine is, the installer meets both. The lock of
# the package lists goes once the installer has said that apt-get update
# met it. The lock of dpkg goes 3 s after apt-get install has said that it
# waits for it, so that it waits through some of its tries; an apt-get
# install that fails on the lock instead gets it back at once, and the
# scenario's checks fail. The scenario ends the wait when the install is
# over, and 10 minutes end it too.
waits = None
while (lists is not None or frontend is not None) \
        and not os.path.exists(os.path.join(state, "apt-locks-stop")) and time.time() - start < 600:
    text = install_log()
    if lists is not None and LISTS_MET in text:
        give_back(lists, LISTS, "apt-get update had met it")
        lists = None
    if frontend is not None and waits is None and FRONTEND_WAITS in text:
        waits = time.time()
    if frontend is not None and waits is not None and time.time() - waits >= 3:
        give_back(frontend, FRONTEND, "apt-get install had met it")
        frontend = None
    if frontend is not None and waits is None and FRONTEND_FAILED in text:
        give_back(frontend, FRONTEND, "apt-get install failed on it and did not wait")
        frontend = None
    time.sleep(0.2)
if lists is not None:
    give_back(lists, LISTS, "no apt-get update met it")
if frontend is not None:
    give_back(frontend, FRONTEND, "no apt-get install waited for it")
HOLDER
    touch "${S}/real-sleep"
    python3 "${holder}" "${S}" "${LOG}" > /w/apt-lock-holder.out 2>&1 &
    holder_pid=$!
    # Until the holder says that it holds both locks, or has ended.
    for _ in $(seq 1 600); do
        [[ -e "${S}/apt-locks-held" ]] && break
        kill -0 "${holder_pid}" 2>/dev/null || break
        /usr/bin/sleep 0.1
    done
    [[ -e "${S}/apt-locks-held" ]] || setup_error "the lock holder did not take the locks: $(cat /w/apt-lock-holder.out 2>&1)"
    post_install boot localtest
    touch "${S}/apt-locks-stop"
    wait "${holder_pid}"
    holder_rc=$?
    rm -f "${S}/real-sleep"
    check_rc "[apt-lock] post-install" "${rc}" /w/boot.out /w/boot.err
    check "[apt-lock] install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[apt-lock] log has 'Running OS bootstrap: ${TREE}/installer/os/${expected}'" \
        has_text "Running OS bootstrap: ${TREE}/installer/os/${expected}" "${LOG}"
    lists_line="apt-get update: another apt or dpkg process holds a lock (Could not get lock /var/lib/apt/lists/lock. It is held by process ${holder_pid} (python3)); trying again in 10 s"
    check "[apt-lock] the installer waited for the lock of the package lists: log has '${lists_line}'" \
        has_line "[monitoring-install] ${lists_line}" "${LOG}"
    check "[apt-lock] sleep-calls has 'sleep 10'" has_line 'sleep 10' "${S}/sleep-calls"
    check "[apt-lock] apt-get install waited for the lock of dpkg: log has 'Waiting for cache lock: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process ${holder_pid} (python3)'" \
        has_text "Waiting for cache lock: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process ${holder_pid} (python3)" "${LOG}"
    check_eq "[apt-lock] the lock holder's exit status" "${holder_rc}" 0
    check "[apt-lock] the lock holder gave back the lock of the package lists once apt-get update had met it" \
        grep -q -E '^gave back /var/lib/apt/lists/lock after [0-9]+ s: apt-get update had met it$' /w/apt-lock-holder.out
    check "[apt-lock] the lock holder gave back the lock of dpkg once apt-get install had met it" \
        grep -q -E '^gave back /var/lib/dpkg/lock-frontend after [0-9]+ s: apt-get install had met it$' /w/apt-lock-holder.out
    check_not "[apt-lock] every apt-get call has DPkg::Lock::Timeout=600" \
        grep -q -v -E '^apt-get -o DPkg::Lock::Timeout=600 ' "${S}/pkg-calls"
    check "[apt-lock] docker --version works" docker --version
    check "[apt-lock] ${user} is in the docker group" bash -c "id -nG '${user}' | tr ' ' '\n' | grep -qx docker"
    role_checks
    echo "# info: $(tr '\n' ';' < /w/apt-lock-holder.out) apt-get calls: $(wc -l < "${S}/pkg-calls")"
}
# ---------------------------------------------------------------------------
# AWS PCS: the address of the Slurm controller
# ---------------------------------------------------------------------------
# slurm_targets [<host>]: the static targets of the rendered prometheus.yml
# on slurmctld's port, 6817: those that name the host, or all of them.
slurm_targets() {
    if [[ $# -gt 0 ]]; then
        count_text "- targets: ['$1:6817']" "${TREE}/prometheus/prometheus.yml"
    else
        grep -c -E "^ *- targets: \[.*:6817'\]" "${TREE}/prometheus/prometheus.yml" 2>/dev/null || true
    fi
}
get_cluster_calls() { grep -c -E '^aws pcs get-cluster( |$)' "${S}/aws-calls" 2>/dev/null || true; }
# The label of the login node's own scrape target, and the requests for it.
login_instance_id() { sed -n -E 's/^ +instance_id: (.*)$/\1/p' "${TREE}/prometheus/prometheus.yml"; }
instance_id_requests() { grep -c -F -- 'curl GET http://169.254.169.254/latest/meta-data/instance-id rc=' "${S}/curl-calls" 2>/dev/null || true; }
UNKNOWN_ID_LINE='[monitoring-install][WARN] Could not read this instance'"'"'s ID from IMDS: the series of this login node carry instance_id="unknown" until the installer runs again and reads it'
no_address_msg() { # no_address_msg <privateIpAddress> <ipv6Address>: what the API answered
    echo "[monitoring-install][ERROR] The PCS API gave no address for the Slurm controller of cluster ${PCS_CLUSTER}: privateIpAddress is '$1' and ipv6Address is '$2'. Prometheus on this login node scrapes Slurm's metrics at that address. Check that the cluster is ACTIVE and that this node's role allows pcs:GetCluster"
}
scenario_pcs_address() {
    local word answer
    # A cluster with IPv4 networking.
    post_install boot localtest
    check_rc "[address] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[address] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    check_eq "[address] boot: targets '10.0.0.10:6817' in prometheus.yml" "$(slurm_targets 10.0.0.10)" 5
    check_eq "[address] boot: targets on port 6817 in all" "$(slurm_targets)" 5
    check_eq "[address] boot: 'aws pcs get-cluster' calls (an IPv4 address takes one)" "$(get_cluster_calls)" 1
    check_eq "[address] boot: instance_id of the login node's own target" "$(login_instance_id)" i-0123456789abcdef0
    check_eq "[address] boot: requests to IMDS for the instance ID" "$(instance_id_requests)" 1
    check_not "[address] boot: log has no warning about the instance ID" has_text "Could not read this instance's ID" "${LOG}"
    save_config address-ipv4

    # A cluster with IPv6 networking: the API gives an empty
    # privateIpAddress, and the address as ipv6Address.
    echo ipv6 > "${S}/slurmctld-address"
    : > "${S}/aws-calls"
    post_install ipv6 localtest
    check_rc "[address] ipv6: post-install" "${rc}" /w/ipv6.out /w/ipv6.err
    check "[address] ipv6: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[address] ipv6: targets '[2001:db8::10]:6817' in prometheus.yml" "$(slurm_targets '[2001:db8::10]')" 5
    check_eq "[address] ipv6: targets on port 6817 in all" "$(slurm_targets)" 5
    check_eq "[address] ipv6: 'aws pcs get-cluster' calls (privateIpAddress, then ipv6Address)" "$(get_cluster_calls)" 2
    check_not "[address] ipv6: no __PLACEHOLDER__ left in prometheus.yml (the retention anchor comment aside)" \
        placeholder_left "${TREE}/prometheus/prometheus.yml"
    stack_checks
    # run.sh runs promtool on it.
    save_config address-ipv6

    # The API gives no address: empty fields, or none, as before the cluster
    # has its endpoints. The install fails before it changes the node.
    for word in empty none; do
        answer=""
        [[ "${word}" == none ]] && answer=None
        echo "${word}" > "${S}/slurmctld-address"
        : > "${S}/pkg-calls"
        : > "${S}/docker-calls"
        : > "${S}/logger-calls"
        post_install "${word}" localtest
        expect_fatal "${word}" 1
        check "[address] ${word}: install log has '$(no_address_msg "${answer}" "${answer}")'" \
            has_line "$(no_address_msg "${answer}" "${answer}")" "/w/${word}-install.log"
        check_not "[address] ${word}: install log doesn't end with '[monitoring-install] Done.'" ends_done "/w/${word}-install.log"
        check "[address] ${word}: no dnf, yum or apt-get call" test ! -s "${S}/pkg-calls"
        check "[address] ${word}: no docker call" test ! -s "${S}/docker-calls"
    done

    # The API answers again.
    rm -f "${S}/slurmctld-address"
    post_install recovered localtest
    check_rc "[address] recovered: post-install" "${rc}" /w/recovered.out /w/recovered.err
    check "[address] recovered: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[address] recovered: targets '10.0.0.10:6817' in prometheus.yml" "$(slurm_targets 10.0.0.10)" 5
    save_config address-recovered

    # IMDS doesn't give the instance ID: the install goes on, says what
    # the login node's series then carry, and a later run corrects it.
    touch "${S}/instance-id-down"
    post_install no-id localtest
    check_rc "[address] no-id: post-install" "${rc}" /w/no-id.out /w/no-id.err
    check "[address] no-id: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[address] no-id: instance_id of the login node's own target" "$(login_instance_id)" unknown
    check "[address] no-id: log has '${UNKNOWN_ID_LINE}'" has_line "${UNKNOWN_ID_LINE}" "${LOG}"
    check_not "[address] no-id: no __PLACEHOLDER__ left in prometheus.yml (the retention anchor comment aside)" \
        placeholder_left "${TREE}/prometheus/prometheus.yml"
    save_config address-no-id
    rm -f "${S}/instance-id-down"
    post_install with-id localtest
    check_rc "[address] with-id: post-install" "${rc}" /w/with-id.out /w/with-id.err
    check_eq "[address] with-id: instance_id of the login node's own target" "$(login_instance_id)" i-0123456789abcdef0
    check_not "[address] with-id: log has no warning about the instance ID" has_text "Could not read this instance's ID" "${LOG}"
}
# ---------------------------------------------------------------------------
# AWS PCS: the monitoring-role tag
# ---------------------------------------------------------------------------
role_tag_msg() { echo "[monitoring-install][ERROR] The monitoring-role tag of this node is '$1': it must be login, compute or none"; }
NONE_LINE="[monitoring-install] The monitoring-role tag of this node is none: nothing is installed"
# no_node_change <label>: the run called no package manager, no docker and
# no systemctl.
no_node_change() {
    check "[role] $1: no dnf, yum or apt-get call" test ! -s "${S}/pkg-calls"
    check "[role] $1: no docker call" test ! -s "${S}/docker-calls"
    check "[role] $1: no systemctl call" test ! -s "${S}/systemctl-calls"
}
scenario_role_tag() {
    local value label
    # A tag that names none of the three roles: a typo, or head, which is
    # ParallelCluster's word for the node that AWS PCS calls login.
    for value in Login head; do
        label="tag-${value}"
        printf '%s' "${value}" > "${S}/role-tag"
        : > "${S}/pkg-calls"
        : > "${S}/docker-calls"
        : > "${S}/systemctl-calls"
        : > "${S}/logger-calls"
        post_install "${label}" localtest
        expect_fatal "${label}" 1
        check "[role] ${value}: install log has '$(role_tag_msg "${value}")'" \
            has_line "$(role_tag_msg "${value}")" "/w/${label}-install.log"
        check_not "[role] ${value}: install log has no '[monitoring-install] Done.'" \
            has_line '[monitoring-install] Done.' "/w/${label}-install.log"
        no_node_change "${value}"
    done
    # The node is not identified as a compute node, so the option that
    # keeps compute nodes doesn't keep it.
    : > "${S}/pkg-calls"
    : > "${S}/docker-calls"
    : > "${S}/systemctl-calls"
    post_install tag-continue localtest --compute-failure=continue
    expect_fatal tag-continue 1 "not identified"
    check "[role] head, --compute-failure=continue: install log has '$(role_tag_msg head)'" \
        has_line "$(role_tag_msg head)" /w/tag-continue-install.log
    no_node_change "head, --compute-failure=continue"

    # none leaves the node out, on purpose: nothing is installed, and the
    # run succeeds.
    printf 'none' > "${S}/role-tag"
    : > "${S}/pkg-calls"
    : > "${S}/docker-calls"
    : > "${S}/systemctl-calls"
    post_install none localtest
    check_rc "[role] none: post-install" "${rc}" /w/none.out /w/none.err
    check "[role] none: install log has '${NONE_LINE}'" has_line "${NONE_LINE}" "${LOG}"
    check "[role] none: install log has 'Node type: none'" has_line '[monitoring-install] Node type: none' "${LOG}"
    check_not "[role] none: install log has no '[monitoring-install] Done.'" has_line '[monitoring-install] Done.' "${LOG}"
    check_not "[role] none: install log has no WARN or ERROR line" grep -q -E '^\[monitoring-install\]\[(WARN|ERROR)\]' "${LOG}"
    no_node_change none
    check_eq "[role] none: files in /usr/local/bin and /etc/systemd/system" \
        "$(find /usr/local/bin /etc/systemd/system -mindepth 1 | wc -l)" 0
    check "[role] none: the saved identity has the role none" \
        has_line 'MONITORING_ROLE=none' /etc/aws-parallelcluster-monitoring/pcs-node.env
    check "[role] none: no ${FAILURE_PROM}" test ! -e "${FAILURE_PROM}"

    # The tag is login: the node gets the stack.
    rm -f "${S}/role-tag"
    post_install login localtest
    check_rc "[role] login: post-install" "${rc}" /w/login.out /w/login.err
    check "[role] login: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    save_config role-tag-login
}
# ---------------------------------------------------------------------------
# A container that doesn't stay up
# ---------------------------------------------------------------------------
# What the stubs give: the line of ss for the process that holds port 9100,
# and the last log line of the container.
LISTENER_9100='LISTEN 0      4096               *:9100            *:*    users:(("node_exporter",pid=4242,fd=3))'
CRASH_LOG='time=2026-01-01T00:00:00.000Z level=ERROR source=node_exporter.go:254 msg="listen tcp :9100: bind: address already in use" (stub: crash-loop)'
# not_up <seconds>: how the installer names the container.
not_up() { echo "node-exporter (status restarting, 1 restart in $1 s; port 9100 is held by node_exporter[4242])"; }
# has_line_after <whole line> <file> <line number>: the file has the line
# after that line number. The install log also holds the shell trace, so
# what a command printed doesn't directly follow the line before it.
# tail's output goes through a here-string, not a pipe: grep -q ends at the
# first match, and a tail that still has lines to write then dies of
# SIGPIPE, which pipefail turns into a failed check.
has_line_after() { [[ -n "$3" ]] && grep -q -x -F -- "$1" <<<"$(tail -n "+$(($3 + 1))" "$2")"; }
# not_up_lines <label> <seconds> <file>: what containers_stay_up prints for
# the container, in that order.
not_up_lines() {
    local l="$1" first second third
    first="$(first_line "[monitoring-install] The container node-exporter does not stay up: status restarting, 1 restart in $2 s" "$3")"
    second="$(first_line "[monitoring-install] Listeners on port 9100, which node-exporter needs:" "$3")"
    third="$(first_line "[monitoring-install] The last 20 log lines of node-exporter:" "$3")"
    check "[stay-up] ${l}: log has 'The container node-exporter does not stay up: status restarting, 1 restart in $2 s'" test -n "${first}"
    check "[stay-up] ${l}: then 'Listeners on port 9100, which node-exporter needs:'" \
        test -n "${second}" -a "${second:-0}" -gt "${first:-0}"
    check "[stay-up] ${l}: then the line of ss for the process that holds the port" has_line_after "${LISTENER_9100}" "$3" "${second}"
    check "[stay-up] ${l}: then 'The last 20 log lines of node-exporter:'" \
        test -n "${third}" -a "${third:-0}" -gt "${second:-0}"
    check "[stay-up] ${l}: then the container's last log line" has_line_after "${CRASH_LOG}" "$3" "${third}"
    check "[stay-up] ${l}: docker-calls has 'logs --tail 20 node-exporter'" has_line 'docker logs --tail 20 node-exporter' "${S}/docker-calls"
    check "[stay-up] ${l}: ss-calls has 'ss -Hltnp ( sport = :9100 )'" has_line 'ss -Hltnp ( sport = :9100 )' "${S}/ss-calls"
    check "[stay-up] ${l}: sleep-calls has 'sleep $2' (the time between the two reads)" has_line "sleep $2" "${S}/sleep-calls"
}
scenario_stay_up() {
    local msg wait_s=3
    [[ "${monitoring_node}" == 1 ]] && wait_s=10
    # Another exporter holds port 9100, as on an image that ships its own:
    # Docker starts the stack's node-exporter again and again.
    echo node-exporter > "${S}/crash-loop"
    echo "${LISTENER_9100}" > "${S}/listeners"
    : > "${S}/logger-calls"
    : > "${S}/sleep-calls"
    post_install loop localtest
    if [[ "${monitoring_node}" == 1 ]]; then
        msg="[monitoring-install][ERROR] These containers of the monitoring stack don't stay up: $(not_up 10). See the listeners on their ports and their last log lines above. When another process holds a container's port, stop it or take it out of the image, and run the installer again"
        expect_fatal loop 1
        not_up_lines loop 10 /w/loop-install.log
        check "[stay-up] loop: install log has '${msg}'" has_line "${msg}" /w/loop-install.log
        check_not "[stay-up] loop: install log has no '[monitoring-install] Done.'" has_line '[monitoring-install] Done.' /w/loop-install.log
        check "[stay-up] loop: Compose had started the stack" \
            has_line "docker compose -f ${TREE}/compose/head.yml -p monitoring-head up -d" "${S}/docker-calls"
        # A head or login node is never kept.
        post_install loop-continue localtest --compute-failure=continue
        expect_fatal loop-continue 1 "${node_type}"
        check "[stay-up] loop-continue: install log has the ERROR line" has_line "${msg}" /w/loop-continue-install.log
    else
        msg="These containers of the monitoring stack don't stay up: $(not_up 3). The install goes on. Until they run, this node's metrics are missing, or come from the process that holds the port"
        check_rc "[stay-up] loop: post-install" "${rc}" /w/loop.out /w/loop.err
        check "[stay-up] loop: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
        not_up_lines loop 3 "${LOG}"
        check "[stay-up] loop: install log has '[monitoring-install][WARN] ${msg}'" has_line "[monitoring-install][WARN] ${msg}" "${LOG}"
        check_eq "[stay-up] loop: WARN lines in the install log" "$(grep -c -E '^\[monitoring-install\]\[WARN\] ' "${LOG}" || true)" 1
        check "[stay-up] loop: logger-calls has the same text" \
            has_line "logger -t aws-parallelcluster-monitoring -p user.warning -- ${msg}" "${S}/logger-calls"
        check_eq "[stay-up] loop: logger calls" "$(wc -l < "${S}/logger-calls")" 1
        check "[stay-up] loop: no ${FAILURE_PROM} (the install didn't fail)" test ! -e "${FAILURE_PROM}"
        check_not "[stay-up] loop: stderr has no 'monitoring install FAILED'" has_text 'monitoring install FAILED' /w/loop.err
        role_checks
    fi

    # The other process is gone, and the installer runs again while Docker
    # still waits before the container's next start: the status is
    # restarting at both reads, with the same count, and nothing listens on
    # the port. Docker starts the container 10 s later.
    rm -f "${S}/crash-loop" "${S}/listeners"
    echo "node-exporter 3" > "${S}/restart-wait"
    : > "${S}/logger-calls"
    : > "${S}/sleep-calls"
    : > "${S}/docker-calls"
    post_install freed localtest
    check_rc "[stay-up] freed: post-install" "${rc}" /w/freed.out /w/freed.err
    check "[stay-up] freed: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    msg="[monitoring-install] The container node-exporter is not running yet: Docker waits up to 60 s before it starts a container again whose earlier starts failed, and nothing listens on port 9100. Waiting for Docker to start it, up to 65 s"
    check "[stay-up] freed: install log has '${msg}'" has_line "${msg}" "${LOG}"
    check "[stay-up] freed: install log has '[monitoring-install] Docker started the container node-exporter again, after 10 s'" \
        has_line "[monitoring-install] Docker started the container node-exporter again, after 10 s" "${LOG}"
    check_not "[stay-up] freed: install log has no 'does not stay up' line" has_text 'does not stay up' "${LOG}"
    check_not "[stay-up] freed: install log has no \"don't stay up\" line" has_text "don't stay up" "${LOG}"
    check "[stay-up] freed: no logger call" test ! -s "${S}/logger-calls"
    check_not "[stay-up] freed: stderr has no 'monitoring install FAILED'" has_text 'monitoring install FAILED' /w/freed.err
    check_eq "[stay-up] freed: reads of node-exporter's status and restart count (two, two of the wait, one after Docker's start)" \
        "$(grep -c -x -F 'docker inspect -f {{.State.Status}}/{{.RestartCount}} node-exporter' "${S}/docker-calls" || true)" 5
    check "[stay-up] freed: sleep-calls has the two reads, the wait and the last read: ${wait_s}, 5, 5 and ${wait_s} s" \
        grep -q -F "sleep ${wait_s} sleep 5 sleep 5 sleep ${wait_s} " <<<"$(tr '\n' ' ' < "${S}/sleep-calls")"
    rm -f "${S}/restart-wait" "${S}/restart-wait-inspects"

    # The port is free: the container stays up.
    : > "${S}/logger-calls"
    : > "${S}/sleep-calls"
    : > "${S}/docker-calls"
    post_install fixed localtest
    check_rc "[stay-up] fixed: post-install" "${rc}" /w/fixed.out /w/fixed.err
    check "[stay-up] fixed: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_not "[stay-up] fixed: install log has no 'does not stay up' line" has_text 'does not stay up' "${LOG}"
    check_not "[stay-up] fixed: install log has no \"don't stay up\" line" has_text "don't stay up" "${LOG}"
    check "[stay-up] fixed: no logger call" test ! -s "${S}/logger-calls"
    check_not "[stay-up] fixed: docker-calls has no 'logs' call" grep -q -E '^docker logs ' "${S}/docker-calls"
    if [[ "${monitoring_node}" == 1 ]]; then
        check "[stay-up] fixed: sleep-calls has 'sleep 10'" has_line 'sleep 10' "${S}/sleep-calls"
        check_eq "[stay-up] fixed: reads of each container's status and restart count" \
            "$(grep -E '^docker inspect -f \{\{\.State\.Status\}\}/\{\{\.RestartCount\}\} ' "${S}/docker-calls" \
                | grep -v -E ' prometheus$' | sort | uniq -c | awk '{ printf "%s x%s ", $NF, $1 }')" \
            "cloudwatch-exporter x2 grafana x2 nginx x2 node-exporter x2 "
        role_checks
        save_config stay-up-fixed
    else
        check_eq "[stay-up] fixed: sleeps" "$(tr '\n' ' ' < "${S}/sleep-calls")" "sleep 3 "
        check_eq "[stay-up] fixed: reads of the container's status and restart count" \
            "$(grep -c -x -F 'docker inspect -f {{.State.Status}}/{{.RestartCount}} node-exporter' "${S}/docker-calls" || true)" 2
    fi
}
# ---------------------------------------------------------------------------
# A kernel without the IPv6 address family, and a reload of nginx that
# doesn't take effect
# ---------------------------------------------------------------------------
NGINX_AGAIN="[monitoring-install] The nginx container is restarting, as it does when nginx can't start: it is made again, so that it starts now with this run's configuration"
NGINX_NOT_APPLIED="[monitoring-install][ERROR] nginx did not apply this run's configuration: it still runs the configuration and the certificate that it had before (no new worker process within 10 s of the reload). Its log since the reload is above. When another process holds port 80 or 443, stop it and run the installer again"
# What the stubs give: the line of ss for another process on [::]:443, and
# the two lines of nginx's error log.
LISTENER_443='LISTEN 0      511                 [::]:443           [::]:*    users:(("other",pid=4343,fd=6))'
BIND_FAILED='2026/01/01 00:00:00 [emerg] 1#1: bind() to [::]:443 failed (98: Address in use) (stub: nginx-reload-ignored)'
STILL_NOT='2026/01/01 00:00:02 [emerg] 1#1: still could not bind() (stub: nginx-reload-ignored)'
scenario_no_inet6() {
    local conf="${TREE}/nginx/conf.d/nginx.conf" state recreate up_all
    # The container's profile stands for the kernel.
    if /usr/bin/python3 -c 'import socket; socket.socket(socket.AF_INET6, socket.SOCK_STREAM).close()' 2>/dev/null; then
        setup_error "this container can open a socket of the IPv6 address family: run no-inet6 with run.sh, which gives it tests/installer/no-inet6.json"
    fi
    post_install boot localtest
    check_rc "[no-inet6] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[no-inet6] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[no-inet6] boot: listen lines of nginx.conf" "$(grep -c -E '^ *listen ' "${conf}")" 2
    check_not "[no-inet6] boot: log has no '${LISTENS_BOTH}'" has_line "${LISTENS_BOTH}" "${LOG}"
    check_not "[no-inet6] boot: log has no WARN line about the address family" has_text 'Could not tell whether' "${LOG}"
    check_not "[no-inet6] boot: log has no '${NGINX_AGAIN}'" has_line "${NGINX_AGAIN}" "${LOG}"
    role_checks
    cp -f "${conf}" /w/nginx-boot.conf
    # The upgrade of a node where nginx of an earlier release restarts in a
    # loop: Docker waits up to 60 s between its starts.
    touch "${S}/nginx-restarting"
    : > "${S}/docker-calls"
    post_install upgrade localtest
    check_rc "[no-inet6] upgrade: post-install" "${rc}" /w/upgrade.out /w/upgrade.err
    check "[no-inet6] upgrade: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[no-inet6] upgrade: log has '${NGINX_AGAIN}'" has_line "${NGINX_AGAIN}" "${LOG}"
    state="$(first_line "docker inspect -f {{.State.Status}} nginx" "${S}/docker-calls")"
    recreate="$(first_line "${UP_NGINX_AGAIN}" "${S}/docker-calls")"
    up_all="$(first_line "docker compose -f ${TREE}/compose/head.yml -p monitoring-head up -d" "${S}/docker-calls")"
    check "[no-inet6] upgrade: docker-calls: nginx's state, then '${UP_NGINX_AGAIN}', then the stack's 'up -d'" \
        test -n "${state}" -a -n "${recreate}" -a -n "${up_all}" -a "${state:-0}" -lt "${recreate:-0}" -a "${recreate:-0}" -lt "${up_all:-0}"
    check_eq "[no-inet6] upgrade: docker-calls: '${UP_NGINX_AGAIN}' calls" "$(count_text "${UP_NGINX_AGAIN}" "${S}/docker-calls")" 1
    check_not "[no-inet6] upgrade: docker-calls has no '${UP_NGINX}'" has_line "${UP_NGINX}" "${S}/docker-calls"
    check "[no-inet6] upgrade: nginx.conf is the one of the first boot" same_content /w/nginx-boot.conf "${conf}"
    role_checks
}
scenario_nginx_reload() {
    local log=/w/ignored-install.log warned emerg listeners failed
    touch "${S}/nginx-reload-ignored"
    echo "${LISTENER_443}" > "${S}/listeners"
    : > "${S}/logger-calls"
    : > "${S}/sleep-calls"
    post_install ignored localtest
    expect_fatal ignored 1
    check "[nginx-reload] ignored: install log has '${NGINX_NOT_APPLIED}'" has_line "${NGINX_NOT_APPLIED}" "${log}"
    check_not "[nginx-reload] ignored: install log has no 'nginx reloaded its configuration and certificate'" \
        has_line '[monitoring-install] nginx reloaded its configuration and certificate' "${log}"
    check_not "[nginx-reload] ignored: install log has no '[monitoring-install] Done.'" has_line '[monitoring-install] Done.' "${log}"
    # In that order: nginx's log since the reload, its listeners, the error.
    warned="$(first_line "[monitoring-install][WARN] nginx's log since the reload:" "${log}")"
    emerg="$(first_line "${BIND_FAILED}" "${log}")"
    listeners="$(first_line "[monitoring-install][WARN] listeners on ports 80 and 443:" "${log}")"
    failed="$(first_line "${NGINX_NOT_APPLIED}" "${log}")"
    check "[nginx-reload] ignored: log has nginx's log since the reload, its listeners, then the error" \
        test -n "${warned}" -a -n "${emerg}" -a -n "${listeners}" -a -n "${failed}" \
            -a "${warned:-0}" -lt "${emerg:-0}" -a "${emerg:-0}" -lt "${listeners:-0}" -a "${listeners:-0}" -lt "${failed:-0}"
    check "[nginx-reload] ignored: then nginx's 'still could not bind()'" has_line_after "${STILL_NOT}" "${log}" "${emerg}"
    check "[nginx-reload] ignored: then the line of ss for the process on [::]:443" has_line_after "${LISTENER_443}" "${log}" "${listeners}"
    check_not "[nginx-reload] ignored: install log has no line of nginx's access log" has_text '(stub: the access log)' "${log}"
    check "[nginx-reload] ignored: docker-calls has 'logs --since <time> nginx'" \
        grep -q -x -E 'docker logs --since [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{9}Z nginx' "${S}/docker-calls"
    check_eq "[nginx-reload] ignored: docker-calls: 'exec nginx nginx -s reload' calls" \
        "$(grep -c -x -F 'docker exec nginx nginx -s reload' "${S}/docker-calls" || true)" 1
    check_eq "[nginx-reload] ignored: docker-calls: '${NGINX_TOP}' calls (one before the reload, 21 after)" \
        "$(grep -c -x -F "${NGINX_TOP}" "${S}/docker-calls" || true)" 22
    check_eq "[nginx-reload] ignored: sleep-calls: 'sleep 0.5' calls" "$(grep -c -x -F 'sleep 0.5' "${S}/sleep-calls" || true)" 20
    check_not "[nginx-reload] ignored: Prometheus did not reload (the install ended before)" \
        has_text 'Prometheus reloaded its configuration' "${log}"
    # The other process is gone: the reload takes effect.
    rm -f "${S}/nginx-reload-ignored" "${S}/listeners"
    : > "${S}/logger-calls"
    : > "${S}/sleep-calls"
    : > "${S}/docker-calls"
    post_install fixed localtest
    check_rc "[nginx-reload] fixed: post-install" "${rc}" /w/fixed.out /w/fixed.err
    check "[nginx-reload] fixed: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[nginx-reload] fixed: sleep-calls: 'sleep 0.5' calls" "$(grep -c -x -F 'sleep 0.5' "${S}/sleep-calls" || true)" 0
    check_eq "[nginx-reload] fixed: docker-calls: '${NGINX_TOP}' calls" "$(grep -c -x -F "${NGINX_TOP}" "${S}/docker-calls" || true)" 2
    check_not "[nginx-reload] fixed: docker-calls has no 'logs --since'" grep -q -E '^docker logs --since ' "${S}/docker-calls"
    role_checks
}
# ---------------------------------------------------------------------------
# --imds-root-only: only root reaches the instance metadata service
# ---------------------------------------------------------------------------
IMDS_SCRIPT=/usr/local/bin/monitoring-imds-root-only.sh
IMDS_UNIT=aws-parallelcluster-monitoring-imds.service
# The rule, as the script gives it to iptables and ip6tables after the chain.
IMDS_RULE4='-p tcp -d 169.254.169.254 -m owner ! --uid-owner 0 -j REJECT'
IMDS_RULE6='-p tcp -d fd00:ec2::254 -m owner ! --uid-owner 0 -j REJECT'
IMDS_ON_LINE="[monitoring-install] Only root can reach the instance metadata service on this login node (--imds-root-only). To turn that off: sudo systemctl disable --now ${IMDS_UNIT}"
# calls_of <iptables|ip6tables>: the calls that the stub recorded, on one line.
calls_of() { tr '\n' ';' < "${S}/$1-calls" 2>/dev/null || true; }
# imds_rules <label> <iptables rules> <ip6tables rules>: the OUTPUT chains
# that the stubs keep, each on one line.
imds_rules() {
    check_eq "[imds] $1: OUTPUT chain of iptables" "$(tr '\n' ';' < "${S}/iptables-rules" 2>/dev/null || true)" "$2"
    check_eq "[imds] $1: OUTPUT chain of ip6tables" "$(tr '\n' ';' < "${S}/ip6tables-rules" 2>/dev/null || true)" "$3"
}
scenario_imds_root_only() {
    local warn_line imds_line stack_line
    if [[ "${platform}" != pcs || "${node_type}" != login ]]; then
        # Any other node: the option changes nothing, and says so.
        warn_line="[monitoring-install][WARN] --imds-root-only applies to AWS PCS login nodes only: it changes nothing on this node (platform ${platform}, node type ${node_type})"
        post_install other localtest --imds-root-only
        check_rc "[imds] other: post-install" "${rc}" /w/other.out /w/other.err
        check "[imds] other: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
        check "[imds] other: install log has '${warn_line}'" has_line "${warn_line}" "${LOG}"
        check_eq "[imds] other: WARN lines in the install log" "$(grep -c -E '^\[monitoring-install\]\[WARN\] ' "${LOG}" || true)" 1
        check "[imds] other: no iptables and no ip6tables call" test ! -e "${S}/iptables-calls" -a ! -e "${S}/ip6tables-calls"
        check "[imds] other: no ${IMDS_SCRIPT}" test ! -e "${IMDS_SCRIPT}"
        check "[imds] other: no /etc/systemd/system/${IMDS_UNIT}" test ! -e "/etc/systemd/system/${IMDS_UNIT}"
        check_not "[imds] other: systemctl-calls doesn't name ${IMDS_UNIT}" has_text "${IMDS_UNIT}" "${S}/systemctl-calls"
        role_checks
        return 0
    fi

    # An AWS PCS login node.
    post_install on localtest --imds-root-only
    check_rc "[imds] on: post-install" "${rc}" /w/on.out /w/on.err
    check "[imds] on: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[imds] on: ${IMDS_SCRIPT}: owner, group and mode" "$(stat -c '%u:%g %a' "${IMDS_SCRIPT}" 2>/dev/null)" "0:0 755"
    check "[imds] on: ${IMDS_SCRIPT} is custom-metrics/imds-root-only.sh" \
        same_content "${TREE}/custom-metrics/imds-root-only.sh" "${IMDS_SCRIPT}"
    check_eq "[imds] on: /etc/systemd/system/${IMDS_UNIT}: owner, group and mode" \
        "$(stat -c '%u:%g %a' "/etc/systemd/system/${IMDS_UNIT}" 2>/dev/null)" "0:0 644"
    check "[imds] on: /etc/systemd/system/${IMDS_UNIT} is the tree's unit" \
        same_content "${TREE}/systemd/${IMDS_UNIT}" "/etc/systemd/system/${IMDS_UNIT}"
    check "[imds] on: systemctl-calls has 'enable --now ${IMDS_UNIT}'" \
        has_line "systemctl enable --now ${IMDS_UNIT}" "${S}/systemctl-calls"
    check "[imds] on: the unit is enabled" has_line "${IMDS_UNIT%.service}" "${S}/enabled-units"
    check "[imds] on: the unit is active" has_line "${IMDS_UNIT%.service}" "${S}/active-units"
    # The script asks whether the rule is there, then puts it first.
    check_eq "[imds] on: iptables calls" "$(calls_of iptables)" \
        "iptables -w -C OUTPUT ${IMDS_RULE4};iptables -w -I OUTPUT ${IMDS_RULE4};"
    check_eq "[imds] on: ip6tables calls" "$(calls_of ip6tables)" \
        "ip6tables -w -C OUTPUT ${IMDS_RULE6};ip6tables -w -I OUTPUT ${IMDS_RULE6};"
    imds_rules on "${IMDS_RULE4};" "${IMDS_RULE6};"
    check "[imds] on: install log has '${IMDS_ON_LINE}'" has_line "${IMDS_ON_LINE}" "${LOG}"
    check_eq "[imds] on: lines of the installer about the option" "$(grep -c -E '^\[monitoring-install\].*imds-root-only' "${LOG}" || true)" 1
    imds_line="$(first_line "${IMDS_ON_LINE}" "${LOG}")"
    stack_line="$(first_line '[monitoring-install] nginx is serving https://127.0.0.1/' "${LOG}")"
    check "[imds] on: the rule is in place before the stack starts" \
        test -n "${imds_line}" -a -n "${stack_line}" -a "${imds_line:-0}" -lt "${stack_line:-0}"
    check_not "[imds] on: install log has no WARN line" grep -q -E '^\[monitoring-install\]\[WARN\] ' "${LOG}"
    role_checks

    # A second run with the option: the rule is there, and none is added.
    rm -f "${S}/iptables-calls" "${S}/ip6tables-calls"
    post_install again localtest --imds-root-only
    check_rc "[imds] again: post-install" "${rc}" /w/again.out /w/again.err
    check_eq "[imds] again: iptables calls" "$(calls_of iptables)" "iptables -w -C OUTPUT ${IMDS_RULE4};"
    check_eq "[imds] again: ip6tables calls" "$(calls_of ip6tables)" "ip6tables -w -C OUTPUT ${IMDS_RULE6};"
    imds_rules again "${IMDS_RULE4};" "${IMDS_RULE6};"
    check "[imds] again: install log has '${IMDS_ON_LINE}'" has_line "${IMDS_ON_LINE}" "${LOG}"

    # A run without the option, as the upgrade of the release notes: the
    # option stays on, through its unit, and the installer touches nothing.
    rm -f "${S}/iptables-calls" "${S}/ip6tables-calls"
    : > "${S}/systemctl-calls"
    post_install without localtest
    check_rc "[imds] without: post-install" "${rc}" /w/without.out /w/without.err
    check "[imds] without: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check "[imds] without: no iptables and no ip6tables call" test ! -e "${S}/iptables-calls" -a ! -e "${S}/ip6tables-calls"
    check "[imds] without: the unit is still enabled" has_line "${IMDS_UNIT%.service}" "${S}/enabled-units"
    check_not "[imds] without: systemctl-calls doesn't name ${IMDS_UNIT}" has_text "${IMDS_UNIT}" "${S}/systemctl-calls"
    check "[imds] without: ${IMDS_SCRIPT} and the unit file are still there" \
        test -x "${IMDS_SCRIPT}" -a -r "/etc/systemd/system/${IMDS_UNIT}"
    imds_rules without "${IMDS_RULE4};" "${IMDS_RULE6};"
    check_not "[imds] without: no line of the installer names the option" grep -q -E '^\[monitoring-install\].*imds-root-only' "${LOG}"

    # Turning it off, as the unit's stop command does.
    rm -f "${S}/iptables-calls" "${S}/ip6tables-calls"
    systemctl disable --now "${IMDS_UNIT}"
    "${IMDS_SCRIPT}" remove > /w/remove.out 2>&1
    rc=$?
    check_rc "[imds] off: ${IMDS_SCRIPT} remove" "${rc}" /w/remove.out
    check_eq "[imds] off: iptables calls" "$(calls_of iptables)" \
        "iptables -w -C OUTPUT ${IMDS_RULE4};iptables -w -D OUTPUT ${IMDS_RULE4};iptables -w -C OUTPUT ${IMDS_RULE4};"
    check_eq "[imds] off: ip6tables calls" "$(calls_of ip6tables)" \
        "ip6tables -w -C OUTPUT ${IMDS_RULE6};ip6tables -w -D OUTPUT ${IMDS_RULE6};ip6tables -w -C OUTPUT ${IMDS_RULE6};"
    imds_rules off "" ""
    check_not "[imds] off: the unit is no longer enabled" has_line "${IMDS_UNIT%.service}" "${S}/enabled-units"
}
# ---------------------------------------------------------------------------
# A cluster whose only way out is a proxy
# ---------------------------------------------------------------------------
PROXY_URL=http://proxy.example.com:3128
PROXY_ENV=/etc/aws-parallelcluster-monitoring/proxy.env
DOCKER_DROPIN=/etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf
# What the installer adds to NO_PROXY.
DIRECT_HOSTS=localhost,127.0.0.1,169.254.169.254
# The password of a proxy address that the installer must not keep: a word
# that no output of an install and no file of the node holds. In two parts,
# because the tree under test holds this file.
PROXY_PASSWORD="not-for-any""-log"
# proxy_line <source> <NO_PROXY>: the installer's line about the proxy.
proxy_line() { echo "[monitoring-install] Proxy: ${PROXY_URL} ($1). No proxy for: $2"; }
# proxy_saved <label> <NO_PROXY>: proxy.env holds the six proxy variables,
# and root owns it, mode 0644.
proxy_saved() {
    printf 'HTTPS_PROXY=%s\nhttps_proxy=%s\nHTTP_PROXY=%s\nhttp_proxy=%s\nNO_PROXY=%s\nno_proxy=%s\n' \
        "${PROXY_URL}" "${PROXY_URL}" "${PROXY_URL}" "${PROXY_URL}" "$2" "$2" > /w/proxy-env.want
    check "[proxy] $1: ${PROXY_ENV} holds the six proxy variables, with NO_PROXY=$2" \
        same_content /w/proxy-env.want "${PROXY_ENV}"
    check_eq "[proxy] $1: ${PROXY_ENV}: owner, group and mode" "$(stat -c '%u:%g %a' "${PROXY_ENV}" 2>/dev/null)" "0:0 644"
}
# no_proxy_kept <label>: what a run without a proxy leaves. A head or login
# node has the file, empty, because Compose needs it, and any other node has
# none. Docker was neither asked for its proxy nor given one.
no_proxy_kept() {
    if [[ "${monitoring_node}" == 1 ]]; then
        check_eq "[proxy] $1: ${PROXY_ENV}: owner, group, mode and size" \
            "$(stat -c '%u:%g %a %s' "${PROXY_ENV}" 2>/dev/null)" "0:0 644 0"
    else
        check "[proxy] $1: no ${PROXY_ENV}" test ! -e "${PROXY_ENV}"
    fi
    check "[proxy] $1: no drop-in for the Docker daemon" test ! -e "${DOCKER_DROPIN}"
    check_not "[proxy] $1: systemctl-calls has no 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
    check_not "[proxy] $1: docker-calls has no 'info --format {{.HTTPSProxy}}'" has_text '{{.HTTPSProxy}}' "${S}/docker-calls"
    check_not "[proxy] $1: install log has no 'Proxy:' line" has_text '[monitoring-install] Proxy: ' "${LOG}"
}
# direct_requests <label>: every request that curl made to 127.0.0.1 and to
# the instance metadata service had its host in no_proxy (stubs/curl).
direct_requests() {
    local all through
    all="$(grep -c . "${S}/curl-no-proxy" 2>/dev/null || true)"
    through="$(awk '{ if (index("," $2 ",", "," $1 ",") == 0) n++ } END { print n + 0 }' "${S}/curl-no-proxy" 2>/dev/null)"
    if [[ "${ROLE}" == pc-compute ]]; then
        # A ParallelCluster compute node asks neither.
        echo "# info: $1: requests to 127.0.0.1 and to the instance metadata service: ${all:-0}"
    else
        check "[proxy] $1: curl made requests to 127.0.0.1 or to the instance metadata service (${all:-0})" \
            test "${all:-0}" -gt 0
    fi
    check_eq "[proxy] $1: such requests without their host in no_proxy" "${through:-0}" 0
}
# rerun_installer <label>: install.sh in place with no proxy variable, as a
# re-run through sudo. A RES desktop names its environment again.
rerun_installer() {
    if [[ "${ROLE}" == res-desktop ]]; then
        RES_ENVIRONMENT_NAME=res-a installer "$1"
    else
        installer "$1"
    fi
}
# proxy_error <status>: what download makes of a status that the proxy
# answered itself, with the curl stub's message.
proxy_error() { echo "the proxy answered with HTTP status $1 (curl: (22) The requested URL returned error: $1 (stub: the proxy's answer))"; }
# proxy_answered <label> <address> <status> <requests that the proxy
# answered itself> <requests that got the file>
proxy_answered() {
    check_eq "[proxy] $1: ${2##*/}: requests that the proxy answered with $3" "$(requests "$2" 22)" "$4"
    check_eq "[proxy] $1: ${2##*/}: requests that got the file" "$(requests "$2" 0)" "$5"
}
scenario_proxy() {
    local file="${TREE}/compose/${compute_compose}" images first unit before want last_pull first_up
    local exporter tree_before
    local compose=/usr/local/libexec/monitoring-installer-test/docker-compose
    local boot_hosts="10.0.0.11,${DIRECT_HOSTS}"
    [[ "${monitoring_node}" == 1 ]] && file="${TREE}/compose/head.yml"
    # Each run below names the proxy that it gives the installer: nothing
    # comes from the environment of the harness.
    unset HTTPS_PROXY https_proxy HTTP_PROXY http_proxy NO_PROXY no_proxy MONITORING_PROXY_SOURCE

    # A first boot with the proxy in the environment, as ParallelCluster
    # gives a custom action the cluster's proxy.
    rm -f "${S}/curl-no-proxy"
    HTTPS_PROXY="${PROXY_URL}" NO_PROXY=10.0.0.11 post_install boot localtest
    check_rc "[proxy] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[proxy] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    proxy_saved boot "${boot_hosts}"
    want="$(proxy_line "from HTTPS_PROXY in the environment, saved in ${PROXY_ENV}" "${boot_hosts}")"
    check "[proxy] boot: install log has '${want}'" has_line "${want}" "${LOG}"
    check_not "[proxy] boot: install log has no WARN line about a proxy" \
        grep -q -i -E '^\[monitoring-install\]\[WARN\] .*proxy' "${LOG}"
    direct_requests boot
    # The node has its images: nothing is pulled, and Docker is left alone.
    check "[proxy] boot: no drop-in for the Docker daemon" test ! -e "${DOCKER_DROPIN}"
    check_not "[proxy] boot: systemctl-calls has no 'restart docker'" has_line 'systemctl restart docker' "${S}/systemctl-calls"
    role_checks
    if [[ "${monitoring_node}" == 1 ]]; then
        # role_checks ran 'compose config -q' on the rendered head.yml,
        # which fails without the file.
        check_eq "[proxy] boot: the services of compose/head.yml that name ${PROXY_ENV} as an env_file" \
            "$("${compose}" -f "${file}" config --no-env-resolution --format json 2>/dev/null \
                | jq -r --arg f "${PROXY_ENV}" '[.services | to_entries[] | select((.value.env_file // []) | map(.path) | index($f) != null) | .key] | sort | join(" ")')" \
            "cloudwatch-exporter grafana prometheus"
        check_eq "[proxy] boot: the services that get a proxy variable, as Compose reads the file" \
            "$("${compose}" -f "${file}" config --format json 2>/dev/null \
                | jq -r '[.services | to_entries[] | select((.value.environment // {}) | keys | any(test("(?i)_proxy$"))) | .key] | sort | join(" ")')" \
            "cloudwatch-exporter grafana prometheus"
        check_eq "[proxy] boot: their HTTPS_PROXY, HTTP_PROXY and NO_PROXY" \
            "$("${compose}" -f "${file}" config --format json 2>/dev/null \
                | jq -r '[.services["cloudwatch-exporter","grafana","prometheus"].environment | "\(.HTTPS_PROXY) \(.HTTP_PROXY) \(.NO_PROXY)"] | unique | join("; ")')" \
            "${PROXY_URL} ${PROXY_URL} ${boot_hosts}"
        check "[proxy] boot: prometheus.yml has EC2 service discoveries" \
            grep -q -E '^ +region: ' "${TREE}/prometheus/prometheus.yml"
        check_eq "[proxy] boot: EC2 service discoveries of prometheus.yml with 'proxy_from_environment: true'" \
            "$(grep -c -E '^ +proxy_from_environment: true$' "${TREE}/prometheus/prometheus.yml" || true)" \
            "$(grep -c -E '^ +region: ' "${TREE}/prometheus/prometheus.yml" || true)"
        for unit in cluster-cost grafana-password-refresh grafana-cognito-refresh; do
            check "[proxy] boot: /etc/systemd/system/${unit}.service has 'EnvironmentFile=-${PROXY_ENV}'" \
                has_line "EnvironmentFile=-${PROXY_ENV}" "/etc/systemd/system/${unit}.service"
        done
        save_config proxy-boot
    fi

    # install.sh again, without the variable: sudo drops it.
    before="$(stat -c '%i %Y' "${PROXY_ENV}" 2>/dev/null)"
    rm -f "${S}/curl-no-proxy"
    rerun_installer again
    check_rc "[proxy] again: install.sh" "${rc}" /w/again.out
    check "[proxy] again: output ends with '[monitoring-install] Done.'" ends_done /w/again.out
    want="$(proxy_line "saved by an earlier run in ${PROXY_ENV}" "${boot_hosts}")"
    check "[proxy] again: output has '${want}'" has_line "${want}" /w/again.out
    proxy_saved again "${boot_hosts}"
    check_eq "[proxy] again: ${PROXY_ENV} is not written again (inode and time)" \
        "$(stat -c '%i %Y' "${PROXY_ENV}" 2>/dev/null)" "${before:-none}"
    direct_requests again

    # post-install.sh again, without the variable: the downloads use the
    # saved proxy too.
    rm -f "${S}/curl-no-proxy"
    post_install rerun localtest
    check_rc "[proxy] rerun: post-install" "${rc}" /w/rerun.out /w/rerun.err
    check "[proxy] rerun: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    check_eq "[proxy] rerun: the first line of post-install.sh's output" "$(head -n 1 /w/rerun.out)" \
        "Using the proxy ${PROXY_URL}, which an earlier install saved in ${PROXY_ENV}"
    check "[proxy] rerun: install log has '${want}'" has_line "${want}" "${LOG}"
    proxy_saved rerun "${boot_hosts}"
    check_eq "[proxy] rerun: ${PROXY_ENV} is not written again (inode and time)" \
        "$(stat -c '%i %Y' "${PROXY_ENV}" 2>/dev/null)" "${before:-none}"
    direct_requests rerun

    # The proxy answers a download itself, to the CONNECT that asks it for
    # the connection. Its 503, as when it can't reach GitHub, once for each
    # download: the request after it gets the file.
    echo "503 1" > "${S}/proxy-status"
    : > "${S}/curl-calls"
    : > "${S}/sleep-calls"
    post_install proxy-503 localtest
    check_rc "[proxy] proxy-503: post-install" "${rc}" /w/proxy-503.out /w/proxy-503.err
    check "[proxy] proxy-503: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    proxy_answered proxy-503 "${TAG_TARBALL}" 503 1 1
    want="WARN: could not download ${TAG_TARBALL} ($(proxy_error 503)): attempt 2 of 4 in 5 s"
    check "[proxy] proxy-503: stderr has '${want}'" has_line "${want}" /w/proxy-503.err
    check "[proxy] proxy-503: sleep-calls has 'sleep 5'" has_line 'sleep 5' "${S}/sleep-calls"
    if [[ "${ROLE}" == pc-head ]]; then
        exporter="$(cat "${S}/slurm-exporter-url")"
        proxy_answered proxy-503 "${exporter}" 503 1 1
        want="WARN: could not download ${exporter} ($(proxy_error 503)): attempt 2 of 4 in 5 s"
        check "[proxy] proxy-503: install log has '${want}'" has_line "${want}" "${LOG}"
    fi

    # Its 503 for every request: four attempts, and the error names the
    # address, the attempts and the proxy's status. The proxy's answer is
    # not GitHub's "no such tag": no branch is asked for.
    echo 503 > "${S}/proxy-status"
    tree_before="$(tree_digest "${TREE}")"
    : > "${S}/curl-calls"
    : > "${S}/sleep-calls"
    : > "${S}/logger-calls"
    post_install proxy-503-kept localtest
    expect_fatal proxy-503-kept 0
    proxy_answered proxy-503-kept "${TAG_TARBALL}" 503 4 0
    check_eq "[proxy] proxy-503-kept: sleeps between the attempts" "$(tr '\n' ' ' < "${S}/sleep-calls")" "sleep 5 sleep 15 sleep 30 "
    want="ERROR: could not download ${TAG_TARBALL} after 4 attempts: $(proxy_error 503)"
    check "[proxy] proxy-503-kept: stderr has '${want}'" has_line "${want}" /w/proxy-503-kept.err
    check_not "[proxy] proxy-503-kept: no refs/heads/ request" grep -q -F '/archive/refs/heads/' "${S}/curl-calls"
    check_eq "[proxy] proxy-503-kept: ${TREE} unchanged (paths, modes, owners, mtimes, contents)" "$(tree_digest "${TREE}")" "${tree_before}"

    # Its 403, as a proxy whose rules don't allow the host: asked once.
    echo 403 > "${S}/proxy-status"
    : > "${S}/curl-calls"
    : > "${S}/sleep-calls"
    : > "${S}/logger-calls"
    post_install proxy-403 localtest
    expect_fatal proxy-403 0
    proxy_answered proxy-403 "${TAG_TARBALL}" 403 1 0
    check "[proxy] proxy-403: no sleep" test ! -s "${S}/sleep-calls"
    want="ERROR: could not download ${TAG_TARBALL} after 1 attempt: $(proxy_error 403). Not tried again. The hosts that a proxy must allow are in 'Network requirements' of README.md"
    check "[proxy] proxy-403: stderr has '${want}'" has_line "${want}" /w/proxy-403.err
    check "[proxy] proxy-403: stderr has 'ERROR: could not fetch localtest from ${SLUG}'" \
        has_line "ERROR: could not fetch localtest from ${SLUG}" /w/proxy-403.err
    check_not "[proxy] proxy-403: no refs/heads/ request" grep -q -F '/archive/refs/heads/' "${S}/curl-calls"
    check_eq "[proxy] proxy-403: ${TREE} unchanged (paths, modes, owners, mtimes, contents)" "$(tree_digest "${TREE}")" "${tree_before}"
    rm -f "${S}/proxy-status"

    # A node that has neither the file nor a variable, as on AWS PCS, where
    # a node lifecycle action can't set one: the option names the proxy.
    cp -f "${PROXY_ENV}" /w/proxy-env.boot 2>/dev/null
    rm -f "${PROXY_ENV}"
    post_install option localtest "--proxy=${PROXY_URL}"
    check_rc "[proxy] option: post-install" "${rc}" /w/option.out /w/option.err
    check "[proxy] option: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    proxy_saved option "${DIRECT_HOSTS}"
    check "[proxy] option: the four lines of the proxy are those of the boot with the variable" \
        bash -c "[[ -s /w/proxy-env.boot && \"\$(head -n 4 '${PROXY_ENV}')\" == \"\$(head -n 4 /w/proxy-env.boot)\" ]]"
    want="$(proxy_line "from --proxy, saved in ${PROXY_ENV}" "${DIRECT_HOSTS}")"
    check "[proxy] option: install log has '${want}'" has_line "${want}" "${LOG}"

    # A Docker daemon that reaches no registry without the proxy, on a node
    # without the stack's images. No variable: the saved proxy.
    touch "${S}/images-missing" "${S}/pull-needs-proxy"
    rm -f "${S}/pulled-images" "${S}/pull-attempts"
    : > "${S}/docker-calls"
    : > "${S}/systemctl-calls"
    : > "${S}/sleep-calls"
    post_install pull localtest
    check_rc "[proxy] pull: post-install" "${rc}" /w/pull.out /w/pull.err
    check "[proxy] pull: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    images="$("${compose}" -f "${file}" config --images 2>/dev/null)"
    first="$(sed -n 's/^docker pull -q //p' "${S}/docker-calls" | head -n 1)"
    check "[proxy] pull: the first image that was pulled is one of ${file##*/} (${first:-none})" \
        grep -q -x -F -- "${first:-none}" <<<"${images}"
    check_eq "[proxy] pull: pulls of ${first:-none}: one without the proxy, then one through it" "$(pulls_of "${first:-none}")" 2
    check_eq "[proxy] pull: pulls in all (every other image once)" "$(all_pulls)" "$(($(grep -c . <<<"${images}") + 1))"
    printf '%s\n' \
        "# Written by the aws-parallelcluster-monitoring installer: the proxy of the" \
        "# Docker daemon, after an image pull that failed without one." \
        "[Service]" \
        "Environment=\"HTTP_PROXY=${PROXY_URL}\"" \
        "Environment=\"HTTPS_PROXY=${PROXY_URL}\"" \
        "Environment=\"NO_PROXY=${DIRECT_HOSTS}\"" > /w/docker-dropin.want
    check "[proxy] pull: ${DOCKER_DROPIN} gives the daemon the saved proxy" same_content /w/docker-dropin.want "${DOCKER_DROPIN}"
    check_eq "[proxy] pull: ${DOCKER_DROPIN}: owner, group and mode" "$(stat -c '%u:%g %a' "${DOCKER_DROPIN}" 2>/dev/null)" "0:0 644"
    check_eq "[proxy] pull: 'systemctl restart docker' calls" \
        "$(grep -c -x -F 'systemctl restart docker' "${S}/systemctl-calls" || true)" 1
    check_eq "[proxy] pull: the systemctl call before 'restart docker'" \
        "$(grep -B 1 -x -F 'systemctl restart docker' "${S}/systemctl-calls" | head -n 1)" "systemctl daemon-reload"
    check_eq "[proxy] pull: 'docker info --format {{.HTTPSProxy}}' calls" \
        "$(grep -c -F '{{.HTTPSProxy}}' "${S}/docker-calls" || true)" 1
    want="[monitoring-install] The Docker daemon had no proxy: it now has ${PROXY_URL} (${DOCKER_DROPIN}), and was restarted"
    check "[proxy] pull: install log has '${want}'" has_line "${want}" "${LOG}"
    check "[proxy] pull: install log has 'Could not pull ${first:-none} (…): trying again, through the proxy'" \
        has_line "[monitoring-install] Could not pull ${first:-none} (${PULL_ERROR}): trying again, through the proxy" "${LOG}"
    check_not "[proxy] pull: no wait before the second pull (no '… attempt 2 of 3 …' line, no 'sleep 15')" \
        bash -c "grep -q -F 'attempt 2 of 3' '${LOG}' || grep -q -x -F 'sleep 15' '${S}/sleep-calls'"
    last_pull="$(grep -n -E '^docker pull ' "${S}/docker-calls" | tail -n 1 | cut -d: -f1)"
    first_up="$(grep -n -E '^docker compose .* up( |$)' "${S}/docker-calls" | head -n 1 | cut -d: -f1)"
    check "[proxy] pull: every pull comes before the first 'compose … up'" \
        test -n "${last_pull}" -a -n "${first_up}" -a "${last_pull:-0}" -lt "${first_up:-0}"
    rm -f "${S}/pull-needs-proxy"

    # A node without any proxy, as a new one: neither the file nor the
    # drop-in. Its pulls fail once, and Docker is left as it is.
    rm -f "${PROXY_ENV}" "${DOCKER_DROPIN}" "${S}/pulled-images" "${S}/pull-attempts"
    echo 1 > "${S}/flaky-pull"
    : > "${S}/docker-calls"
    : > "${S}/systemctl-calls"
    post_install none localtest
    check_rc "[proxy] none: post-install" "${rc}" /w/none.out /w/none.err
    check "[proxy] none: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    no_proxy_kept none
    check_not "[proxy] none: post-install.sh names no saved proxy" has_text 'Using the proxy' /w/none.out
    check_eq "[proxy] none: pulls (each image twice: its first pull fails)" "$(all_pulls)" "$((2 * $(grep -c . <<<"${images}")))"

    # A proxy that needs credentials: its address is neither saved nor
    # passed on, also when a pull fails, and it is in no output.
    rm -f "${S}/pulled-images" "${S}/pull-attempts"
    : > "${S}/docker-calls"
    : > "${S}/systemctl-calls"
    HTTPS_PROXY="http://user:${PROXY_PASSWORD}@proxy.example.com:3128" post_install credentials localtest
    check_rc "[proxy] credentials: post-install" "${rc}" /w/credentials.out /w/credentials.err
    check "[proxy] credentials: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    want="[monitoring-install][WARN] HTTPS_PROXY holds a proxy address with a user name or a password. Such an address is not saved in ${PROXY_ENV} and not given to the Docker daemon or to the monitoring stack, where local accounts could read it. The environment stays as it is, so this install uses it for its own downloads"
    check "[proxy] credentials: install log has '[WARN] HTTPS_PROXY holds a proxy address with a user name or a password. …'" \
        has_line "${want}" "${LOG}"
    check_eq "[proxy] credentials: WARN lines about a proxy" \
        "$(grep -c -i -E '^\[monitoring-install\]\[WARN\] .*proxy' "${LOG}" || true)" 1
    no_proxy_kept credentials
    check_eq "[proxy] credentials: pulls (each image twice: its first pull fails)" "$(all_pulls)" "$((2 * $(grep -c . <<<"${images}")))"
    check_not "[proxy] credentials: the password is in no captured output, install log or record of a stub" \
        grep -r -q -D skip -F -- "${PROXY_PASSWORD}" /w "${LOG}"
    check_not "[proxy] credentials: the password is in no file under /etc, /run and ${TREE}" \
        grep -r -q -D skip -F -- "${PROXY_PASSWORD}" /etc /run "${TREE}"
    rm -f "${S}/flaky-pull" "${S}/images-missing"
}
# ---------------------------------------------------------------------------
# --dcgm-exporter-image and --no-gpu-profiling
# ---------------------------------------------------------------------------
DCGMF=/etc/aws-parallelcluster-monitoring/dcgm-exporter.env
GPU_IMAGE=registry.example.com/monitoring/dcgm-exporter:4.7.0-4.9.0
NO_PROFILING="${TREE}/dcgm/counters-no-profiling.csv"
NO_PROFILING_LINE="[monitoring-install] dcgm-exporter doesn't collect the profiling metrics (DCGM_FI_PROF_*), so that NVIDIA's profilers can use the GPUs' performance counters"
# gpu_state <label> <image, or nothing> <counters file> <saved lines, each
# with a ; after it, or none> <output file>: what Compose got at the last
# 'compose … up' (state/compose-up-env), what it makes of
# compose/compute.gpu.yml with that, the saved file, and the counters file
# without the profiling metrics.
gpu_state() {
    local l="$1" image="$2" counters="$3" saved="$4" out="$5" rendered
    check_eq "[gpu-options] ${l}: what the last 'compose … up' got" "$(tail -n 1 "${S}/compose-up-env" 2>/dev/null)" \
        "monitoring-compute DCGM_EXPORTER_IMAGE=${image} DCGM_COUNTERS_FILE=${counters}"
    rendered="$(DCGM_EXPORTER_IMAGE="${image}" DCGM_COUNTERS_FILE="${counters}" \
        /usr/local/libexec/monitoring-installer-test/docker-compose -f "${TREE}/compose/compute.gpu.yml" config 2>&1)"
    check "[gpu-options] ${l}: with that, Compose mounts the tree's dcgm directory for dcgm-exporter" \
        grep -q -x -F -- "        source: ${TREE}/dcgm" <<<"${rendered}"
    check "[gpu-options] ${l}: and names dcgm/${counters} of it as the counters file in dcgm-exporter's command" \
        grep -q -x -F -- "      - /etc/aws-parallelcluster-monitoring/dcgm/${counters}" <<<"${rendered}"
    check "[gpu-options] ${l}: that file is in the tree" test -s "${TREE}/dcgm/${counters}"
    if [[ -n "${image}" ]]; then
        check "[gpu-options] ${l}: and runs dcgm-exporter from ${image}" grep -q -x -F -- "    image: ${image}" <<<"${rendered}"
        check "[gpu-options] ${l}: output has 'dcgm-exporter image: ${image} (…)'" \
            has_text "[monitoring-install] dcgm-exporter image: ${image} (" "${out}"
        check "[gpu-options] ${l}: docker-calls has 'image inspect ${image}' (the installer pulls the image when the node lacks it)" \
            has_line "docker image inspect ${image}" "${S}/docker-calls"
    else
        check "[gpu-options] ${l}: and runs dcgm-exporter from the image that the file pins by digest" \
            grep -q -E '^    image: nvcr\.io/nvidia/k8s/dcgm-exporter:[0-9.-]+@sha256:[0-9a-f]{64}$' <<<"${rendered}"
        check_not "[gpu-options] ${l}: output has no 'dcgm-exporter image:' line" has_text 'dcgm-exporter image:' "${out}"
    fi
    if [[ "${saved}" == none ]]; then
        check "[gpu-options] ${l}: no ${DCGMF}" test ! -e "${DCGMF}"
    else
        check_eq "[gpu-options] ${l}: ${DCGMF}" "$(tr '\n' ';' < "${DCGMF}" 2>/dev/null)" "${saved}"
        check_eq "[gpu-options] ${l}: ${DCGMF}: owner, group and mode" "$(stat -c '%u:%g %a' "${DCGMF}" 2>/dev/null)" "0:0 644"
    fi
    if [[ "${counters}" == counters-no-profiling.csv ]]; then
        check_eq "[gpu-options] ${l}: ${NO_PROFILING}: lines that start with DCGM_FI_PROF_" \
            "$(grep -c '^DCGM_FI_PROF_' "${NO_PROFILING}" 2>/dev/null || true)" 0
        check_eq "[gpu-options] ${l}: lines of dcgm/counters.csv that it doesn't have" \
            "$(($(wc -l < "${TREE}/dcgm/counters.csv") - $(wc -l < "${NO_PROFILING}" 2>/dev/null || echo 0)))" 10
        check "[gpu-options] ${l}: it is dcgm/counters.csv without those lines" \
            bash -c "[[ \"\$(grep -v '^DCGM_FI_PROF_' '${TREE}/dcgm/counters.csv' | sha256sum)\" == \"\$(sha256sum < '${NO_PROFILING}')\" ]]"
        check_eq "[gpu-options] ${l}: its mode" "$(stat -c %a "${NO_PROFILING}" 2>/dev/null)" 644
        check "[gpu-options] ${l}: output has 'dcgm-exporter doesn't collect the profiling metrics (DCGM_FI_PROF_*), … (…)'" \
            has_text "${NO_PROFILING_LINE} (" "${out}"
    else
        check_not "[gpu-options] ${l}: output has no 'doesn't collect the profiling metrics' line" \
            has_text "doesn't collect the profiling metrics" "${out}"
    fi
}
scenario_gpu_options() {
    local both="DCGM_EXPORTER_IMAGE=${GPU_IMAGE};MONITORING_GPU_PROFILING=off;" bad tree_before
    unset DCGM_EXPORTER_IMAGE MONITORING_GPU_PROFILING DCGM_COUNTERS_FILE
    # The toolkit of a GPU AMI: the installer finds it, and installs none.
    ln -sf /t/stubs/nvidia-ctk-stub "${SPIES}/nvidia-ctk"

    # A first boot without an option: the pinned image, and every counter.
    post_install boot localtest
    check_rc "[gpu-options] boot: post-install" "${rc}" /w/boot.out /w/boot.err
    check "[gpu-options] boot: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    role_checks
    check "[gpu-options] boot: log has 'nvidia-container-toolkit is already installed (NVIDIA Container Toolkit CLI version 1.18.2 (stub)): not installing it again'" \
        has_line "[monitoring-install] nvidia-container-toolkit is already installed (NVIDIA Container Toolkit CLI version 1.18.2 (stub)): not installing it again" "${LOG}"
    check "[gpu-options] boot: nvidia-ctk-calls has 'runtime configure --runtime=docker'" \
        has_line 'nvidia-ctk runtime configure --runtime=docker' "${S}/nvidia-ctk-calls"
    check_eq "[gpu-options] boot: dnf, yum and apt-get calls" "$(wc -l < "${S}/pkg-calls")" 0
    gpu_state boot "" counters.csv none "${LOG}"
    check "[gpu-options] boot: no ${NO_PROFILING}" test ! -e "${NO_PROFILING}"

    # The two options: another image, and no profiling metrics.
    : > "${S}/docker-calls"
    post_install options localtest "--dcgm-exporter-image=${GPU_IMAGE}" --no-gpu-profiling
    check_rc "[gpu-options] options: post-install.sh --dcgm-exporter-image=… --no-gpu-profiling" "${rc}" /w/options.out /w/options.err
    check "[gpu-options] options: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    gpu_state options "${GPU_IMAGE}" counters-no-profiling.csv "${both}" "${LOG}"
    check "[gpu-options] options: log has '… (given to this run, saved in ${DCGMF})' for the image" \
        has_line "[monitoring-install] dcgm-exporter image: ${GPU_IMAGE} (given to this run, saved in ${DCGMF})" "${LOG}"
    check "[gpu-options] options: and for the profiling metrics" \
        has_line "${NO_PROFILING_LINE} (given to this run, saved in ${DCGMF})" "${LOG}"
    check "[gpu-options] options: compose config -q on compose/compute.gpu.yml" compose_config "${TREE}/compose/compute.gpu.yml"

    # post-install.sh again without the options, as at the node's next
    # boot: a new tree, and the saved settings.
    rm -f "${NO_PROFILING}"
    : > "${S}/docker-calls"
    post_install rerun localtest
    check_rc "[gpu-options] rerun: post-install.sh without the options" "${rc}" /w/rerun.out /w/rerun.err
    check "[gpu-options] rerun: install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
    gpu_state rerun "${GPU_IMAGE}" counters-no-profiling.csv "${both}" "${LOG}"
    check "[gpu-options] rerun: log has '… (saved by an earlier run in ${DCGMF})' for the image" \
        has_line "[monitoring-install] dcgm-exporter image: ${GPU_IMAGE} (saved by an earlier run in ${DCGMF})" "${LOG}"
    check "[gpu-options] rerun: and for the profiling metrics" \
        has_line "${NO_PROFILING_LINE} (saved by an earlier run in ${DCGMF})" "${LOG}"

    # install.sh in place, without the options.
    : > "${S}/docker-calls"
    installer again
    check_rc "[gpu-options] again: install.sh without the options" "${rc}" /w/again.out
    check "[gpu-options] again: output ends with '[monitoring-install] Done.'" ends_done /w/again.out
    gpu_state again "${GPU_IMAGE}" counters-no-profiling.csv "${both}" /w/again.out

    # Every counter again, with the image that is saved.
    : > "${S}/docker-calls"
    MONITORING_GPU_PROFILING=on installer profiling-on
    check_rc "[gpu-options] profiling-on: install.sh with MONITORING_GPU_PROFILING=on" "${rc}" /w/profiling-on.out
    gpu_state profiling-on "${GPU_IMAGE}" counters.csv "DCGM_EXPORTER_IMAGE=${GPU_IMAGE};MONITORING_GPU_PROFILING=on;" /w/profiling-on.out
    check "[gpu-options] profiling-on: output has 'dcgm-exporter collects the profiling metrics (DCGM_FI_PROF_*) again (given to this run, saved in ${DCGMF})'" \
        has_line "[monitoring-install] dcgm-exporter collects the profiling metrics (DCGM_FI_PROF_*) again (given to this run, saved in ${DCGMF})" /w/profiling-on.out

    # An image name that is none: install.sh stops before Compose runs,
    # and post-install.sh before any download.
    bad='bad image'
    : > "${S}/docker-calls"
    DCGM_EXPORTER_IMAGE="${bad}" installer bad-env
    check_rc_nonzero "[gpu-options] bad-env: install.sh with DCGM_EXPORTER_IMAGE='${bad}'" "${rc}"
    check "[gpu-options] bad-env: output has \"[monitoring-install][ERROR] Invalid dcgm-exporter image '${bad}': …\"" \
        has_line "[monitoring-install][ERROR] Invalid dcgm-exporter image '${bad}': use an image name of letters, digits and . _ / : @ -, 255 characters at most, for example nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0" /w/bad-env.out
    check_not "[gpu-options] bad-env: no 'compose … up' call" grep -q -E '^docker compose .* up( |$)' "${S}/docker-calls"
    check_eq "[gpu-options] bad-env: ${DCGMF} unchanged" "$(tr '\n' ';' < "${DCGMF}" 2>/dev/null)" \
        "DCGM_EXPORTER_IMAGE=${GPU_IMAGE};MONITORING_GPU_PROFILING=on;"
    tree_before="$(tree_digest "${TREE}")"
    : > "${S}/curl-calls"
    : > "${S}/docker-calls"
    post_install bad-opt localtest "--dcgm-exporter-image=${bad}"
    check_eq "[gpu-options] bad-opt: post-install.sh --dcgm-exporter-image='${bad}': rc" "${rc}" 2
    check "[gpu-options] bad-opt: stderr has \"ERROR: Invalid dcgm-exporter image '${bad}': …\"" \
        has_line "ERROR: Invalid dcgm-exporter image '${bad}': use an image name of letters, digits and . _ / : @ -, 255 characters at most, for example nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0" /w/bad-opt.err
    check "[gpu-options] bad-opt: no curl call (nothing downloaded)" test ! -s "${S}/curl-calls"
    check "[gpu-options] bad-opt: no docker call" test ! -s "${S}/docker-calls"
    check_eq "[gpu-options] bad-opt: ${TREE} unchanged (paths, modes, owners, mtimes, contents)" "$(tree_digest "${TREE}")" "${tree_before}"
    check_eq "[gpu-options] bad-opt: ${DCGMF} unchanged" "$(tr '\n' ';' < "${DCGMF}" 2>/dev/null)" \
        "DCGM_EXPORTER_IMAGE=${GPU_IMAGE};MONITORING_GPU_PROFILING=on;"

    # Without the saved file: the pinned image and every counter again.
    rm -f "${DCGMF}"
    : > "${S}/docker-calls"
    installer reset
    check_rc "[gpu-options] reset: install.sh after removing ${DCGMF}" "${rc}" /w/reset.out
    check "[gpu-options] reset: output ends with '[monitoring-install] Done.'" ends_done /w/reset.out
    gpu_state reset "" counters.csv none /w/reset.out
}
# A node whose AMI has the container runtime: a first boot and a re-run,
# both through the fast path, with no package-manager call.
# What the installer installs in /usr/local/bin on a head or login node,
# each file by name: "<file> <owner>:<group> <mode>" lines.
STACK_BIN="cluster-cost-collector root:root 755
efa-metrics.sh root:root 755
refresh-ec2-credentials.sh root:root 755
refresh-grafana-cognito.sh root:root 755
refresh-grafana-password.sh root:root 755
slurm-snapshot root:root 755"
scenario_prebaked() {
    local phase compose_file="${TREE}/compose/${compute_compose}" old_image=example.invalid/old-exporter:v0.0.1
    local tls_key="${TREE}/nginx/ssl/nginx.key" tls_crt="${TREE}/nginx/ssl/nginx.crt" tls_before=""
    [[ "${monitoring_node}" == 1 ]] && compose_file="${TREE}/compose/head.yml"
    for phase in boot rerun; do
        : > "${S}/pkg-calls"
        if [[ "${phase}" == rerun ]]; then
            # As on an upgrade: one of the node's containers runs an image
            # that the tree no longer names, the others the tree's images.
            { echo "${old_image}"; docker compose -f "${compose_file}" config --images; } > "${S}/old-images"
            : > "${S}/docker-calls"
        fi
        if [[ "${phase}" == rerun && "${monitoring_node}" == 1 ]]; then
            # A script of an earlier release that this one no longer has:
            # the download adds and replaces files in the tree, and removes
            # none.
            printf '#!/bin/bash\necho left behind\n' > "${TREE}/custom-metrics/left-behind.sh"
        fi
        post_install "${phase}" localtest
        check_rc "[${phase}] post-install" "${rc}" "/w/${phase}.out" "/w/${phase}.err"
        check "[${phase}] install log ends with '[monitoring-install] Done.'" ends_done "${LOG}"
        check "[${phase}] log has 'skipping OS bootstrap (${expected})'" has_text "skipping OS bootstrap (${expected})" "${LOG}"
        check_eq "[${phase}] dnf, yum and apt-get calls" "$(wc -l < "${S}/pkg-calls")" 0
        check_eq "[${phase}] owner of the monitoring tree" "$(stat -c %U "${TREE}" 2>/dev/null)" "${user}"
        check "[${phase}] ${user} is in the docker group" bash -c "id -nG '${user}' | tr ' ' '\n' | grep -qx docker"
        check_not "[${phase}] log has no '[WARN] Could not add … to the docker group'" \
            has_text '[monitoring-install][WARN] Could not add' "${LOG}"
        role_checks
        if [[ "${monitoring_node}" == 1 ]]; then
            check_eq "[${phase}] /usr/local/bin: files, owners and modes" \
                "$(find /usr/local/bin -mindepth 1 -maxdepth 1 -printf '%f %u:%g %m\n' | LC_ALL=C sort | tr '\n' ';')" \
                "$(tr '\n' ';' <<<"${STACK_BIN}")"
            if [[ "${phase}" == rerun ]]; then
                check "[rerun] the tree still has custom-metrics/left-behind.sh" test -e "${TREE}/custom-metrics/left-behind.sh"
                check "[rerun] /usr/local/bin/left-behind.sh doesn't exist: the installer copies no script that it doesn't name" \
                    test ! -e /usr/local/bin/left-behind.sh
            fi
        fi
        [[ "${monitoring_node}" == 1 ]] && save_config "prebaked-${phase}"
        # nginx's TLS key and certificate: made at the first boot, and kept
        # by the re-run, which is an upgrade on a node whose names are the
        # same.
        if [[ "${monitoring_node}" == 1 && "${phase}" == boot ]]; then
            check "[boot] log has 'Created a new TLS key and certificate for nginx (SANs: …)'" \
                has_text '[monitoring-install] Created a new TLS key and certificate for nginx (SANs: localhost, ' "${LOG}"
            tls_before="$(cat "${tls_key}" "${tls_crt}" | sha256sum)"
        elif [[ "${monitoring_node}" == 1 ]]; then
            check "[rerun] log has 'Kept nginx's TLS key and certificate: the node's names and addresses are unchanged'" \
                has_line "[monitoring-install] Kept nginx's TLS key and certificate: the node's names and addresses are unchanged" "${LOG}"
            check_eq "[rerun] nginx's TLS key and certificate are those of the first boot (SHA-256 of both)" \
                "$(cat "${tls_key}" "${tls_crt}" | sha256sum)" "${tls_before}"
        fi
        # A re-run without --role finds the role that the first run saved.
        [[ "${ROLE}" == pcsla-compute ]] && LA_ROLE_SOURCE="saved identity"
    done
    # The re-run removed the replaced image, and only that one.
    check_eq "[rerun] images that the node's containers ran before the re-run" "$(wc -l < "${S}/old-images")" \
        "$(($(grep -c -E '^ +image: ' "${compose_file}") - $(grep -c -E "^ +profiles: " "${compose_file}") + 1))"
    # 'docker image inspect' is the installer's look at each image of the
    # file before it starts Compose (pull_missing_images): the node has
    # them all, so nothing is pulled.
    check_eq "[rerun] docker-calls: 'docker image' calls other than 'inspect'" \
        "$(grep -E '^docker image ' "${S}/docker-calls" | grep -v -E '^docker image inspect ')" \
        "docker image rm ${old_image}"
    check_not "[rerun] docker-calls has no 'docker pull' call" grep -q -E '^docker pull ' "${S}/docker-calls"
    check "[rerun] log has 'Removed image ${old_image}, which this release no longer runs'" \
        has_line "[monitoring-install] Removed image ${old_image}, which this release no longer runs" "${LOG}"
    check_eq "[rerun] post-install.sh work dirs left in /tmp" "$(workdirs_left)" 0
}
case "${SCENARIO}" in
    prebaked)               scenario_prebaked ;;
    logs)                   scenario_logs ;;
    credentials)            scenario_credentials ;;
    slurm-metrics)          scenario_slurm_metrics ;;
    default)                scenario_default ;;
    res-twice)              scenario_res_twice ;;
    latest-redirect)        scenario_latest_redirect ;;
    latest-unresolvable)    scenario_latest_unresolvable ;;
    fail-late)              scenario_fail_late ;;
    fail-early)             scenario_fail_early ;;
    fail-dcgm)              scenario_fail_dcgm ;;
    opts)                   scenario_opts ;;
    retention)              scenario_retention ;;
    pushgateway)            scenario_pushgateway ;;
    memory)                 scenario_memory ;;
    download-retry)         scenario_download_retry ;;
    pull-retry)             scenario_pull_retry ;;
    apt-lock)               scenario_apt_lock ;;
    pcs-address)            scenario_pcs_address ;;
    role-tag)               scenario_role_tag ;;
    stay-up)                scenario_stay_up ;;
    no-inet6)               scenario_no_inet6 ;;
    nginx-reload)           scenario_nginx_reload ;;
    imds-root-only)         scenario_imds_root_only ;;
    proxy)                  scenario_proxy ;;
    gpu-options)            scenario_gpu_options ;;
    bake)                   scenario_bake ;;
    offline-boot)           scenario_offline_boot ;;
    baked-default)          scenario_baked_default ;;
    offline-no-marker)      scenario_offline_no_marker ;;
    offline-latest)         scenario_offline_latest ;;
    offline-mismatch)       scenario_offline_mismatch ;;
    offline-head)           scenario_offline_head ;;
    offline-runtime-down)   scenario_offline_runtime_down ;;
    offline-gpu-no-toolkit) scenario_offline_gpu_no_toolkit ;;
    offline-continue)       scenario_offline_continue ;;
esac
trace_checks

echo "# ${fails} check(s) failed"
[[ "${fails}" == 0 ]]
