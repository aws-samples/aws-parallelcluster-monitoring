# Changelog

## vNEXT — YYYY-MM-DD

A fix release, and the sections that the README lacked. nginx starts on a
head or login node whose kernel has no IPv6 address family, as one booted
with `ipv6.disable=1`: there it listens on ports 80 and 443 over IPv4 only,
where no earlier release started it. On every other node it listens as in
v3.6.1. A reload of nginx that doesn't take effect, because the new
configuration needs an address that another process holds, now fails the
install and says why, where the install ended with `Done.` and nginx kept
its configuration of before. On an Ubuntu head node, an installer run
that AWS Systems Manager starts, through Run Command or in a Session
Manager shell, reloads Prometheus, where the installers of v3.4.2 to
v3.6.1 ended with an error at that reload, a known issue of v3.6.1. The
IAM policies allow two reads that AWS refused at every call:
`ec2:DescribeAvailabilityZones`, and `oam:ListSinks` on ParallelCluster
head nodes. Grafana Live is off, so Grafana's pages no longer ask for a
websocket that nginx refused. The example cluster configuration no longer
opens the head node's SSH port to every address: pcluster refuses it until
you put your address range in it. The README gets the sections Requirements,
Upgrading, Troubleshooting and Uninstalling, a table of the operating
systems of each platform, which says what is validated, what the installer
accepts without a validation and what it refuses, and an SSH tunnel for
cluster users without AWS credentials. The source archive that every node
downloads at every boot leaves out the tests, the CI files and the
screenshots: about 0.5 MB, where v3.6.1's was 6.9 MB.
`parallelcluster-setup/build-ami.sh --arch arm64` builds on an arm64
instance. The tests and the docs no longer hold names, IDs or an address of
earlier test clusters, and CI checks that every address and ID in the
repository is made up or public.

Upgrade every ParallelCluster head node and AWS PCS login node: from v3.6.1
the upgrade recreates the `grafana` container, once. Then update the IAM
policy of each such node's role, which the upgrade doesn't change (Fixed).
On compute nodes this release runs what v3.6.1 runs: the fixes concern the
head and login nodes. A day after that upgrade, `MonitoringVersionSkew`
lists the compute nodes that report another version, until they install
this release too (Upgrade notes). Read the Upgrade notes first: an install
whose reload of nginx doesn't take effect now fails.

### Fixed

- **Upgrade.** Run this release's installer on each ParallelCluster head
  node and AWS PCS login node:

  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/vNEXT/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" vNEXT
  ```

  From the release before this one, it recreates the `grafana` container,
  once, and no other: its environment turns Grafana Live off (Fixed).
  Grafana doesn't answer while the new container starts, and `/grafana/`
  returns 502 meanwhile; the landing page and Prometheus answer throughout.
  As on every run, nginx and Prometheus reload their configuration, also
  when Systems Manager starts the command. On a node whose nginx container
  restarts in a loop, as on a kernel without the IPv6 address family, the
  upgrade makes the nginx container again. From an earlier release, the
  Upgrade notes of the releases in between apply too. `latest` resolves to
  vNEXT once it is released.
- **A head or login node whose kernel has no IPv6 address family didn't
  install.** On a kernel booted with `ipv6.disable=1`, as some hardened
  images are, no program can open a socket of the IPv6 address family.
  nginx's configuration has listened on IPv6 for port 80 since the first
  release, and for port 443 since v3.6, so nginx stopped at its start with
  `nginx: [emerg] socket() [::]:80 failed (97: Address family not supported by protocol)`,
  and Docker started it again and again. The install ended after a minute
  with
  `[monitoring-install][ERROR] nginx is not serving https://127.0.0.1/ after 60 s; another process may hold port 80 or 443`,
  a line that names another cause, and the web entry never answered. On
  ParallelCluster, the head node's failed install fails the cluster's
  creation.
  - **Affected releases.** Every release, on ParallelCluster head nodes and
    AWS PCS login nodes booted with `ipv6.disable=1`. A node where IPv6 is
    only switched off with `net.ipv6.conf.all.disable_ipv6=1`, and a node
    without an IPv6 address, have the address family: they install and
    answer as before. Compute nodes and Amazon RES desktops run no nginx.
  - **The fix.** Before the stack starts, the installer asks the kernel for
    one socket of the IPv6 address family. Where the kernel has none, it
    turns the two IPv6 listen lines of
    `/opt/aws-parallelcluster-monitoring/nginx/conf.d/nginx.conf` into
    comments, and logs
    `[monitoring-install] This node's kernel has no IPv6 address family (booted with ipv6.disable=1, for example): nginx listens on ports 80 and 443 over IPv4 only`.
    nginx then listens on ports 80 and 443 of the node's IPv4 addresses,
    with the same locations and rules. On every other node the file is the
    release's, byte for byte, and the install logs
    `[monitoring-install] nginx listens on ports 80 and 443 over IPv4 and IPv6`.
    A later run on a kernel that has the family again gives the file its
    two lines back. Where the installer can't tell, it warns with
    `[monitoring-install][WARN] Could not tell whether this node's kernel has the IPv6 address family (python3 exited with <status>): nginx keeps its IPv6 listeners, and doesn't start on a kernel without that family`
    and keeps the listeners.
  - **A container that restarts in a loop.** On such a node, the nginx
    container of an earlier release restarts again and again, and Docker
    waits up to 60 s between two starts: Compose's `up -d` doesn't start it
    sooner. When the installer finds the nginx container restarting, it
    makes it again with `docker compose … up -d --force-recreate nginx`, so
    that nginx starts at once with the new configuration, and logs
    `[monitoring-install] The nginx container is restarting, as it does when nginx can't start: it is made again, so that it starts now with this run's configuration`.
    A restarting nginx holds no port, so this frees none.
  - **Upgrade.** Run this release's upgrade command on the head or login
    node. On ParallelCluster, a cluster whose creation failed for this
    reason is created again with this release.
  - **Check**, on the head or login node:
    ```bash
    ss -Hltn '( sport = :80 or sport = :443 )'
    sudo grep -E '^\[monitoring-install\].*(nginx listens on ports 80 and 443|IPv6 address family|nginx did not apply)' /var/log/parallelcluster-monitoring-install.log
    ```
    1. The first prints four sockets on a node whose kernel has the IPv6
       address family, IPv6 switched off by a setting included: ports 80
       and 443 on `0.0.0.0` and on `[::]`. On a kernel without the family it
       prints two: `0.0.0.0:80` and `0.0.0.0:443`.
    2. The second prints the install's line on the address families:
       `[monitoring-install] nginx listens on ports 80 and 443 over IPv4 and IPv6`,
       or the line above for a kernel without the family. The log holds the
       last run of `post-install.sh`, at the cluster's creation or at an
       upgrade: a re-run of
       `sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh`
       prints the same lines in its own output, and doesn't write the log.
- **A reload of nginx that didn't take effect was reported as done.** Every
  run of the installer reloads nginx, so that it loads the release's
  configuration and certificate. `nginx -s reload` exits 0 once nginx has
  the signal, also when nginx can't apply the new configuration: when
  another process holds the address of a listener that the new
  configuration adds, nginx logs
  `bind() to [::]:443 failed (98: Address in use)` and
  `still could not bind()`, and goes on with the configuration of before.
  The installer logged
  `[monitoring-install] nginx reloaded its configuration and certificate`
  all the same, and ended with `Done.`.
  - **Affected releases.** v3.4.1 to v3.6.1, on head and login nodes. It
    shows only when the reload has to open a listener that another process
    holds. Of the published upgrades, only the one to v3.6 opens a
    listener, `[::]:443`.
  - **The fix.** nginx applies a new configuration with new worker
    processes. After the reload, the installer looks for a worker process
    of the nginx container that wasn't there before: at once, and every
    0.5 s for 10 s. A reload that takes effect at once adds no wait.
    Without a new worker, the installer prints nginx's log since the
    reload, without its access log, and the listeners on ports 80 and 443,
    and the install fails with
    `[monitoring-install][ERROR] nginx did not apply this run's configuration: it still runs the configuration and the certificate that it had before (no new worker process within 10 s of the reload). Its log since the reload is above. When another process holds port 80 or 443, stop it and run the installer again`.
    nginx keeps serving with the configuration of before, the containers
    stay up, and the install ends before Prometheus reloads, as it does
    when `nginx -s reload` itself fails.
  - **Check:** the second command of the entry above prints that error
    line too, when a reload didn't take effect at the last run of
    `post-install.sh`.
- **On an Ubuntu head node, an installer run that AWS Systems Manager
  started ended with an error at the reload of Prometheus.** Every
  installer run on a head or login node ends with a reload of Prometheus,
  by SIGHUP, and the installer sent that signal from its own shell. On
  Ubuntu the SSM agent is a snap, and the commands that it starts carry the
  AppArmor label `snap.amazon-ssm-agent.amazon-ssm-agent`, also under
  `sudo`: the label was read for Run Command, for a non-interactive Session
  Manager command and for an interactive Session Manager shell. Docker's
  AppArmor profile for containers, `docker-default`, takes no signal from a
  process with that label. So the run ended with exit status 1 and without
  `[monitoring-install] Done.`, after the two lines
  `/opt/aws-parallelcluster-monitoring/installer/common.sh: line <n>: kill: (<pid>) - Permission denied`
  and
  `[monitoring-install][ERROR] Could not send SIGHUP to Prometheus (pid <pid>)`.
  Prometheus kept the configuration that it had. The installer stopped
  before what follows the reload: it didn't remove the images that the
  release replaced, nor the container of a Pushgateway that is off, and
  the node went on reporting the release of before to Monitoring Health. In
  the switch to native Slurm metrics of
  [docs/slurm-metrics.md](docs/slurm-metrics.md) the Slurm exporter is
  removed by then, so the Slurm panels had no data until a run succeeded.
  - **Affected releases.** v3.4.2, which began to reload Prometheus by a
    signal, to v3.6.1, whose notes have it under Known issues. It was seen
    on ParallelCluster head nodes: through Run Command with Ubuntu 22.04
    and 24.04, and in an interactive Session Manager shell with Ubuntu
    24.04. Every installer run on a head node ends with that reload, so
    expect the error from each one that Systems Manager starts there: the
    Upgrade command of each of these releases' notes, and every command of
    the README, of [docs/](docs/) and of
    [cognito/README.md](cognito/README.md) that runs
    `installer/install.sh` again. The Cognito guide tells you to run its
    command through Session Manager, whose commands carry the same label:
    expect the error there too. The README's command for
    [reloading Prometheus by hand](README.md#reloading-prometheus-by-hand)
    sent the same signal: through Run Command on Ubuntu 22.04 it ended with
    `sh: 3: kill: Permission denied` and exit status 1. An AWS PCS login
    node with Ubuntu runs the same code: expect the same there. Not
    affected: the install at a node's first boot, a run that a process
    without that label starts, such as a transient systemd unit, and Amazon
    Linux, RHEL and Rocky Linux, which have no AppArmor.
  - **The fix.** The installer has the signal sent from inside the
    container: `docker exec prometheus kill -s HUP <pid>`, with the PID that
    Docker reports for the container, after the same test that this process
    is Prometheus. The sender is then a process of the container, with the
    container's own AppArmor profile or SELinux label, and the kernel lets
    the processes of a container signal one another, whatever started the
    installer. nginx has always been reloaded that way, with
    `docker exec nginx nginx -s reload`, which is why the runs that failed
    got as far as Prometheus. The signal is still no `docker kill`, after
    which Docker doesn't start a container again, and Prometheus still
    reloads without a restart. When Docker can't run the command, the
    install fails with
    `[monitoring-install][ERROR] Could not send SIGHUP to Prometheus (pid <pid>): 'docker exec prometheus kill -s HUP <pid>' failed, with the message above`,
    after Docker's own message.
  - **Reloading Prometheus by hand.** The README's command sends the signal
    the same way now:

    ```bash
    sudo sh -c 'if pid="$(docker inspect -f "{{.State.Pid}}" prometheus)" &&
            [ "$(cat "/proc/${pid}/comm" 2>/dev/null)" = prometheus ]; then
        docker exec prometheus kill -s HUP "${pid}" && echo "Sent SIGHUP to Prometheus (pid ${pid})"
    else
        echo "The prometheus container is not running: nothing was signaled" >&2
        exit 1
    fi'
    ```

    It prints `Sent SIGHUP to Prometheus (pid <pid>)`, and as before it
    signals nothing when the container doesn't run. The notes of v3.4.3
    print the command of before, which works only where nothing confines
    the shell.
  - **Upgrade.** Run this release's upgrade command, through Systems
    Manager too: it runs this release's installer, also on a node whose
    last upgrade ended with the error. That run reloads Prometheus, removes
    the container of a Pushgateway that is off, and writes the node's
    version. An image that the failed upgrade replaced stays on the disk:
    the Known issues of v3.6.1 say how to find and remove it.
  - **The way round of v3.6.1's Known issues,** the upgrade command with
    the installer in a transient systemd unit, is no longer needed: the
    upgrade command of this release works from Session Manager and from
    Run Command as printed. The way round still works, and a node that was
    upgraded with it has nothing to undo: it runs the same installer and
    the same containers.
  - **Check**, on the head or login node, in the shell that ran the
    upgrade:

    ```bash
    sudo grep -c '^\[monitoring-install\] Prometheus reloaded its configuration (SIGHUP), without a restart$' /var/log/parallelcluster-monitoring-install.log
    ```

    It prints `1`. The command above for a reload by hand prints its line
    there too.
- **AWS refused two reads of the stack's components, whenever they were
  made, and CloudTrail recorded each refusal.** No figure was missing: both
  components go on without the answer. But an alarm on unauthorized API
  calls, which many accounts have, counts them.
  - **`ec2:DescribeAvailabilityZones`.** Prometheus's EC2 service discovery
    reads the Region's Availability Zones, to label each target with its
    zone's ID, and after a refusal asks again at every refresh: it has no
    setting that leaves the zones out. Each EC2 discovery of Prometheus's
    configuration asks for itself. A ParallelCluster head node has three,
    and there the refused calls were counted: 3 a minute on v3.6, about
    4,300 a day for one cluster, and 18 a minute on v3.5 and v3.4.5, which
    refreshed every 10 s, about 26,000 a day. An AWS PCS login node has two
    discoveries, and Amazon RES discovery adds two on either platform. The
    validation of this release counted them on v3.6.1: 2 refused calls a
    minute on an AWS PCS login node, and 5 a minute on a ParallelCluster
    head node with Amazon RES discovery on.
  - **`oam:ListSinks`.** Before each CloudWatch Logs query, Grafana's
    CloudWatch data source asks whether the account is a monitoring account
    of CloudWatch cross-account observability. The Cluster Logs dashboard of
    a ParallelCluster cluster with CloudWatch logs on, ParallelCluster's
    default, runs such queries: up to 5 refused calls at each load of the
    dashboard, and a warning in Grafana's log for each,
    `OAM lookup failed, treating account as not a monitoring account`.
    Grafana has no setting that leaves the question out: in the code of the
    CloudWatch plugin that Grafana 13.3.3 and 13.3.4 bundle, 12.11.5, every
    Logs query asks it, and only a failed answer is asked again, a minute
    later.
  - **Affected releases.** Neither action has been in the head node's
    policy since it came, with v2.0, nor in the AWS PCS login node's
    permissions: a list in the README from v2.1, and
    `iam/monitoring-login-node-policy.json` from v3.4.5. The refused calls
    were measured on v3.4.5, v3.5 and v3.6, on ParallelCluster 3.16.3 and
    3.16.4; v3.6.1 has the same policies. By the source, v2.12 to v3.4.4
    make the EC2 call too: their Prometheus, v3.16.0, has the same EC2
    discovery. The Prometheus of earlier releases, and the Grafana of
    releases before v3.4.5, were not read.
  - **The fix.** The EC2 statement of both policies,
    `iam/monitoring-head-node-policy.json` and
    `iam/monitoring-login-node-policy.json`, allows
    `ec2:DescribeAvailabilityZones`, in the cluster's Region as its other
    reads. The head node's policy has a statement more,
    `OamListSinksForClusterLogs`, which allows `oam:ListSinks` in the
    cluster's Region and nothing else of that service: it tells whether the
    account has a sink, and the role can read no other account's data. The
    login node's policy doesn't get it: no dashboard of AWS PCS runs a Logs
    query. With the answers, Prometheus asks once per discovery when it
    starts, and not again at a refresh or at a reload of its configuration:
    3 calls on a ParallelCluster head node and 2 on an AWS PCS login node,
    in the validation of this release. Grafana asks at the first load of
    the Cluster Logs dashboard after it starts, 3 to 5 calls within one
    second in that validation, and not at later loads.
    [iam/README.md](iam/README.md) says what calls each action.
  - **Existing clusters.** Nothing changes for a cluster until its role has
    the new policy: the calls stay refused, and every figure stays. The
    upgrade of the node doesn't change the policy. At the top of a clone of
    this release:
    - On ParallelCluster, render the head node's policy again and make it
      the default version of the policy that the head node has:

      ```bash
      ./iam/render-policy.sh <cluster-name> <region> > policy.json
      aws iam create-policy-version \
          --policy-arn arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name> \
          --policy-document file://policy.json --set-as-default
      ```

    - On AWS PCS, the same for the login node's policy, with the cluster's
      ID (`pcs_...`):

      ```bash
      ./iam/render-policy.sh --platform pcs <cluster-id> <region> > login-policy.json
      aws iam create-policy-version \
          --policy-arn arn:aws:iam::<account-id>:policy/pcs-monitoring-<cluster-name> \
          --policy-document file://login-policy.json --set-as-default
      ```

    A managed policy keeps at most five versions. If yours has five, delete
    an old one that is not the default first, with
    `aws iam delete-policy-version`. If you host `post-install.sh` in your
    own S3 bucket, give `render-policy.sh` the account ID and the bucket
    too, as when you created the policy. The containers need no restart.
    AWS goes on refusing the call for some minutes after the update, up to
    five in the validation of this release. Prometheus then gets its
    answer at a refresh, and doesn't ask again.
  - **Check** the node's role with the IAM policy simulator:

    ```bash
    aws iam simulate-principal-policy --policy-source-arn <node-role-arn> \
        --action-names ec2:DescribeAvailabilityZones oam:ListSinks \
        --context-entries ContextKeyName=aws:RequestedRegion,ContextKeyValues=<region>,ContextKeyType=string \
        --query 'EvaluationResults[].[EvalActionName,EvalDecision]' --output text
    ```

    For a head node's role it prints `allowed` on both lines, and for a
    login node's role `allowed` and `implicitDeny`. With the earlier
    policy it prints `implicitDeny` on both lines.
- **Every page of Grafana asked for a websocket that the stack's nginx
  refused.** Grafana Live, which Grafana has on by default, opens a
  websocket at `/grafana/api/live/ws` on every page, and asks again every
  few seconds. nginx's `location /grafana/` forwards no upgrade, so it
  answered each request with 400, and the browser's console logged
  `WebSocket connection to 'wss://<host>/grafana/api/live/ws' failed`. The
  dashboards rendered all the same: no dashboard of the stack streams data,
  and nobody has had Live through nginx in any release.
  - **Affected releases.** No release's nginx configuration forwards an
    upgrade. The 400s were measured on ParallelCluster 3.16.3 and 3.16.4,
    and v3.4.5 to v3.6.1 run Grafana 13.3 behind the same location; the
    releases before v3.4.5 were not checked. An AWS PCS login node has the
    same nginx configuration.
  - **The fix.** `compose/head.yml` gives Grafana
    `GF_LIVE_MAX_CONNECTIONS=0`, which turns Live off. Its pages then read
    `liveEnabled` false and open no websocket. nginx forwards nothing new.
  - **Check**, on the head or login node, after a page of Grafana was open
    for a minute:

    ```bash
    sudo docker exec grafana printenv GF_LIVE_MAX_CONNECTIONS
    sudo docker logs --since 10m nginx 2>/dev/null | grep -c '/grafana/api/live/ws'
    ```

    The first prints `0`. The second counts the requests for the websocket
    in nginx's access log of the last 10 minutes: `0`. Before the upgrade
    it counts every page that was open.
- **The example cluster configuration left the head node's SSH port open
  to every address.** `parallelcluster-setup/pcluster.yaml` named a key
  pair under `HeadNode/Ssh`, and no `AllowedIps`. ParallelCluster then
  opens port 22 of the head node to every IPv4 address, `0.0.0.0/0`, also
  for a configuration without a key pair. So a cluster created from the
  example admitted SSH connections from the internet wherever the head node
  had a public address, without anybody having chosen that.
  - **Affected releases.** Every release since v0.9, which brought the
    example in its ParallelCluster 3 form. The README's quickstart showed
    no `Ssh` section, and said nothing of `AllowedIps`.
  - **The fix.** The example names `AllowedIps: <your-address-range>` next
    to the key pair, and pcluster refuses the configuration until the
    placeholder is replaced with a range in CIDR notation. Its comment, and
    the README's [Create the cluster](README.md#create-the-cluster), say what
    to put there: your own network's range, or the VPC's, for a bastion
    host inside it or for SSM port forwarding alone. That section and the
    SSH tunnel of [Access Grafana](README.md#access-grafana) say who else
    reaches the port: the cluster's compute nodes, to which ParallelCluster
    opens every port of the head node, whatever `AllowedIps` says. The test
    clusters of `test-clusters/` admit the range of `SSH_ALLOWED_IPS`, by
    default the IPv4 range of their subnet's VPC.
  - **Clusters that exist don't change:** the head node admits what its
    configuration said at the creation. To see which address ranges the
    security group that ParallelCluster made for the head node admits on
    port 22, from your workstation:

    ```bash
    aws ec2 describe-security-groups --region <region> \
        --group-ids "$(aws cloudformation describe-stack-resource --region <region> --stack-name <cluster-name> \
            --logical-resource-id HeadNodeSecurityGroup --query StackResourceDetail.PhysicalResourceId --output text)" \
        --query 'SecurityGroups[].IpPermissions[?ToPort==`22`][].[IpRanges[].CidrIp, PrefixListIds[].PrefixListId][][]' \
        --output text
    ```

    It prints `0.0.0.0/0` for a cluster whose configuration has no
    `AllowedIps`, and the range or the prefix list that it names otherwise.
    It doesn't print the rule for the cluster's compute nodes, which names
    their security group and no address range.
    A security group of your own that the head node has as well, such as
    the additional security group of Option A, admits what its own rules
    say: none of them should admit every address on port 22, `0.0.0.0/0`
    or `::/0`. To narrow the range, set `HeadNode/Ssh/AllowedIps` in the
    configuration that created the cluster, and update the cluster:

    ```bash
    pcluster update-cluster --region <region> --cluster-name <cluster-name> --cluster-configuration pcluster.yaml
    ```

    `HeadNode/Ssh/AllowedIps` can change on a running cluster: ParallelCluster
    changes the rule of the head node's security group, without a stop of
    the compute fleet. The first command then prints the new range.

### Changed

- **Seven unused images left `docs/`:** `Costs.png`, `HeadNode.png`,
  `List.png`, `Login1.png`, `Login2.png`, `Logs.png` and
  `ParallelCluster.png`. No page has shown them since v2.0; the README's
  screenshots are in `docs/screenshots/`. Four of them showed instance IDs,
  a private address and a file system ID of a cluster of 2020.
  - **Affected releases.** Four of them were in every release from
    v0.1-alpha, all seven from v0.9 to v3.6.1.
  - **Who is affected.** Nobody who runs the stack: no page, script or
    installer step reads them. They were 4.6 MB of the source archive
    that a node downloads.
- **`parallelcluster-setup/pcluster-template.config` is gone.** It was a
  configuration of ParallelCluster 2, in that version's INI format, which
  no supported ParallelCluster reads: ParallelCluster 3 takes the YAML of
  [parallelcluster-setup/pcluster.yaml](parallelcluster-setup/pcluster.yaml).
  It installed this project by a script that the tree no longer has, and it
  gave the head node five broad AWS-managed policies and SSH from every
  address. No doc named it. A node that is upgraded keeps the copy of an
  earlier release until you delete it: Upgrade notes have the command.
  - **Affected releases.** It was in every release from v0.3-beta to
    v3.6.1. Nobody who runs the stack on ParallelCluster 3 used it.
- **The source archive holds what a node uses.** `.gitattributes` marks
  `tests/`, `cost/tests/`, `prometheus/tests/`, `test-clusters/`, `.github/`
  and `docs/screenshots/` `export-ignore`, and GitHub leaves them out of the
  archive of a release, which `post-install.sh` downloads at every boot of
  every node. The archive keeps the files that the installer and the stack
  read, and the docs, `CHANGELOG.md` among them. Every release before this
  one sent the whole tree. Upgrade notes say what an upgrade does with the
  copies that an earlier release left on a node.
- **`build-ami.sh --arch arm64` builds on an arm64 instance.** The script
  put the templates' instance types, `c5.xlarge` and `g4dn.xlarge`, in the
  configuration of every build, and ParallelCluster refuses an x86_64
  build instance for an arm64 base AMI. On `--arch arm64` the script now
  takes `c7g.xlarge` for a CPU AMI and `g5g.xlarge` for a GPU AMI, and
  `--instance-type` names another type. It prints the type next to the
  base AMI. Affected releases: v2.11, which brought the script, and every
  later release before this one. Check: the script's line
  `Base AMI: <ami-id> (arm64), build instance type: c7g.xlarge`, for
  `--type cpu --arch arm64`.

### Documentation

- `docs/public-access.md`: the example of the names in nginx's
  certificate gives the host name `ip-10-0-0-10` and the address
  `10.0.0.10`, the made-up address of the other examples. From v2.0 to
  v3.6.1 it gave a private address outside their made-up range.
- `cost/tests/fixtures/README.md` (new) says how the output of a command
  on a live cluster becomes a test fixture: the fields that a test reads
  stay, every identifier gets a made-up value of the same form, and names
  that identify nothing, such as a queue, a node or `ec2-user`, can stay.
- `test-clusters/README.md` lists the two kinds of identifiers that the
  screenshot tool now replaces too (see Tests and CI).
- README:
  - new sections: "Requirements", for your workstation and for the nodes;
    "Upgrading", with what an upgrade keeps, replaces and leaves, the
    check of the release whose tree a node has and the way back to an
    earlier release; "Troubleshooting", with where the install writes, a
    ParallelCluster creation that fails and the lines that end an install;
    and "Uninstalling", for the cluster's configuration, the nodes and the
    account;
  - "Supported platforms" has a table of the operating systems and node
    roles of each platform: validated, in which release, accepted without
    a validation, or refused. The new
    [docs/validation-matrix.md](docs/validation-matrix.md) quotes, for each
    validated cell, the record of the release that the cell names. For the
    compute nodes of Ubuntu 22.04, Ubuntu 24.04 and RHEL 9 on
    ParallelCluster that is v3.6, which was validated on them after its
    release (below). Their head nodes, and arm64 nodes with Amazon Linux
    2023, were validated with this release (Validation);
  - the ParallelCluster quickstart creates the cluster and checks the
    install, and the AWS PCS launch templates show the whole MIME document
    of their user data;
  - "Access Grafana", "Optional: Cognito SSO" and "Testing from a fork" are
    sections of their own. Access Grafana has a third way in: an SSH
    tunnel, for cluster users with SSH and without AWS credentials. The
    IPv6 check there, and the Security section, say what a node whose
    kernel has no IPv6 address family answers;
  - "Prometheus disk use" counts about 22 series per vCPU, where it said
    20, as measured on a node with 192 vCPUs, and the sizes that follow;
  - the quickstart and `parallelcluster-setup/pcluster.yaml` say what the
    head node's additional security group is for.
- `docs/slurm-metrics.md`: the switch back to the Slurm exporter shows the
  node counts at 0 for about 35 seconds, and no double count. The text said
  that they read double for up to 5 minutes.
- **v3.6 on ParallelCluster 3.16.4.** After its release, on 2026-12-29 and
  2026-12-30, v3.6 was validated live on ParallelCluster 3.16.4 with Slurm
  25.11.9, x86_64, on 11 clusters and 3 custom images that the 3.16.4 CLI
  created. What ran:
  - Amazon Linux 2023: a head node, CPU and GPU compute nodes (c6i.large,
    and g4dn.xlarge with a Tesla T4), static and dynamic, with native Slurm
    metrics and CloudWatch logs on, and a login node pool, which the cost
    collector counts;
  - Ubuntu 24.04: a head node, a CPU and a GPU compute node, with native
    Slurm metrics, CloudWatch logs off and only the README's policies on
    the roles;
  - Ubuntu 22.04: a head node, a CPU and a GPU compute node, with the Slurm
    exporter, and with native Slurm metrics after the switch of
    [docs/slurm-metrics.md](docs/slurm-metrics.md);
  - RHEL 9.9: a head node, a CPU and a GPU compute node, with native Slurm
    metrics;
  - on Amazon Linux 2023 also: EFA on c5n.9xlarge under traffic, a cluster
    behind a proxy, ParallelCluster's GPU health checks next to the GPU
    exporter on one T4, four T4 and four NVIDIA L4, v3.5 and v3.4.5 from
    their tags, and v3.6's upgrade from v3.5;
  - the custom AMIs of `build-ami.sh`: for Amazon Linux 2023, CPU and GPU,
    in the default and the offline mode, and for Ubuntu 24.04, CPU, in the
    default mode.

  Every scrape target was up but port 9400 of nodes without a GPU, every
  dashboard rendered without an error on the 8 clusters where all were
  rendered, and the job panels agreed with `squeue` on the 5 clusters of
  v3.6 and v3.5 where they were compared. Limits: the GPU dashboards were
  rendered for nodes with
  one T4 only, and for the nodes with four GPUs the GPU exporter's figures
  and Prometheus's series were checked; no cluster had an FSx or EFS file
  system, so the Storage dashboard rendered without data; no queue had Spot
  instances. Of what v3.6's notes list under "Not validated live", this
  ran: Ubuntu and the EFA collector with v3.6 as it was published; on
  ParallelCluster, the upgrade of a head node that installed v3.5 from its
  tag, without a proxy; a head node on Ubuntu and on RHEL 9; nodes with
  several GPUs and a GPU other than the T4, within the limit above; EFA
  counters under traffic; the AMI build, a boot from a custom AMI and the
  offline boot mode; and of login node pools, one pool without the stack,
  whose node the cost collector counts. It found what this release fixes
  about the reload of Prometheus on an Ubuntu head node through Run
  Command, the two refused reads and Grafana Live (Fixed): each is older
  than ParallelCluster 3.16.4, and the first two are on record on 3.16.3
  too.
- **Corrected from v3.6's notes:** its entry on apt locks on Ubuntu said
  that ParallelCluster's Ubuntu AMI has Docker. ParallelCluster's Ubuntu
  22.04 and 24.04 AMIs hold no Docker, on 3.16.3 as on 3.16.4: the stack
  installs Docker CE at every boot there. The entry's conclusion, that
  their first boot is not affected, holds for another reason: these AMIs
  switch the apt timers off, and no install of that check met an apt lock.
- The docs name ParallelCluster 3.16.4 where it ran, and keep the version
  of each earlier record: the platform row and the Requirements of the
  README (the CLI of 3.16.4 needs Python 3.10 or later, and
  `test-clusters/README.md` says the same),
  [docs/slurm-metrics.md](docs/slurm-metrics.md),
  [docs/cost-estimates.md](docs/cost-estimates.md), the Validation section
  of [iam/README.md](iam/README.md), the boot times of
  [docs/custom-ami.md](docs/custom-ami.md), which no longer says that the
  ParallelCluster bootstrap takes as long on both AMIs, the series of
  "Prometheus disk use", and "Clusters behind a proxy" on ParallelCluster's
  CloudWatch agent. `parallelcluster-setup/pcluster.yaml` names no version:
  it points to the README's table.
- `docs/custom-ami.md`: the offline boot mode asks for ParallelCluster
  3.16.4 or later. Its notes fix the custom action executor, which logged
  the session token and the access key ID of the node's credentials when
  it downloaded a script from S3, as an offline queue's `post-install.sh`
  is. On ParallelCluster 3.16.3 an offline queue's nodes did so at each
  boot, in logs that reach the cluster's log group with CloudWatch logs on.
- README: the two commands that stop using a proxy say what they do on a
  node whose only way out is the proxy; Troubleshooting has a failed
  creation that is not the stack's, for want of EC2 capacity; the table of
  operating systems has ParallelCluster's own note on Ubuntu 22.04; and the
  FP64 activity of the GPU dashboards says that some GPUs, such as the
  NVIDIA L4, have none.
- `docs/custom-ami.md` has the arm64 example of `build-ami.sh`, and says that
  an arm64 AMI is for a cluster whose head node is arm64 too, and when a
  build needs an image ID of its own.
- `RELEASING.md` (new) says how a release is built and published.
  `CONTRIBUTING.md` names the `main` branch. Two comments that described an
  earlier design are corrected: in `prometheus/prometheus-pcs.yml` and in
  `docs/imds-secured-design.md`.

### Tests and CI

- **The installer harness has two scenarios more:** `no-inet6`, a head and
  a login node whose kernel has no IPv6 address family, at the first boot
  and at the upgrade of a node whose nginx restarts in a loop; and
  `nginx-reload`, a reload of nginx that doesn't take effect. The
  container of `no-inet6` runs under the seccomp profile
  `tests/installer/no-inet6.json`, in place of Docker's default one: every
  socket of the IPv6 address family fails with `EAFNOSUPPORT`, as on a
  kernel booted with `ipv6.disable=1`. Every head and login run also checks
  that the installed `nginx.conf` is the release's, byte for byte, or, in
  `no-inet6`, the release's with its two IPv6 listen lines as comments, that
  the install logged which address families nginx listens on, and that the
  installer read nginx's worker processes before and after the reload, and
  that every SIGHUP that the stand-in for Prometheus got came through
  `docker exec prometheus kill -s HUP <pid>`. The set `pr` has 80 runs,
  and `full` 108.
- **The harness tests the files that a node downloads.** Without `--ref`,
  it leaves out what `.gitattributes` marks `export-ignore`, as
  `git archive`, and so the source archive of a release, does.
- **A registry that refuses a pull doesn't fail the installer jobs at once.**
  Amazon ECR Public refused the pulls of CI's runners for more than ten
  minutes, and the job "Installer in OS containers" failed three times in a
  row on `main` without a fault in the repository. Each operating system image
  of `tests/installer/images` now names a second registry that holds the same
  digest, and the harness pulls from it as soon as the first refuses. For
  that, Amazon Linux and Ubuntu are now the Docker official images, which
  Amazon ECR Public and Docker Hub hold under one digest. `tests/README.md`
  says what each job does when a registry refuses. No job was added, renamed
  or removed.
- **The harness scenario `apt-lock` doesn't depend on the runner's speed.**
  Its lock holder gave each lock back after a fixed time, so an
  `apt-get install` that reached the lock of dpkg late never waited: on
  GitHub's runners the scenario failed once, in 1 of the 108 runs of the
  full matrix, on an install that had done everything right. The holder
  now reads the install log: it gives the lock of the package lists back
  once the installer has logged that `apt-get update` met it, and the lock
  of dpkg 3 s after `apt-get install` has printed that it waits for it.
  The scenario came with v3.6. The installer's waits for the two locks are
  unchanged.
- **The head node stack smoke test has a fifth layout,** `pc-noinet6`, a
  ParallelCluster head node on a kernel without the IPv6 address family:
  every container of the stack runs under the same seccomp profile, and
  `nginx.conf` is rendered as the installer renders it there. The stack
  answers over IPv4, the installer's reload takes effect, and the stack
  listens on ports 80, 443 and 9100 of every IPv4 address and on
  `127.0.0.1:9090`, and on nothing else. **Check 18**, in the four layouts
  with the address family: nginx runs without the IPv6 listener of port
  443, as nginx of v3.5 does, and another process holds `[::]:443` in the
  stack's private network namespace. The installer's reload of the
  release's `nginx.conf` then fails with its error while nginx serves on,
  and takes effect once that process is gone. **Check 19**, in every
  layout: the installer's signal for a reload, `docker exec` of the
  Prometheus image's `kill` in its container, reaches Prometheus, which
  loads its configuration again in the same process. **Check 20**, in
  every layout: Grafana's frontend settings say `liveEnabled` false, so no
  page asks for the websocket that nginx doesn't forward. The test prints
  `== 99 checks, 0 failed`.
- **Made-up values in the tests and fixtures.** None of the values that
  they replace was a credential.
  - `cost/tests/test_config.py` used the ID of an AWS PCS cluster of a
    test run, deleted since (v3.0 to v3.6.1). It uses `pcs_abc123def4`, as
    the other tests do.
  - The ten Slurm fixtures that were captured on live clusters
    (`cost/tests/fixtures/slurm/`: `parallelcluster-3.16.3-*`,
    `pcs-slurm-*` and `sdiag-*`) held the names of the clusters and jobs
    of those test runs, deleted since, the Slurm IDs of the jobs and, in
    the AWS PCS nodes of Slurm 26.05.5, the Availability Zone ID of the
    subnet (v3.0 to v3.6.1; the `sdiag` files from v3.4). They hold made-up
    values of the same form: the clusters `mycluster` and `mypcs`, the
    jobs `job-a` and `job-b`. No test reads these fields, and the files
    are otherwise unchanged, byte for byte.
  - `cost/tests/test_iam_policy.py` names its cluster `mycluster`, as the
    other tests do. Each name that a case derives from it keeps its role:
    a cluster whose name starts with this one's still doesn't match its
    log groups and Grafana parameters.
  - **Who is affected.** Nobody who runs the stack: these files are not
    part of what a node installs. The tests test what they tested, and
    their number is unchanged by these edits.
- **A check that every identifier in the repository is made up or
  public.** `.github/ci/check-identifiers.py` reads every tracked text
  file and fails on each IPv4 or IPv6 address, `ip-a-b-c-d` or
  `ec2-a-b-c-d` host name, AWS resource ID, AWS PCS ID, 12-digit number,
  UUID, MAC address or Amazon Cognito user pool ID that
  `.github/ci/identifiers-allowed.txt` doesn't list. The list holds the
  made-up values and the public constants that the repository has, such
  as `10.0.0.10`, `2001:db8::10`, `i-0123456789abcdef0`, `123456789012`
  and `127.0.0.1`. A change that adds a made-up value adds it to the list,
  so that its reviewer sees it. The check can't tell a made-up name from a
  real one, and it doesn't look into images. The job "Dashboards and
  Markdown links" runs it as the step "Identifiers: made-up values only";
  no job was added, renamed or removed.
  - **Check**, in a clone of the repository at this release (the source
    archive has no `.github/` and no tests):

    ```bash
    python3 .github/ci/check-identifiers.py
    ```

    It prints one line that ends with
    `not in .github/ci/identifiers-allowed.txt: 0`, and exits 0.
    `python3 .github/ci/check-identifiers.py --list` prints every value
    that it finds, with its first place.
- **The screenshot tool replaces AWS PCS IDs and IPv6 addresses.**
  `test-clusters/screenshots.js` rewrites the identifiers of a page before
  each shot of the README's screenshots, and keeps no image of a page that
  still holds one. From v3.5 to v3.6.1 it didn't know the IDs of AWS PCS
  clusters and node groups, nor IPv6 addresses. It now replaces them with
  `pcs_ng00000001`, `2001:db8::10` and the values that follow. A time such
  as 12:34:56 and the loopback address `::1` stay.
  `cost/tests/test_screenshots_tool.py` (new) reads the tool's table of
  identifiers out of the script and checks what each kind finds and what
  stays.
  - **Check**, in a clone of the repository:

    ```bash
    python3 -B -m unittest discover -s cost/tests -t cost -p test_screenshots_tool.py
    ```

    It ends with `OK` after `Ran 3 tests`.
- **New unit tests:** `cost/tests/test_identifiers_check.py` (the check's
  shapes, its list and its exit status),
  `cost/tests/test_screenshots_tool.py`, and
  `cost/tests/test_harness_images.py` (the two registries of each operating
  system image of the harness, and a pull that the first one refuses).
- `cost/tests/test_release_docs.py` holds the new sections to the code:
  the ports and tools of Requirements, the MIME document of the user data,
  the settings that Upgrading says an upgrade keeps, every unit, program,
  file and group that the installer creates against the Uninstalling
  commands, the installer's messages that Troubleshooting quotes, each row
  of the table of operating systems against the installer and the
  validation matrix, the SSH tunnel's port against Grafana's root URL, and
  `RELEASING.md`'s checks against the CI jobs. `ArchiveTest` holds the
  archive's file list, read from `.gitattributes`, to every file that the
  node-side code reads and every path that the docs name on a node. It
  also holds the command that deletes what an upgrade leaves to the files
  that v3.6.1's archive had and this one's lacks, where git has that tag.

### Upgrade notes

- **An install fails where nginx keeps its configuration of before after
  the reload,** with the error of Fixed, where earlier releases ended with
  `Done.`. nginx keeps serving meanwhile. Stop the process that holds the
  port, which the lines above the error list, and run the installer again.
- **On a kernel without the IPv6 address family, nginx listens on ports 80
  and 443 over IPv4 only.** The node's
  `/opt/aws-parallelcluster-monitoring/nginx/conf.d/nginx.conf` then has
  its two IPv6 listen lines as comments, each ending with
  `# no IPv6 address family on this node (nginx_ipv6_listeners)`. Every
  other node gets the release's file, as before.
- **The installer stops when `nginx.conf` lacks one of its two IPv6 listen
  lines,** with
  `[monitoring-install][ERROR] /opt/aws-parallelcluster-monitoring/nginx/conf.d/nginx.conf has no line 'listen [::]:80 default_server;' or 'listen [::]:443 ssl;', in either form: it is not the nginx.conf of this release`,
  where earlier releases started nginx with the file as it was. That
  happens only to a re-run of
  `sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh` on a
  node where the file was edited by hand, for example to remove those
  lines: the upgrade command puts the release's file in place first.
- **An nginx container that restarts in a loop is made again,** and gets a
  new container ID. No other container is made again for this.
- **Every install logs which address families nginx listens on,** and the
  installer reads the processes of the nginx container (`docker top`) at
  every reload.
- **The installer sends Prometheus's reload signal from inside its
  container,** at every run on a head or login node: it runs
  `docker exec prometheus kill -s HUP <pid>`, as it reloads nginx with a
  `docker exec`, where the installers of v3.4.2 to v3.6.1 sent the signal
  from their own shell. The image's `kill` runs in the container, as the
  image's user. When Docker can't run it, the install fails with a new
  line,
  `[monitoring-install][ERROR] Could not send SIGHUP to Prometheus (pid <pid>): 'docker exec prometheus kill -s HUP <pid>' failed, with the message above`
  (Fixed). The README's command for
  [reloading Prometheus by hand](README.md#reloading-prometheus-by-hand)
  changed the same way. The command that the notes of v3.4.3 print, which a
  script of yours may hold, still sends the signal from its own shell, and
  works only where nothing confines that shell.
- **The made-up values of the tests, the fixtures and one example of the
  docs, the identifier check, the screenshot tool and the seven images
  that left `docs/` change nothing on a cluster:** no node runs or shows
  any of them. A node's download no longer has the seven images.
- **Grafana Live is off.** Grafana's pages no longer open a websocket, and
  a dashboard or a panel that streams data through Grafana Live, which
  none of the stack's does, gets no data. The upgrade recreates the
  `grafana` container for it, once: Grafana's database and its users stay,
  in the volume `grafana-data`.
- **The IAM policies of `iam/` allow two reads more:**
  `ec2:DescribeAvailabilityZones` on head and login nodes, and
  `oam:ListSinks` on ParallelCluster head nodes (Fixed). A cluster's role
  keeps the policy it has until you update it, with the commands of that
  entry. Until then AWS goes on refusing the two calls, and nothing else
  changes.
- **The example cluster configuration names no SSH range for you:**
  `parallelcluster-setup/pcluster.yaml` has `AllowedIps: <your-address-range>`,
  and pcluster refuses it until you put a range there (Fixed). A cluster
  that exists keeps what its head node admits until you update it.
- **Contributors:** a pull request that adds an address, an ID or a
  12-digit number fails the check "Dashboards and Markdown links" until
  `.github/ci/identifiers-allowed.txt` lists the value. Use the made-up
  values that the list holds where one fits.
- **New clusters:** use the snippets of this release's README, which name
  `vNEXT` in both the Script URL and Args, or `latest` to follow the
  newest release.
- **Running clusters:** run the upgrade under Fixed on the ParallelCluster
  head node or the AWS PCS login node. Compute nodes keep working on the
  release that their queue or node group names, and show in the version
  alert (next note).
- **The version alert lists the compute nodes on another release.** A day
  after the upgrade of the head or login node, `MonitoringVersionSkew`
  lists the compute nodes that report another version
  ([Installed versions](README.md#installed-versions)). The alert came with
  v3.6, and this release doesn't change it. To clear it, move the compute
  nodes to this release: change the version that their queue or node group
  names, as step 2 of the README's [Upgrading](README.md#upgrading) says,
  or, for a queue in the offline boot mode, whose nodes report the version
  that their AMI holds, follow the steps under Upgrades in
  [docs/custom-ami.md](docs/custom-ami.md#upgrades), which start with a new
  AMI. A node that runs keeps its release, and its place in the alert,
  until it is replaced or installs this release. For a compute node on
  v3.6.1, the move changes the version that it reports and the archive that
  it downloads, and nothing that it runs: `post-install.sh`,
  `compose/compute.yml`, `compose/compute.gpu.yml`, `custom-metrics/`,
  `dcgm/`, `systemd/`, `installer/os/` and `installer/platform/` are
  v3.6.1's, byte for byte, and the changes of `installer/install.sh` and
  `installer/common.sh` are in the steps of head and login nodes.
- **Each node downloads less.** The archive of this release holds the files
  that a node uses and the docs: about 0.5 MB, where v3.6.1's held 6.9 MB. It
  no longer has `tests/`, `cost/tests/`, `prometheus/tests/`,
  `test-clusters/`, `.github/`, `docs/screenshots/`, the seven images of
  2020 in `docs/` and `parallelcluster-setup/pcluster-template.config`
  (Changed). A node that installs this release first has none of them in
  `/opt/aws-parallelcluster-monitoring`.
- **An upgrade leaves the earlier release's copies of them.**
  `post-install.sh` unpacks the new archive over the installed tree and
  deletes nothing, so a node that is upgraded keeps the copies that the
  release before put there. Nothing of the stack reads them: no command of
  the README or of any release's notes names them on a node, and
  Prometheus, whose container mounts `prometheus/` with the old
  `prometheus/tests/` in it, reads only its configuration and its `rules/`
  directory. They can stay. To delete them, on the head, login or compute
  node, as its default user:

  ```bash
  cd /opt/aws-parallelcluster-monitoring &&
      sudo rm -rf .github cost/tests docs/screenshots prometheus/tests test-clusters tests \
          docs/Costs.png docs/HeadNode.png docs/List.png docs/Login1.png docs/Login2.png docs/Logs.png docs/ParallelCluster.png \
          parallelcluster-setup/pcluster-template.config
  ```

  The README's [Upgrading](README.md#upgrading) section prints the same
  command.
- **`build-ami.sh` sets the build instance's type** in the configuration
  that it generates, from `--arch` or `--instance-type`. For an x86_64 AMI
  that is the template's type, as before.

### Validation

This release was validated live on 2026-12-30 in us-east-1, with
ParallelCluster 3.16.4 and Slurm 25.11.9, and on AWS PCS, on ten clusters.
Every ParallelCluster cluster had `Imds.Secured: true`. The head and login
nodes were c6i.large, and c7g.large on arm64:

- ParallelCluster 3.16.4, Amazon Linux 2023, x86_64, native Slurm metrics,
  CloudWatch logs on, a static c6i.large compute node: created with v3.6.1
  and upgraded in place;
- ParallelCluster 3.16.4, Amazon Linux 2023, x86_64, the same configuration
  with a static c6i.large compute node and a static g4dn.xlarge GPU node
  with a Tesla T4: created with this release from the README's quickstart;
- ParallelCluster 3.16.4, Amazon Linux 2023, arm64: a c7g.large head node
  from ParallelCluster's image and a static c7g.large compute node from an
  AMI that `build-ami.sh --arch arm64` built: created with this release;
- ParallelCluster 3.16.4, Amazon Linux 2023, a head node from an AMI whose
  kernel boots with `ipv6.disable=1`, no compute node: created with this
  release. A cluster from the same AMI with v3.6.1 failed at its creation,
  twice;
- ParallelCluster 3.16.4, Amazon Linux 2023, no compute node: created with
  v3.6.1, rebooted with `ipv6.disable=1` and upgraded there, and run again
  with IPv6 back and with IPv6 switched off by a setting;
- ParallelCluster 3.16.4, Ubuntu 22.04 with the Slurm exporter and Ubuntu
  24.04 with native Slurm metrics and CloudWatch logs off, each with a
  static c6i.large compute node: created with v3.6.1, and the head nodes
  upgraded;
- ParallelCluster 3.16.4, RHEL 9.9 with SELinux set to enforcing, native
  Slurm metrics, no compute node: created with v3.6.1 and upgraded;
- AWS PCS, Slurm 26.05, IPv6 networking, the AWS PCS sample AMI for Amazon
  Linux 2023: a c6i.large login node from a launch template, created with
  v3.6.1 and upgraded in place; a c6i.xlarge compute node from a launch
  template with this release's user data; and a login node group in
  standard configuration, whose login node installed this release from the
  README's node lifecycle action.

The commands of these notes, and the commands that this release adds to the
README and the docs or changes there, ran as printed, by the cluster's
default user on the nodes and from a workstation for the AWS CLI,
`pcluster` and git commands, with the branch under test in place of vNEXT
and the placeholders replaced. On the nodes they ran through AWS Systems
Manager Run Command, and in a Session Manager session or over SSH from the
cluster's compute node where a check below says so. The Verify and Check
commands of v3.4.2 to v3.6.1 that the list below names ran the same way.
The test fixtures were jobs that slept, so that the dashboards had data; a
process that held `[::1]:443` on two test head nodes, and accepted nothing,
for the reload of nginx that can't take effect; a kernel argument and a
setting that took IPv6 away; Amazon RES discovery turned on, on one head
node, with no desktop; and SELinux set to enforcing on the RHEL node, whose
ParallelCluster image has it disabled. These checks passed:

- **A kernel without the IPv6 address family.** On the head node from the
  AMI whose kernel boots with `ipv6.disable=1`, the cluster's creation with
  this release completed. The install logged the line of a kernel without
  the family, with no warning and no error, and nginx held `0.0.0.0:80` and
  `0.0.0.0:443` and no other socket on these ports. The web entry answered
  over IPv4 on the node, at the node's address and through SSM port
  forwarding, the 14 dashboards rendered, a re-run of the installer
  reloaded nginx with the same file and made no container again, and after
  a reboot nginx started by itself and answered 12 seconds after the boot.
  With v3.6.1 on the same AMI, the creation failed twice. The second time
  the head node was kept: its install log ended with the error line that
  Fixed quotes, and its nginx container restarted in a loop. On the head
  node of v3.6.1 that was rebooted with the kernel argument, the nginx
  container restarted 12 times in three minutes. The upgrade command then
  ended with `Done.` and the line of a container that is made again, the
  landing page answered 0.12 seconds after the new container started, and
  only the `nginx` and `grafana` containers were new. On both nodes the
  Check printed two sockets and the line.
- **Every other node listens as before.** On the head and login nodes whose
  kernel has the address family, on Amazon Linux 2023, x86_64 and arm64, on
  Ubuntu 22.04 and 24.04, on RHEL 9.9 and on AWS PCS, the installed
  `nginx.conf` was the release's, byte for byte, and nginx held the four
  sockets. With IPv6 switched off by `net.ipv6.conf.all.disable_ipv6=1`,
  the install logged both families and nginx kept the four sockets. Back on
  a kernel with the family, a re-run gave the file its two lines back. The
  stack's listening sockets were those of v3.6.1: nginx on ports 80 and
  443, node_exporter on port 9100, and Prometheus, cloudwatch-exporter and
  the Slurm exporter on 127.0.0.1 only. Where a node was upgraded without a
  reboot in between, on Amazon Linux 2023, Ubuntu and RHEL and on the AWS
  PCS login node, its listening sockets were the same list before and after
  the upgrade. From the compute node of each Ubuntu cluster, ports 80, 443
  and 9100 of the head node took a connection and ports 9090, 9091, 9092,
  9106 and 9400 refused it; on Ubuntu 24.04, where both were compared, the
  open ports and the web entry's answers to that client were the same
  before and after the upgrade. On AWS PCS with IPv6 networking, the web
  entry answered the compute node over IPv6 as over IPv4, with the same 30
  answers before and after the upgrade and on a login node that installed
  this release first.
- **A reload of nginx that doesn't take effect.** On a head node whose
  nginx ran without the IPv6 listener of port 443, while the test process
  held `[::1]:443`, v3.6.1's installer ended with `Done.` and `nginx
  reloaded its configuration and certificate`, although nginx had logged
  `bind() to [::]:443 failed (98: Address in use)` and `still could not
  bind()` and kept its worker processes. In the same state, this release's
  installer ended with exit status 1 and without `Done.`: it printed
  nginx's log since the reload, the listeners with the test process among
  them, and the error of Fixed, while nginx answered every probe with the
  same processes. Run through the upgrade command, the error was in the
  install log, where the Check and the README's commands of Troubleshooting
  printed it, and the Check of the reload of Prometheus printed `0`. With
  the test process gone, the same command ran to its end, and nginx had new
  worker processes and its four sockets. The RHEL 9.9 head node showed the
  same through the upgrade from v3.6.1: the README's command for the
  installed release then printed this release's heading while the node
  still reported v3.6.1, as Upgrading says. Where the reload took effect
  and nginx's processes were read, on the upgraded ParallelCluster head
  node, on the AWS PCS login node and on the node without the address
  family, nginx had new worker processes under the same master process.
- **The reload of Prometheus on Ubuntu.** On the head nodes with Ubuntu
  22.04 and 24.04, v3.6.1's upgrade command, started by Run Command, ended
  with the two lines of Fixed and exit status 1: the kernel logged
  AppArmor's denial of the signal, and Prometheus's last reload time didn't
  move. On Ubuntu 24.04 the same command ended the same way in an
  interactive Session Manager shell, whose AppArmor label was the SSM
  agent's. On Ubuntu 22.04 the reload command that the README printed up to
  v3.6.1, started by Run Command, ended with `sh: 3: kill: Permission
  denied` and exit status 1. This release's upgrade command ran to its end
  through Run Command on Ubuntu 22.04 and in an interactive Session Manager
  shell on Ubuntu 24.04: the Check printed `1`, only the `grafana`
  container was new, Prometheus had the same process and a later reload
  time, and the kernel logged no new denial. Over SSH on Ubuntu 22.04 it
  ran to its end again, and made no container again. On both head nodes,
  the re-run of the installer and the README's reload command then worked
  in four ways each: through Run Command, in an interactive Session Manager
  shell, as a Session Manager command without a terminal, and over SSH from
  the compute node, where the shell's label was `unconfined`. After a
  reboot, the five containers ran. The way round of v3.6.1's Known issues,
  started by Run Command on the Ubuntu 24.04 head node of v3.6.1, ran to
  its end and left no unit behind. On the RHEL 9.9 head node with SELinux
  enforcing, the upgrade through Run Command, and the reload command
  through Run Command and in an interactive Session Manager shell, did the
  same, and the kernel logged no denial of a signal. On Amazon Linux 2023,
  the upgrade ran through Run Command on ParallelCluster and on AWS PCS,
  and the reload command through Run Command on AWS PCS and over SSH on
  ParallelCluster. With the `prometheus` container stopped, the reload
  command signaled nothing, printed its line and exited with status 1.
- **The upgrade from v3.6.1.** On the ParallelCluster head node and on the
  AWS PCS login node, the upgrade command ended without an error within
  half a minute and recreated the `grafana` container, once: the four other
  containers kept their IDs and start times, nginx had new worker processes
  under the same master, and Prometheus reloaded in the same process. On
  ParallelCluster the install's trace had the two `docker exec` commands of
  the reloads, and no `docker kill` and no restart. Probed about four times
  a second, the landing page and Prometheus answered every probe, and
  Grafana's health endpoint was away for at most 3.7 and 3.9 seconds. Every
  dashboard that Grafana lists, 14 on ParallelCluster and 13 on AWS PCS,
  was opened in a browser through nginx, signed in as admin, before and
  after the upgrade: none had an error badge. On ParallelCluster the 367
  queries of their panels returned the same series before and after, but
  for three that hold the head node's version. An hour after the upgrade,
  past a change of the node's role key, the ParallelCluster head node's
  containers had the same start times and no restart, and the credentials
  files their owner, group and mode.
- **What an upgrade leaves.** The upgraded head and login nodes held this
  release's files, and v3.6.1's 163 files that the archive no longer has,
  8.6 MB. The command of Upgrade notes deleted them and printed nothing, on
  Amazon Linux 2023, on Ubuntu 22.04 and on AWS PCS, and the tree was then
  that of a first install, with each of the 13 paths that the docs name on
  a node.
- **A first install from the smaller archive.** Nine nodes installed this
  release at their first boot: the head nodes of the quickstart's cluster,
  of the arm64 cluster and of the kernel without the address family, a CPU
  and a GPU compute node, the arm64 compute node, the AWS PCS compute node
  and two AWS PCS login nodes in standard configuration. Each install ended
  with `Done.`, and each node held the archive's files, with those that the
  installer renders, and none that left the archive, but the arm64 compute
  node, whose AMI held v3.6.1's. The archive that GitHub served for the
  branch under test held the 97 files of `git archive`, in 0.52 MB.
- **The two reads.** On the ParallelCluster head node of v3.6.1 with its
  policy, CloudTrail's event history had 3 refused
  `ec2:DescribeAvailabilityZones` calls in every minute for 16 minutes,
  then 5 in each of three minutes with Amazon RES discovery on, and one
  refused `oam:ListSinks` call at the load of Cluster Logs. The AWS PCS
  login node of v3.6.1 had 2 refused calls a minute for 18 minutes. The
  Check printed `implicitDeny` twice for both roles. After the commands for
  existing clusters, each policy's new version was the default, and the
  Check printed `allowed` twice for the head node's role, and `allowed` and
  `implicitDeny` for the login node's. AWS went on refusing the EC2 call
  for three to five minutes after the update, and then answered it: on one
  of the nodes nothing else was done meanwhile. The validation counted the
  calls of three nodes whose role had this release's policy from their
  first boot. On the head node of the quickstart's cluster and on an AWS
  PCS login node, Prometheus made one call per discovery within two seconds
  of its start, 3 on the head node and 2 on the login node, and none
  afterwards: for half an hour on each, across the installer's own reload
  and a reload by hand, while the discoveries refreshed once a minute. On
  the arm64 head node, its 3 calls came within one second, and none in the
  19 minutes that followed; its record has no start time of Prometheus.
  Grafana made 3 to 5 `oam:ListSinks` calls within one second at the first
  load of Cluster Logs after its start: 5 on the upgraded head node, on the
  head node of the quickstart's cluster and on the arm64 head node, and 3
  on the head node that went back to v3.6.1. It made none at a later load,
  on the two nodes where the dashboard was loaded again. No login node's
  role made that call. From the moment AWS answered the EC2 call, no call
  of the stack's components was refused in the role session of the upgraded
  head node, for 26 minutes, nor in those of the AWS PCS login nodes: the
  only calls with an error code read a parameter that doesn't exist.
- **Grafana Live.** On v3.6.1, right after every dashboard had been opened,
  the Check counted 49 requests for the websocket on the ParallelCluster
  head node and 44 on the AWS PCS login node. After the upgrade, and on two
  head nodes and a login node that installed this release first, it printed
  `0` and `0` after the same pages were opened: on Amazon Linux 2023,
  x86_64 and arm64, on Ubuntu 22.04 and 24.04, on RHEL 9.9 and on AWS PCS.
- **The head node's SSH range.** `pcluster create-cluster --dryrun true`
  refused the example configuration with its placeholder, with
  `'<your-address-range>' is neither a valid CIDR nor a valid prefix-list`,
  and accepted it with a range. On the cluster created from the quickstart,
  whose configuration named its VPC's range, the notes' command printed
  that range, the security group's other rule admitted the cluster's
  compute nodes, and no rule admitted every address. `pcluster
  update-cluster` with a narrower range completed in 4 minutes 22 seconds,
  with the compute fleet and its jobs running, and the command then printed
  the new range.
- **The README's new sections.** The quickstart's create, status and
  install-check commands created the cluster and printed what the section
  says. Through the SSH tunnel of Access Grafana, opened as the default
  user on a compute node that stood for a user's machine, the landing page,
  Grafana's sign-in page and the admin's sign-in answered 200, Grafana's
  API 401 without a sign-in and Prometheus 200, on ParallelCluster and on
  AWS PCS: the forward listened on the loopback addresses only, and no
  security group rule was added for it. The sequence of Troubleshooting for
  a creation that fails ran with the cluster of v3.6.1 on the kernel
  without the address family: the status command printed `"CREATE_FAILED"`,
  a second create command was refused, the delete command removed the
  cluster, and after a creation with `--rollback-on-failure false` the head
  node stayed, with the error at the end of its install log. A run of
  `post-install.sh` that ended at its download left the install log of the
  run before, byte for byte. The commands of Uninstalling removed the stack
  from a head node, a CPU and a GPU compute node of ParallelCluster and
  from two AWS PCS login nodes. Docker went on running on each of them,
  Slurm on ParallelCluster and on the AWS PCS login node from a launch
  template, and the jobs on ParallelCluster. Its commands for the account
  deleted the policies and the password parameters, and IAM refused to
  delete a policy that a role still had. Going back to v3.6.1 worked in the
  three ways of Upgrading: with v3.6.1's command on the ParallelCluster
  head node and on the AWS PCS login node from a launch template, and
  through the node group's lifecycle action for the login node in standard
  configuration, where the command on the node had stopped with `Cannot
  detect platform`.
- **arm64.** `build-ami.sh --type cpu --os alinux2023 --arch arm64`, with
  an image ID of its own, printed `build instance type: c7g.xlarge` and
  built an AMI in 30 minutes, and ParallelCluster refused a second build
  with the same image ID. The build baked v3.6.1, the latest release then.
  The compute node from that AMI installed this release at its boot without
  a package-manager call or an image pull, 188 seconds after its launch,
  where an x86_64 node from ParallelCluster's image took 220 seconds with
  v3.6.1, one node each. On the arm64 head node, the five containers ran
  their pinned images as `linux/arm64`, the five targets of native Slurm
  metrics were up, the 14 dashboards rendered, the cost collector priced
  both c7g.large nodes, and this release's Checks and the Verify commands
  of v3.6 and v3.6.1 printed what they print on x86_64.
- **Compute nodes and the version alert.** The compute nodes of the
  upgraded ParallelCluster clusters stayed on v3.6.1 and kept reporting.
  After the upgrade of the ParallelCluster head node, the versions query
  printed the head node on this release and the compute node on v3.6.1, and
  `MonitoringVersionSkew` was pending for that compute node. On the cluster
  created with this release, the alert had no series.
- **The checks of earlier releases.** On the upgraded ParallelCluster head
  node, on the head node created with this release and on the upgraded AWS
  PCS login node, the Verify commands of v3.4.2, v3.4.4, v3.4.5, v3.5, v3.6
  and v3.6.1 printed what their notes describe, and so did v3.4.5's check
  of the installed release and v3.6's query of the versions; on
  ParallelCluster also v3.4.3's two checks, v3.4.4's check of Amazon RES
  discovery and v3.6's checks of the proxy and of Prometheus's memory, on
  the GPU node the GPU checks of v3.5 and v3.6, and on AWS PCS v3.6's check
  of the metadata service. On the head nodes with Ubuntu and RHEL, v3.6.1's
  Verify command and v3.6's check of HTTPS over IPv6 printed what they
  print on Amazon Linux 2023.
- **Tests.** On the build that the nodes installed, the installer harness
  passed its 108 runs and the head node stack smoke test its 99 checks, on
  a workstation and, the harness at its second attempt, on GitHub's
  runners. There a registry refused one pull of an operating system image,
  and the job took the image from its second registry and passed.

Validation found no defect in the stack. Where these notes had worded a
statement from the source or as expected, they now give what it measured:
how often the two reads are made once the policy allows them, the minutes
for which AWS still refuses the call after the policy's update, the refused
calls of an AWS PCS login node and with Amazon RES discovery, the message
of the earlier reload command on Ubuntu, and the interactive Session
Manager shell, in which the error of the earlier releases was seen too. The
first attempt of the harness on GitHub's runners failed in 1 of its 108
runs, on an install that had done everything right: its `apt-get install`
reached the lock of dpkg after the test had given it back, so it didn't
wait. That scenario no longer depends on the runner's speed (Tests and CI).
No node runs it.

Not validated live: a kernel without the IPv6 address family on Ubuntu,
RHEL, Rocky Linux and Amazon Linux 2, on arm64 and on an AWS PCS login
node, which the installer harness covers for Amazon Linux 2023 and Amazon
Linux 2, and the installer's warning when it can't tell whether the kernel
has the family; a reload of nginx that doesn't take effect on Ubuntu and on
AWS PCS; on Ubuntu, this release's upgrade command as a Session Manager
command without a terminal, the error of the earlier releases in such a
command, the command of the Cognito guide, compute and GPU nodes on this
release, and a login node of AWS PCS; on RHEL, compute nodes on this
release, SSH, and an image that ships SELinux enforcing; Rocky Linux; the
installer's error when `docker exec` can't send Prometheus's signal, which
the unit tests cover; Grafana's `oam:ListSinks` call after an update of the
policy alone, because the upgrade had recreated Grafana before Cluster Logs
was loaded again; the two reads with Amazon RES discovery on AWS PCS; the
check of the SSH range on a cluster without `AllowedIps`, which prints
`0.0.0.0/0` by ParallelCluster's source: every cluster of the validation
named a range; a cluster with an EC2 key pair; the SSH tunnel from a
machine outside the VPC and with a browser; as printed, the README's
commands for SSM port forwarding, for the compute nodes' policy and, on AWS
PCS, for the Slurm settings and the login node's policy, which this release
doesn't change: the validation's own scripts made the same calls, with
their own ports and names; the 24 hours after which `MonitoringVersionSkew`
fires; the steps of Uninstalling on an Amazon RES desktop, on a GPU node of
AWS PCS, behind a proxy, with `--imds-root-only` and with the Pushgateway
on, and its step for the cluster's configuration; an arm64 GPU node, whose
AMI build passed ParallelCluster's dry run only, arm64 on AWS PCS and on
other operating systems than Amazon Linux 2023, `--instance-type`, and an
x86_64 AMI built with this release's `build-ami.sh`, whose two
configurations passed the dry run; the source archive of a release's tag,
which is checked when the release is published; the switch back to the
Slurm exporter, whose corrected sentence rests on a measurement of v3.4.3;
a real Amazon RES environment and Amazon RES discovery with desktops; FSx
and EFS file systems, so the Storage dashboard had no data, and
cloudwatch-exporter's `cloudwatch:GetMetricStatistics` call; GPUs other
than the Tesla T4; a cluster behind a proxy; Amazon Cognito sign-in and the
load balancer of `docs/public-access.md`; a node that is reachable from
outside its VPC; ParallelCluster 3.14, 3.15 and 3.16.3, Amazon Linux 2 and
a ParallelCluster login node pool with this release; and upgrades from
releases before v3.6.1 in one step.

## v3.6.1 — 2026-12-30

A security release: Grafana 13.3.4, which fixes eight CVEs that Grafana
published on 2026-12-22. Two of them affect a default install:
CVE-2026-142621 (critical), with which a signed-in user could crash
Grafana or run code as the Grafana process, and CVE-2026-130389 (high), a
link that runs a script in the browser of a signed-in admin who opens it.
With Cognito sign-in, the first is within reach of every user of the user
pool. Five need a feature, a role, a repository or a directory that this
project doesn't set up, and no public source describes the eighth.
Upgrade every ParallelCluster head node and AWS PCS login node: from
v3.6, the upgrade recreates the Grafana container and no other. Compute
nodes run no Grafana and need nothing. A node that can't be upgraded at
once can turn SQL expressions off, which prevents CVE-2026-142621, as its
advisory says (see Security). Read the Upgrade notes for clusters whose
queues or node groups name an earlier release, and Known issues before
you upgrade an Ubuntu head node through AWS Systems Manager.

### Security

- **Upgrade.** Run this release's installer on each ParallelCluster head
  node and AWS PCS login node:

  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.1/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" v3.6.1
  ```

  From v3.6, it recreates the `grafana` container, once, and no other. On
  an Ubuntu head node, a run that AWS Systems Manager starts ends with an
  error: see Known issues. Grafana doesn't answer while the new container
  starts, and `/grafana/` returns 502 meanwhile: in the validation, on
  c6i.large nodes, for at most 19.0 seconds on a ParallelCluster head
  node with Amazon Linux 2023, 38.2 seconds on an AWS PCS login node
  with Amazon Linux 2023, and 72.1 seconds on a head node with Ubuntu
  22.04. The landing page and Prometheus answer throughout. From an
  earlier release, the Upgrade notes of the releases in between apply
  too. `latest` resolves to v3.6.1 once it is released.
- **Verify**, after the upgrade, on the head or login node:

  ```bash
  sudo docker ps --no-trunc --format '{{.Names}} {{.Image}}' | grep '^grafana '
  curl -sk --noproxy '*' https://127.0.0.1/grafana/api/health | grep '"version"'
  sudo grep -E '^\[monitoring-install\] (Removed|Kept) image ' /var/log/parallelcluster-monitoring-install.log
  ```

  1. The first command prints
     `grafana grafana/grafana:13.3.4@sha256:c6919b5b2ffb5faddc76c9080460a7048ae24b88978458248756841e510121b5`.
     v3.6 prints
     `grafana grafana/grafana:13.3.3@sha256:0446304a3080a17bd1a795e37471547791d04ca3a72f40279013202e04a61e64`.
  2. The second prints `"version": "13.3.4",`: the version that the
     running Grafana reports. While Grafana starts, it prints nothing: run
     it again once `/grafana/` answers.
  3. After the upgrade from v3.6, the third prints
     `[monitoring-install] Removed image grafana/grafana:13.3.3@sha256:0446304a3080a17bd1a795e37471547791d04ca3a72f40279013202e04a61e64, which this release no longer runs`.
     After a new install, it prints nothing.
- **The eight CVEs.** Grafana's release notes of 13.3.4
  (<https://github.com/grafana/grafana/releases/tag/v13.3.4>) list their
  fixes, as those of 13.2.9, 13.1.13 and 13.0.16 do. Each entry below says
  what the CVE is, from Grafana's advisory; whether this stack is
  affected in a default install, with Cognito sign-in
  ([cognito/README.md](cognito/README.md)) and behind the load balancer
  of [docs/public-access.md](docs/public-access.md), and why; and which
  releases of this project install an affected Grafana.
  - v2.0 to v2.8 install Grafana 11.2.2, v2.9 to v2.11 13.0.2, v2.12 to
    v3.4.4 13.3.2, and v3.4.5 to v3.6 13.3.3. Up to v0.9 the stack ran
    `grafana/grafana` without a version, the image that `latest` named
    when the node pulled it: the history of this repository can't tell
    which Grafana such a node runs.
  - The CVE records list minor versions as affected, such as 13.3.0, and
    Grafana fixed each of the eight in 13.3.4 and in 13.0.16. These notes
    read a listed 13.3.0 as the releases of 13.3 before the fix, 13.3.0
    to 13.3.3, and a listed 13.0.0 as 13.0.0 to 13.0.15. Where a record
    gives a range, such as 9.0.0 to 11.6.16, the range decides.
  - What an entry says Grafana reports was read from Grafana 13.3.3 and
    13.3.4, started with the settings of `compose/head.yml`, and again
    from the running Grafana of the validation's nodes, on v3.6 and on
    this release (see Validation).
- **CVE-2026-110329, medium (4.6): a plugin could escape the Plugin
  Frontend Sandbox.**
  - **What it is.** A plugin that runs in Grafana's Plugin Frontend
    Sandbox could leave it and run JavaScript "with the privileges of the
    current user's session". The advisory adds: "The Plugin Frontend
    Sandbox is an opt-in public-preview hardening feature; it must be
    explicitly enabled for a plugin".
  - **This stack.** Not affected in a default install, with Cognito
    sign-in or behind the load balancer of `docs/public-access.md`: no
    release of this project turns the sandbox on for a plugin. Grafana
    13.3.3 reports `security.enable_frontend_sandbox_for_plugins` as
    empty, and 13.3.4 removes the sandbox (see the last entry of this
    list).
  - **Affected releases.** The record lists 11.5.0, 12.0.0, 13.0.0 and
    13.3.0. v2.9 to v3.6 install a listed version, 13.0.2, 13.3.2 or
    13.3.3, and none of them turns the sandbox on. v2.0 to v2.8 install
    11.2.2, which the record doesn't list.
  - **Sources.** Grafana's advisory,
    <https://grafana.com/security/security-advisories/cve-2026-110329>;
    GitHub's, <https://github.com/advisories/GHSA-45pj-gpcj-x6qv>; the CVE
    record, <https://www.cve.org/CVERecord?id=CVE-2026-110329>.
- **CVE-2026-111023, medium (5.4): an Organization Admin could reach a
  directory next to a permitted provisioning path.**
  - **What it is.** In Grafana's file provisioning feature, a user with
    the Organization Admin role could create a local repository on a
    directory outside `permitted_provisioning_paths` whose name begins
    with a permitted path, "for example /data/provisioning-other when
    /data/provisioning is permitted", and then list, read, create, change
    and delete Grafana resource files in it.
  - **This stack.** Not affected in a default install, with Cognito
    sign-in or behind the load balancer of `docs/public-access.md`. The
    only user with the Organization Admin role is `admin`, and Cognito
    users are Viewers. And no directory exists that the flaw reaches:
    Grafana 13.3.3 reports its default permitted paths,
    `devenv/dev-dashboards` and `conf/provisioning`, which are relative
    to the directory that Grafana runs in, `/usr/share/grafana` in its
    image. There, `conf/provisioning` is the one directory whose name
    begins with one of them.
  - **Affected releases.** v2.9 to v3.6: the record lists 13.0.0, 13.1.0,
    13.2.0 and 13.3.0. v2.0 to v2.8 install 11.2.2, which it doesn't list.
  - **Sources.** Grafana's advisory,
    <https://grafana.com/security/security-advisories/cve-2026-111023>;
    GitHub's, <https://github.com/advisories/GHSA-2pj3-h4cg-px45>; the CVE
    record, <https://www.cve.org/CVERecord?id=CVE-2026-111023>.
- **CVE-2026-119063, medium (4.3): Git Sync let any signed-in user learn
  whether paths exist on the Grafana server.**
  - **What it is.** In Grafana's Git Sync provisioning feature, "any
    signed-in user, including a Viewer, could learn whether paths exist
    on the Grafana host through the file move endpoint of a local
    repository created by an Org Admin".
  - **This stack.** Not affected in a default install, with Cognito
    sign-in or behind the load balancer of `docs/public-access.md`, while
    no admin creates a Git Sync repository: no release of this project
    creates one, and Grafana 13.3.3 lists none. With such a repository,
    every user who can sign in could use the flaw: with Cognito, every
    user of the user pool.
  - **Affected releases.** v2.9 to v3.6: the record lists 13.0.0, 13.1.0,
    13.2.0 and 13.3.0. v2.0 to v2.8 install 11.2.2, which it doesn't list.
  - **Sources.** Grafana's advisory,
    <https://grafana.com/security/security-advisories/cve-2026-119063>;
    GitHub's, <https://github.com/advisories/GHSA-52rg-vrgj-r6f8>; the CVE
    record, <https://www.cve.org/CVERecord?id=CVE-2026-119063>.
- **CVE-2026-121466, severity not published.** No public source describes
  it. Grafana's release notes of 13.3.4 list "Security: Fix
  CVE-2026-121466", as those of 13.4.1, 13.2.9, 13.1.13, 13.0.16 and
  12.4.18 do. On 2026-12-30, Grafana's list of security advisories had no
  entry for it and the address of its advisory answered 404, the CVE List
  had no record of it, and the GitHub Advisory Database no advisory. The
  CHANGELOG.md of Grafana's repository at the tag v13.3.4 lists the other
  seven and not this one. So these notes can't say what it is, whether
  this stack is affected, or which releases install an affected Grafana.
  The upgrade brings Grafana's fix all the same.
- **CVE-2026-130388, high (7.1): an Editor could make themselves Admin of
  a dashboard.**
  - **What it is.** "A user with the Editor role who can edit a dashboard
    can move it into a folder they administer, gain Admin on it and grant
    themselves lasting permission to manage it, even after moving it
    back".
  - **This stack.** Not affected in a default install, whose only user is
    the admin, nor with Cognito sign-in, whose users are Viewers from
    their first sign-in (Grafana 13.3.3 reports
    `users.auto_assign_org_role` as `Viewer`), nor behind the load
    balancer of `docs/public-access.md`, unless an admin gives a user the
    Editor role.
  - **Affected releases.** v2.0 to v3.6: the record gives the range 9.0.0
    to 11.6.16, which holds 11.2.2, and lists 12.0.0, 12.3.0, 12.4.0,
    13.0.0, 13.1.0, 13.2.0 and 13.3.0.
  - **Sources.** Grafana's advisory,
    <https://grafana.com/security/security-advisories/cve-2026-130388>;
    GitHub's, <https://github.com/advisories/GHSA-wp7m-p368-443c>; the CVE
    record, <https://www.cve.org/CVERecord?id=CVE-2026-130388>.
- **CVE-2026-130389, high (7.6): a crafted Explore link could run a script
  in the browser of a signed-in user.**
  - **What it is.** "An attacker without a Grafana account can craft an
    Explore link that runs JavaScript in the browser session of any
    signed-in user with Explore access who opens it", through markup in
    the icon of a node of a Node Graph.
  - **This stack.** Affected in a default install, with Cognito sign-in
    and behind the load balancer of `docs/public-access.md`, for the
    admin: Explore is on, and the admin has Explore access. Grafana 13.3.3
    reports `explore.enabled` as `true` and gives the admin
    `datasources:explore`. The attacker needs no account and no way to the
    node: only the address at which the admin opens Grafana,
    `https://localhost:8443/grafana/` by default, in a link that the admin
    opens while signed in. The admin's session has every right in
    Grafana. Cognito users are Viewers, and a Viewer has no Explore
    access: Grafana 13.3.3 reports `users.viewers_can_edit` as `false`,
    and Grafana's basic roles give Explore (`fixed:datasources:explorer`)
    to Editors and not to Viewers
    (<https://grafana.com/docs/grafana/latest/administration/roles-and-permissions/access-control/rbac-fixed-basic-role-definitions/>).
    A user whom an admin makes an Editor or an Admin is affected as the
    admin is.
  - **Affected releases.** v2.0 to v3.6: the record gives the range 9.5.0
    to 11.6.16, which holds 11.2.2, and lists 12.0.0, 12.3.0, 12.4.0,
    13.0.0, 13.1.0, 13.2.0 and 13.3.0.
  - **Sources.** Grafana's advisory,
    <https://grafana.com/security/security-advisories/cve-2026-130389>;
    GitHub's, <https://github.com/advisories/GHSA-4vc6-xw6h-99wx>; the CVE
    record, <https://www.cve.org/CVERecord?id=CVE-2026-130389>.
- **CVE-2026-130404, medium (5.4): an Editor could reset the permissions
  of Git Sync folders.**
  - **What it is.** "An Editor can start a Git Sync fixFolderMetadata job
    without permission on the repository's folders. The job gives those
    folders new UIDs, and the next sync recreates them with default
    permissions, exposing dashboards in restricted folders".
  - **This stack.** Not affected in a default install, with Cognito
    sign-in or behind the load balancer of `docs/public-access.md`: it
    needs a Git Sync repository, which no release of this project creates
    and of which Grafana 13.3.3 lists none, and an Editor, which a default
    install doesn't have and Cognito users aren't.
  - **Affected releases.** v2.9 to v3.6: the record lists 13.0.0, 13.1.0,
    13.2.0 and 13.3.0. v2.0 to v2.8 install 11.2.2, which it doesn't list.
  - **Sources.** Grafana's advisory,
    <https://grafana.com/security/security-advisories/cve-2026-130404>;
    GitHub's, <https://github.com/advisories/GHSA-c26m-9q2v-wfc2>; the CVE
    record, <https://www.cve.org/CVERecord?id=CVE-2026-130404>.
- **CVE-2026-142621, critical (9.2, CVSS 4.0): SQL expressions could let a
  signed-in user run code as the Grafana process.**
  - **What it is.** "A race condition in Grafana's SQL expressions feature
    could corrupt memory in the Grafana server." A user with the Viewer
    role, or an anonymous visitor where anonymous access with the Viewer
    role is on, could send a crafted SQL expression, "which could crash
    the Grafana server and could be used to execute arbitrary code as the
    Grafana process". The advisory adds: "SQL expressions are enabled by
    default from Grafana 13.1.0."
  - **This stack.** Affected in a default install, with Cognito sign-in
    and behind the load balancer of `docs/public-access.md`: SQL
    expressions are on, and every user who signs in is a Viewer or more.
    Grafana 13.3.3 reports `featureToggles.sqlExpressions` as `true`, and
    anonymous access as off, so a visitor who doesn't sign in can't use
    the flaw. In a default install the one user is the admin, so the flaw
    is within reach of whoever can read the admin password: on a
    ParallelCluster head node root, ParallelCluster's administrative user
    and the cluster's default user, through the node's role; on an AWS
    PCS login node every local account, unless the node was installed
    with `--imds-root-only`; and every principal of the account that may
    read the parameter (README, "Security"). With Cognito sign-in, every
    user whom the user pool and `allowed_domains` admit can use it:
    Grafana makes each a Viewer at the first sign-in. Behind the load
    balancer, the same holds for everyone whom its gate admits and who can
    sign in. Code that runs as the Grafana process runs in the `grafana`
    container, which holds the node role's credentials, and the Grafana
    process has the admin password and, with Cognito, the client secret
    in its environment (README, "Security" and "Optional: Cognito SSO").
  - **Affected releases.** v2.12 to v3.6, which install 13.3.2 or 13.3.3
    with SQL expressions on. The record lists 12.1.10, 12.2.8, 12.3.6,
    12.4.2 and 13.0.0, and no version of 13.1, 13.2 or 13.3. The advisory
    says that SQL expressions are on by default from 13.1.0, and Grafana's
    release notes list the fix in 13.1.13, 13.2.9 and 13.3.4: these notes
    take that to mean that 13.3.2 and 13.3.3 are affected. v2.9 to v2.11
    install 13.0.2, which the record lists, and which the advisory says is
    affected only with the toggle on: "Earlier affected versions are
    vulnerable only when the sqlExpressions feature toggle is enabled."
    Grafana 13.0.2 has it off by default, and no release of this project
    turns it on. v2.0 to v2.8 install 11.2.2, which the record doesn't
    list.
  - **Sources.** Grafana's advisory,
    <https://grafana.com/security/security-advisories/cve-2026-142621>;
    GitHub's, <https://github.com/advisories/GHSA-cjcv-9hx2-4gv2>; the CVE
    record, <https://www.cve.org/CVERecord?id=CVE-2026-142621>.
  - **Manual fix,** for a head or login node that stays on v2.12 to v3.6
    for now. The advisory says: "Disabling the sqlExpressions feature
    toggle prevents the issue." This adds
    `GF_FEATURE_TOGGLES_sqlExpressions=false` to the `grafana` service of
    the node's `compose/head.yml` and recreates that container, so
    Grafana doesn't answer for a moment, at most 4.3 seconds on the login
    node of the validation:

    ```bash
    grep -q 'GF_FEATURE_TOGGLES_sqlExpressions' /opt/aws-parallelcluster-monitoring/compose/head.yml ||
        sudo sed -i "/^      - 'GF_SECURITY_ADMIN_PASSWORD__FILE=/a\      - 'GF_FEATURE_TOGGLES_sqlExpressions=false'" /opt/aws-parallelcluster-monitoring/compose/head.yml
    sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head up -d grafana
    ```

    Write the name as it is: `GF_FEATURE_TOGGLES_SQLEXPRESSIONS=false`
    leaves SQL expressions on. A second run changes nothing. No dashboard
    of this project uses SQL expressions: none has a query of the
    `__expr__` data source. The upgrade replaces `compose/head.yml`, and
    the line with it: 13.3.4 has the fix and doesn't need it. A node that
    installs one of v2.12 to v3.6 again, such as an AWS PCS login node
    that AWS PCS replaces, has SQL expressions on again. To check, on the
    head or login node:

    ```bash
    sudo docker logs grafana 2>&1 | grep -o 'sqlExpressions=[a-z]*' | tail -n 1
    ```

    It prints `sqlExpressions=false` after the fix. Before it, v2.12 to
    v3.6 print `sqlExpressions=true`, or nothing once that line has left
    the container's log. On this release it prints `sqlExpressions=true`:
    13.3.4 has the fix and keeps SQL expressions on.
- **What else Grafana 13.3.4 changes.** Its release notes list two bug
  fixes: "Return 404 for undefined flags on the static OFREP endpoint"
  (OpenFeature) and "Fix rendering across organizations" (Public
  dashboards). It also removes the Plugin Frontend Sandbox: its
  `conf/defaults.ini` says of `enable_frontend_sandbox_for_plugins` that
  "This setting has no effect". No release of this project sets it.

### Changed

- **Component versions.** Grafana 13.3.4 (from 13.3.3), pinned by digest.
  Every other component is the version that v3.6 installs. The CloudWatch
  plugin that Grafana bundles is 12.11.5 in both, with the same files.

### Tests and CI

- **The smoke test reads the running Grafana.** Check 17 of
  `.github/ci/smoke-head-stack.sh` compares the version that Grafana
  reports with the tag that `compose/head.yml` pins, and reads from
  Grafana the settings that v3.4.5 put in place: no usage reports, no
  update checks, the `Secure` cookie, Metrics Drilldown at its version as
  the one preinstalled app, the four other apps off, and HTTP on its Unix
  socket only. Until now, only `compose/head.yml` was checked for them.
  The job "Head node stack smoke test" prints 68 checks, one more in each
  of its four layouts.
- **A floor for the pinned Grafana.** A unit test fails when
  `compose/head.yml` pins a Grafana below the release of its minor
  version with the fixes of 2026-12-22: 13.0.16, 13.1.13, 13.2.9, 13.3.4
  or 13.4.1. Another holds `docs/imds-secured-design.md` to the pinned
  images.

### Upgrade notes

- **The upgrade recreates the `grafana` container,** once, from v3.6: the
  image of the grafana service is the only line of `compose/head.yml`
  that changes. nginx and Prometheus reload, as on every run of the
  installer.
- **The image of Grafana 13.3.3 is removed,** as every upgrade since
  v3.4.5 removes the images that it replaces: the third Verify command
  prints the line. To see the images that earlier upgrades left, use the
  command of v3.4.5's Upgrade notes.
- **Grafana keeps its data:** the data volume, with its users, their
  preferences and the sessions of signed-in users; the admin password,
  which stays the one in Parameter Store, and with which the admin signs
  in as before; and Metrics Drilldown 3.4.0. The dashboards come from the
  release's files, as on every run. The settings of v3.4.5 hold on
  13.3.4: no usage reports, no update checks, the `Secure` cookie,
  Metrics Drilldown as the one app, at 3.4.0, and HTTP on the Unix socket
  only.
- **New clusters:** use the snippets of this release's README, which name
  `v3.6.1` in the Script URL and in Args, or `latest` to follow the newest
  release.
- **Clusters whose queues, node groups or user data name an earlier
  release** keep it on every node that launches: earlier tags don't
  change. This release changes nothing on compute nodes:
  `compose/compute.yml`, `compose/compute.gpu.yml` and the installer are
  those of v3.6, so a compute node on v3.6 runs what it would run on this
  release. A day after the upgrade of the head or login node,
  `MonitoringVersionSkew` lists the compute nodes that report another
  version ([Installed versions](README.md#installed-versions)). To clear
  it, move their version to this release, as v3.4.5's Upgrade notes
  describe: for a compute node on v3.6, that changes nothing but the
  version that it reports.
- **A head or login node that installs v3.6 again runs Grafana 13.3.3
  again:** an AWS PCS login node that AWS PCS replaces, which installs
  what its node group names, also after you upgraded the node before it,
  and the head node of a new cluster whose configuration names v3.6. On
  AWS PCS, run the upgrade on each new login node, or change the node
  group at a time when a new login node is acceptable
  ([What a replaced login node loses](README.md#what-a-replaced-login-node-loses)).
- **Custom AMIs hold no Grafana image:** the AMI build of
  `docs/custom-ami.md` pulls the images of compute nodes only
  (`parallelcluster-setup/build-custom-ami-component.sh`). Nothing has to
  be rebuilt.

### Known issues

- **On an Ubuntu head node, an installer run that AWS Systems Manager
  starts ends with an error,** since v3.4.2, which began to signal
  Prometheus's process. This release runs v3.6's installer and doesn't
  change that. The upgrade command of Security is such a run when Run
  Command starts it. A command that Session Manager starts carries the
  same label (below), so expect the error in a Session Manager shell
  too: the installer was not run there. A node's first install, which
  ParallelCluster starts, is not affected.
  - **What you see.** The run ends with exit status 1 and without the
    line `[monitoring-install] Done.`. Its last two lines are
    `/opt/aws-parallelcluster-monitoring/installer/common.sh: line 1595: kill: (<pid>) - Permission denied`
    and
    `[monitoring-install][ERROR] Could not send SIGHUP to Prometheus (pid <pid>)`.
    The line's number is the one of v3.6 and of this release.
  - **Why.** Near its end, the installer signals Prometheus to load its
    configuration again. On Ubuntu the SSM agent is a snap, and the
    commands that it starts carry the AppArmor label
    `snap.amazon-ssm-agent.amazon-ssm-agent`, also under `sudo`. Docker's
    `docker-default` profile, under which the stack's containers run,
    refuses a signal from that label, and the kernel logs the denial.
  - **What the upgrade has done by then.** It has recreated the `grafana`
    container with Grafana 13.3.4, and no other, and nginx has reloaded.
    Once Grafana answers, the first two Verify commands print what
    Security says. The third prints nothing: the installer stops before
    it removes the image of Grafana 13.3.3, which stays on the disk. It
    also stops before it writes the version that the node reports
    ([Installed versions](README.md#installed-versions)), which stays
    `v3.6` after an upgrade from v3.6.
  - **The way round.** Start the installer in a transient systemd unit,
    whose processes don't carry that label:

    ```bash
    tmp="$(mktemp)" &&
        curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.1/post-install.sh -o "${tmp}" &&
        sudo systemd-run --quiet --wait --pipe --collect bash "${tmp}" v3.6.1
    ```

    It prints the installer's output and ends with
    `[monitoring-install] Done.`. As the first command on a head node of
    v3.6, it does what the upgrade does, and the three Verify commands
    print what Security says. On a head node where the upgrade ended with
    the error, it reloads Prometheus, writes the node's version and
    recreates no container. The image of Grafana 13.3.3 stays there. The
    command of v3.4.5's Upgrade notes lists it, as the image whose digest
    the first Verify command doesn't print, and
    `sudo docker image rm <ID>` removes it.
  - **The fix** comes with the next release.

### Validation

This release was validated live on 2026-12-30 in us-east-1, with
ParallelCluster 3.16.3, on six clusters. Every head and login node was a
c6i.large:

- ParallelCluster 3.16.3, Amazon Linux 2023, native Slurm metrics,
  CloudWatch logs on, `Imds.Secured: true`, a static c6i.large compute
  node: created with v3.6 and upgraded in place;
- AWS PCS, Slurm 26.05, the AWS PCS sample AMI for Amazon Linux 2023, a
  login node and a static c6i.large compute node, both from launch
  templates with v3.6's user data: created with v3.6. The login node got
  the manual fix of Security, and then the upgrade;
- ParallelCluster 3.16.3, Amazon Linux 2023, the first cluster's
  configuration: created with this release;
- three clusters with ParallelCluster 3.16.3 and Ubuntu 22.04, created
  with v3.6, whose head nodes served the checks of Known issues.

The five commands of this section ran as printed, by the cluster's
default user, through AWS Systems Manager Run Command, with the branch
under test in place of v3.6.1, and so did the Verify and Check commands of
v3.4.2 to v3.6 that the list below names. The test fixtures were jobs
that slept, so that the dashboards had data, a star and a preference of
the admin, and a session of the admin whose cookie stayed on the node. No
request tried any of the eight CVEs: what an advisory names was read from
the running Grafana. These checks passed:

- **The upgrade from v3.6.** On the ParallelCluster head node and on the
  AWS PCS login node, the upgrade command ended without an error and
  recreated the `grafana` container, once: the four other containers kept
  their IDs and their start times, and nginx and Prometheus reloaded.
  Probed about four times a second, Grafana's health endpoint answered
  502 for at most 19.0 seconds on the head node and 38.2 seconds on the
  login node, and the landing page and Prometheus answered every probe.
  Most of that time passed before Grafana wrote its first log line. The
  installer logged the removal of the image of Grafana 13.3.3, and no
  image of it was left. The three Verify commands printed what Security
  describes. Each node then held this release's files. Sixty-five
  minutes later, past a rotation of the node's role key, every container
  had the same start time and no restart.
- **Grafana's data.** After the upgrade, on both nodes, the data volume
  was the one of before, `admin` was the only user, the admin's star was
  there, the session that had signed in before the upgrade still
  answered, and the admin signed in with the password of Parameter
  Store. On the login node the admin's preference was as before. Metrics
  Drilldown 3.4.0 was the only app, and the only plugin in the data
  volume.
- **The dashboards.** Every dashboard that Grafana lists, 14 on
  ParallelCluster and 13 on AWS PCS, was opened in a browser through
  nginx, signed in as admin, before and after the upgrade and on the new
  cluster. No panel had an error badge. Of the 230 panels on
  ParallelCluster and the 202 on AWS PCS, the same 67 said "No data" each
  time: those of the GPU, Amazon RES and storage dashboards for which the
  clusters had no GPU, no desktop and no file system. The other panels'
  texts differed only where time had passed, and on Monitoring Health,
  which showed the new version of the head or login node and the compute
  node on v3.6. Every panel's Prometheus queries, run through Grafana,
  returned the same series before and after, but for those of Monitoring
  Health. The seven panels of Cluster Logs query CloudWatch Logs
  instead: see AWS access.
- **The settings of v3.4.5.** Grafana 13.3.4 reported them as Grafana
  13.3.3 had, on the upgraded nodes and on the new cluster: no usage
  reports and no update checks, the `Secure` attribute on both session
  cookies, Metrics Drilldown 3.4.0 as the one preinstalled app, the four
  other apps disabled, and HTTP on the Unix socket, with no TCP listener
  of Grafana's process.
- **The eight CVEs.** What the advisories name was read on the nodes of
  v3.6 and again on this release, with the same result: `admin` as the
  only user, new users as Viewers, anonymous access off, no Git Sync
  repository, `conf/provisioning` as the one directory whose name begins
  with a permitted provisioning path, Explore on and the admin with
  Explore access, SQL expressions on, and the sandbox's setting empty.
  One read differs: in Grafana's frontend settings, 13.3.3 gave the
  sandbox a list with one empty name, and 13.3.4 gives it no list.
- **The manual fix.** On the AWS PCS login node of v3.6, its two commands
  ran as printed. The first added the one line and recreated the
  `grafana` container and no other, and Grafana's health endpoint
  answered 502 for at most 4.3 seconds. The check then printed
  `sqlExpressions=false`, where it had printed `sqlExpressions=true`,
  and the toggle was no longer among those that Grafana's frontend
  settings list as on. The 13 dashboards rendered as before, and every
  panel's queries returned the same series. A second run added no line
  and recreated nothing. The upgrade replaced the file, the line was
  gone, and the check printed `sqlExpressions=true` on Grafana 13.3.4.
- **A new install.** The cluster created with this release installed it
  on both nodes. On its head node the first two Verify commands printed
  what Security describes and the third nothing, Grafana 13.3.4
  downloaded Metrics Drilldown 3.4.0 into the new volume, and the 14
  dashboards rendered with the same panels as on the upgraded cluster.
  An hour and a half after the install, past a rotation of the node's
  role key, every container had its first start time and no restart.
- **AWS access.** After the upgrade and on the new cluster, Prometheus's
  EC2 discovery and cloudwatch-exporter reached AWS, and so did
  Grafana's CloudWatch data source, with the same plugin, 12.11.5: on
  ParallelCluster its health check passed and each of the seven queries
  of Cluster Logs answered, as before the upgrade. On AWS PCS, whose
  login node's policy has no CloudWatch Logs action, the check's metrics
  part passed and its logs part failed, before and after alike.
- **Compute nodes and the version alert.** The compute nodes stayed on
  v3.6 and kept reporting. After the upgrade of the head node, the
  versions query of v3.6's notes printed the head node on this release
  and the compute node on v3.6, Monitoring Health listed that compute
  node, and `MonitoringVersionSkew` was pending for it.
- **The checks of earlier releases.** On the upgraded head node, on the
  upgraded login node and on the new head node, the Verify commands of
  v3.4.2, v3.4.4, v3.4.5, v3.5 and v3.6 printed what their notes
  describe, and so did v3.4.3's check of the reload, v3.4.5's checks of
  the installed release, the replaced images, Grafana's provisioning
  errors and the images left, and v3.6's checks of HTTPS over IPv6,
  Prometheus's memory and the versions; on ParallelCluster also v3.4.3's
  check of the Cluster Logs dashboard. v3.6's check of the metadata
  service printed `200` twice, as it does on a node without
  `--imds-root-only`, which no node had. Two outputs differ with this
  release, as they should: v3.4.5's first Verify command lists Grafana
  13.3.4, and v3.6's fourth prints the name of the installed release.
- **Ubuntu head nodes.** On the three head nodes with Ubuntu 22.04, on
  v3.6, the first Verify command printed what Security says of v3.6. On
  two of them, the upgrade command, started by Run Command, ended as
  Known issues says: with the two lines and exit status 1, `grafana` on
  13.3.4 and no other container touched, the image of 13.3.3 on the
  disk, the node reporting `v3.6`, and the denial in the kernel's log.
  The same command, started from a transient systemd unit, ran to its
  end. The command of Known issues, started by Run Command, ran to its
  end three times: as the first command on a head node of v3.6, where it
  did what the upgrade does and Grafana's health endpoint answered 502
  for at most 72.1 seconds; on a node that had met the error, where it
  recreated nothing; and as a repeated run. On the node that had met the
  error, v3.4.5's command listed the image of 13.3.3 and
  `sudo docker image rm <ID>` removed it. A command that Session Manager
  started on such a node carried the same label as one of Run Command.

Not validated live: a sign-in through Amazon Cognito, for which the role
of new users was read from Grafana and no user pool was made; the load
balancer of `docs/public-access.md`, and a node that is reachable from
outside its VPC; GPU nodes, Amazon RES desktops and FSx or EFS file
systems, so the panels of their dashboards said "No data"; head nodes
with RHEL, Rocky Linux or Amazon Linux 2, Ubuntu 24.04, and arm64; the
upgrade from a release before v3.6 in one step; the manual fix on a
ParallelCluster head node and on v2.12 to v3.5, whose edit was run on
the Compose file of each of those releases without a node;
CVE-2026-121466, which no public source describes; the hosts that
Grafana 13.3.4 contacts, of which only the settings were read; a cluster
behind a proxy; ParallelCluster 3.16.4; on Ubuntu, the installer in a
Session Manager shell or an SSH session, a login node of AWS PCS, and the
error on v3.4.2 to v3.6 themselves, whose installers send the same
signal; the 24 hours after which `MonitoringVersionSkew` fires; a login
node that AWS PCS replaces after the upgrade of the one before it; a
cluster from a custom AMI; and the time that Grafana takes to start on
instance types other than c6i.large.

## v3.6 — 2026-12-21

An installer that fails less, and says so when it fails. Downloads and
image pulls are tried again, and Ubuntu nodes wait for the package
manager's locks. Three installs that reported success while the stack
didn't work now fail and name the cause: an AWS PCS login node that gets no
address for the Slurm controller, a `monitoring-role` tag that names no
role, and a head or login node whose containers don't stay up. AWS PCS
clusters with IPv6 networking get their Slurm panels, nginx answers HTTPS
over IPv6 as over IPv4, clusters whose only way out is a proxy install and
work, and Amazon RES desktops on Rocky Linux 9 install. Prometheus gets a
memory limit, half of the node's memory by default, so that it can no
longer take the memory of slurmctld or of the users' sessions. New: five
installer options, the installed version as a metric, with an alert and a
dashboard for compute nodes on another version, and a smoke test in CI that
starts the head node's containers.
Upgrade every ParallelCluster head node and AWS PCS login node. Compute
nodes that install `latest` run this release from their next boot. Read
the Upgrade notes first: the upgrade recreates the Prometheus container,
puts Prometheus under its limit, and makes three kinds of install fail that
ended with `Done.` before. It also makes nginx listen on port 443 over
IPv6: look at the IPv6 rules of the node's security groups before you
upgrade.

### Fixed

- **Upgrade.** Run this release's installer on each ParallelCluster head
  node and AWS PCS login node:

  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" v3.6
  ```

  From v3.5, it recreates the `prometheus` container, once, and no other.
  A run that saves a proxy also recreates `grafana` and
  `cloudwatch-exporter`: see Upgrade notes for what users see meanwhile.
  On a node that reaches GitHub only through a proxy, give the proxy to
  this one run, with
  `sudo HTTPS_PROXY=http://<proxy>:<port> bash "${tmp}" v3.6` as the last
  line: `sudo` drops the variables of your shell. The installer saves the
  proxy, and later runs need nothing. `latest` resolves to v3.6 once it is
  released.
- **Verify**, after the upgrade, on the head or login node:

  ```bash
  sudo docker inspect -f '{{.HostConfig.Memory}}' prometheus
  curl -s http://127.0.0.1:9090/metrics | grep '^go_gc_gomemlimit_bytes'
  curl -s http://127.0.0.1:9090/api/v1/status/config | grep -o 'refresh_interval: [0-9a-z]*' | sort | uniq -c
  grep -v '^#' /var/lib/prometheus/node-exporter/monitoring_version.prom
  ```

  1. The first command prints Prometheus's memory limit in bytes: half of
     the node's memory, in whole MiB. On a node with 8 GiB that is
     `4099932160`, 3,910 MiB. An earlier release prints `0`.
  2. The second prints the memory limit that Prometheus gives itself, 90%
     of the first number: `go_gc_gomemlimit_bytes 3.689938944e+09` on that
     node.
  3. The third prints `3 refresh_interval: 1m` on a ParallelCluster head
     node and `2 refresh_interval: 1m` on an AWS PCS login node, and two
     more with Amazon RES discovery on: Prometheus asks the EC2 API once a
     minute, in each of its discoveries. An earlier release prints `10s`.
  4. The fourth prints
     `aws_parallelcluster_monitoring_info{version="v3.6"} 1`.
- **One failed download or image pull failed a node.** No download but the
  `latest` lookup was tried again or had a time limit, and Docker Compose
  pulled each missing image once. One error of GitHub or of a registry
  failed the install. On ParallelCluster, a compute node whose install
  fails is replaced, repeated failures put the cluster in protected mode,
  and a failure on the head node rolls the cluster's creation back.
  - **Affected releases.** Every release before this one.
  - **The fix.** Every download that the installer makes itself gets four
    attempts, 5, 15 and 30 s apart, with 15 s to connect and 300 s per
    attempt: the monitoring tree, the Docker Compose plugin, the Slurm
    exporter, the key of Docker's package repository, and the key and the
    repository definitions of the NVIDIA Container Toolkit. The installer
    tries again after a network error, a timeout and the HTTP statuses
    408, 429 and 5xx, also when a proxy on the way answers with one of
    them itself, as it does when it can't reach the host. Any other status
    ends the download at once, so a branch name in place of a tag still
    costs one request. A status of a proxy is never taken for GitHub's
    answer that there is no such tag: a proxy that refuses the host, with
    403 where its rules don't allow it, ends the download at the first
    attempt, with the address and the proxy's status.
    Before Compose starts the containers, the installer pulls each image
    that the node doesn't have, with three attempts, 15 and 45 s apart.
    The last failure names the address or the image, the attempts and the
    last error. The README's quickstart now names
    `--compute-failure=continue`, which lets a compute node join the
    cluster when its install fails all the same. The default stays `fail`.
  - **Check:** there is one line that starts with
    `WARN: could not download` or `[monitoring-install] Could not pull`
    per attempt that failed and was followed by another, and none when
    nothing failed. The lines of the monitoring tree's download are in the
    output of `post-install.sh`, which downloads the tree before the
    install log starts. Those of the installer's own downloads and of the
    image pulls are in the install log,
    `/var/log/parallelcluster-monitoring-install.log`. The README's
    [Failed installs on compute nodes](README.md#failed-installs-on-compute-nodes)
    lists the messages.
- **Ubuntu nodes failed at boot when another apt process held a lock.**
  The installer's `apt-get` calls failed at once, with exit status 100 and
  `Could not get lock`, while the daily `apt-get update` or the unattended
  upgrade ran.
  - **Who.** Nodes that install Docker at boot from an image that was
    made from a running instance, such as custom AMIs for AWS PCS and
    Amazon RES: systemd starts the missed daily runs within the hour
    after their boot. By the times measured on Ubuntu 24.04, about 1 boot
    in 40 meets the upgrade's lock. The first boot of Canonical's own
    image, and ParallelCluster's Ubuntu AMI, which has Docker, are not
    affected. GPU nodes ran apt at every boot, for the NVIDIA Container
    Toolkit.
  - **Affected releases.** Every release before this one on Ubuntu 22.04
    and 24.04. On Ubuntu 26.04, which v2.13 added, the installer waited
    for the lock of dpkg and not for the lock of the package lists.
  - **The fix.** Every `apt-get` call of the installer waits for both
    locks, for up to 10 minutes, and logs each wait. One script,
    `installer/os/ubuntu.sh`, serves the three Ubuntu releases: the lock
    fix of v2.13 had reached one copy of three. On every operating
    system, a GPU node that has the NVIDIA Container Toolkit no longer
    runs a package manager for it.
  - **Check**, in the install log of an Ubuntu node,
    `/var/log/parallelcluster-monitoring-install.log`: a node that met a
    lock has one line
    `[monitoring-install] apt-get <command>: another apt or dpkg process holds a lock (<apt's message>); trying again in 10 s`
    for each wait for the lock of the package lists, and apt's own
    `Waiting for cache lock` lines for the lock of dpkg, and its log ends
    with `[monitoring-install] Done.` all the same. A node that met no
    lock has neither kind of line.
- **Amazon RES desktops on Rocky Linux 9 failed the install.** On a
  desktop, the installer took `ec2-user` for the default user unless the
  image had an `ubuntu` user. On a Rocky Linux 9 desktop without Docker in
  its image, it installed Docker and stopped at
  `usermod: user 'ec2-user' does not exist`, with exit status 6: no
  exporter ran, and the launch script reported a failure.
  - **Affected releases.** v2.10, which added Amazon RES desktops, and
    every later release before this one.
  - **The fix.** A desktop gets the default user as the other platforms
    find it: `ubuntu`, `rocky` or `ec2-user`. Adding that user to the
    `docker` group can no longer stop an install: a failure there is one
    warning. The README names the operating systems that the installer
    accepts on a desktop, and says that it refuses RHEL 8.
  - **Check**, on a Rocky Linux 9 desktop: the install log ends with
    `[monitoring-install] Done.`, and the `node-exporter` container runs.
    With RES discovery on, the desktop's target is `up` in
    `https://localhost:8443/prometheus/targets` on the head or login
    node, through the SSM port forward, and the desktop is in the **RES
    Node List** dashboard.
- **On AWS PCS with IPv6 networking, Prometheus scraped the wrong host and
  the install reported success.** On such a cluster the PCS API gives the
  Slurm controller an IPv6 address and an empty IPv4 one. The installer
  read only the IPv4 one, wrote the five Slurm targets as `:6817`, and
  ended with `Done.`. Prometheus then asked port 6817 of the login node
  itself, where nothing listens. While jobs ran, Cluster Summary **Jobs
  Running** and **Jobs Pending** and Slurm Detail **Total Running Now**
  and **Total Pending Now** read 0 up to v3.4.5, and "No data" on v3.5,
  next to the right node counts, which come from the Slurm snapshot.
  - **Affected releases.** v2.1, which added AWS PCS, and every later
    release before this one, on clusters with `networkType=IPV6`.
  - **The fix.** The installer takes the controller's IPv6 address when
    the cluster has no IPv4 one, and writes the targets as
    `[<address>]:6817`. When the API gives neither, the install fails
    before anything is installed, and says what the API returned.
  - **Check**, on the login node: the Slurm targets are `up` in
    `https://localhost:8443/prometheus/targets`, through the SSM port
    forward.
- **nginx didn't answer HTTPS over IPv6.** On the head or login node,
  nginx listened on port 80 over IPv4 and IPv6, and on port 443 over IPv4
  only. A browser that opened the node at an IPv6 address got the redirect
  from port 80 to `https://`, and there its connection was refused. At an
  IPv6 address, the dashboards were reachable only through SSM port
  forwarding.
  - **Who.** Users who open the web entry at an IPv6 address of the
    node, above all on AWS PCS clusters with IPv6 networking. Access at
    an IPv4 address and through SSM port forwarding worked.
  - **Affected releases.** Every release before this one.
  - **The fix.** nginx listens on port 443 over IPv6 too, and answers an
    IPv6 client as it answers an IPv4 client. It serves the landing page
    and Grafana, behind its sign-in, to every client that the node's
    security groups admit. It serves `/prometheus/`, and `/pushgateway/`
    when the Pushgateway is on, to local clients only, which over IPv6
    is the node itself at `::1`: every other client gets 403 there. No
    other listener of the stack changes. The Upgrade notes say whom this
    opens port 443 to, and what to look at first. The README's
    [Access Grafana](README.md#access-grafana) says how to open the
    dashboards at an IPv6 address.
  - **Check**, on the head or login node:

    ```bash
    curl -sk --noproxy '*' -o /dev/null -w '%{http_code}\n' 'https://[::1]/'
    curl -sk --noproxy '*' -o /dev/null -w '%{http_code}\n' 'https://[::1]/grafana/api/dashboards/home'
    ```

    It prints `200` and `401`: the landing page, and Grafana's API, which
    answers only after a sign-in. On an earlier release both print `000`,
    and so they do on a node where IPv6 is switched off.
- **A `monitoring-role` tag that named no role installed nothing, and
  reported success.** On an AWS PCS node with a launch template, a tag
  such as `Login` made the installer install Docker, warn
  `Unknown node type` and exit with status 0: a login node without its
  stack, and nothing that said so. `head` ran the stack without an address
  for the Slurm controller, with the result of the entry above.
  - **Affected releases.** v2.1 and every later release before this one.
  - **The fix.** The tag is `login`, `compute` or `none`. Any other
    value, an empty one included, fails the install before anything is
    installed, with the value and the three names. `none`, the way to
    leave a node out, now ends at once: one log line, exit status 0, and
    nothing installed, where the installer installed Docker first.
  - **Check:** a node whose tag is `none` logs
    `[monitoring-install] The monitoring-role tag of this node is none: nothing is installed`,
    and its install log has no `Done.` line. A node whose tag is `Login`
    fails its user data script, with
    `[monitoring-install][ERROR] The monitoring-role tag of this node is 'Login': it must be login, compute or none`.
    On a node of a PCS node group that line is in
    `/var/log/amazon/pcs/bootstrap.log` and in `journalctl -t user-data`,
    and on a node launched outside PCS in
    `/var/log/cloud-init-output.log`.
- **The install didn't check that its containers stay up.** With another
  node_exporter on port 9100, as some images ship one, the install ended
  with `Done.` while the stack's `node-exporter` container restarted in a
  loop. Prometheus scraped the other exporter. On a head or login node it
  then had no cost and no Slurm snapshot series, Cluster Costs read "Not
  reporting", and nothing said why.
  - **Affected releases.** Every release before this one.
  - **The fix.** After Compose has started the containers, the installer
    looks at each of them twice. On a head or login node, one that
    restarts or has exited fails the install, with the container, its
    port, the process that holds the port and the container's last log
    lines. On a compute node and on a RES desktop the install goes on,
    with one warning in its log and in the journal: an image with its own
    node_exporter works today, with that exporter's metrics, and a failure
    would keep such nodes from booting. After starts that failed, Docker
    waits before the next one, up to 60 s, and Compose doesn't start a
    container in that wait. So when the installer finds a container
    there and nothing holds its port, as right after the other process
    was stopped, it waits for Docker's start, for up to 65 s, and then
    checks the container as any other.
  - **Check:** the install log of a node whose containers stay up has no
    line with `does not stay up`. Where another process holds a
    container's port, the install of a head or login node ends with
    `[monitoring-install][ERROR] These containers of the monitoring stack don't stay up: …`,
    which names the container, its port and that process. On a compute
    node the same list is in one `[monitoring-install][WARN]` line of the
    install log, and in the journal under the tag
    `aws-parallelcluster-monitoring`.
- **Clusters whose only way out is a proxy could not install, and the
  stack's own calls to AWS failed.** The installer's downloads went
  through the proxy of its environment, but the Docker daemon had none:
  the first image pull timed out, and on ParallelCluster with
  `Networking/Proxy` the cluster's creation failed. With a proxy given to
  Docker by hand, the stack still did not work: Prometheus found no
  compute node, because its EC2 service discovery ignored the proxy,
  cloudwatch-exporter and the cost collector timed out, and Cluster Costs
  read "Not reporting".
  - **Affected releases.** Every release before this one.
  - **The fix.** The installer saves the proxy of its environment, or of
    the new option `--proxy=URL`, in
    `/etc/aws-parallelcluster-monitoring/proxy.env`, and later runs use
    it. The Docker daemon gets it when an image pull fails without it.
    Prometheus uses it for EC2 service discovery, cloudwatch-exporter for
    its calls to CloudWatch, Grafana for everything that it sends out,
    which is above all the calls of its CloudWatch data source, and the
    cost collector and the two jobs that read Parameter Store for theirs.
    Scrapes, and requests to the node itself and to the instance
    metadata service, stay direct. The README's new sections
    [Clusters behind a proxy](README.md#clusters-behind-a-proxy) and
    [Network requirements](README.md#network-requirements) say where the
    proxy comes from, what uses it and which hosts it must allow.
  - **Not supported:** a proxy that needs a user name or a password, and
    one that re-signs TLS with a certificate authority of its own.
  - **Check**, on the head or login node:

    ```bash
    cat /etc/aws-parallelcluster-monitoring/proxy.env
    sudo docker info --format '{{.HTTPSProxy}}'
    curl -s http://127.0.0.1:9090/api/v1/targets | grep -o '"health":"[a-z]*"' | sort | uniq -c
    ```

    It prints the six lines of the saved file, the proxy of the Docker
    daemon, which is empty where Docker could pull without one, and the
    scrape targets by health, the compute nodes among those that are up.
- **Nothing bounded Prometheus's memory.** Prometheus keeps the newest
  hours of every series in memory: about 130 MB plus 4 KB per series were
  measured, as a minimum. On a cluster with more series than the head or
  login node could hold, Prometheus took the node's memory, and the
  kernel then chose what to stop: slurmctld on a ParallelCluster head
  node, the users' sessions on an AWS PCS login node.
  - **Affected releases.** Every release before this one.
  - **The fix.** The `prometheus` container has a memory limit: half of
    the node's memory by default, or what the new option
    `--prometheus-memory-limit=SIZE` sets. Prometheus sets its own Go
    memory limit to 90% of it. At the limit the kernel stops Prometheus
    inside its container, Docker starts it again, and the rest of the
    node keeps its memory. The README's new section
    [Prometheus memory use](README.md#prometheus-memory-use) says what a
    limit holds, how to change it and what to do when it is reached.
  - **Check:** the first and the second Verify command. To see whether
    Prometheus was stopped and started again:

    ```bash
    sudo docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' prometheus
    ```

    It prints `false 0` while nothing stopped it.

### Added

- **`--imds-root-only`,** for AWS PCS login nodes, off by default. On a
  login node, the instance metadata service answers every local process,
  so every account can use the node's role, and with it read and replace
  the Grafana admin password and the Cognito settings. With the option,
  a firewall rule lets only root reach the metadata service, and a
  systemd unit puts the rule back at every boot. The stack runs as root
  and keeps working. Every other account loses the role, the default
  user included unless it uses `sudo`. Members of the `docker` group can
  still start a container as root. To check, as the default user:

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token
  sudo curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token
  ```

  It prints `000`, then `200`. To turn it off:

  ```bash
  sudo systemctl disable --now aws-parallelcluster-monitoring-imds.service
  ```

- **`--no-gpu-profiling`,** for GPU compute nodes. dcgm-exporter's ten
  profiling metrics (`DCGM_FI_PROF_*`) hold each GPU's performance
  counters, so NVIDIA's profilers fail on every monitored GPU node:
  Nsight Compute with
  `Profiling failed because a driver resource was unavailable`, and the
  GPU metrics of Nsight Systems with `Already under profiling`. Only
  stopping the exporter's container, as root, freed them. That holds for
  v2.4, which added these metrics, and every later release before this
  one. With the option, dcgm-exporter starts without the ten metrics, and
  the profilers work next to it. Eight panels of GPU Node Details then
  stay empty for those nodes. The README's new section
  [NVIDIA profilers on GPU nodes](README.md#nvidia-profilers-on-gpu-nodes)
  describes both ways around the conflict. To check, on the GPU node:

  ```bash
  sudo docker inspect -f '{{.Config.Image}}' nvidia-dcgm
  curl -s http://127.0.0.1:9400/metrics | grep -c '^DCGM_FI_PROF_'
  ```

  With the option the second command prints `0`.
- **`--dcgm-exporter-image=IMAGE`,** for GPU compute nodes: the image to
  run in place of the pinned one. Until now only the variable
  `DCGM_EXPORTER_IMAGE` set it, which an AWS PCS node lifecycle action
  can't pass, and no run saved it, so the next installer run on the node
  went back to the pinned image. That holds for v2.0, v2.1, and v2.9.1
  and every later release before this one. The installer now saves the
  image, from the option or the variable, in
  `/etc/aws-parallelcluster-monitoring/dcgm-exporter.env`, and later runs
  on the node keep it. The first Check command above prints the image
  that runs.
- **`--proxy=URL` and `--prometheus-memory-limit=SIZE`:** see Fixed.
- **The installed version, as a metric, with an alert and a dashboard.**
  Every install that succeeds writes
  `aws_parallelcluster_monitoring_info{version="<version>"} 1` to
  `/var/lib/prometheus/node-exporter/monitoring_version.prom`, on every
  node. The new alert `MonitoringVersionSkew` fires for a compute node
  that has reported another version than the head or login node for 24
  hours, or none. The new dashboard **Monitoring Health**, on both
  platforms, shows the version of the head or login node, the versions
  that the nodes report, and the compute nodes on another version. To
  list the versions on the head or login node:

  ```bash
  curl -s 'http://127.0.0.1:9090/api/v1/query?query=count%20by%20(version,instance_name)(aws_parallelcluster_monitoring_info)'
  ```

- **CI: a smoke test of the head node's stack.** A new job, `Head node
  stack smoke test`, starts nginx, Grafana, Prometheus and node_exporter
  from the tree, rendered as the installer renders it, for ParallelCluster
  and for AWS PCS, once more with the Pushgateway on, and once more with
  IPv6 switched off. It checks them as a local client through nginx: the
  landing page, Grafana's health and sign-in, the list of dashboards,
  Grafana's data sources and a query through them, Prometheus's rules and
  its targets on the node, its memory limit, and every route of nginx.
  With the Pushgateway off, which is the default, it checks that nginx has
  no route and Prometheus no target to the Pushgateway's port. Over IPv4
  and over IPv6, it checks what a local client gets and what any other
  client gets, which is 403 from Prometheus, and from the Pushgateway when
  it is on. It checks that a reload opens the IPv6 listener of port 443 on
  a running nginx, and that the stack listens on its ports and on no
  other. The containers run in a network namespace of their own, so
  nothing listens on the runner. Until now no test started a container of
  the stack. It catches the kind of defect that v3.4.1 fixed, an nginx
  route to a port that nothing serves, by behavior.
- **Tests.** Each fix of this release comes with a test that fails
  without it. The installer harness has ten new scenarios, for downloads
  and pulls that fail, apt's locks, the address of the Slurm controller,
  the role tag, containers that don't stay up, the metadata rule, the
  proxy, the memory limit and the GPU options: `tests/installer/matrix.sh
  pr` now makes 76 runs, where it made 52, and `full` 104, where it made
  76. These cases had no test while the installer's behavior for them was
  not settled, and have one now: an AWS PCS cluster whose API gives no
  address, a `monitoring-role` tag with another value, an Amazon RES
  desktop with neither `ec2-user` nor `ubuntu`, a login node that can't
  read its instance ID, a download that fails once, the package manager's
  locks on Ubuntu, and an Enterprise Linux 9 image with `curl-minimal`.

### Changed

- **EC2 service discovery asks the EC2 API once a minute,** in each of
  its discoveries, where it asked every 10 seconds since the first
  release. On a ParallelCluster head node that is 3 `DescribeInstances`
  calls a minute in place of 18, and on an AWS PCS login node 2 in place
  of 12. Amazon RES discovery adds 2 calls a minute, where it added 12.
  A new compute node shows up, and one that is gone drops out, within a
  minute.
- **The EFA collector no longer starts a process per counter.** On an
  instance with 32 EFA devices it started about 1,500 processes every
  30 seconds, about a tenth of a core. It now reads the counters with the
  shell's own means. Its output is the same. Affected: v2.7, which added
  the collector, and every later release before this one.
- **One copy where there were several.** The three Ubuntu scripts are
  one. The default user of a node is found in one place for AWS PCS,
  Amazon RES and the AMI build, and the NVIDIA Container Toolkit is
  installed by one function, at boot and in the AMI build. On an AWS PCS
  login node, the instance ID of the node's own scrape target comes from
  the platform's detection, and the installer warns when it is unknown,
  where it wrote `unknown` without a word.
- **Leftovers are gone.** The installer no longer copies the whole
  `custom-metrics/` directory to `/usr/local/bin`: each script was
  already installed by name, and the copy brought back scripts that a
  newer release had deleted, from an old tree. It no longer installs
  `bc`, which nothing used, or `curl`, which every supported image has:
  on Enterprise Linux 9 images with `curl-minimal`, that install
  conflicted. `www/aws-logo.svg` and the `Grafana` tag of
  `parallelcluster-setup/pcluster.yaml` had no reader.

### Documentation

- README:
  - the quickstart names `--compute-failure=continue`;
  - the AWS PCS quickstart says how to run several login nodes: the stack
    on one, with `--role login`, and the others with `--role compute`. It
    lists the three values of the `monitoring-role` tag, describes
    `--imds-root-only`, and says what IPv6 networking supports;
  - "Installer options" has the five new options, and "Failed installs
    on compute nodes" what the installer tries again, the check of the
    containers and the three installs that now fail;
  - new sections: "Installed versions", "Prometheus memory use",
    "Clusters behind a proxy", "Network requirements" and "NVIDIA
    profilers on GPU nodes";
  - the Amazon RES section names the operating systems of desktops, and
    the Dashboards table has Monitoring Health;
  - "Access Grafana" says how to open the dashboards at an IPv6 address
    of the node, and which security group rule that takes.
- `docs/public-access.md` says that the head node admits port 443 from
  the load balancer only, over IPv4 and over IPv6, and how to check that
  over IPv6.
- `docs/slurm-metrics.md` has a new section, "Clusters with many jobs":
  what the Slurm snapshot costs at 2,000, 20,000 and 100,000 jobs, at
  Slurm's default `MaxJobCount`, its two time limits, and what stops when
  a run passes them.
- `docs/cost-estimates.md` says that the cost collector gets the saved
  proxy, and that a drop-in still works.
- `docs/custom-ami.md` says that a GPU node keeps the NVIDIA Container
  Toolkit of its AMI, and that an AMI built with another dcgm-exporter
  image needs `--dcgm-exporter-image` at boot.
- `tests/README.md` describes the new scenarios and the smoke test.
- `cognito/README.md` and `docs/imds-secured-design.md` name
  `--imds-root-only` where they say that every account on an AWS PCS
  login node can use the node's role.

### Upgrade notes

- **New clusters:** use the snippets of this release's README, which name
  `v3.6` in both the Script URL and Args, or `latest` to follow the
  newest release.
- **Running clusters:** run the upgrade under Fixed on the ParallelCluster
  head node or the AWS PCS login node. Compute nodes that install `latest`
  run this release from their next boot. Compute nodes that pin an
  earlier release keep working, and show in the new alert (below).
- **The upgrade recreates the `prometheus` container,** once, because its
  definition gets the memory limit. Prometheus replays its write-ahead
  log when it starts: the dashboards have a gap of some seconds, or of
  several minutes on a large Prometheus. On a node without a proxy, every
  other container keeps running: the file with the saved proxy, which
  `prometheus`, `grafana` and `cloudwatch-exporter` read from this release
  on, is empty there and changes no container. A run that saves a proxy,
  or another one than the node had, recreates these three: Grafana
  doesn't answer for some seconds, and `/grafana/` returns 502 meanwhile.
  This is the upgrade from v3.5. From an earlier release, the Upgrade
  notes of the releases in between apply too.
- **nginx listens on port 443 over IPv6,** on every head and login node.
  Whom that admits is the choice of the node's security groups, as over
  IPv4. An IPv6 client that they admit on port 443 gets what an IPv4
  client gets: the landing page and Grafana's sign-in page, and 403 from
  `/prometheus/`. Until this release, an IPv6 rule for port 443 admitted
  no one, because nothing listened there. So look at the IPv6 rules of
  the node's security groups before the upgrade: keep port 443 to the
  address ranges that your users come from, and remove a rule that admits
  `::/0` on it. An IPv6 address of a VPC is usually a public address:
  where the subnet routes `::/0` to an internet gateway, such a rule
  opens the landing page and Grafana's sign-in page to the internet. With
  the load balancer of [docs/public-access.md](docs/public-access.md),
  the node admits port 443 from the load balancer's security group only,
  over IPv6 too. A node whose security groups admit no IPv6 source on
  port 443 is reached as before: over IPv4, and through SSM port
  forwarding.

  The upgrade reloads nginx, as every run of the installer does. It
  recreates and restarts no container for the listener, and requests in
  progress end normally.

  A node where IPv6 is switched off with
  `net.ipv6.conf.all.disable_ipv6=1`, and a node without an IPv6 address,
  install, upgrade and answer over IPv4 as before. On a kernel without
  the IPv6 address family, as one booted with `ipv6.disable=1`, nginx
  doesn't start, as in every earlier release: port 80 has listened on
  IPv6 since the first one. This release doesn't change that.
- **Prometheus has a memory limit:** half of the node's memory, in whole
  MiB. A Prometheus that needs more is then stopped and started again by
  Docker, where it took the node's memory before: see
  [Prometheus memory use](README.md#prometheus-memory-use). A node whose
  Prometheus already uses more than 80% of that default at the upgrade
  gets the node's whole memory as its limit instead, saved in
  `/etc/aws-parallelcluster-monitoring/prometheus-memory.env`, and a
  warning with both numbers. To set another limit:

  ```bash
  sudo PROMETHEUS_MEMORY_LIMIT=6GB bash /opt/aws-parallelcluster-monitoring/installer/install.sh
  ```

  When the limit stops Prometheus while the installer waits for it, for
  example if it needs more memory to replay its write-ahead log than it
  used before, the upgrade fails, and its last line names the limit:
  [Prometheus memory use](README.md#prometheus-memory-use) has the three
  forms of that line. Run the installer again with a higher limit, with
  the command above.
- **New compute nodes show up within about a minute,** and a node that is
  gone leaves the targets within a minute. Both took up to 10 seconds.
- **Three installs fail that ended with `Done.` before,** on the nodes
  where the stack didn't work. Each line starts with
  `[monitoring-install][ERROR]`:
  - `These containers of the monitoring stack don't stay up: <containers>. …`,
    on a head or login node, also at this upgrade. Stop the process that
    holds the container's port, which the message names, or take it out
    of the image, and run the installer again. That run can take a minute
    longer: it waits until Docker has started the container, which Docker
    does up to 60 s after the last start that failed. Until that run
    succeeds,
    the node is between two releases: its containers and their
    configuration are this release's, and the Slurm snapshot, the
    collectors and their units are still those of the release that it
    had.
  - `The PCS API gave no address for the Slurm controller of cluster <cluster-id>: …`,
    on an AWS PCS login node. Check that the cluster is `ACTIVE` and that
    the node's role allows `pcs:GetCluster`.
  - `The monitoring-role tag of this node is '<value>': it must be login, compute or none`,
    on an AWS PCS node with a launch template, compute nodes included.
    Correct the tag. `--compute-failure=continue` doesn't keep this
    failure. AWS PCS doesn't act on a user data script that fails: the
    node still joins the cluster and takes jobs, without monitoring. The
    failure shows on the node, where `cloud-init status --long` names the
    failed `scripts-user` module and the line is in
    `/var/log/amazon/pcs/bootstrap.log` and in `journalctl -t user-data`,
    and on the login node, where the node's port 9100 target is down and
    the alert `ComputeNodeNotMonitored` names the node after 15 minutes.

  On a compute node and on a RES desktop, a container that doesn't stay
  up is one warning, in the install log and in the journal, and the
  install succeeds as before.
- **`monitoring-role=none` installs nothing,** Docker included, and the
  install log has no `Done.` line. The node keeps the downloaded tree in
  `/opt/aws-parallelcluster-monitoring`, and
  `/etc/aws-parallelcluster-monitoring/pcs-node.env`, which records the
  role.
- **Downloads and image pulls are tried again.** A node that can't reach
  GitHub fails, with a pinned version, after 50 s when its connections are
  refused, and after about 21 minutes when every attempt hangs until its
  limit. With `latest`, the lookup of the release fails first: after 15 s
  when its connections are refused, and after 105 s when its attempts
  hang, as since v3.3. A tag that GitHub can't serve for a while
  is no longer taken for a missing tag: the installer tries a branch of
  that name only when GitHub answers that there is no such tag. Behind a
  proxy, a status that the proxy answers itself is tried again when it is
  408, 429 or 5xx. With any other, such as the 403 of an allow list that
  lacks the host, the download ends at the first attempt, with
  `ERROR: could not download <url> after 1 attempt: the proxy answered with HTTP status 403 (…)`.
  The installer pulls missing images itself, one after the other, before
  Compose starts the containers.
- **Ubuntu nodes wait for the package manager's locks,** for up to 10
  minutes, where the install failed at once.
- **A GPU node whose image has the NVIDIA Container Toolkit keeps that
  version,** at boot and in an AMI build. The installer no longer runs the
  package manager for it, so it no longer brings a newer toolkit.
- **On Enterprise Linux 9 and 10, the key of Docker's repository is
  downloaded with four attempts,** and imported from the downloaded file.
  v3.4.5 and v3.5 let `rpm` fetch the key, three times on Enterprise
  Linux 9 and once on Enterprise Linux 10. A key that can't be downloaded
  or imported stops the install, as in those two releases, now with
  `Could not download Docker's GPG key from <url>: <error>` for the
  download.
- **Every install takes a few seconds longer:** the check of the
  containers waits 10 s on a head or login node and 3 s on a compute
  node. On a node where a container's earlier starts failed and nothing
  holds its port now, it waits up to 65 s more, for Docker to start the
  container again.
- **Packages and files.** `bc` and `curl` are no longer installed.
  Scripts that an earlier release copied to `/usr/local/bin` stay there,
  and no new ones are copied in bulk. On Ubuntu the install log names
  `ubuntu.sh` in place of `ubuntu22.sh`, `ubuntu24.sh` or `ubuntu26.sh`,
  and the lines `NVIDIA GPU detected — installing nvidia-container-toolkit`
  and `Fast path: jq and bc already present` have changed. If you watch
  the log for them, change the pattern. An AMI build on a Rocky Linux
  image adds `rocky` to the `docker` group, where it added `root`.
- **A new alert, `MonitoringVersionSkew`.** A day after the upgrade of the
  head or login node, it lists the compute nodes that still install an
  earlier release: they report no version. It clears when they install
  this release. Compute nodes that install this release with a copy of
  `post-install.sh` from an earlier one, as a copy in Amazon S3 or a
  `Script` URL that names an earlier tag, report the version `unknown`,
  and the alert lists them until that copy or URL is this release's
  ([Installed versions](README.md#installed-versions)). From then on it
  also lists compute nodes on a newer release than the head or login
  node: after the next release, the nodes of queues that install
  `latest`, until the head or login node is upgraded. No Alertmanager is
  configured, so no notification is sent.
- **A new dashboard, Monitoring Health, and new files:**
  `/var/lib/prometheus/node-exporter/monitoring_version.prom` on every
  node, `/opt/aws-parallelcluster-monitoring/.installed-ref` on nodes
  that download the tree, and
  `/etc/aws-parallelcluster-monitoring/proxy.env` on every head and login
  node, empty without a proxy.
- **A node whose install environment names a proxy now saves it and uses
  it,** for later runs and for the stack's calls to AWS: EC2 service
  discovery, CloudWatch, the cost collector and the two jobs that read
  Parameter Store. Grafana takes the proxy for everything that it sends
  out, so also for a sign-in with Cognito SSO. A head or login node that
  has such a variable and also a direct route needs the proxy to allow
  the AWS endpoints of
  [Network requirements](README.md#network-requirements) and, with
  Cognito SSO, the user pool's domain, or the saved file removed:

  ```bash
  sudo rm -f /etc/aws-parallelcluster-monitoring/proxy.env
  sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
  ```

  When an image pull fails on a node that knows a proxy and whose Docker
  daemon has none, the installer gives Docker the proxy and restarts it.
  A proxy address with a user name or a password is not saved.
- **AWS PCS clusters with IPv6 networking get their Slurm panels:** the
  job panels showed "No data" on v3.5, and 0 up to v3.4.5.
- **A GPU node that once got `DCGM_EXPORTER_IMAGE` keeps that image** at
  later installs, until
  `/etc/aws-parallelcluster-monitoring/dcgm-exporter.env` is deleted. A
  value with other characters than letters, digits and `. _ / : @ -`
  stops the install.
- **Five new options, all off by default:** `--imds-root-only`,
  `--proxy=URL`, `--prometheus-memory-limit=SIZE`,
  `--dcgm-exporter-image=IMAGE` and `--no-gpu-profiling`. A
  `post-install.sh` of an earlier release stops at them with exit status
  2, so pass them only with v3.6 or later, or with `latest`.

### Left for later releases

- Several AWS PCS login nodes: scraping and listing the other login nodes
  from the one that runs the stack, and choosing that one automatically.
  This release documents how to run them.
- One EC2 discovery shared by the scrape jobs of a node. The interval
  alone removes five calls of six.
- An alert when Prometheus nears its memory limit.
- Registries without limits on anonymous pulls, for the container images.
- A proxy that needs a user name or a password, and one that re-signs
  TLS.
- More copies of the same logic: the calls to the instance metadata
  service, the platform detection of the password script, and three
  node-detail dashboards.

### Validation

This release was validated live on 2026-12-19 and 2026-12-21 in us-east-1,
in three rounds. The results below are the second round's, on this release
as it is built on v3.5, unless a line says that they are the first or the
third round's. The third round ran on the final build. Of the files that a
node runs or reads, that build differs from the second round's in one line
of nginx's configuration, the IPv6 listener of port 443, and in comments,
so the third round ran the checks of the web entry again. The second round
ran on seven clusters, and on two EC2 instances that stood in for Amazon
RES desktops. The ParallelCluster head nodes and the AWS PCS login nodes
had Amazon Linux 2023, the ParallelCluster ones with `Imds.Secured: true`
and CloudWatch logs on:
- ParallelCluster 3.16.3, native Slurm metrics, a c6i.large head node, and
  four queues with one static node each: a c6i.large and a g4dn.xlarge with
  a Tesla T4 on v3.5, and a c6i.large and a g4dn.xlarge that install this
  release, the second with `--no-gpu-profiling` and
  `--dcgm-exporter-image`. The head node was created with v3.5, got Amazon
  RES discovery turned on, and was upgraded in place;
- a second cluster of that shape, from the first round: its head node was
  created with v3.4.4, had run the first round's build of this release, and
  still had the Pushgateway container that v3.4.4 created. Two of its
  queues install v3.4.4. It was upgraded in place;
- AWS PCS, Slurm 26.05, IPv6 networking, the AWS PCS sample AMI for Amazon
  Linux 2023, with c6i.large login nodes: one from a launch template,
  created with v3.5 and upgraded in place; the first round's, created with
  v3.4.4, which still had a Pushgateway container and was upgraded in
  place; and one in standard configuration, which installed this release
  from the README's node lifecycle action with `--imds-root-only`. The
  compute nodes ran this release's installer at their first boot: a
  c6i.xlarge from a launch template, one from the README's node lifecycle
  action for compute nodes, and one from a launch template with the tag
  `monitoring-role=Login`, in a queue of its own;
- two clusters of ParallelCluster 3.16.3 behind a proxy, with the Slurm
  exporter path and a static c6i.large compute node: the nodes' subnet had
  no route out of its VPC, a Squid proxy in another subnet was the only way
  out, and both nodes had `Networking/Proxy/HttpProxyAddress`. The first
  round's cluster had its c6i.large head node put on v3.5 and upgraded in
  place. The other was created with this release, with
  `--prometheus-memory-limit=6GB` on its c6i.xlarge head node, from the
  README's example;
- two clusters of ParallelCluster 3.16.3 with the Slurm exporter path, a
  c6i.large head node and no compute node, created without the stack: each
  installed this release with the upgrade command, next to another
  node_exporter on port 9100;
- two stand-in instances, installed with the README's command for an Amazon
  RES desktop: one with Rocky Linux 9.9, and one with Amazon Linux 2023
  behind the proxy.

The upgrades that the Upgrade notes describe started from v3.5. Behind the
proxy the head node installed it from its tag: v3.5 can't pull its images
there by itself, so the Docker daemon got the proxy by hand first, and
v3.5's upgrade command ran with `sudo -E`, which keeps the proxy variables
of the login shell. The other two nodes had installed v3.5 as it was three
commits before its tag. Those commits change the release notes, the version
that the docs and three example files name, and a unit test, and no file
that a node runs or reads.

The third round ran on four of these clusters. On the two ParallelCluster
clusters with native Slurm metrics, the head nodes ran the second round's
build and were upgraded in place, one of them with IPv6 switched off by
sysctl. That node was then booted with a kernel argument that removes IPv6,
and booted again without it. On the AWS PCS cluster, the first round's
login node ran the second round's build and was upgraded in place, and a
new login node from a launch template installed v3.5 from its tag, with the
user data that v3.5's README prints, and was upgraded in place too. The
head node of the first round's cluster behind the proxy ran the second
round's build and was upgraded with the notes' proxy line. An EC2 instance
in the AWS PCS cluster's subnet, in a security group of its own that the
login nodes' security group doesn't admit, stood in for a client that a
node's security groups don't admit.

The first round ran on 2026-12-19, on this release as it was built on
v3.4.4, with upgrades from v3.4.4. It found eight defects, which are
corrected (below). v3.4.5 and v3.5 were published after it, and this
release was put on top of them. The second round ran again the checks that
a correction or the new base touches. Some results are the first round's,
and were not taken again. For Ubuntu and apt's locks, the EFA collector,
the `monitoring-role` tag on an instance outside AWS PCS and a reboot under
`--imds-root-only`, the script that the check exercises is the same file in
both builds, and the function that waits for apt's locks is the same text.
The others are what an earlier release does on Rocky Linux 9, next to
another exporter and on AWS PCS with IPv6 networking, the requests of two
login nodes, a proxy address with a user name and a password in a variable,
and the two proxy commands on a compute node.

The commands of this section, and those that this release adds or changes
in the README, ran as printed: by the cluster's default user on the nodes,
by root for the user data and the desktop command, and from a workstation
for the AWS CLI, with the branch under test in place of v3.6 and the
placeholders replaced. The command that sets Prometheus's memory limit also
ran with `1GB`, `64MB`, `48MB`, `40MB` and `32MB`, and behind the proxy the
desktop command got the proxy for its `curl` and the option `--proxy`. The
test fixtures ran on the test nodes only: another node_exporter on port
9100 of nodes that had never run the stack; rules on the test proxy that
answered the requests for one host with 403 or with 503, or reset them; one
line in the hosts file of a test head node, for 50 seconds, that sent the
proxy's name to an address without a host; a `monitoring-role` tag with a
wrong value; log lines written to the log groups of the clusters behind the
proxy; and in the third round, IPv6 switched off on a test head node, by
sysctl and by a kernel argument. These checks passed:
- **The upgrade from v3.5.** On the ParallelCluster head node and on the
  AWS PCS login node, neither with a proxy, the upgrade command ended
  without an error in under 30 seconds, and recreated the `prometheus`
  container and no other. Probed four times a second, the landing page and
  Grafana's health endpoint answered every time, and Prometheus didn't
  answer for at most 1.7 seconds. The Verify commands then printed what
  Fixed describes. These nodes have 3,814 MiB of memory: the limit was
  1,907 MiB, Prometheus's own limit 90% of it, and the interval `1m`, in
  five discoveries on the head node, which has Amazon RES discovery on, and
  in two on the login node. On v3.5 they had printed `0`, `10s` and no
  version. Amazon RES discovery was still on after the upgrade, and with it
  turned off the third command counted three discoveries. An hour later the
  containers of both nodes had the start times of right after the upgrade,
  and on the head node the instance role's key had changed in between. In
  the third round, the AWS PCS login node that had installed v3.5 from its
  tag was upgraded to the final build the same way: without an error in
  under 30 seconds, with `prometheus` recreated and no other container, the
  landing page and Grafana's health endpoint answering every time, and
  Prometheus not answering for at most 1.1 seconds.
- **The upgrade behind a proxy.** On the head node on v3.5, Prometheus's
  EC2 service discovery found no node, cloudwatch-exporter and the cost
  collector timed out, the query of Cluster Costs' status returned -1,
  which the panel shows as "Not reporting", and Grafana's CloudWatch data
  source answered 504. The upgrade command with the notes' proxy line ended
  without an error in 29 seconds, saved the proxy, and recreated
  `prometheus`, `grafana` and `cloudwatch-exporter` and no other container.
  Grafana's health endpoint returned 502 for at most 6.6 seconds,
  Prometheus didn't answer for at most 2.7 seconds, and the landing page
  answered every time. Afterwards the three containers had the proxy
  variables, discovery found both nodes, cloudwatch-exporter and the cost
  collector worked, the data source was healthy for metrics and for logs,
  and 14 dashboards rendered without an error. Before the upgrade most
  panels of HeadNode Details, Compute Node Details and Cluster Costs had no
  data, and the page of Cluster Logs had not finished loading after 90
  seconds. The proxy that the Docker daemon had been given by hand was
  untouched. A compute node that ParallelCluster launched after the upgrade
  installed this release through the proxy.
- **Dashboards and series across the upgrade.** On the two nodes without a
  proxy, signed in as admin through nginx with a session cookie, every
  dashboard rendered without an error before and after the upgrade: 13 and
  then 14 on ParallelCluster, 12 and then 13 on AWS PCS. The new one is
  Monitoring Health. Run through Grafana before and after the upgrade, the
  508 panel queries of the ParallelCluster cluster returned the same
  series, none failed, and the label sets of `up` were the same. On AWS PCS
  none of the 329 queries failed, none lost a series, and no scrape job
  lost a metric name: 26 queries gained series, those that Slurm's own
  metrics feed. For two dashboards the comparison says less: 16 of the 17
  panels of Storage had no data before and after, because the Region had no
  FSx or EFS file system on that day, and 20 of the 27 panels of RES Node
  Details, because no instance carried the name of the test's environment.
- **Nodes with the containers of an earlier release.** On the head node and
  on the login node that v3.4.4 had installed, the upgrade command ended
  without an error in under a minute. It recreated the five containers,
  stopped and removed the Pushgateway's, and no check of the containers
  failed. Grafana returned 502 for at most 9.2 seconds, and `/pushgateway/`
  answered 404 afterwards. Both nodes had run the first round's build in
  between, so this is not the upgrade from v3.4.4 in one step.
- **Compute nodes of both releases.** The head node on v3.5 scraped the
  compute nodes that had installed this release, and the upgraded head node
  kept every metric name of the two compute nodes on v3.5. After the
  upgrade, ParallelCluster replaced a terminated node of a queue that
  installs this release, and AWS PCS one of a node group: each new node's
  install ended with `Done.`, its target was up, and it reported this
  release's version. With discovery once a minute, on ParallelCluster the
  old node's target had its last sample 25 seconds after the termination,
  and the new node's target its first sample 11 seconds after its launch.
- **Downloads and image pulls.** With the test proxy answering 503 to the
  request for the tree, the upgrade command logged two failed attempts with
  their waits, fetched the tree and ended with `Done.` after 42 seconds.
  With the 503 kept, it ended with exit status 1 after 51 seconds: three
  warnings, with waits of 5, 15 and 30 seconds, and the error that names
  the address, the four attempts and the proxy's status. With the proxy
  answering 403, it ended at the first attempt, with the address, the one
  attempt and the proxy's status, and made no request for a branch of that
  name. With the connections to the proxy failing, it logged three failed
  attempts, fetched the tree and ended with `Done.` after 81 seconds. On a
  head node with no way out and no saved proxy, the same download timed out
  four times and the command failed after 110 seconds. Where the proxy
  reset a connection, the installer tried again. During these runs the
  stack kept answering. The warnings of the tree's download were in the
  command's output and not in the install log, as the Check says. An
  installer run on the node without a way out failed the same way at the
  Slurm exporter's download, and its error named that address. An image
  pull that the proxy refused twice was tried again after 15 and after 45
  seconds, and then succeeded.
- **AWS PCS with IPv6 networking.** On v3.5 the API gave the controller an
  IPv6 address and an empty IPv4 one, the install ended with `Done.`, the
  five Slurm targets were `:6817` and down, and Cluster Summary and Slurm
  Detail read "No data" in their four job panels while `squeue` showed 1
  job running and 3 pending. After the upgrade the five targets were at the
  controller's IPv6 address and up, and the four panels showed 1 and 3. In
  the third round the new login node on v3.5 read "No data" in the four
  panels too, with 1 job running and 3 pending, and in none of them after
  its upgrade.
- **A `monitoring-role` tag that names no role, on a node that AWS PCS
  launched.** On the node from the launch template with the tag `Login`,
  the user data failed with the message of Fixed, and the node had no
  Docker and no container. AWS PCS made the node group `ACTIVE` without an
  error, Slurm had the node as idle, and a job ran on it to its end. The
  error line was in `/var/log/amazon/pcs/bootstrap.log` and in `journalctl
  -t user-data`, which the default user could read, and not in
  `/var/log/cloud-init-output.log`. `cloud-init status --long` named the
  failed `scripts-user` module. On the login node the node's port 9100
  target was down, and `ComputeNodeNotMonitored` went from pending to
  firing for it after 15 minutes.
- **Containers that don't stay up.** On a head node with another
  node_exporter on port 9100, this release ended with exit status 1, and
  its last lines named the container, port 9100, the process that held it
  and the container's last log lines. Run again with the port still taken,
  right after one of Docker's starts of the container had failed, it failed
  the same way, without a wait. Then that process was stopped right after
  such a failed start, when Docker waits 60 seconds before its next one.
  The same command, 8 seconds later, logged that the container was not
  running yet and that nothing listened on port 9100, waited 35 seconds
  until Docker had started the container, and ended with `Done.`. On the
  other head node Docker's start came between the installer's two looks at
  the container, and the command ended with `Done.` without a wait. On the
  stand-in for a desktop with such an exporter, the install ended with
  `Done.` and one warning with the same names, which `journalctl -t
  aws-parallelcluster-monitoring` printed too, as the default user. With
  the process stopped, the command run again waited 20 seconds for Docker's
  start and ended with `Done.`, without a warning.
- **A fresh install.** On that other head node, once its install had ended
  with `Done.`, the Verify commands printed what Fixed describes, with
  three discoveries, 14 dashboards rendered without an error on the Slurm
  exporter path, Cluster Costs read OK, and the checks of "No regression"
  below passed. The cluster that was created behind the proxy and the login
  node from the node lifecycle action, where 14 and 13 dashboards rendered,
  were fresh installs too.
- **Rocky Linux 9.** On the stand-in with Rocky Linux 9.9 and no Docker,
  this release ended with `Done.` at its first run: the tree belonged to
  `rocky`, `rocky` was in the `docker` group, Docker's repository checked
  signatures, and its five packages were signed with Docker's key.
- **Clusters behind a proxy.** The creation of the cluster with this
  release completed. Both install logs had the line that names the proxy,
  and the line that the Docker daemon got it after a pull had failed
  without it. The Check printed the six lines of the saved file, the Docker
  daemon's proxy, and five targets up and one down, port 9400 of the
  compute node, which has no GPU. Each of the three EC2 discoveries went
  through the proxy, the head node's own included, cloudwatch-exporter
  scraped without an error, the cost collector's run had no failed stage,
  the job that reads the admin password ended without an error, and
  Grafana's CloudWatch data source was healthy for metrics and for logs.
  The proxy variables were in the three containers and in no other. With
  the saved file removed by the command of the Upgrade notes, on the head
  node whose only way out is the proxy, the three containers were recreated
  without the variables: discovery found no node, and cloudwatch-exporter
  and the cost collector timed out. The upgrade command with the notes'
  proxy line then saved the proxy and recreated the three containers, and
  the stack worked again. Of 25 installer runs on that node, the seven that
  changed the saved proxy recreated these three containers, and the
  eighteen others none. Later runs without a proxy variable used the saved
  proxy. On the instance behind the proxy, with no proxy variable,
  `--proxy` made the install work: the pull failed, the Docker daemon got
  the proxy, the pull succeeded, and node_exporter answered. There the
  README's two commands for a desktop, which set and remove the saved
  proxy, ended with `Done.`, and the two for a cluster node changed the
  file and ended with `Cannot detect platform`, as the README says. On the
  head node the command that sets the proxy worked as printed, also with
  another address. The requests of the installer and of the stack in the
  proxy's log went to hosts that the README lists, and those of
  ParallelCluster's own services to five more. At its first start with the
  proxy, on the new head node and on the upgraded one, Grafana downloaded
  the Metrics Drilldown app from `grafana.com` and
  `storage.googleapis.com`, 4.5 MB, and asked `grafana.com` nothing more in
  the hour that followed. Cluster Logs showed log lines of a test fixture:
  the clusters' own log groups were empty, because ParallelCluster's
  CloudWatch agent doesn't use the proxy.
- **Prometheus's memory limit.** With `6GB` and with `1GB`, the command of
  the Upgrade notes recreated the `prometheus` container with that limit
  and saved it, and nginx and Grafana answered throughout. At `64MB`
  Prometheus kept running, with about 7,100 series: the container used 51
  to 56 MB. At `32MB` the installer ended after 67 seconds with exit status
  1 and the first of the README's three lines, which names the limit of 32
  MiB. The Check printed `true` and a count that grew, slurmctld kept its
  process and answered, and nginx, Grafana and the other containers kept
  running without a restart. At `40MB` the result was the same. At `48MB`
  the installer failed the same way, and seven seconds later Prometheus got
  through a start and ran on at the edge of the limit: the Check then
  printed `false 9`, and the next installer run ended with `Done.`. Over
  the three sizes the kernel's log had 35 "Memory cgroup out of memory"
  lines, all for Prometheus, and none for the node as a whole. After the
  saved file was deleted and the installer had run again, the default limit
  was back, Prometheus was ready, and its data from before the test was
  there, with gaps of 205 and 265 seconds. `6G` stopped the installer with
  its message and changed nothing. As an option of `post-install.sh`,
  `--prometheus-memory-limit=6GB` set the limit at the creation of a
  cluster, from the README's example for ParallelCluster, and on two
  running head nodes, from its user data example: the first Verify command
  printed `6442450944`, and a later run without the option kept the limit.
- **EC2 service discovery.** In ten minutes with Amazon RES discovery on,
  Prometheus refreshed its EC2 discoveries 300 times before the upgrade and
  50 times after it, without a failure: the head node's own discovery,
  which v3.4.5 added, 60 times and then 10.
- **Installed versions.** Every node that installed this release reported
  its version, and the command of Added listed the versions per kind of
  node. After the upgrade of the head node, Monitoring Health showed its
  version, the versions that the nodes report, and the two compute nodes on
  v3.5, which report none. `MonitoringVersionSkew` was pending for those
  two, and not for the two on this release. On the second ParallelCluster
  cluster the alert fired 24 hours after it had become active, for the two
  compute nodes on v3.4.4. Its head node then ran the first round's build,
  whose rule has the same text, and the alert kept firing through the
  upgrade to this release. On AWS PCS, where every node ran this release,
  the alert's expression returned nothing.
- **The GPU options.** On the T4 node on v3.5, Nsight Compute failed with
  exit status 9 and `Profiling failed because a driver resource was
  unavailable` while dcgm-exporter ran, and worked while its container was
  stopped, with the README's two commands. On the node with
  `--no-gpu-profiling` it worked next to the exporter. That node's Check
  printed the image that `--dcgm-exporter-image` had named, and `0`. It
  exported 28 `DCGM_*` names, where the other node exported 38: exactly the
  ten profiling names were missing. A later installer run kept both
  settings and recreated no container. With the saved file deleted and the
  installer run again, as the README says, the node ran the pinned image
  and exported the 38 names.
- **`--imds-root-only`.** On the login node from the node lifecycle action
  the check printed `000` and `200`, and `200` twice on a login node
  without the option. An account without sudo and the account of EC2
  Instance Connect got no answer from the metadata service, the AWS CLI
  found no credentials as the default user and the node's role with `sudo`,
  and the unit was active with one rule each for IPv4 and IPv6. Twelve
  minutes later the stack still had what it needs: its credentials had been
  written again, the job that reads the admin password ended without an
  error, the cost collector's run succeeded, and the targets were up. A
  later installer run without the option kept the rule. The command of
  Added removed both rules, and the check printed `200` twice. After the
  README's command that updates a node group, AWS PCS replaced the node
  with one from the README's own arguments, which had no unit and no rule.
- **The README's blocks for AWS PCS.** The user data for a launch template,
  the node lifecycle actions for login nodes and for compute nodes, and the
  command that updates a node group ran as printed. Apart from the node
  with the tag `Login`, each node that they launched ended its install with
  `Done.` and held this release.
- **The new options.** v3.5's `post-install.sh` stopped at each of the five
  with exit status 2 and `unknown option`, and changed nothing. This
  release's stopped before any download, with exit status 2 and a message
  of its own, at a memory limit of `6G` or `0GB`, at a proxy address with a
  user name and a password or without a scheme, and at an image name with
  spaces. On a compute node, the command that sets the memory limit ended
  with `Done.` and saved nothing.
- **No regression.** On the four nodes that were upgraded without a proxy
  and on the fresh head node, v3.4.2's Verify commands, v3.4.3's Check
  commands, of which AWS PCS has the one of the reload, and the Verify
  commands of v3.4.4, v3.4.5 and v3.5 printed what those notes describe,
  and on the two nodes on v3.5 they had printed the same before the
  upgrade. Two lines differ from those notes, each by a later release's
  change. v3.4.4's list of ports has no 9091, since v3.4.5 turned the
  Pushgateway off by default. And on the GPU node with
  `--no-gpu-profiling`, v3.5's Verify command for GPU nodes printed
  `counters-no-profiling.csv`, the counters file without the ten metrics,
  where the GPU nodes without the option printed `counters.csv`, as v3.5's
  notes say. v3.4.4's check of Amazon RES discovery printed `1` and the
  name before and after the upgrade, its commands turned discovery off, and
  the README's command turned it on again, without recreating a container.
  On the two nodes that were upgraded from v3.5 without a proxy, the
  landing page, the redirect from `http://`, Grafana's health and login
  pages, `/prometheus/` (200 on the node and through SSM port forwarding,
  403 through the node's private address), and `/pushgateway/` and
  `/slurmexporter/` (nginx's 404) answered as before the upgrade. On the
  ParallelCluster head node that was upgraded from v3.5, EC2 service
  discovery had the compute nodes, cloudwatch-exporter scraped without an
  error, and the queries of Cluster Logs answered, before and after the
  upgrade. In the third round, the landing page, the redirect, Grafana's
  pages, `/prometheus/`, `/pushgateway/` and `/slurmexporter/` answered the
  same before and after the upgrade on every node that it upgraded, and
  v3.4.2's, v3.4.4's and v3.4.5's Verify commands printed the same on the
  ParallelCluster head nodes.
- **Tests.** The installer harness's full matrix passed on the builds of
  the second and the third round, with 104 runs each. The head node stack
  smoke test passed on the final build with 64 checks, which include HTTPS
  over IPv6 and a node with IPv6 switched off. On GitHub, the seven
  required checks, the new `Head node stack smoke test`, the installer's
  full matrix and code scanning passed on the commits of the second and the
  third round.
- **In the third round: HTTPS over IPv6.** On the AWS PCS login node on
  v3.5 and on the one with the second round's build, a compute node's HTTPS
  requests to the login node's IPv6 address failed to connect, those to its
  IPv4 address were answered, and the check of Fixed printed `000` twice.
  Each upgrade reloaded nginx, whose container kept its start time, and the
  landing page and Grafana answered on every probe. From the second round's
  build the upgrade recreated no container, also behind the proxy with the
  notes' proxy line. After each upgrade `ss` listed one more listening
  socket, `[::]:443`, and no other change. From the compute node, over IPv6
  as over IPv4, the landing page, the redirect from port 80, Grafana's
  sign-in page and its health endpoint answered, and a caller without
  credentials got 401 from Grafana's API, 403 from four paths of Prometheus
  and 404 from the Pushgateway, which was off: 30 requests, each with its
  expected answer. The check printed `200` and `401`, and the admin signed
  in at `::1` and at the login node's IPv6 address. With the Pushgateway
  turned on by the README's command, the install ended with `Done.`,
  `/pushgateway/` answered the node itself, and the compute node got 403
  there over both families. From the stand-in instance, the check of
  `docs/public-access.md` timed out with `000` at both login nodes, and
  from the compute node, which the login nodes' security group admits, it
  printed `200`. On the ParallelCluster head node with IPv6 on, which has
  no global IPv6 address, the check printed `000` twice before the upgrade
  and `200` and `401` after it, also in a login shell, and a compute node
  got the same 15 answers over IPv4 before and after. On the head node
  behind the proxy, it printed the same in a login shell of the default
  user, which has ParallelCluster's proxy variables, and the proxy logged
  no request for `::1`. Signed in as admin through nginx, every dashboard
  rendered without an error before and after the upgrade: on these two head
  nodes and on the login node with the second round's build, 14, 14 and 13,
  each with the same panels without data, and on the login node on v3.5, 12
  and then 13. SSM port forwarding reached nginx from 127.0.0.1 throughout.
- **In the third round: a node without IPv6.** On the other ParallelCluster
  head node, with IPv6 switched off by `net.ipv6.conf.all.disable_ipv6=1`,
  the upgrade command ended without an error and recreated no container,
  and nginx listened on port 443 over IPv6 too, where nothing could reach
  it. The landing page, Grafana and Prometheus answered on every probe, the
  web entry's answers over IPv4 were those of before, and the check of
  Fixed printed `000` twice, as Fixed says. An installer run and a restart
  of nginx with IPv6 still off worked too: the landing page answered about
  half a second after the restart began. With IPv6 on again, the check
  printed `200` and `401`, without a restart. Booted with `ipv6.disable=1`,
  the node had no IPv6 address family, and nginx didn't start: its log had
  `socket() [::]:80 failed (97: Address family not supported by protocol)`.
  The installer then ended after about a minute with exit status 1 and
  `nginx is not serving https://127.0.0.1/ after 60 s; another process may
  hold port 80 or 443`, a line that names another cause than nginx's own
  lines above it. With the kernel's argument removed and a reboot, the
  stack ran again, and the installer ended with `Done.`.
- **In the first round: Ubuntu and apt's locks.** On Ubuntu 24.04, with the
  lock of the package lists held by another `apt-get`, v3.4.4 ended with
  exit status 100 after 1.1 seconds. This release logged its wait six
  times, 10 seconds apart, went on when the lock was released after 60
  seconds, and ended with `Done.`. Started 5 seconds after the unattended
  upgrade, which held dpkg's lock for 94 seconds, the install waited 86
  seconds and ended with `Done.`. On Ubuntu 22.04 one install met both
  locks: it waited 120 seconds for dpkg's, then 60 seconds for that of the
  lists, and ended with `Done.`. The install logs had the lines that the
  Check names. The images were Canonical's, a week old for the unattended
  upgrade.
- **In the first round: earlier releases.** On a stand-in for a desktop
  with Rocky Linux 9.9 and no Docker, v3.4.4 ended with exit status 6 and
  `usermod: user 'ec2-user' does not exist`. On a head node with another
  node_exporter on port 9100, v3.4.4 ended with `Done.` while its
  `node-exporter` container restarted in a loop: four minutes later
  Prometheus had no cost and no Slurm snapshot series, and Cluster Costs
  read "Not reporting". On AWS PCS with IPv6 networking, v3.4.4 showed 0 in
  the four job panels while `squeue` showed 1 job running and 2 pending,
  where v3.5 shows "No data".
- **In the first round: the `monitoring-role` tag outside AWS PCS.** On an
  instance with instance metadata tags, with the values `Login`, `head` and
  an empty one, the README's user data for this release ended with exit
  status 1 and the message of Fixed, and the node had no Docker and the
  packages that it had before. With `none` it ended with exit status 0 and
  the one line, without Docker. With `compute` it ended with `Done.`, and
  node_exporter answered. v3.4.4 with `Login` warned `Unknown node type`
  and ended with `Done.`. As the user data of such an instance at its boot,
  the script failed, cloud-init reported it, and
  `/var/log/cloud-init-output.log` had the error line.
- **In the first round: the EFA collector.** On a c5n.9xlarge with one EFA
  device, v3.4.4's collector and this release's printed the same 23 series
  from the same counters, byte for byte: the first with 23 `cat` and 25
  `basename` calls, the second with none. node_exporter served the 23
  series.
- **In the first round: a reboot under `--imds-root-only`, and two login
  nodes.** After `scontrol reboot` the same instance came back, the check
  printed `000` and `200`, and the unit was active 2.5 seconds after boot,
  half a minute before the network. With the stack on a second login node,
  slurmctld answered 36.2 requests a minute where it had answered 32.2: one
  more node query, job query, statistics query and partition query a
  minute.
- **In the first round: more of the proxy.** A proxy address with a user
  name and a password in a variable was not saved, with its message. On the
  cluster's compute node, the commands that set and that remove the saved
  proxy worked as printed.

The first round found eight defects, which are corrected in this release.
These notes said that the upgrade recreates three containers, where it
recreates one on a node without a proxy. A download that a proxy refused or
couldn't forward was not tried again, and its failure named neither the
address nor the status. After the process on a container's port was
stopped, the installer could fail once more, inside Docker's wait before
its next start. The two commands for the saved proxy failed on a RES
desktop, for which the README now prints two of its own. The docs didn't
say that AWS PCS lets a node join the cluster when the user data of its
launch template fails, or where that failure shows, and named
`/var/log/cloud-init-output.log` for the output of such a node. Network
requirements lacked `storage.googleapis.com`. And the Check of the retries
named the install log for the tree's download. The second round's checks
above ran on the corrected release.

The second round found two errors in the texts of this release, which are
corrected too. The entry of Fixed, its line in the Upgrade notes and the
README's table of the installs that now fail said that the job panels read
0 before the fix for IPv6 networking. That holds up to v3.4.5: on v3.5 the
four panels read "No data", since v3.5's Slurm stats no longer read 0
without a Slurm source. And the README named the eight panels that
`--no-gpu-profiling` leaves empty by their titles of before v3.5, which
rebuilt GPU Node Details. It now names them by the titles of this release's
dashboard. Neither the second nor the third round looked at these panels
for the node with the option: the first round saw the eight panels of its
build empty for that node. Neither correction changes a file that a node
runs or reads.

The third round found no defect.

One more change came out of the validation, before the first round's first
check: GitHub's code scanning flagged a comparison in a new unit test,
which now compares the host of an address. No node runs it.

Not validated live: a real Amazon RES environment, and a desktop as a
target of a head node with Amazon RES discovery on; RHEL 8's refusal; with
this release as it is built on v3.5, what the lines above give as the first
round's: Ubuntu, the EFA collector, the `monitoring-role` tag outside AWS
PCS, a reboot under `--imds-root-only`, the requests of a second login
node, a proxy address with a user name and a password in a variable, and
the proxy commands on a compute node; the upgrade from v3.4.5 or an earlier
release in one step; on ParallelCluster, the upgrade of a head node that
installed v3.5 from its tag, without a proxy, and the upgrade from v3.5 to
the final build in one step, which the third round made on AWS PCS; an AWS
PCS cluster whose API gives no address for the Slurm controller, which the
harness covers, and a subnet with IPv6 only; HTTPS over IPv6 from a client
outside the VPC, for which a stand-in in the subnet stood in, and from a
browser: the renders went through SSM port forwarding, and the sign-in at
an IPv6 address was made with Grafana's API; a security group rule that
admits an IPv6 address range on port 443, and the load balancer of
`docs/public-access.md`; a ParallelCluster head node with a global IPv6
address; SSM port forwarding whose connection to nginx comes from `::1`; a
node that installs the final build from nothing: the fresh installs ran the
second round's build, and the third round started nginx anew with the final
configuration, at a node's boot and with IPv6 switched off; an earlier
release on a kernel without the IPv6 address family; a failed install at a
cluster's creation or at a compute node's boot on ParallelCluster, and a
node lifecycle action that fails on AWS PCS: the failures were provoked by
hand on running nodes, and as user data on AWS PCS; a container that
doesn't stay up on a ParallelCluster compute node, a container other than
`node-exporter` whose port is taken, and a container that Docker doesn't
start within the installer's wait; a proxy on AWS PCS, with the README's
two examples for it, and a `post-install.sh` hosted in Amazon S3 behind a
proxy; a proxy that needs credentials or re-signs TLS; a node with a proxy
in its environment and also a direct route; the removal of the saved proxy
on a head node with another way out; GPU nodes, Ubuntu and Enterprise Linux
behind a proxy; Cluster Logs with a cluster's own log lines behind a proxy;
a download that GitHub or a registry answers with 408, 429 or a 5xx, for
which the proxy's own 503 stood in, a reset by a proxy that is followed by
an attempt that succeeds, and a failure of the downloads of the Compose
plugin, of Docker's key and of the NVIDIA Container Toolkit;
`--compute-failure=continue`; Prometheus at its memory limit on a large
cluster, where the limit was reached on purpose with a small value;
Prometheus's own memory limit under cgroup v1; a Prometheus that the limit
stops during the installer's check of the containers or its last reload,
with the README's second and third lines for it, and the upgrade of a
Prometheus that already uses more than 80% of the default; the README's
examples of `--prometheus-memory-limit` for an AWS PCS node lifecycle
action, of `--proxy` for AWS PCS and of the two GPU options, whose nodes
got them in another form; a node that reports the version `unknown`; the
eight panels of GPU Node Details for a node with `--no-gpu-profiling` in
this release's dashboard, and NVIDIA Nsight Systems, for which Nsight
Compute stood in; `--imds-root-only` on another operating system than
Amazon Linux 2023, a sign-in with EC2 Instance Connect under it, a unit
that fails at boot, and a reboot after it is turned off; other login nodes
with `--role compute`; the figures of `docs/slurm-metrics.md` for clusters
with many jobs, which were measured on a development host; the Storage
dashboard with a file system, since the Region had none in the second and
third rounds; a head node on Ubuntu, RHEL 9 or Amazon Linux 2, and RHEL 10,
Rocky Linux 10 and Ubuntu 26.04 on any node, where the harness's full
matrix runs the installer; arm64; GPUs other than a Tesla T4, nodes with
several GPUs, and GPU nodes on AWS PCS; nodes with more than one EFA
device, and EFA counters under traffic; the AMI build, a boot from a custom
AMI and the offline boot mode, which the harness covers with stand-ins;
registry pull limits, and a scale-out behind one NAT address;
ParallelCluster 3.14 and 3.15, login node pools, a sign-in through Amazon
Cognito, also on a node with a saved proxy, and the AWS GovCloud (US) and
China Regions.

## v3.5 — 2026-12-20

Bug fixes for the dashboards: figures that were wrong or empty now show the
right numbers, with their units. The Storage dashboard showed a steady read
of 105 MB/s as 26 to 79 MB/s, five times the EFS client connections, and
four utilization panels without data. Cluster Summary counted a node's CPUs
once for each of the node's partitions, showed an empty cluster when its
Slurm source was down, and read 0 jobs on ParallelCluster head nodes with
the Slurm exporter. Compute Node List added a row for every further job of
a node. GPU Health counted XID errors of any age as errors of the last hour,
and GPU Node Details opened on a terminated instance after a node was
replaced. Compute Node Details, RES Node Details, HeadNode Details and GPU
Node Details are rebuilt: every panel has a unit, where 67 panels showed raw
numbers. A `Name` tag in a ParallelCluster cluster's `Tags` no longer hides
the head node from Cluster Costs and from the rules. The stack's requests to
Amazon CloudWatch change: the Cluster Logs dashboard no longer refreshes on
its own, and the Storage dashboard's exporter lists the metrics every 11
minutes instead of every minute. The exporter now also asks for the
utilization of each file server and storage target of an FSx for Lustre file
system, so it sends fewer requests than v3.4.4 where these file systems are
small, and more where they are large: see the Upgrade notes. Upgrade every
ParallelCluster head node and AWS PCS login node. GPU compute nodes count
XID errors once they run this release: replace them, or upgrade them too.
The upgrade restarts Docker on a GPU compute node, so drain the node first.
Other compute nodes need nothing. The release before this one, v3.4.5, the
security follow-up of v3.4.4, has the dashboards, the Slurm rules and the
exporter's configuration of v3.4.4: what these notes say of v3.4.4 holds
for that release too, unless they say otherwise.

### Fixed

- **Upgrade.** Run this release's installer on each ParallelCluster head
  node and AWS PCS login node, and on each GPU compute node that should
  count XID errors without being replaced:

  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.5/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" v3.5
  ```

  On a head or login node that runs the release before this one, it
  recreates the cloudwatch-exporter container and no other. Grafana loads
  the new dashboards under their old addresses, Prometheus reloads its
  configuration and its rules, and the Slurm snapshot writes its new series
  at its next run, within a minute. From v3.4.4 or earlier, the Upgrade
  notes of the releases in between apply too. `latest` resolves to v3.5
  once it is released.

  On a GPU compute node, the installer restarts Docker, as at every run
  there, and Compose then recreates the nvidia-dcgm container and no other.
  The restart of Docker stops every container on the node. node-exporter
  and nvidia-dcgm start again by themselves. A container that a job started
  with `docker run` stops, and doesn't start again. So drain the node before
  the upgrade, or run it while no job uses Docker on the node, or replace
  the node instead.
- **Verify**, after the upgrade, on the head or login node:

  ```bash
  sudo docker inspect -f '{{range .Mounts}}{{if eq .Destination "/config"}}{{.Source}} {{.RW}}{{end}}{{end}}' cloudwatch-exporter
  curl -s 'http://127.0.0.1:9090/api/v1/query?query=cluster:slurm_cpus:sum' | grep -o '"state":"[a-z]*"' | sort
  curl -s 'http://127.0.0.1:9090/api/v1/query?query=cluster:slurm_source:up' | grep -o '"value":\[[^]]*\]'
  curl -s http://127.0.0.1:9100/metrics | grep -c '^slurm_snapshot_cpus{'
  ```

  1. The first command prints
     `/opt/aws-parallelcluster-monitoring/cloudwatch-exporter false`: the
     exporter reads its configuration from that directory, mounted
     read-only. v3.4.4 prints an empty line.
  2. The second prints `"state":"allocated"` and `"state":"idle"`, the two
     series of the rule behind CPUs Allocated and CPUs Idle. v3.4.4 prints
     nothing.
  3. The third prints `"value":[<time>,"1"]`: a Slurm source supplies data.
     It prints nothing while none does, and on v3.4.4.
  4. The fourth prints `4` on AWS PCS and on ParallelCluster with native
     Slurm metrics: the Slurm snapshot's four series of the cluster's CPUs.
     It prints `0` on a head node with the Slurm exporter, where the
     exporter supplies these figures, and on v3.4.4.

  On a GPU compute node, after the upgrade there:

  ```bash
  sudo docker inspect -f '{{join .Config.Cmd " "}}' nvidia-dcgm
  ```

  It prints `-f /etc/aws-parallelcluster-monitoring/dcgm/counters.csv`.
  v3.4.4 prints `-f /etc/dcgm-exporter/counters.csv`.
- **The Storage dashboard showed wrong throughput, IOPS, connection and
  capacity figures, and four of its panels never had data.**
  - **What was wrong.**
    - FSx Throughput, FSx IOPS and EFS Throughput applied `rate()` to
      CloudWatch's sums of a minute, which are not counters. With a steady
      read of 104.9 MB/s from an FSx for Lustre file system, the panel
      showed 26 to 79 MB/s. A steady read of 21 MB/s from an EFS file system
      showed as 0.
    - EFS Client Connections showed five times the count: 10 for 2 clients.
    - CPU Utilization, Disk IOPS Util %, FSx Disk Throughput Utilization %
      and FSx CPU Utilization % had no data. The exporter asked for these
      metrics by file system, and CloudWatch publishes them by file server
      and by storage target.
    - Free Capacity showed the free space of one storage target: half of
      the free space of a file system with two.
    - Storage (total) and EFS Storage Bytes lost an EFS file system
      between two datapoints of its size. EFS publishes the size every 15
      to 20 minutes, and the exporter asked for the last 10 minutes: a file
      system was missing from both panels for 3 to 4 of every 15 minutes,
      or for 8 to 9 of every 20.
    - A stat without data read 0, and a stat with several file systems
      didn't say which value belonged to which.
  - **Affected releases.** v2.6 to v3.4.5, on ParallelCluster and AWS PCS,
    wherever the Region has an FSx for Lustre or EFS file system.
  - **The fix.**
    - The throughput and IOPS panels show CloudWatch's sum of a minute
      divided by 60. The exporter asks for one minute of data, so it no
      longer repeats a datapoint for 10 minutes: EFS has byte figures only
      for the minutes with traffic, and one minute of writing now shows as
      one minute. An EFS file system without traffic reads 0.
    - EFS Client Connections is the count of one minute.
    - The exporter asks for the utilization metrics with the dimensions
      that CloudWatch publishes. Each panel shows the busiest file server
      or storage target of each file system, in percent.
    - Free Capacity is the free space of the file system.
    - The exporter asks for 30 minutes of an EFS file system's size and
      shows the newest datapoint, with the same number of requests. So
      Storage (total) and EFS Storage Bytes show each file system without
      a gap, with a size that is 10 to 40 minutes old.
    - Every stat names each value by its file system ID, and reads "No
      data" without data. Every panel has a description with its
      CloudWatch metric, its statistic and its delay, and a text panel at
      the top says which file systems are listed.
  - **Check.** The figures are about 11 minutes old. For a minute of
    steady traffic, the read series of FSx Throughput equals the Sum of
    `DataReadBytes` that the CloudWatch console shows for that minute, with
    a period of 1 minute, divided by 60. Free Capacity equals the available
    space that `lfs df` prints for the file system on a client.
- **Cluster Summary counted a node's CPUs once for each partition of the
  node.** CPUs Allocated, CPUs Idle, CPU Allocation and Idle CPU-hours (last
  24h) summed the CPU counts of the partitions. With a node in two
  partitions, CPUs Allocated read 4 for 2 allocated CPUs.
  - **Affected releases.** v2.12 to v3.4.5, on clusters where a node
    belongs to several partitions: on AWS PCS, a compute node group in
    several queues. Both platforms, with native Slurm metrics and with the
    Slurm exporter.
  - **The fix.** These panels read a new rule, `cluster:slurm_cpus:sum`,
    which counts each node once. On AWS PCS and on ParallelCluster with
    native metrics it reads two new families of the Slurm snapshot. With
    the Slurm exporter it reads the exporter's own totals. `sinfo`'s idle
    CPUs include those of powered-down nodes, and CPUs Idle leaves them
    out. Only while the Slurm snapshot is unavailable, a node in several
    partitions still counts once in each. The Partitions table of Slurm
    Detail and Top partitions keep counting a node in each of its
    partitions, as `sinfo` does per partition.
  - **Check.** `sinfo -h -o %C` prints the cluster's allocated, idle, other
    and total CPUs. CPUs Allocated equals the first figure. CPUs Idle
    equals the second, less the CPUs of the powered-down nodes. With the
    Slurm exporter, the free CPUs of a draining node count as allocated.
- **With its Slurm source down, Cluster Summary and Slurm Detail showed an
  empty cluster.** Within 2 to 3 minutes the panels read 0 nodes, 0 CPUs
  and 0 jobs, as for a cluster without nodes, and no panel said whether the
  Slurm data was current. The two pending-reason panels of Slurm Detail
  then named the Slurm snapshot as the cause, whatever the source was.
  - **Affected releases.** v2.1 to v3.4.5 for Cluster Summary, v2.3 to
    v3.4.5 for Slurm Detail, on both platforms.
  - **The fix.** A Slurm stat without a result reads "No data". It fills
    an empty result with 0 only while the source of its own figure
    answered: the five node figures of Cluster Summary while Total Nodes
    has a value; the job stats while slurmctld's jobs endpoint answered
    Prometheus's last scrape; the four scheduler stats of Slurm Detail
    while its scheduler endpoint did; and, on a head node with the Slurm
    exporter, the job and scheduler stats while the exporter's last scrape
    held the nodes' CPU totals. A new stat at the top of both dashboards,
    **Slurm data**, reads Current while a Slurm source supplies data, and
    Missing otherwise. That source is the Slurm exporter on a head node
    that runs it, and there a stopped exporter and a stopped slurmctld both
    read Missing. Elsewhere it is the Slurm snapshot or slurmctld's native
    metrics. There, after slurmctld stops, the job and scheduler stats read
    "No data" from Prometheus's next scrape, within about a minute. The
    node and CPU stats keep the snapshot's last figures, and Slurm data
    reads Current, for up to about 3 minutes. Then every Slurm stat reads
    "No data". The two stats over 24 hours keep their value. The empty
    pending-reason panels read "No pending jobs, or no Slurm data: see
    Slurm data".
  - **Check.** The third Verify command prints the value 1, and Slurm data
    reads Current.
- **Compute Node List showed an almost empty row for every further job of
  a node, and kept old jobs when `squeue` failed.** A node with three jobs
  had three rows, two of them with a job and no gauges. When the Slurm
  snapshot stopped or its `squeue` failed, the table kept the jobs of the
  last good run. Two columns had no heading.
  - **Affected releases.** v2.12 to v3.4.5, on both platforms.
  - **The fix.** The table has one row for each node. The columns Job ID,
    User and Job Name are replaced by Jobs and Users, the number of jobs on
    the node and of their users. A new table below, **Jobs on compute
    nodes**, has one row for each job on each node. Both show jobs only
    while the snapshot's job list is less than 150 s old. The columns
    without a heading are hidden: they held labels that only some of the
    table's queries return.
  - **Check.** On a node whose jobs are all running, the Jobs column equals
    the number of lines that `squeue -h -t RUNNING -w <node name>` prints.
    `<node name>` is Slurm's name of the node, as `sinfo -N` prints it in
    its first column. The table's Node Name is the operating system's host
    name: the same name on ParallelCluster, and another one on AWS PCS.
- **Slurm Detail had a panel and three columns that never had data.** The
  panel Slurm Licenses, and the columns CPU Limit, Mem Limit (B) and Job
  Limit of Account Quota Utilization, read series that no source exports:
  not the Slurm exporter, not Slurm's native metrics and not the Slurm
  snapshot.
  - **Affected releases.** v2.3 to v3.4.5, on every cluster.
  - **The fix.** The panel, its row and the three columns are removed. The
    table and its row are now **Account Usage**, and its description says
    that Slurm's account limits are not shown. The README no longer lists
    license usage.
  - **Check.** Slurm Detail has a row Account Usage, and no row License
    Usage.
- **On ParallelCluster head nodes with the Slurm exporter, six job panels
  read 0.** Cluster Summary's Jobs Running, Jobs Pending and Jobs Over
  Time, and Slurm Detail's Total Pending Now, Total Running Now and
  Suspended, read only the names of Slurm's native metrics. With 2 running
  jobs, Slurm Detail read 0 in Total Running Now and 2 in another panel of
  the same page.
  - **Affected releases.** v2.1 to v3.4.5 for Cluster Summary and v2.3 to
    v3.4.5 for Slurm Detail, on ParallelCluster head nodes that run the
    Slurm exporter: ParallelCluster 3.14, and later versions without
    `MetricsType`, which is what the quickstart creates.
  - **The fix.** With the Slurm exporter, these panels read its count of
    jobs per user and state. Jobs Completed, Jobs Failed and Failed
    (recent) still read 0 there, because the exporter has no such count,
    and their descriptions say so.
  - **Check.** Jobs Running equals the number of lines that
    `squeue -h -t RUNNING` prints.
- **Some node states were in no figure, or in the wrong one.** Cluster
  Summary's Nodes Allocated, Nodes Idle and Nodes Down/Drain left out
  reserved, maintenance, completing, rebooting and failing nodes, so the
  three didn't add up to Total Nodes: with one node in a maintenance
  reservation they added up to 5 of 6 nodes. The Partitions table of Slurm
  Detail counted reserved, maintenance and failing nodes as busy.
  - **Affected releases.** v2.1 to v3.4.5 for Cluster Summary, v2.3 to
    v3.4.5 for Slurm Detail, on both platforms.
  - **The fix.** Both dashboards put every `sinfo` state in one of five
    figures, which add up to Total Nodes: Nodes Allocated (Nodes Busy in
    Partitions) with `alloc`, `mix`, `comp` and `boot`; Nodes Idle with
    `idle` and `plnd`; Powered down with `idle~`; Nodes Down/Drain with
    `down`, `drain`, `drng`, `fail`, `failg`, `inval` and `unk`; and
    Reserved/other with every other state, such as `resv` and `maint`. Each
    panel's description names its states.
  - **Check.**
    `sinfo -h -N -o '%N %t' | sort -u | awk '{print $2}' | sort | uniq -c`
    prints the number of nodes in each state, each node once. The five
    figures of Cluster Summary add up to its Total Nodes.
- **Two scheduler panels of Slurm Detail said something else than their
  data.** "Backfill Cycles (since boot)" shows `sdiag`'s counter, which
  Slurm resets at midnight UTC by default. Backfill Cycles per Minute took
  the rate of a series whose name is not a counter's, so Grafana showed an
  info badge on the panel.
  - **Affected releases.** v2.3 to v3.4.5 for the title, v2.12 to v3.4.5
    for the badge.
  - **The fix.** The stat is "Backfill cycles (since sdiag's reset)", and
    its description says when the counter restarts. Backfill Cycles per
    Minute reads a new rule, `slurm_backfill_cycles_total`.
  - **Check.** The stat shows the count of Prometheus's last scrape, which
    is up to about a minute old. So it equals `Total cycles` under
    "Backfilling stats" in the output of `sdiag` once no backfill cycle has
    run for two minutes, and is up to a few cycles behind while cycles run.
- **GPU Health counted XID errors of any age as errors of the last hour,
  and couldn't show a GPU's first XID error.** Its XID panels read
  `DCGM_FI_DEV_XID_ERROR`, the code of a GPU's last XID error, which keeps
  its value. "GPUs with XID error (last 1h)" still read 1 two hours after
  one error. The graph showed changes of that code, so not a GPU's first
  error. "Recent XID events" listed each GPU with the time of viewing, so
  every viewing looked like a new event.
  - **Affected releases.** v2.4 to v3.4.5, for GPU nodes on both
    platforms.
  - **The fix.** dcgm-exporter now also serves
    `DCGM_EXP_XID_ERRORS_COUNT`, the number of XID errors in its window of
    5 minutes, and the three panels read it. The stat counts the GPUs with
    an error in the last hour. The graph, "XID errors (count in the
    exporter's 5-minute window)", has one line for each GPU and XID code.
    The table, "XID errors in the last hour", lists the GPU, the XID code,
    the highest count in 5 minutes, and when the error was first and last
    seen.
  - **GPU nodes must run this release.** A GPU compute node serves the new
    series after its next installer run: at the Upgrade above, or when the
    node is replaced. Until then the node reports no XID errors, whatever
    happened there. So the stat reads 0 only when every GPU of the fleet
    serves the new series. While one doesn't, and no other GPU has an
    error, it reads "Not all GPUs report" in place of 0.
  - **Check.** The command for GPU compute nodes under Verify.
- **With Amazon RES discovery on, the GPUs of RES desktops counted as the
  cluster's.** Cluster Summary's Total GPUs and Avg GPU Util, GPU Node
  List, GPU Health and the node selector of GPU Node Details read the GPU
  series of every scraped node.
  - **Affected releases.** v2.10 to v3.4.5, on clusters with RES discovery
    on and desktops with GPUs.
  - **The fix.** Cluster Summary's two figures and GPU Node List show the
    GPUs of the cluster's compute nodes. GPU Health and GPU Node Details
    have a selector, **Fleet**: Compute by default, and RES for the
    desktops. RES Node List shows the desktops' average GPU utilization, as
    before, and a click on that figure offers the desktop's page on GPU
    Node Details.
  - **Check.** Total GPUs equals the number of GPUs of the cluster's
    running GPU compute nodes.
- **GPU Node Details opened on a terminated instance after a node was
  replaced.** A replaced node keeps its host name and gets a new instance
  ID. The dashboard took the instance ID that sorts first. When that was
  the old one, 26 of its 36 panels read "No data" for a healthy node, for
  at least 2 hours and with any time range, and the page had no control to
  change it. RES Node Details chose its instance the same way.
  - **Affected releases.** v2.4.4 to v3.4.5 for GPU Node Details, v2.10 to
    v3.4.5 for RES Node Details. v3.0 fixed this in Compute Node Details
    only.
  - **The fix.** Both dashboards open on the instance that reported last.
    A click on a row of GPU Node List or RES Node List opens that row's
    instance.
  - **Check.** After a GPU node is replaced, the table Node and GPU model
    on GPU Node Details shows the ID of the running instance.
- **67 panels of the four node detail dashboards showed raw numbers
  without units.** Compute Node Details, HeadNode Details, RES Node Details
  and GPU Node Details kept panel options of Grafana 6, which the stack's
  Grafana ignores. Total RAM read `99089948672`, in red. Graphs had axes
  without units. GPU Node Details read 1 for Hostname and for Kernel. Used
  swap read NaN on a node without swap.
  - **Affected releases.** v1.0-rc1 to v3.4.5: the panels have had these
    options since then. RES Node Details exists since v2.10.
  - **The fix.** The four dashboards are rebuilt: see Changed. Every panel
    has a unit, and a check in CI now fails on a panel without one.
  - **Check.** On Compute Node Details, Total memory reads the node's
    memory in GiB, and Swap in use reads "No swap" on a node without swap.
- **Some rates were taken over windows shorter than their source's
  interval.** The EFA panels of Compute Node Details took rates over 1
  minute of counters that are written every 30 seconds: a steady 2.0 Gbit/s
  showed as 1.09 to 2.56 Gbit/s. GPU Node Details' NVLink errors were
  empty at the default time range. The CPU, disk and network graphs of the
  node detail dashboards showed the rate between the last two samples of
  each point, and so missed peaks.
  - **Affected releases.** v2.7 to v3.4.5 for the EFA panels, v1.0-rc1 to
    v3.4.5 for the others.
  - **The fix.** EFA rates and NVLink error rates are taken over 5
    minutes, so an EFA graph is steady and follows a change within 5
    minutes. The CPU, disk and network graphs take the rate over Grafana's
    rate interval, which covers every sample.
  - **Check.** With a steady transfer over EFA, EFA bandwidth shows a
    steady line.
- **A `Name` tag in a ParallelCluster cluster's `Tags` hid the head node
  from the rules and from Cluster Costs.** Prometheus took the label
  `instance_name` from the instance's `Name` tag. ParallelCluster sets
  `Name` to `HeadNode` on the head node, and a `Name` in the cluster's
  `Tags` replaces it there. The rules and dashboards that select
  `instance_name="HeadNode"` then found nothing: Cluster Costs read "Not
  reporting" while its collector worked, HeadNode Details was empty, and
  the panels that the Slurm snapshot feeds had no data or fell back to
  approximate figures. In v3.4.4 alone, Prometheus also dropped the head
  node's own Slurm and cost series at the scrape. Compute nodes keep their
  name and were not affected.
  - **Affected releases.** ParallelCluster clusters whose configuration
    has a `Name` key in `Tags`: Cluster Costs and HeadNode Details since
    v3.0, the Slurm snapshot's panels since v3.4. AWS PCS is not affected.
  - **The fix.** On ParallelCluster, `instance_name` comes from the tag
    `parallelcluster:node-type`, which ParallelCluster sets on every
    instance and which a cluster's `Tags` can't replace.
  - **Check.** On such a cluster, the Status of Cluster Costs no longer
    reads "Not reporting", and HeadNode Details shows the head node.

### Changed

- **Compute Node Details, RES Node Details, HeadNode Details and GPU Node
  Details are rebuilt.** They keep their addresses, their titles and the
  URL variables that links and bookmarks use. They show what the old ones
  showed, in rows, with new panel titles, a description and a unit on every
  panel. What reads differently:
  - **File systems.** A table lists every ext4 and xfs file system with its
    size, its available space and the share in use. It replaces the
    Mountpoint selector. The share in use counts the space that is not
    available to unprivileged users. The old graph counted from the free
    space, which includes the reserve of root.
  - **Inodes in use** is the share in use. The old series was the share
    that is free.
  - **EFA.** The EFA panels are in a row of their own, which has data only
    on instances with an Elastic Fabric Adapter. HeadNode Details has no
    EFA row.
  - **GPU Node Details.** The stats at the top are one figure for the
    node: the average utilization, the share of the framebuffer in use,
    the power of all GPUs together, the hottest GPU, and the average
    clocks, encoder and decoder utilization. The old stats had one value
    for each GPU, without a name. The row Each GPU has every GPU's values.
    A new selector, **Fleet**, names whose nodes its node selector lists:
    the cluster's compute nodes by default, or the RES desktops.
- **Powered-down nodes are no longer idle nodes.** Dynamic nodes that
  Slurm has powered down (`idle~`) have no instance. Cluster Summary shows
  them in a new stat, **Powered down**, and in a series of their own in
  Node States. Nodes Idle and CPUs Idle no longer count them, where they
  counted them since v2.12, as `sinfo` does. So the idle figures of Cluster
  Summary now describe the nodes that have an instance. Slurm Detail's
  Partitions has the same column, and its CPUs Idle column still counts the
  CPUs of powered-down nodes, as `sinfo` does.
- **Cluster Summary** also has the stats **Slurm data** and
  **Reserved/other**. Nodes Allocated also counts completing and rebooting
  nodes, Nodes Idle and Idle node-hours also count `plnd` nodes, and Nodes
  Down/Drain also counts failing and unknown nodes. Node States has seven
  series. Avg GPU Util reads "No GPUs" on a cluster without GPU nodes,
  where it read 0 %.
- **Slurm Detail.** The Partitions table has the columns Nodes Busy, Nodes
  Idle, Powered down, Nodes Down/Drain and Reserved/other. The columns "Avg
  Time (μs)" and "Total Time (μs)" of the two RPC tables are "Avg Time" and
  "Total Time", and each cell carries its unit.
- **GPU Health.** Besides the Fleet selector and the XID panels under
  Fixed: the five throttling panels show the share of time that the GPUs
  were throttled, from 0 to 100 %, where they showed microseconds per
  second without a unit. Their titles end in "(share of time)". The error
  rates have a unit, and every panel has a description. The XID stat reads
  "No GPUs" when the fleet has no GPU, and "Not all GPUs report" in place of
  0 while a GPU of the fleet serves no XID count.
- **Cluster Logs opens on the last hour and doesn't refresh on its own.**
  It opened on the last 12 hours and refreshed every 30 seconds. Each logs
  panel in view runs one CloudWatch Logs Insights query per load, which
  scans the cluster's whole log group over the time range: a visible tab
  ran 8 to 14 scans a minute. Its last panel is "All streams of the
  cluster's log group". The panels and their queries are unchanged.
- **The CloudWatch exporter sends other requests: fewer to list the metrics
  and for EFS, more for FSx for Lustre.** It lists the metrics every 11
  minutes, with 17 `ListMetrics` requests, where it sent 18 every minute.
  For an EFS file system it asks for three storage classes, where it asked
  for six, and no longer for `TotalIOBytes`, which no panel reads: up to 9
  requests a minute, where it sent up to 13. For an FSx for Lustre file
  system it now also asks for the utilization of each file server and
  storage target, with one request a minute for each. These requests give
  the four utilization panels their data. Up to v3.4.4 the exporter asked
  for these metrics by file system, found none and sent no such request. So
  the total depends on the size of the Region's FSx for Lustre file
  systems. The exporter sends fewer requests than v3.4.4 while these file
  systems have fewer than about 16 file servers and storage targets
  together, plus up to 4 for each EFS file system, and more beyond that. A
  Persistent 2 file system of 2.4 TiB has 5. In one Region with seven file
  systems, v3.4.4 sent 75 requests a minute. The README's
  [What the stack costs in CloudWatch](README.md#what-the-stack-costs-in-cloudwatch)
  gives the requests for each file system, an example for a large one, and
  the way to leave the utilization metrics out.
- **Storage.** Besides the figures under Fixed: FSx IOPS has the unit
  IOPS, and a new text panel at the top, About these figures, moves the
  other panels down.
- **Login Node List** (AWS PCS). Its table is "Login node that runs the
  monitoring stack", and its description says that Prometheus scrapes no
  other login node. The dashboard keeps its name and its address.
- **RES Node List and Login Node List** hide the columns without a heading,
  as Compute Node List does. On RES Node List, a click on a desktop's GPU %
  also offers **View GPU node details**, which opens the desktop on GPU
  Node Details with Fleet set to RES.
- **`slurm_cpus_per_state`**, with the states `idle`, `alloc` and `idle~`,
  counts each node once on AWS PCS and on ParallelCluster with native
  metrics, while the Slurm snapshot is available.

### Added

- **A check of the dashboards' panels in CI,**
  `.github/ci/check-dashboard-panels.py`, in the job "Dashboards and
  Markdown links". It fails when a dashboard carries the metadata of a
  grafana.com import, when a panel has an option that current Grafana
  ignores, when a stat, gauge, graph or table column of numbers has no
  unit, when a query reads a metric that nothing in the stack produces, and
  when `rate()`, `irate()` or `increase()` is applied to a series that is
  not a counter. The dashboards of v3.4.4 fail it in 236 places, which this
  release fixes.
- **Two families of the Slurm snapshot,** on AWS PCS and on ParallelCluster
  with native metrics: `slurm_snapshot_cpus`, the cluster's CPUs as
  `sinfo`'s CPUS(A/I/O/T) counts them, and `slurm_snapshot_node_cpus`, the
  CPUs of the nodes in each `sinfo` state. Both count each node once. They
  need no further Slurm command and add 4 series, and one for each node
  state.
- **Recording rules** in `prometheus/rules/pcs-compat.yml`:
  `cluster:slurm_cpus:sum` (the cluster's allocated CPUs, and the idle CPUs
  of the nodes that have an instance), `cluster:slurm_source:up` (1 while a
  Slurm source supplies data), `slurm_snapshot:jobs_fresh` (present while
  the snapshot's job list is less than 150 s old) and
  `slurm_backfill_cycles_total`. They record on both Slurm metrics sources.
- **A new series from GPU nodes,** `DCGM_EXP_XID_ERRORS_COUNT`.
  `DCGM_FI_DEV_XID_ERROR` is still served.
- **New series from the CloudWatch exporter:**
  `aws_fsx_cpuutilization_average` and
  `aws_fsx_file_server_disk_throughput_utilization_average`, with the label
  `file_server`, and `aws_fsx_disk_iops_utilization_average`, with the
  label `storage_target_id`.
- **`test-clusters/screenshots.js`,** which takes the README's screenshots
  from a running cluster and replaces instance IDs, addresses and names in
  each page before the shot. CI checks that the script parses.
- **Tests.** Rule tests for the Storage and GPU Health queries and for the
  new rules, with the Slurm exporter's series too, and unit tests for the
  rebuilt dashboards, the node lists' links, the new snapshot families and
  the new check.

### Documentation

- README:
  - the Dashboards table describes the dashboards as they are. It no
    longer lists CPU/memory aggregates on Cluster Summary, license usage
    on Slurm Detail, a log-group picker on Cluster Logs, or a table of all
    login nodes;
  - a new section,
    [What the stack costs in CloudWatch](README.md#what-the-stack-costs-in-cloudwatch),
    gives the Logs Insights scans of Cluster Logs and the requests of the
    CloudWatch exporter, how to measure both, and how to leave out the
    exporter's utilization requests;
  - the native Slurm metrics section says which job panels read 0 with the
    Slurm exporter: Jobs Completed, Jobs Failed and Failed (recent);
  - the AWS PCS quickstart says that only the login node that runs the
    stack is monitored;
  - the seven screenshots show this release. Six of them showed v2.1.
- `docs/slurm-metrics.md` describes the two snapshot families, the new
  rules and their source on each path, the five node-state figures, and
  when a Slurm stat reads 0 and when "No data".
- `docs/cost-estimates.md` says that the stack's own CloudWatch charges are
  not in the estimate, and names the tag that marks the head node.
- `test-clusters/README.md` has a new section, Screenshots for the README.
- `tests/README.md` describes the new check of the dashboards' panels, and
  the syntax check of the screenshot tool.

### Upgrade notes

- **New clusters:** use `latest`, or pin `v3.5` in both the Script URL and
  Args.
- **Running clusters:** run the upgrade under Fixed on the ParallelCluster
  head node or the AWS PCS login node. Compute nodes without a GPU need
  nothing.
- **GPU compute nodes count XID errors only once they run this release.**
  Until then they report no XID errors, and "GPUs with XID error (last 1h)"
  on GPU Health reads "Not all GPUs report" where it would read 0. Replace
  each static GPU node, or run the upgrade on it. A node that starts later
  installs the release that the cluster's configuration names: `latest`
  brings this one, and a pinned cluster needs its pin moved. A node that
  boots offline from a custom AMI runs the release of its AMI. The same
  holds for Amazon RES desktops with GPUs, which are the GPUs of the fleet
  RES: a new desktop installs the release that its launch script names, and
  a running desktop needs that script's command run again.
- **The upgrade restarts Docker on a GPU compute node,** as every run of
  the installer does there. Every container on the node stops.
  node-exporter and nvidia-dcgm start again by themselves, and a container
  that a job started with `docker run` doesn't. Before you run the upgrade
  on a GPU compute node, drain it, or make sure that no job uses Docker on
  it. Or replace the node instead of upgrading it. On a RES desktop with a
  GPU, the installer restarts Docker in the same way.
- **Clusters pinned to an older tag** keep the issues above: earlier tags
  are not changed. Move the pin to v3.5, in the Script URL and in Args (on
  AWS PCS, in the node lifecycle action or the user data), and run the
  upgrade on the running head or login node.
- **The upgrade recreates the cloudwatch-exporter container** on a head or
  login node, because its configuration is now mounted as a directory, and
  no other container of a node that runs the release before this one. On a
  GPU compute node Compose recreates the nvidia-dcgm container, because its
  counters file is now mounted as a directory, and no other. The restart of
  Docker, above, also stops and starts node-exporter. From v3.4.4 or
  earlier, the Upgrade notes of the releases in between apply too.
- **For up to a minute after the upgrade,** on AWS PCS and on
  ParallelCluster with native metrics, CPUs Allocated, CPUs Idle and CPU
  Allocation read "No data": the rules load at once, and the Slurm snapshot
  writes its new series at its next run.
- **Idle CPU-hours (last 24h) starts again at the upgrade.** It reads the
  new rule, which has no history. For the first 24 hours it covers only
  the time since the upgrade.
- **Cluster Summary shows other figures for the same cluster:**
  - CPUs Allocated and CPUs Idle are lower where nodes belong to several
    partitions;
  - Nodes Idle and CPUs Idle no longer count powered-down nodes, which
    have their own stat;
  - Nodes Allocated and Nodes Down/Drain count more states, and
    Reserved/other counts the rest;
  - on a head node with the Slurm exporter, Jobs Running, Jobs Pending and
    Jobs Over Time show jobs;
  - Total GPUs and Avg GPU Util count the compute nodes' GPUs only;
  - without a Slurm source, the Slurm stats read "No data" and not 0. So
    does a stat whose own source doesn't answer while another one does:
    the job stats, for example, in the first minutes after slurmctld
    stops.
- **Slurm Detail:** the row License Usage with its panel is gone, and so
  are the columns CPU Limit, Mem Limit (B) and Job Limit. The table Account
  Quota Utilization is Account Usage. Nodes Busy no longer counts reserved,
  maintenance and failing nodes, and Nodes Idle no longer counts
  powered-down nodes.
- **Compute Node List:** the columns Job ID, User and Job Name are gone
  from the node table. The new table below it has them.
- **The four rebuilt dashboards:**
  - bookmarks and links to the dashboards work as before, with `var-node`,
    `var-node_instance_id`, `var-instance_id` and `var-gpu_node`. A
    bookmark of GPU Node Details for a RES desktop is the exception: it now
    needs `var-fleet=RES`, as the next entry says;
  - every panel has a new title and no fixed number, so a link to a single
    panel (`viewPanel=<n>`) opens the dashboard and no panel;
  - the Mountpoint selector of Compute Node Details and RES Node Details
    is gone, and so are five hidden variables of HeadNode Details. A URL
    that carries one of them still opens the dashboard;
  - GPU Node Details has the tag `dcgm`, where it had `GPU`;
  - the share of a file system in use is higher than the old graph showed,
    by the reserve of root, and Inodes in use is no longer the share that
    is free.
- **GPU Health and GPU Node Details** open on the cluster's compute nodes.
  Choose RES in their Fleet selector, or add `var-fleet=RES` to their
  address, for the GPUs of RES desktops. Without it, GPU Node Details shows
  no data for a desktop. GPU Node List no longer lists RES desktops: RES
  Node List does, and a click on a desktop's GPU % there offers the
  desktop's page on GPU Node Details.
- **Series of the CloudWatch exporter that changed.** If you read them in
  your own dashboards or alerts:
  - `aws_fsx_free_data_storage_capacity_average` is gone.
    `aws_fsx_free_data_storage_capacity_sum` replaces it and holds the
    free space of the file system. Its history starts at the upgrade;
  - `aws_efs_total_iobytes_sum` is gone;
  - `aws_efs_storage_bytes_average` has the storage classes Total, Standard
    and IA only. It holds a file system's newest size of the last 40
    minutes that is at least 10 minutes old, where it held one of the last
    20 minutes. So it has a sample at every scrape, where it had none
    between two datapoints, and a size can be up to 40 minutes old;
  - `aws_efs_client_connections_sum` is the count of one minute, a fifth of
    what it was;
  - every series with a period of one minute has no sample for a minute
    without a datapoint in CloudWatch, where it repeated the last
    datapoint for 10 minutes. So a stat of the Storage dashboard reads "No
    data" where it read 0 or an old value.
- **The Storage dashboard still lists every FSx for Lustre and EFS file
  system of the Region** that has CloudWatch data, the file systems of
  other clusters included, and the exporter still asks for all of them.
- **The CloudWatch exporter's requests change, and with large FSx for
  Lustre file systems it sends more than v3.4.4.** For each monitoring node
  and minute, `ListMetrics` went from 18 requests to 1.55, and each EFS file
  system from up to 13 requests to up to 9. Each FSx for Lustre file system
  went from 7 requests to 7 plus one for each of its file servers and
  storage targets, which the four utilization panels need. So the exporter
  sends more requests than v3.4.4 once the Region's FSx for Lustre file
  systems have more than about 16 file servers and storage targets
  together, plus up to 4 for each EFS file system. A Persistent 2 file
  system of 2.4 TiB has 5. A file system of 96 TiB with one object storage
  server for each 2.4 TiB, and two storage targets for each server, has
  more than 120: more than 5 million requests in 30 days for each
  monitoring node, for its utilization metrics alone. CloudWatch bills each
  request. The README's
  [What the stack costs in CloudWatch](README.md#what-the-stack-costs-in-cloudwatch)
  says how to measure the requests, and how to leave the three utilization
  metrics out when they cost more than the four panels are worth to you.
- **A change of `cloudwatch-exporter/config.yml` needs a restart of the
  container:** the exporter reads the file when it starts.
- **On ParallelCluster, `instance_name` comes from the tag
  `parallelcluster:node-type`.** Clusters without a `Name` key in their
  `Tags` see no change. With one, the head node's series get
  `instance_name="HeadNode"` from the upgrade on: they are new series, and
  the history under the tag's value stays until it ages out. If you
  maintain your own `prometheus.yml`, take over the `instance_name` rule of
  its two scrape configs for the cluster's instances, `ec2_instances` and
  `ec2_instances_head_node`.
- **Cluster Logs no longer refreshes on its own,** and opens on the last
  hour. Use the refresh button, or set an interval in Grafana's refresh
  menu: each refresh scans the log group again.
- **Not in this release:** Prometheus still scrapes only the login node
  that runs the stack, the exporter still reads every file system of the
  Region, and no alert fires when a Slurm source is down.

### Validation

This release was validated live on 2026-12-19 in us-east-1, on three
clusters and an EC2 instance that stood in for an Amazon RES desktop:
- ParallelCluster 3.16.3, Amazon Linux 2023, native Slurm metrics,
  `Imds.Secured: true`, CloudWatch logs on, Amazon RES discovery on, a
  c6i.xlarge head node, a queue with one static and one dynamic c6i.xlarge
  node, a queue with one dynamic g4dn.xlarge GPU node, an FSx for Lustre
  Persistent 2 file system of 2.4 TiB and an EFS file system: the head node
  ran the release before this one and was upgraded in place, and the GPU
  nodes started with this release;
- ParallelCluster 3.16.3, Amazon Linux 2023, the Slurm exporter path,
  CloudWatch logs on, a `Name` key in the cluster's `Tags`, a c6i.large
  head node and a queue with one static and one dynamic c6i.large node:
  created with this release from the README's quickstart. Before it, a
  cluster of the same configuration, whose head node ran v3.4.4, was
  upgraded in place and then deleted;
- AWS PCS, Slurm 26.05, a t3.medium login node and a compute node group in
  two queues, with one static t3.medium node and one powered-down node, on
  Amazon Linux 2023, a static g4dn.xlarge GPU node on Ubuntu 24.04, and an
  EFS file system: the login node and the GPU node ran the release before
  this one and were upgraded in place, and the CPU node stayed on v3.4.4.

The validation ran in three rounds on these clusters. The results below are
those of the third round, which ran every check again, because the base of
this release had changed: it is built on v3.4.5, with that release's
installer, images, Grafana settings and Prometheus configuration. In that
round the base was v3.4.5 as it was one commit before its tag, a commit
that only puts the version in place of a placeholder: below, "the release
before this one" is that base, and "the tag v3.4.5" the published release.
On AWS PCS the login node and the GPU node installed the tag too, and were
upgraded from it once more. The first two rounds ran before this release
had that base. The first found six failures and the second one. What they
found is corrected: in the queries of the Slurm stats on Cluster Summary
and Slurm Detail and the description of their Slurm data stat, in the
exporter's request for the size of an EFS file system, in three texts of
the Storage dashboard, in the screenshot tool, and in the wording of these
notes, of the README and of `docs/slurm-metrics.md`. One of these
corrections, a text of `docs/slurm-metrics.md`, failed again in the third
round: see below. Each node that was upgraded had run an earlier build of
this release, and was put on v3.4.4 or on the release before this one by
that release's own installer.

The test fixtures were Slurm jobs, a second partition over a queue's nodes,
a maintenance reservation, node states set with `scontrol` while
ParallelCluster's clustermgtd was stopped, a stopped timer of the Slurm
snapshot, a stopped slurmctld, a stopped Slurm exporter, a firewall rule on
the AWS PCS login node that cut its connections to the controller, a scrape
job of Prometheus that was pointed for four minutes at a path that
slurmctld doesn't serve, an fio job that read 100 MiB/s from the FSx for
Lustre file system and 20 MiB/s from each cluster's EFS file system, files
written to the EFS file systems, a CUDA program that caused one Xid 31
error, a test container without a restart policy, and a test exporter on
port 9400 of the RES stand-in that served one GPU utilization series. The
commands of this section, those of the README's section What the stack
costs in CloudWatch and those of the section Screenshots for the README of
`test-clusters/README.md` ran as printed, by the default user of each node,
and from a workstation for the AWS CLI commands and the screenshot tool,
with the branch under test in place of v3.5 and the placeholders replaced.
Every dashboard was rendered in headless Chrome through nginx, signed in as
admin, over an SSM port forward, on Grafana 13.3.3 and Prometheus v3.17.0.
These checks passed:
- **The upgrade from the release before this one.** The upgrade command
  took 10.5 seconds on the ParallelCluster head node and 19 seconds on the
  AWS PCS login node, and 18 seconds on that login node from the tag
  v3.4.5. Each time it recreated the cloudwatch-exporter container and no
  other: the other four containers kept their IDs and start times,
  Prometheus reloaded, nginx answered every probe during the run with 200
  and kept its certificate. Compared by SHA-256, each node then held the
  files of this release. Grafana listed 13 dashboards on ParallelCluster
  and 12 on AWS PCS, each once, with the uid, title and address that they
  have on v3.4.4. The old addresses of the rebuilt dashboards opened them:
  the four of ParallelCluster, and the three that AWS PCS has. Before the
  upgrade the Verify commands printed what Fixed says of v3.4.4, on the
  release before this one and, on AWS PCS, on the tag v3.4.5 too. After it
  they printed what Fixed describes. The second and the third command still
  printed nothing 6 and 10 seconds after the upgrade, and printed their
  lines 90 and 95 seconds after it: the Upgrade notes give up to a minute.
  A further run of the upgrade, on the new cluster and on the AWS PCS login
  node, recreated and restarted no container.
- **The upgrade from v3.4.4.** A ParallelCluster head node with the Slurm
  exporter ran v3.4.4, with v3.4.4's IAM policy. The upgrade command took
  43 seconds. It recreated every container once and removed the
  Pushgateway, as v3.4.5's notes say of an upgrade from v3.4.4. The landing
  page was away for at most 0.7 seconds and Grafana for at most 8.5. nginx
  kept its certificate, the node then held the files of this release, and
  the policy of v3.4.4 kept working. Before the upgrade the Verify commands
  printed what Fixed says of v3.4.4.
- **GPU compute nodes.** A ParallelCluster GPU node that started with this
  release ran dcgm-exporter 4.10.0 with the new counters file. Put on the
  release before this one, it served no XID count, and the command for GPU
  compute nodes under Verify printed `-f /etc/dcgm-exporter/counters.csv`.
  The upgrade then restarted Docker, which was down for 8 seconds, and
  recreated the nvidia-dcgm container and no other. node-exporter kept its
  ID and started again by itself, the command printed
  `-f /etc/aws-parallelcluster-monitoring/dcgm/counters.csv`, and the Slurm
  job on the node kept running. On the AWS PCS GPU node the upgrade took 18
  seconds from the release before this one, with the node drained first,
  and 9 seconds from the tag v3.4.5, each time with the same result. In the
  first of the two, a test container without a restart policy stopped and
  didn't start again.
- **The fresh install.** The cluster created from the README's quickstart
  installed this release without an error line. Its five containers ran,
  each from an image named by its version and digest, and its head node and
  its static compute node held the files of this release. The Verify
  commands printed what Fixed describes for a head node with the Slurm
  exporter. The README's command for RES desktops installed node_exporter
  on the stand-in, and both of the stand-in's targets were up in the
  `res_instances` job of the first cluster's head node.
- **Storage.** During the steady read, FSx Throughput read 104.81 to 104.94
  MB/s and FSx IOPS 99.95 to 100.08 read operations a second, where fio
  read 100 MiB/s, which is 104.86 MB/s, in 100 operations a second. EFS
  Throughput read 20.98 MB/s on both platforms, where fio read 20 MiB/s,
  which is 20.97 MB/s. Each one-minute step of these read figures, 28 on
  ParallelCluster and 40 on AWS PCS, equalled CloudWatch's Sum of its
  minute divided by 60. On the samples of the EFS read on AWS PCS, v3.4.4's
  query returned 0 at 53 of 56 steps. Client connections read 3 for each
  file system that three instances mounted, which is CloudWatch's Sum of
  one minute. Free Capacity read 2.23 TiB, CloudWatch's Sum over both
  storage targets, and `lfs df` printed the same available space to within
  4 MiB. The four utilization panels had data, each equal to CloudWatch's
  highest value among the file system's file servers or storage targets. A
  write to EFS that crossed two minutes showed in two one-minute steps on
  ParallelCluster, and a write of 29 seconds in one step on AWS PCS, with 0
  in the steps around them. On the release before this one, the same AWS
  PCS login node had read 15 client connections for 3 clients, a Free
  Capacity of 1.12 TiB for the file system with 2.23 TiB free, and a 0 in
  two utilization stats whose queries returned nothing.
- **The size of an EFS file system.** The series had a sample of both of
  the Region's EFS file systems, in each of the three storage classes, at
  every scrape after the upgrade: at 66 scrapes in 65 minutes on
  ParallelCluster, and at 53 scrapes on AWS PCS. On the release before this
  one, on AWS PCS, one file system had no sample at 4 of 14 scrapes and the
  other at 8 of 14. The exporter sent 3 requests for the size of each file
  system at a scrape. A new size showed on the panels about 12 minutes
  after the minute of CloudWatch's first datapoint with it, and the size on
  the panels was about 12 to 30 minutes old, within the 10 to 40 minutes
  that the notes give. While a file was written to one file system, EFS
  published two different sizes two minutes apart. Until the next
  publication the exporter's sample was at times the average of the two, at
  9 of 15 scrapes on the ParallelCluster head node and at 7 of 11 on the
  AWS PCS login node, and from then on it was a datapoint's value again.
  The request is for the Average over 5 minutes, as the two panels'
  descriptions say. "The newest datapoint" of Fixed and "its newest size"
  of the Upgrade notes are exact whenever the two datapoints of a
  publication agree, as they did in every other publication.
- **The CloudWatch exporter's requests.** The requests were counted with
  the README's command, twice, about 10 minutes apart, where Prometheus
  scrapes the exporter once a minute. On the release before this one, on
  AWS PCS, the exporter sent 18 `ListMetrics` requests at each scrape, and
  7 `GetMetricStatistics` requests at a scrape for the FSx for Lustre file
  system of 2.4 TiB. On this release it sent 17 `ListMetrics` requests
  between the two readings on each of the three nodes, and 12
  `GetMetricStatistics` requests at a scrape for that file system: 5 more,
  for its metadata server, its object storage server and its three storage
  targets. For an EFS file system with read, write and metadata traffic it
  sent 9 at a scrape, 3 of them for its size. The counter that Prometheus
  stored showed the list requested every 11 minutes on all three nodes,
  with 17 requests each time, which is 1.55 requests a minute: the exporter
  keeps the list for 600 seconds and asks again at its next scrape. The
  README's example then comes to about 974,000 requests in 30 days. The
  README's way to leave the utilization metrics out ran on the new cluster
  and on AWS PCS. After the change and the restart, the exporter served no
  utilization series, and on ParallelCluster it sent 7 requests at a scrape
  for the FSx for Lustre file system, where it had sent 12. The two
  utilization stats read "No data" from Prometheus's next scrape of the
  exporter, 24 to 29 seconds after the restart on ParallelCluster and 4
  seconds after it on AWS PCS. The two utilization graphs kept the earlier
  samples of their time range, and read "No data" at a time range that
  started after the restart. The other panels kept their data. The upgrade
  then put the release's file back and didn't restart the exporter, and a
  second restart brought the series back.
- **Cluster Logs.** On the new cluster, whose head node has the IAM policy
  of v3.4.5, the dashboard opened on the last hour and without refresh,
  with a text filter and no log-group picker. At 1920 x 1080 it started
  four queries when it loaded, one for each panel in view, each over one
  hour, and none in the next 10 minutes, with its tab visible, then hidden,
  then in front again. The README's two `aws logs` commands listed those
  four queries and no other, and each query had scanned the same 8,505
  records and 2,003,811 bytes.
- **CPUs, each node once.** With a node in two partitions and native
  metrics on ParallelCluster, `sinfo -h -o %C` printed `3/9/0/12` and CPUs
  Allocated read 3, where the partitions add up to 5. With the Slurm
  exporter it printed `2/2/0/4`, and CPUs Allocated read 2, where the
  partitions add up to 4. On AWS PCS, with the compute node group in two
  queues, it printed `1/3/0/4` and CPUs Allocated read 1, where the release
  before this one had read 2 on the same node. With the Slurm exporter, a
  down node and a drained node read CPUs Allocated 0 and CPUs Idle 0, where
  `sinfo` printed `0/0/4/4`. With a draining node that ran a 1-CPU job and
  a powered-down node, where `sinfo` printed `1/2/1/4`, CPUs Allocated read
  2 and CPUs Idle 0: the free CPU of the draining node counted as
  allocated, as Fixed says, and `sinfo`'s 2 idle CPUs were the powered-down
  node's.
- **Node states.** The powered-down dynamic node counted under Powered down
  and not under Nodes Idle, on all three clusters, and CPUs Idle was
  `sinfo`'s idle figure less that node's CPUs: 7 of 11 on ParallelCluster
  with native metrics, 2 of 4 with the Slurm exporter, and 2 of 3 on AWS
  PCS. With a maintenance reservation on a node, Reserved/other read 1 and
  the five figures added up to Total Nodes, on all three clusters. On
  ParallelCluster with native metrics and on AWS PCS, the Partitions table
  of Slurm Detail counted that node under Reserved/other. On AWS PCS a
  drained node counted under Nodes Down/Drain. With the Slurm exporter, a
  down node and a drained node read Nodes Down/Drain 2 of Total Nodes 2.
- **Compute Node List.** A node with four running jobs of one user had one
  row, with Jobs 4 and Users 1, and Jobs on compute nodes had four rows, as
  many as the lines that the Check's command printed. On AWS PCS, a node
  with two jobs and a node with one job had one row each, with Jobs 2 and
  Jobs 1, and the job table had three rows. With the snapshot's timer
  stopped and the jobs cancelled, more than three minutes later the Jobs
  and Users columns were empty and the job table read "No running jobs, or
  the job list is more than 150 s old", on all three clusters. On AWS PCS,
  with the timer started again, both showed the job that then ran.
  `sinfo -N` printed Slurm's node names in its first column, and
  `squeue -h -t RUNNING -w` with such a name printed 4 and 2 lines for the
  two ParallelCluster nodes whose Jobs column read 4 and 2, and 1 line for
  an AWS PCS node whose Jobs column read 1. The table's Node Name was the
  same name on ParallelCluster and the operating system's host name on AWS
  PCS, as the Check says.
- **A Slurm source down.** During each outage the queries of the Slurm
  stats were read every 5 seconds on the node, and both dashboards were
  opened through nginx. On ParallelCluster with native metrics, slurmctld
  was stopped for 4 minutes with 4 running and 2 pending jobs. The four
  scheduler stats read "No data" from 25 seconds after the stop and the job
  stats from 50 seconds, each from the first failed scrape of its own
  endpoint. The node and CPU stats kept their figures, and Slurm data read
  Current, until 120 seconds after the stop. From 125 seconds every Slurm
  stat read "No data" and Slurm data read Missing. After the start, the
  scheduler stats were back after 25 seconds, the node and CPU stats and
  Current after 35, and the job stats after 50, with "No data" until then.
  No stat read 0 where Slurm had a figure, and Jobs Over Time had a gap and
  no dip. The backfill count started again at 0 with slurmctld, as its
  description says. On AWS PCS, the controller was unreachable from the
  login node for 4 minutes 33 seconds, with 3 running jobs and 1 pending.
  The job stats read "No data" from 8 seconds after the cut, at the first
  failed scrape of the jobs endpoint, and the scheduler stats from 43
  seconds. Slurm data read Current, and the node and CPU stats kept their
  figures, until 2 minutes 12 seconds after the cut. Then Slurm data read
  Missing and every Slurm stat "No data", in the same reading, and the two
  stats over 24 hours kept their value. In the 106 readings of the 20
  stats' queries, each stat had its figure or no result. After the cut
  ended, Slurm data, the node and CPU stats and the scheduler stats were
  back within 12 seconds, and the job stats after 35. Before the snapshot's
  node data ended, three tables of Slurm Detail showed their row with the
  memory, which the snapshot supplies, and with empty cells for the CPUs
  and the jobs, and no cell read 0. With the Slurm exporter stopped for 150
  seconds, with 2 running, 1 suspended and 2 pending jobs, every Slurm stat
  read "No data" and Slurm data read Missing from 30 seconds after the
  stop, at Prometheus's next scrape of the exporter, within the same 5
  seconds. After the start all were back after 60 seconds, together. With
  slurmctld stopped for 200 seconds and the exporter running, the node, job
  and scheduler stats read "No data" from 25 seconds after the stop, and
  the CPU stats and Missing followed 20 seconds later. After that start the
  node, job and scheduler figures were back after 5 seconds, and the CPU
  stats and Current after 25. On the first cluster, the scrape job of
  slurmctld's jobs endpoint failed alone for 4 minutes. The eight job stats
  kept their last figures for 75 seconds, which the fixture's reload of
  Prometheus causes, and then read "No data" until the endpoint answered
  again. None read 0 in place of a figure, Slurm data read Current
  throughout, and the node, CPU and scheduler stats kept live figures. The
  statements of Fixed and of the Upgrade notes about a Slurm source that is
  down held against these readings, and so did the description of the Slurm
  data stat on both dashboards.
- **Jobs with the Slurm exporter.** With 2 running, 1 suspended and 2
  pending jobs, Jobs Running read 2 and Jobs Pending 2 on Cluster Summary,
  and Total Running Now 2, Total Pending Now 2 and Suspended 1 on Slurm
  Detail, as `squeue` counted them. Without a job, Jobs Running and Jobs
  Pending read 0.
- **Slurm Detail.** On all three clusters it had no row License Usage and
  no panel Slurm Licenses, and the table Account Usage had no limit column.
  Backfill Cycles per Minute carried no info badge. While backfill cycles
  ran, "Backfill cycles (since sdiag's reset)" equalled `Total cycles` in 6
  of 12 readings on ParallelCluster and in 3 of 12 on AWS PCS, and was one
  or two cycles behind in the others: the scrape that it showed was up to a
  minute old. Once the cycles had stopped it equalled `Total cycles` in
  every reading: in 16 on ParallelCluster, from 72 seconds after the last
  cycle, and in 10 on AWS PCS, from 201 seconds after it.
- **XID errors.** A healthy GPU on this release, with dcgm-exporter 4.10.0,
  served `DCGM_EXP_XID_ERRORS_COUNT` with the value 0, on both platforms,
  and the stat read 0. While the AWS PCS GPU node was still on the release
  before this one and the login node upgraded, the stat read "Not all GPUs
  report". On ParallelCluster the test program caused one Xid 31: 104
  seconds after the kernel logged it, the stat read 1, the graph had a line
  for the GPU and the code, and the table gave the time first seen as 3
  seconds after the kernel's line. 68 minutes after the error the stat read
  0 and the table "No XID error in the last hour", where v3.4.4's query
  still returned 1.
- **The GPUs of RES desktops.** With the stand-in's GPU series scraped,
  Total GPUs read 1 and Avg GPU Util the figure of the compute GPU, GPU
  Node List listed no RES host, and GPU Health counted the compute GPU with
  Fleet set to Compute and the stand-in's with Fleet set to RES. On RES
  Node List, a click on the stand-in's GPU % offered View GPU node details,
  which opened the stand-in on GPU Node Details with Fleet set to RES, in 9
  of 10 loads of that address. In the first of the ten, the first page
  after a sign-in, every panel carried an error badge and the page sent no
  query, while nginx answered each of its requests with 200. The cause was
  not found. No other of this round's 91 renders, and none of its 424 loads
  of Cluster Summary and Slurm Detail during the outages, showed it. A
  bookmark of that page without `var-fleet` showed no data, as the Upgrade
  notes say.
- **A replaced GPU node.** The dynamic GPU node powered down and came back
  as a new instance, whose ID sorts after the old one's. GPU Node List's
  row linked to the new instance. GPU Node Details, opened from that row,
  sent 176 queries that named the new instance and none that named the old
  one, at the default time range and at one hour. A bookmark without an
  instance ID opened the new instance too.
- **Every panel.** Every panel of every dashboard was on its page and none
  had an error badge: 255 panels on 14 pages of each ParallelCluster
  cluster, and 311 on 16 pages of AWS PCS. No stat or graph lacked a unit.
  On the first cluster 228 panels showed data, 2 were text panels, 21
  showed a text that says why they have no data, such as "No swap" or "No
  EFA data", and 4 read "No data": three NVLink panels of GPU Health, whose
  descriptions say why, and one panel of Cluster Logs whose query matched
  no record of the last hour. On AWS PCS 227 showed data and 2 were text
  panels. The 82 others were the RES dashboards, without a RES desktop, and
  the swap, EFA, NVLink and XID panels, which say why. On the new cluster
  157 showed data, 2 were text panels, 33 showed a text of their own and 63
  read "No data": 54 on the GPU and RES dashboards, without a GPU node and
  without RES discovery, 8 on Compute Node Details, which had opened on the
  dynamic node that had powered down, and showed data once the running node
  was chosen, and the table of RES Node List.
- **The rebuilt dashboards.** The 108 panels of the four old dashboards map
  to the rebuilt ones in 136 pairs of an old and a new panel. In the render
  of the first cluster, the new panel of each pair was on its page, 115
  times with data and 21 times with a text of its own, and every unit
  showed. The pages sent no `irate` query: the EFA and NVLink error rates
  were taken over 5 minutes, and the CPU, disk and network rates over
  Grafana's rate interval. On AWS PCS, the overview of Compute Node Details
  equalled the operating system's figures on three nodes: the CPUs as
  `nproc` prints them, the memory as `MemTotal`, the root disk in use as
  `df`, the time since boot as `uptime -s`, and "No swap". GPU Node Details
  read 40.8 W and clocks of 1.59 GHz and 5 GHz, where `nvidia-smi` printed
  40.93 W, 1590 MHz and 5000 MHz.
- **The screenshots.** The two blocks of Screenshots for the README ran as
  printed, from a copy of this release's files, with puppeteer-core 25 and
  Chrome 159, against the first cluster. For the hour before, that cluster
  had held one state: two jobs on its CPU node, two on its GPU node, two
  pending jobs and the storage load on. Both blocks ended with status 0,
  and the script wrote seven files. Each image was looked at. Each shows
  its page with its panels: Cluster Summary its 22 panels, Compute Node
  List both tables, Compute Node Details every row, GPU Node List its node
  and Cluster Costs every row. The figures of Cluster Summary are those
  that `squeue` and `sinfo` gave at the shots. None shows an instance ID,
  an address, an account number or a file system ID: instance IDs show as
  the script's placeholders. The files hold image data only. They are the
  images of `docs/screenshots/`.
- **The `Name` tag.** On the new cluster, whose `Tags` have a `Name` key,
  the head node's `Name` tag held that key's value, its target had
  `instance_name="HeadNode"`, and no series carried the tag's value. The
  rules that the Slurm snapshot and the cost collector feed had series, the
  Status of Cluster Costs read OK, and HeadNode Details showed data in 21
  panels and "No swap" in the last. On the cluster with such a key that ran
  v3.4.4, the head node's target carried the tag's value and the snapshot's
  rule had no series. After its upgrade the target had
  `instance_name="HeadNode"` and the Status read OK. That upgrade recreates
  Prometheus, so for five minutes after it HeadNode Details showed the head
  node's series under both names: two values in several stats, 4 CPUs for a
  node with 2, and an error badge on Load per CPU. Six minutes after the
  upgrade it showed one value in each stat.
- **Login Node List.** On AWS PCS its table was "Login node that runs the
  monitoring stack", with the login node's row, and the row's link opened
  Compute Node Details for the login node.
- **Upgrade notes.** After the upgrade from the release before this one,
  CPUs Allocated and CPUs Idle had no result for 28 seconds. The rule
  behind Idle CPU-hours (last 24h) had no sample from before the upgrade,
  and neither had the CPU Allocation graph of Cluster Summary, which reads
  the same rule. GPU Node Details had the tag `dcgm`,
  `aws_efs_client_connections_sum` was the count of one minute,
  `aws_fsx_free_data_storage_capacity_sum` held the free space of the file
  system, and the exporter no longer served
  `aws_fsx_free_data_storage_capacity_average` and
  `aws_efs_total_iobytes_sum`. `aws_efs_storage_bytes_average` had the
  storage classes Total, Standard and IA and a sample at every scrape.
- **No regression.** v3.4.4's Verify commands printed
  `nginx version: nginx/1.30.9`, `10` on the cluster with RES discovery on
  and `5` on the two others, one line for each port with 127.0.0.1 and none
  with `localhost`, and `600`. They listed no port 9091, because the
  Pushgateway is off since v3.4.5, as its notes say of this command.
  v3.4.2's Verify commands printed what v3.4.2's notes describe. The fifth
  printed the start times, which show what this release's upgrade
  recreated: Prometheus and Grafana had started with the upgrade to the
  release before this one, or with the install, and cloudwatch-exporter
  with this release's upgrade, or with its last restart. v3.4.3's Check
  commands printed what v3.4.3's notes describe. The landing page answered
  200, `http://` redirected to `https://`, Grafana's health and login pages
  answered 200, `/prometheus/` answered 200 on the node and through SSM
  port forwarding and 403 through the node's private IP, `/slurmexporter/`
  answered nginx's 404, and `/pushgateway/` answered 404 from every client,
  as v3.4.5's notes say. On the AWS PCS login node, the credentials
  directory and its file had their owner, group and modes, Grafana listened
  on its Unix socket only, and the listening addresses were those of the
  second round, without port 9091, which is closed since v3.4.5.

One check failed. What it found is corrected in this release, after the
validation, and the corrected text was not checked live:
- **When Slurm data switches.** For AWS PCS and ParallelCluster with native
  metrics, `docs/slurm-metrics.md` said that Slurm data switches after the
  stats, not with them, and that it reads Missing at the next evaluation of
  the rules after the last of slurmctld's endpoints failed its scrape. In
  the third round, on ParallelCluster, the last endpoint failed its scrape
  about 75 seconds after slurmctld stopped. At the next evaluation of the
  rules Slurm data still read Current, because the snapshot's node data was
  still fresh. It read Missing from the evaluation after that, the one at
  which the node and CPU stats lost their figures: with them, not after
  them. In the second round it had read Missing 30 seconds after them,
  because one endpoint had still answered its last scrape when the
  snapshot's node data ended. The two sentences now give both cases. No
  figure was wrong in either round. In the third round the description of
  the stat on both dashboards held, and so did every bound of that section:
  "No data" in the job and scheduler stats within about a minute, the node
  and CPU figures and Current for up to about 3 minutes, Missing at most
  about a minute after every stat read "No data", and Current at most 30
  seconds after the first stat was back.

After the validation this release changed in texts and in one unit test. It
took the tag v3.4.5 as its base, which differs from the validated base in
the version that seven files name. These notes, the README,
`docs/slurm-metrics.md` and a comment of a test file name v3.4.5 where they
mean the release before this one. The two sentences above were corrected,
and this subsection and the images of `docs/screenshots/` were added. The
unit test of the install snippets now takes a release name with two
numbers. No file that a service of the stack reads changed.

Not validated live: EFA hardware, so the EFA panels showed their own text
and their 5-minute windows were seen only in the queries; NVLink, and nodes
with several GPUs; a real Amazon RES environment and a RES desktop with a
GPU, for which an instance with RES's tags and a test exporter stood in,
and so the link from RES Node List to GPU Node Details on a real desktop; a
replaced RES desktop on RES Node Details; the two corrected sentences of
`docs/slurm-metrics.md`, which are written against the two measured runs,
and in the third round the case in which Slurm data switches later than the
node and CPU stats; a node that was created with the release it was
upgraded from; the upgrade from the release before this one on a cluster
with a `Name` key in its `Tags`, and on a head node with the Slurm
exporter; the upgrade of a GPU compute node from v3.4.4; on AWS PCS, a
fresh install of this release, the upgrade from v3.4.4 in one step, Amazon
RES discovery, an XID error, a replaced GPU node, a stop of slurmctld
itself, which AWS PCS runs, the jobs endpoint failing alone for minutes, an
FSx for Lustre file system of the cluster's own, for which the Region's
other one stood in, and compute nodes that start with this release; on the
ParallelCluster cluster with native metrics, a compute node without a GPU
that starts with this release; the Pushgateway turned on; the browser's
console during the one page load that showed error badges; the scheduler
endpoint failing alone for longer than 25 seconds, and a Slurm snapshot
that is stale while slurmctld answers; FSx for Lustre file systems larger
than 2.4 TiB; a node in the state `down` with native Slurm metrics; several
AWS PCS login nodes; Slurm 25.11 on AWS PCS; Slurm accounting; a cluster
with CloudWatch logs off; upgrades from v3.4.3 or earlier; head and login
nodes on RHEL, Rocky Linux, Ubuntu and Amazon Linux 2; arm64;
ParallelCluster 3.14 and 3.15; custom AMIs; Amazon Cognito; the AWS
GovCloud (US) and China Regions; and the CloudWatch bill itself, for which
the exporter's request counter and the bytes that the queries scanned stand
in.

## v3.4.5 — 2026-12-19

The security follow-up of v3.4.4, with the current versions of the
components, and bug fixes. The Pushgateway, which nothing in the stack
uses, is off unless you turn it on. Prometheus refuses a scrape of a
compute node or an Amazon RES desktop that is larger than an exporter of
the stack sends. The node's role can no longer replace the Grafana admin
password or the Cognito settings, and AWS PCS login nodes get a rendered
IAM policy of their own. The docs' install snippets name a release instead
of the `main` branch and `latest`. Every container image is pinned by
digest, the Docker Compose binary is checked against its checksum, and RHEL
9 never installs Docker without signature checks. The install trace and
the admin password stay out of every output and command line. Container
logs are rotated, and an upgrade removes the images that it replaces.
Prometheus is v3.17.0, Grafana 13.3.3, the Pushgateway v1.11.5 and
dcgm-exporter 4.10.0.

Upgrade every ParallelCluster head node and AWS PCS login node. If you push
metrics of your own to the Pushgateway, add `--pushgateway=on` to the
upgrade command. Then change the IAM policy of the head node's or the login
node's role, as the Security entry on that policy says: the policy that the
role has keeps working, and keeps the rights that this release takes away.
Nothing has to be run on a compute node. It installs the release that its
queue or node group names, when it is launched, and gets this release that
way. Where your queues or compute node groups name an earlier release,
change the version: until then every node that launches there installs the
earlier release, without what this release fixes in a node's install. The
Upgrade notes say how, and what holds for an AWS PCS login node group.

### Security

- **Upgrade.** Run this release's installer on each ParallelCluster head
  node and AWS PCS login node:

  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.4.5/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" v3.4.5
  ```

  It stops and removes the Pushgateway, with what was pushed to it. To keep
  the Pushgateway, pass the option:

  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.4.5/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" v3.4.5 --pushgateway=on
  ```

  Either way the upgrade recreates every container of the node once,
  because every image now names its digest and every container gets log
  rotation. The landing page and Grafana don't answer while nginx and
  Grafana start, and Prometheus misses the scrapes of the time it takes to
  start. The logs of the old containers go with them. The node keeps
  Prometheus's and Grafana's data, nginx's TLS key and certificate, the size
  cap on Prometheus data and Amazon RES discovery. From v3.4.3 or earlier,
  the Upgrade notes of the releases in between apply too. `latest` resolves
  to v3.4.5 once it is released.
- **Verify**, after the upgrade, on the head or login node:

  ```bash
  sudo docker ps --no-trunc --format '{{.Names}} {{.Image}}' | sort
  curl -s http://127.0.0.1:9090/api/v1/status/config | grep -o 'sample_limit: 50000' | wc -l
  curl -s -o /dev/null -D - -H 'Origin: https://example.org' http://127.0.0.1:9090/api/v1/status/buildinfo | grep -ci '^access-control-allow-origin'
  curl -sk -o /dev/null -w '%{http_code}\n' https://127.0.0.1/pushgateway/
  sudo docker exec grafana env | grep -E '^GF_(ANALYTICS_|PLUGINS_PREINSTALL=|PLUGINS_DISABLE_PLUGINS=|SECURITY_COOKIE_SECURE=)' | sort
  sudo stat -c '%u:%g %a %n' /opt/aws-parallelcluster-monitoring/nginx/ssl/nginx.key /run/grafana-secrets /run/grafana-secrets/admin-password
  sudo ls /run/prometheus-ec2-creds
  ```

  1. The first command prints one line per container, each with an image
     that names a version and a digest: `cloudwatch-exporter
     prom/cloudwatch-exporter:v0.19.0@sha256:…`, `grafana
     grafana/grafana:13.3.3@sha256:…`, `nginx
     nginx:1.30.9-alpine@sha256:…`, `node-exporter
     quay.io/prometheus/node-exporter:v1.13.1@sha256:…` and `prometheus
     prom/prometheus:v3.17.0@sha256:…`. With the Pushgateway on, also
     `pushgateway prom/pushgateway:v1.11.5@sha256:…`.
  2. The second prints `1`, or `2` with Amazon RES discovery on: the jobs
     that scrape compute nodes and RES desktops have the limit. v3.4.4
     prints `0`.
  3. The third prints `0`: Prometheus sends no CORS header. v3.4.4 prints
     `1`.
  4. The fourth prints `404` with the Pushgateway off, and `200` with it
     on.
  5. The fifth prints six lines: the three `GF_ANALYTICS_…` settings with
     `false`, `GF_PLUGINS_DISABLE_PLUGINS` with four apps,
     `GF_PLUGINS_PREINSTALL=grafana-metricsdrilldown-app@3.4.0` and
     `GF_SECURITY_COOKIE_SECURE=true`. v3.4.4 prints nothing.
  6. The sixth prints `0:0 600` for nginx's key, `0:472 750` for
     `/run/grafana-secrets` and `0:472 640` for the password file.
  7. The seventh prints `process.json` and nothing else.
- **A scrape target could send any number of series.** v3.4.4 made
  Prometheus drop the stack's own metric names from the targets that the
  stack doesn't control. It set no limit on how much such a target sends:
  a process that answers on a scraped port of a compute node or an Amazon
  RES desktop could serve millions of series under per-node names, at every
  scrape.
  - **Who, and from where.** Any process on a compute node or a RES desktop
    that listens on a scraped port while its exporter doesn't, a Slurm job
    included: port 9400 on a node without a GPU, port 9400 of a GPU node in
    the seconds after a reboot, and port 9100 where node_exporter isn't
    running. v3.4.4's notes list the cases.
  - **Impact.** Prometheus on the head or login node keeps in memory every
    series that it is sent, and stores it up to the size cap. On
    ParallelCluster that node also runs slurmctld. How far a head node can
    be loaded this way was not measured. No credential, file or command was
    within reach: it is about the node's memory and disk, and about what
    the dashboards keep.
  - **Affected releases.** Every release up to v3.4.4, on ParallelCluster
    and AWS PCS.
  - **The fix.** The jobs that scrape compute nodes and RES desktops,
    `ec2_instances` and `res_instances`, have `sample_limit: 50000` and
    `body_size_limit: 10MB`. Prometheus refuses a scrape that is over
    either limit: it stores nothing of that scrape, and the target shows as
    down, with the error `sample limit exceeded` or
    `body size limit exceeded`. For port 9100 of a compute node,
    `ComputeNodeNotMonitored` then fires after 15 minutes, and its
    description names this cause. The limit is far above what the stack's
    exporters send: node_exporter sent 4,911 samples on a node with 192
    vCPUs, about 18 per vCPU plus 1,450, which makes about 18,000 on the
    largest instance type, with 896 vCPUs. dcgm-exporter sends 37 per GPU.
  - **The ParallelCluster head node has no limit.** Its node_exporter also
    serves the Slurm snapshot, with one series per running job and node:
    32,000 on a cluster of 500 nodes that each run 64 jobs. A limit there
    would take the cost and Slurm panels away on a busy cluster. So the
    head node moves to a scrape configuration of its own,
    `ec2_instances_head_node`. Its series keep the label
    `job="ec2_instances"`, so no dashboard, rule or alert changes.
  - **What the limit doesn't do.** It bounds one scrape, not what Prometheus
    holds over time: a target can still send up to 50,000 new series at
    every scrape, every 5 seconds.
  - **No manual fix.** The limits are in the Prometheus configuration
    files, which every run of an older release's installer writes again.
  - **Verify:** the second Verify command.
- **The node's role could replace the Grafana admin password and the
  Cognito settings.** The head node's policy,
  `iam/monitoring-head-node-policy.json`, allowed `ssm:PutParameter` on
  both Grafana parameters of the cluster, and the README listed the same
  for an AWS PCS login node. The installer needs that right once, to create
  the admin password at the first install. With it, whoever can use the
  node's role could give the password a value of their own, or make
  Grafana's Cognito sign-in use another app client.
  - **Who, and from where.** On an AWS PCS login node, every local account:
    the instance metadata service answers every process there. On a
    ParallelCluster head node, the accounts that `Imds.Secured` admits to
    the role (root, ParallelCluster's administrative user and the default
    user) and the three containers that hold the role's credentials.
  - **Impact.** Such an account could lock the administrators out of
    Grafana, and with the Cognito settings decide where Grafana's sign-in
    goes. It could already read both parameters, and so sign in as admin:
    that stays, and the README's Security section lists who can read them
    on each kind of node.
  - **Three more leftovers of the same policy.**
    - It allowed `kms:Decrypt` on every key of the account, for calls
      through Parameter Store. The parameters are under the account's
      default key, which asks for no KMS permission.
    - Its log actions named `/aws/parallelcluster/<cluster-name>*`, which
      also matches the log groups of every cluster whose name starts with
      this cluster's name.
    - On AWS PCS there was no policy file: the README listed the login
      node's permissions, most of them without a resource, and each user
      wrote a policy from the list. A login node's role that has
      `AmazonSSMManagedInstanceCore` for Session Manager lets every local
      account read every parameter of the account.
  - **Affected.** Clusters whose head node has the policy of v2.0 to
    v3.4.4, and AWS PCS clusters whose login node's role follows the README
    of v2.1 to v3.4.4. The issue is in the cluster's IAM configuration, not
    in the installed release, so an upgrade alone doesn't end it.
  - **The fix.**
    - The head node's policy has three statements for the parameters: it
      reads the cluster's two, it may create the admin password, and a
      Deny refuses every `ssm:PutParameter` that overwrites. Parameter
      Store refuses a `PutParameter` on an existing parameter unless the
      request overwrites, so the role creates the password once and can
      never replace it, or the Cognito settings, and it can't delete
      either. The KMS statement is gone. The log actions name the
      cluster's own log group, `<cluster-name>-` and the 12 digits that
      ParallelCluster adds.
    - A new template, `iam/monitoring-login-node-policy.json`, is the
      login node's policy on AWS PCS: the AWS PCS actions on this cluster
      and its node groups only, the same reads and the same three
      parameter statements, and what the SSM agent needs for Session
      Manager, port forwarding and Run Command. A role that has
      `AmazonSSMManagedInstanceCore` for those three no longer needs it.
      Step 2 below says what else the managed policy allows.
    - `iam/render-policy.sh --platform pcs <cluster-id> <region>` renders
      it. Without the option the script renders the head node's policy, as
      before. See [iam/README.md](iam/README.md).
  - **What the role can no longer do.** With the new policy, the node's
    role can't give either parameter a new value and can't create the
    Cognito parameter. Change the admin password and write the Cognito
    parameter with credentials of your own, as v3.4.4's notes and
    [cognito/README.md](cognito/README.md) do. The policy no longer
    allows `kms:Decrypt`, which a Cognito parameter under a customer
    managed key needs: see the end of this entry. On ParallelCluster the
    log actions no longer reach the log groups of other clusters whose
    names start with this cluster's name. On AWS PCS the rendered policy
    names the cluster and its Region: a policy written from the README's
    list may also have allowed the AWS PCS actions on other clusters, and
    the EC2 and CloudWatch reads in other Regions.
  - **Existing clusters.** Do this without waiting for the upgrade: the
    installer of every release since v2.0 creates the password without
    overwriting, so the new policies work with the release that a node
    runs.
    1. On ParallelCluster, render the policy again, at the top of a
       checkout of this release, and make it the default version of the
       policy that the head node has:

       ```bash
       ./iam/render-policy.sh <cluster-name> <region> > policy.json
       aws iam create-policy-version \
           --policy-arn arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name> \
           --policy-document file://policy.json --set-as-default
       ```

       A managed policy keeps at most five versions. If this one has five,
       delete an old one that is not the default first, with
       `aws iam delete-policy-version`. If you host `post-install.sh` in
       your own S3 bucket, give `render-policy.sh` the account ID and the
       bucket too, as when you created the policy. A head node that still
       has the five AWS-managed policies of the earlier quick start gets
       the rendered policy in their place: create it as the README's
       quickstart says, and change the cluster configuration. The stack
       uses none of the other rights of those five. Whatever else used
       them with the head node's role loses them:
       [iam/README.md](iam/README.md#what-the-policy-does-not-grant)
       lists what the rendered policy doesn't grant.
    2. On AWS PCS, create the login node's policy and attach it to the
       login node's role. Use the cluster's ID (`pcs_...`), not its name:

       ```bash
       ./iam/render-policy.sh --platform pcs <cluster-id> <region> > login-policy.json
       aws iam create-policy --policy-name pcs-monitoring-<cluster-name> \
           --policy-document file://login-policy.json
       aws iam attach-role-policy --role-name <login-node-role> \
           --policy-arn arn:aws:iam::<account-id>:policy/pcs-monitoring-<cluster-name>
       ```

       Then take away what the role had before: the policy that holds the
       README's old list, and `AmazonSSMManagedInstanceCore`. With the
       rendered policy alone, Session Manager, port forwarding and Run
       Command work on the login node. Other Systems Manager features,
       such as State Manager, Patch Manager and Inventory, need actions of
       the managed policy that the rendered policy doesn't have: a login
       node that uses them loses them when the managed policy goes. If
       your login node uses one, first give the role those actions in a
       policy of your own, without `ssm:GetParameter` and
       `ssm:GetParameters`. Those two are the reason to detach the managed
       policy: it allows them on every parameter of the account, to every
       account on the login node.
       [iam/README.md](iam/README.md#aws-pcs-login-nodes) names the
       actions. This project has not validated those features with such a
       policy. The commands:

       ```bash
       aws iam delete-role-policy --role-name <login-node-role> --policy-name <old-policy-name>
       aws iam detach-role-policy --role-name <login-node-role> \
           --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
       ```

       The first command removes an inline policy. If the old list is a
       managed policy, detach it with `aws iam detach-role-policy`
       instead. The login node keeps running through the change.
    3. Check the role with the IAM policy simulator, with
       `parallelcluster/<cluster-name>` or `pcs/<cluster-id>` for
       `<platform>/<cluster>`:

       ```bash
       aws iam simulate-principal-policy --policy-source-arn <node-role-arn> \
           --action-names ssm:PutParameter \
           --resource-arns \
               arn:aws:ssm:<region>:<account-id>:parameter/<platform>/<cluster>/grafana/admin-password \
               arn:aws:ssm:<region>:<account-id>:parameter/<platform>/<cluster>/grafana/cognito \
           --context-entries ContextKeyName=ssm:Overwrite,ContextKeyValues=true,ContextKeyType=string \
           --query 'EvaluationResults[].ResourceSpecificResults[].EvalResourceDecision' --output text
       ```

       It prints `explicitDeny` twice. With the earlier policy it prints
       `allowed` twice.
  - **With a customer managed key** on the Cognito parameter, the role
    needs `kms:Decrypt` on that key, which the earlier policy allowed and
    this one doesn't: add the statement that iam/README.md describes
    before you change the policy.
- **The Pushgateway ran on every head and login node, and nothing used
  it.** Since v3.0 nothing in the stack pushes to it. It still took pushes
  without authentication, under any labels. v3.4.4 made Prometheus drop
  pushed series under the stack's own names. Per-node names (`node_*`,
  `DCGM_*`) and other names still passed, so a push could add series to the
  panels that read node and GPU metrics, under the labels of any node.
  - **Who, and from where.** On the head or login node, any local account,
    and any SSM port-forwarding client through `/pushgateway/`.
  - **Affected releases.** Every release up to v3.4.4.
  - **The fix.** The Pushgateway is off unless `--pushgateway=on` turns it
    on. Off means no container, no `pushgateway` scrape job in Prometheus
    and no `/pushgateway/` route in nginx. Port 9091 is then free, and a
    local process that listens there gets neither a scrape nor a request
    from nginx. An install with the Pushgateway off removes the container
    of an earlier install, after Prometheus and nginx have their new
    configuration.
  - **If you push metrics of your own,** pass `--pushgateway=on` to the
    upgrade command above, and to the head or login node's `Args`,
    lifecycle action arguments or user data for the next cluster. To turn
    it on or off later, on the head or login node:

    ```bash
    sudo PUSHGATEWAY=on bash /opt/aws-parallelcluster-monitoring/installer/install.sh
    ```

    The installer saves the choice in
    `/etc/aws-parallelcluster-monitoring/pushgateway.env`, and later runs
    keep it. The file is on the instance: on AWS PCS, a login node that
    takes the place of another starts without it. See Upgrade notes, on
    the AWS PCS login node group. With the Pushgateway on, what v3.4.4's
    notes say about it holds: every local account can push, and
    Prometheus drops the pushed series under the stack's own names. The
    upgrade recreates the container in either case, and the Pushgateway
    keeps pushed metrics in memory only, so push again after the upgrade.
  - **Verify:** the first and the fourth Verify commands.
- **The docs' install snippets ran the `main` branch's script and the
  newest release as root, at every node boot.** Every snippet named
  `…/main/post-install.sh` as the script and `latest` as its argument. So
  what a node ran as root when it booted was what the `main` branch and the
  latest release held at that moment. Whoever could push to `main`, move a
  tag or edit a release changed it for every cluster created from the docs,
  without a change on the cluster's side.
  - **Affected.** Clusters created from the docs of v2.6.1 to v3.4.4.
    Clusters created from the docs of v0.9 and earlier installed from the
    `main` branch too: v0.8-beta and v0.9 named `…/main/post-install.sh`
    as the script, and v0.1-alpha to v0.8-beta installed the tree of the
    `main` branch, which the head node downloaded once, when the cluster
    was created. The README of v2.0 to v2.6 named a release tag, while the
    example configuration of v2.0 and v2.1,
    `parallelcluster-setup/pcluster.yaml`, named `…/main/post-install.sh`.
  - **The fix,** in two parts.
    - On GitHub, since 2026-12-18: a tag whose name starts with `v` can't
      be moved or deleted, the tag and the files of a release are locked
      when it is published, and `main` only takes commits whose CI checks
      passed.
    - In the docs: every snippet names this release, in the address of
      `post-install.sh` and as its argument. A node then installs the same
      code at every boot. `latest` stays documented as the other choice,
      with what it means. A test fails when a snippet names another
      version than the example configuration.
  - **Existing clusters** keep what their configuration names. To pin
    them, put `v3.4.5` in place of `main` in each script address and in
    place of `latest` in its argument: in the queues' `Script` and `Args`
    with `pcluster update-cluster`, and on AWS PCS in the compute node
    groups' lifecycle action or user data. The README's note
    "The version in these snippets" says how to upgrade a pinned cluster,
    and why the AWS PCS login node is upgraded in place.
  - **Check**, on any node:

    ```bash
    grep -m 1 '^## v' /opt/aws-parallelcluster-monitoring/CHANGELOG.md
    ```

    It prints the first release heading of the CHANGELOG that the node's
    last install or upgrade unpacked: `## v3.4.5` and its date on a node
    that installed this release. On a pinned cluster, a node that boots
    after a newer release is out prints the same heading.
- **Downloads that root runs had no integrity check.**
  - **The Docker Compose binary.** On Amazon Linux 2 and 2023 the
    installer downloads the Compose plugin from GitHub and runs it as
    root. Nothing checked the file. The installer now compares it with the
    SHA-256 of the pinned version, v5.8.1, for x86_64 and aarch64, and
    stops the install on a mismatch. Affected: every release up to
    v3.4.4. v2.0 to v3.4.4 downloaded the plugin on Amazon Linux 2 and
    2023, and v0.9 and earlier downloaded the `docker-compose` 1.27.4
    binary the same way, on every node. A node that already has a working
    Compose plugin keeps it.
  - **The container images.** Five of the seven images named a version
    and no digest, so a tag that is pushed again would bring other content
    under the same name. Every image now names its version and the digest
    of its image index, which covers amd64 and arm64, and CI requires it.
    Affected: every release up to v3.4.4; nginx has had a digest since
    v3.4.4 and dcgm-exporter since v2.12.
  - **Docker's packages on RHEL 9 and Rocky Linux 9.** When the import of
    the key of Docker's repository failed, the installer set `gpgcheck=0`
    for that repository and went on, so `dnf` installed Docker's packages
    without checking their signatures. A network error during the download
    of the key was enough. The installer now tries the import three times
    and then stops the install, as it does on Enterprise Linux 10.
    Affected: v2.6.2 to v3.4.4. The fallback was not seen to fire in our
    tests.
  - **Which nodes get these fixes:** the nodes that install this release.
    The check of the Compose binary and the import of Docker's key are in
    the step that installs Docker, which a node runs when it has no
    working Docker and Compose plugin: every new node whose AMI doesn't
    hold both. The upgrade of a running head or login node skips that
    step. The images are named by their digests on every node that
    installs this release: on a head or login node at the upgrade, and on
    a compute node when it is launched. A node that installs an earlier
    release gets none of the three: see Upgrade notes, on clusters whose
    queues, node groups or user data name an earlier release.
  - **Check, on a RHEL 9 or Rocky Linux 9 node** installed by v2.6.2 to
    v3.4.4. An upgrade doesn't run that step again, so it doesn't repair a
    repository file that an earlier install changed:

    ```bash
    grep -c '^gpgcheck=0' /etc/yum.repos.d/docker-ce.repo
    sudo sed -i 's/^gpgcheck=0/gpgcheck=1/' /etc/yum.repos.d/docker-ce.repo
    ```

    The first command prints `0` when the signature check is on. If it
    prints another number, the second command turns the check on again;
    `dnf` then imports the key that the file names at the next install.
  - **What stays as it is.** The installer doesn't pin Docker and the
    NVIDIA Container Toolkit to a version: they come from their
    repositories as packages whose signatures the package manager checks,
    and a pinned version breaks installs when a repository drops an old
    build.
  - **Verify:** the first Verify command, and on a new Amazon Linux node
    that installed Docker with this release, the line
    `Verified SHA-256 of docker-compose-linux-<arch>` in
    `/var/log/parallelcluster-monitoring-install.log`.
- **Grafana's session cookie had no `Secure` attribute.** nginx serves
  Grafana over HTTPS only, but a browser may send a cookie without that
  attribute over plain HTTP to the same host, where it can be read on the
  network path.
  - **Who, and from where.** Someone on the network path between a user's
    browser and the head or login node, when the browser is led to make an
    HTTP request to the host that it reaches Grafana at. Over SSM port
    forwarding, the host is `localhost`.
  - **Affected releases.** Every release up to v3.4.4.
  - **The fix.** `GF_SECURITY_COOKIE_SECURE=true`.
  - **Verify:** the fifth Verify command.
- **Prometheus answered requests from every web origin.** By default
  Prometheus repeats the request's origin in its CORS header. So a web page
  of another site, open in the browser of someone who reaches
  `/prometheus/` through SSM port forwarding, could read the Prometheus
  API: every metric of the cluster.
  - **Affected releases.** Every release up to v3.4.4.
  - **The fix.** Prometheus runs with an empty `--web.cors.origin`, and
    sends no CORS header to any origin. Grafana queries Prometheus from its
    server, and Prometheus's own pages come from the same origin, so
    neither needs the header.
  - **Verify:** the third Verify command.
- **nginx's TLS key belonged to the cluster's default user, and every
  installer run made a new one.** v3.4.4 gave the key the mode 0600. Its
  owner stayed the default user, who could read and replace it. And every
  installer run and upgrade made a new key and certificate, so a browser
  that had accepted the certificate met an unknown one after each run.
  - **Affected releases.** Every release up to v3.4.4.
  - **The fix.** The key (0600), the certificate and their directory
    belong to root. The installer keeps both while the node's host name
    and addresses are the same and the certificate has more than 30 days
    left, and makes new ones otherwise, or when a file is missing, damaged
    or readable by other accounts. The upgrade from v3.4.4 keeps the key
    and certificate that the node has.
  - **Verify:** the sixth Verify command.
- **Leftovers in how the stack handles secrets.**
  - **The install trace went to standard output.** The installer runs
    under `bash -x`, and the whole trace went where the script's output
    goes: on ParallelCluster to `cfn-init.log` and, with cluster logs on,
    to CloudWatch Logs; on AWS PCS to the lifecycle action's log or to
    `cloud-init-output.log`. The trace shows every command that root runs
    in the install, with its arguments. It now goes only to
    `/var/log/parallelcluster-monitoring-install.log`, which only root can
    read. Standard output has the installer's messages, and a failed
    install prints the last 80 lines of those. Affected: v2.0 to v3.4.4.
    In v0.3-beta to v0.9 the trace went to the file
    `/tmp/monitoring-setup.log` on the node, and v0.1-alpha and v0.2-beta
    ran without one.
  - **The new admin password was a command-line argument.** At the first
    install the installer passed the password to the AWS CLI as an
    argument, which every local account can read in the process list while
    the call runs. It now passes it in a file that only root can read, on
    tmpfs, and deletes the file right after. Affected: v2.0 to v3.4.4, at
    the first install of a cluster.
  - **The secrets directory belonged to Grafana's user.**
    `/run/grafana-secrets` and its files, the admin password and the
    Cognito client secret, belonged to uid 472, the user that Grafana runs
    as in its container, which only needs to read them. Grafana's
    container has always mounted the directory read-only, so Grafana's own
    process could not write there. Besides root, only a process with uid
    472 outside that container could have replaced the files, and the
    stack starts none. They now belong to root, and Grafana's container
    reads them through the group 472. Affected: v2.0 to v3.4.4.
  - **A second copy of the role's credentials.** The credentials timer
    wrote the instance role's key twice. Nothing has read the second file,
    `/run/prometheus-ec2-creds/credentials`, since v3.4.2. The timer no
    longer writes it and deletes the one that is there.
  - **The password's parameter outlives the cluster.** Nothing deletes
    `/<platform>/<cluster>/grafana/admin-password` with the cluster, and on
    ParallelCluster a new cluster of the same name takes the old password.
    The README now says so, with the command:

    ```bash
    aws ssm delete-parameter --region <region> --name /<platform>/<cluster>/grafana/admin-password
    ```

  - **Verify:** the sixth and the seventh Verify commands.
- **Grafana reported usage, checked for updates, and downloaded five apps
  at whatever version was current.** At its first start on a new data
  volume, Grafana 13.3 downloads five app plugins from grafana.com without
  naming a version, and runs them. The stack's dashboards use none of
  them. By Grafana's defaults it also sends usage counters to
  stats.grafana.org once a day, and asks grafana.com for newer versions of
  itself and of its plugins every 10 minutes.
  - **Affected releases.** The app downloads: v2.9 to v3.4.4. v2.12 to
    v3.4.4 run Grafana 13.3.2, which downloads the five apps. v2.9 to
    v2.11 run Grafana 13.0.2, which downloads four of them at its first
    start, all but Advisor. v2.0 to v2.8 run Grafana 11.2.2, which
    downloads none. v0.9 and earlier name no Grafana version: what a node
    downloads depends on the version that it pulled. The reports and the
    checks are Grafana's defaults, which no release changed.
  - **The fix.** Grafana sends no usage reports and checks for no updates.
    Of the five apps it installs one, Metrics Drilldown, at the fixed
    version 3.4.0, and doesn't load the other four (Advisor, Traces
    Drilldown, Logs Drilldown and Profiles Drilldown). A node that already
    has the five apps keeps their files in Grafana's data volume, and
    Grafana no longer loads the four.
  - **Verify:** the fifth Verify command.
- **What this release leaves as it is.** After a reboot, a GPU node can run
  jobs for some seconds before dcgm-exporter listens on port 9400: 7 and 14
  seconds were measured. A job that listens there in that time can serve
  `DCGM_*` series for its own node, and nothing else, since v3.4.4, and not
  more than one scrape's limit, since this release. slurmd is not made to
  wait for the exporters: that would keep a node out of Slurm whenever an
  exporter is slow or broken.

### Fixed

- **Container logs were never rotated.** Docker's default log driver keeps
  every line, on the disk that also holds Prometheus's data, outside
  Prometheus's size cap. nginx logs every request and Grafana every query:
  in a one-hour measurement, one browser tab left open on a node dashboard
  added log lines at 244 to 513 MB a day. At that rate the 21.6 GB that
  were free on the test head node's root volume last 6 to 12 weeks.
  - **Affected releases.** Every release up to v3.4.4, on head and login
    nodes above all.
  - **The fix.** Every container's log is rotated: three files of at most
    10 MB each, so at most 30 MB per container. `docker logs` works as
    before.
  - **Check:**
    `sudo docker inspect --format '{{.Name}} {{.HostConfig.LogConfig.Config}}' $(sudo docker ps -q)`
    prints `map[max-file:3 max-size:10m]` for every container.
- **An upgrade left the replaced images on the disk.** Docker Compose
  pulls the images that a new release names and keeps the old ones, for
  good.
  - **Affected releases.** Every release up to v3.4.4, on nodes that are
    upgraded in place: no release removed an image, so each upgrade that
    changed one left the old one behind.
  - **The fix.** The installer removes the images that the node's
    containers ran before the run and that the release no longer names,
    once the new containers run. It uses `docker image rm` without force
    and never prunes, so it leaves an image that a container uses, and
    every image that isn't the stack's. Images that upgrades before this
    release left stay: see Upgrade notes.
  - **Check**, after the upgrade, on the head or login node:

    ```bash
    sudo grep -E '^\[monitoring-install\] (Removed|Kept) image ' /var/log/parallelcluster-monitoring-install.log
    ```

    It prints what the upgrade did with each replaced image:
    `[monitoring-install] Removed image <reference>, which this release no longer runs`,
    or
    `[monitoring-install] Kept image <reference>: in use or already removed`
    when Docker removed nothing. It prints nothing after a run that
    replaced no image.
- **Grafana logged two errors at every start.** `Failed to read plugin
  provisioning files from directory` and `can't read alerting provisioning
  files from directory`: Grafana looks for a `plugins` and an `alerting`
  directory next to the stack's dashboards and data sources, and neither
  existed. The errors never affected a dashboard.
  - **Affected releases.** v2.0 to v3.4.4. Grafana 11.2.2, 13.0.2 and
    13.3.2, the three versions that these releases run, each log both
    lines.
  - **The fix.** Both directories exist, each with a README and no
    provisioning file.
  - **Check**, on the head or login node:

    ```bash
    sudo docker logs grafana 2>&1 | grep -c 'provisioning files from directory'
    ```

    It prints `0`. On an earlier release it prints `2` for each start of
    the container.
- **The README's AWS PCS command for Slurm's metrics removed the cluster's
  other Slurm settings.** `aws pcs update-cluster` replaces the whole list
  of custom settings, and the command passed only the two that the stack
  needs: a cluster with `MinJobAge` set lost it.
  - **Affected releases.** The README of v2.1 to v3.4.4, which is every
    release with AWS PCS support. A cluster is affected when it had other
    custom Slurm settings at the time the command ran.
  - **The fix.** The README's command reads the cluster's settings first
    and sends them back with the two:

    ```bash
    settings="$(aws pcs get-cluster --region <region> --cluster-identifier <cluster-id> \
            --query 'cluster.slurmConfiguration.slurmCustomSettings' --output json |
        jq -c '(. // []) as $all
            | ([$all[] | select(.parameterName == "CommunicationParameters") | .parameterValue | split(",")[]]
               + ["enable_http"] | unique | join(",")) as $communication
            | [$all[] | select(.parameterName != "MetricsType" and .parameterName != "CommunicationParameters")]
              + [{parameterName: "MetricsType", parameterValue: "metrics/openmetrics"},
                 {parameterName: "CommunicationParameters", parameterValue: $communication}]')"
    aws pcs update-cluster --region <region> --cluster-identifier <cluster-id> \
        --slurm-configuration "{\"slurmCustomSettings\": ${settings}}"
    ```

  - **If you ran the earlier command** on a cluster with other custom
    settings, the cluster no longer has them, and this command can't
    bring them back. Set them again, and then run this command: an
    `update-cluster` call that names only your own settings removes the
    stack's two.
  - **Check:**

    ```bash
    aws pcs get-cluster --region <region> --cluster-identifier <cluster-id> \
        --query 'cluster.slurmConfiguration.slurmCustomSettings' --output table
    ```

    It lists the cluster's custom Slurm settings, each name once:
    `MetricsType` with `metrics/openmetrics`, `CommunicationParameters`
    with `enable_http` among its values, and every other setting of the
    cluster, such as `MinJobAge`.
- **The README's command for the admin password failed on AWS PCS.** It
  named the cluster's name, and the installer names the parameter by the
  cluster's ID, so the command answered `ParameterNotFound`.
  - **Affected releases.** The README of v2.1 to v3.4.4, on AWS PCS only:
    the installer has named the parameter by the cluster's ID since v2.1,
    its first release for AWS PCS. On ParallelCluster the command worked.
  - **The fix.** The README prints one command per platform:

    ```bash
    aws ssm get-parameter --region <region> \
        --name /parallelcluster/<cluster-name>/grafana/admin-password \
        --with-decryption --query Parameter.Value --output text
    ```

    ```bash
    aws ssm get-parameter --region <region> \
        --name /pcs/<cluster-id>/grafana/admin-password \
        --with-decryption --query Parameter.Value --output text
    ```

  - **Check:** with the ID of an AWS PCS cluster (`pcs_...`), the second
    command prints the password.

### Changed

- **Component versions.** Prometheus v3.17.0 (from v3.16.0), Grafana 13.3.3
  (from 13.3.2), the Pushgateway v1.11.5 (from v1.11.4), dcgm-exporter
  4.10.0 with DCGM 4.8.0 (from 4.9.0 with DCGM 4.7.0), and Docker Compose
  v5.8.1 on Amazon Linux (from v5.8.0). node_exporter v1.13.1, nginx 1.30.9
  and cloudwatch-exporter v0.19.0 are unchanged, and now pinned by digest.
  The Pushgateway's v1.11.5 is a build with Go 1.27.3, which fixes
  vulnerabilities in Go's standard library.
- **The Pushgateway is off by default** (see Security).
- **`ComputeNodeNotMonitored`'s description** names the scrape limit among
  its causes.
- **CI tools.** shellcheck v0.12.0, PyYAML 6.0.5, and the unit tests also
  on Python 3.15. ci.yml also runs every Monday, on `main`.
- **`test-clusters/`** gives the ParallelCluster head node
  `AmazonSSMManagedInstanceCore` and the rendered policy, in place of five
  broad AWS-managed policies, and the AWS PCS login node only its rendered
  policy.

### Added

- **`iam/monitoring-login-node-policy.json`** and
  **`iam/render-policy.sh --platform pcs`**, the policy of an AWS PCS login
  node (see Security).
- **`post-install.sh --pushgateway=on|off`**, and `PUSHGATEWAY=on|off` for
  an `install.sh` re-run.
- **`SECURITY.md`**: where to report a vulnerability.
- **A watch on the pinned versions.** `.github/dependabot.yml` covers the
  GitHub Actions and the Python packages of the CI tools.
  `.github/ci/check-pins.py`, which `.github/workflows/pins.yml` runs every
  Monday, covers what Dependabot can't read: every image of
  `compose/*.yml` still resolves to its pinned digest for amd64 and arm64,
  and no pin is behind the newest stable version of its upstream project.
- **CI.** `.github/ci/check-configs.sh` also checks Grafana's settings,
  Prometheus's CORS flag, the Pushgateway's profile, scrape job and nginx
  route in both states, log rotation, a version and a digest on every
  image, and which services share the host's PID namespace.

### Documentation

- README:
  - every install snippet names this release, and one note says what that
    means, how to upgrade, and how to follow the newest release with
    `latest`;
  - the quick start alternative with five broad AWS-managed policies is
    gone;
  - the AWS PCS quickstart: the settings command, the rendered policy for
    the login node, and a new section on what a replaced login node loses
    and how to reboot it through Slurm;
  - the admin password: one command per platform, and the command that
    deletes the parameter with the cluster;
  - a section on the Pushgateway under Installer options;
  - where Amazon RES stands: 2026.09 is its final release, which AWS
    supports until 2027-09-30. This project keeps RES monitoring working
    until then and adds nothing new to it;
  - networks whose only way out is an HTTP proxy are not supported yet;
  - the Security section says who can read the Grafana admin password and
    the Cognito settings on each kind of node, and describes the scrape
    limit, the Pushgateway's default, Grafana's cookie and downloads,
    Prometheus's CORS answer and the TLS key;
  - the Roadmap no longer lists a managed Grafana and Prometheus path.
- `docs/public-access.md`: a gate in front of Grafana is a required step,
  a security group for the load balancer that admits only your address
  ranges, with a sign-in at the load balancer recommended on top. It says
  what a load balancer that is open to the internet exposes, and how to
  check the setup.
- `iam/README.md` describes the three policies, what each allows and
  doesn't, and their checks with IAM Access Analyzer and the IAM policy
  simulator.
- `cognito/README.md`, `docs/imds-secured-design.md`,
  `docs/cost-estimates.md` and `docs/slurm-metrics.md` follow the changes
  to the secrets' owners, the credentials file, the Pushgateway and the
  scrape limit.
- `docs/custom-ami.md` and `parallelcluster-setup/` name this release in
  the AMI build component's address and in the example configuration.

### Tests and CI

#### Added

- **An installer harness, `tests/installer/`.** It runs the real
  `post-install.sh` and `installer/install.sh` as root in containers of the
  supported operating systems, as a node runs them at boot, and checks what
  they leave: files, owners and modes, the rendered configuration, the
  commands that the installer ran and what it logged. `promtool` checks
  every `prometheus.yml` that the installer rendered.
  - **Nodes.** AWS ParallelCluster head, compute and GPU nodes; AWS PCS
    login and compute nodes, with a launch template and in standard
    configuration; an Amazon RES desktop.
  - **Scenarios.** A first boot and a re-run, with the OS bootstrap and on a
    node that has a container runtime; `latest`; `--compute-failure`;
    `--prometheus-retention-size`; `--pushgateway`; `--offline` and the AMI
    bake; Amazon RES discovery; the Cluster Logs dashboard; the containers'
    AWS credentials; and the change between the Slurm exporter and native
    Slurm metrics.
  - **Operating systems.** Amazon Linux 2023 and 2, Ubuntu 22.04, 24.04 and
    26.04, RHEL 9 and 10 (UBI images), Rocky Linux 9 and 10, pinned by
    digest.
  - **What stands in.** Stub commands answer for GitHub, IMDS, the AWS CLI,
    Docker and systemd. No container of the stack starts and nothing calls
    AWS, so the harness doesn't replace a test on a cluster.
  - `tests/installer/matrix.sh pr` runs the 52 runs that need no network:
    their containers have none. `tests/installer/matrix.sh full` adds 24
    runs that install Docker, the Compose plugin and the NVIDIA Container
    Toolkit from package repositories.
- **Unit tests for shell code that had none.** They run the scripts as they
  are, as an ordinary user, with stub commands and with the scripts'
  absolute paths pointed into a temporary directory:
  - `post-install.sh`: the arguments, the lookup of the latest release, the
    download, `--offline`, the handoff to the installer, and
    `--compute-failure`;
  - `installer/platform/`: which platform and which role a node has;
  - `installer/common.sh`: the choice of the OS script, the size cap on
    Prometheus data, the Slurm metrics source, the component that a kept
    failure names, the edit of root's crontab, the services that the
    installer disables, the checksum of the Slurm exporter, and what keeps
    secrets out of the install trace;
  - `custom-metrics/refresh-grafana-cognito.sh`,
    `refresh-grafana-password.sh` and `efa-metrics.sh`;
  - `iam/render-policy.sh`, for a Region of each partition;
  - that both Prometheus configurations load every file of
    `prometheus/rules/`.
- **CI.** Every pull request and every push to `main` now also runs the
  installer harness without network, and the unit tests in an Amazon Linux 2
  image, which has bash 4.2 and gawk 4.0. A second workflow,
  `installer-full.yml`, runs the harness's full matrix every week, and on
  changes to the installer or the harness. It also looks up the latest
  release and downloads its tarball from GitHub with `post-install.sh`'s own
  functions. A weekly run that fails without a change here shows that a
  package, a repository or a download that node boots depend on has changed.
- **[tests/README.md](tests/README.md)** says how to run every check
  locally.

#### Fixed

- **Four tests failed when the test runner ignores SIGHUP**, for example
  under `nohup`: two of `test_installer_restarts.py` and two of
  `test_manual_reload.py`. Their stand-in for Prometheus traps SIGHUP, and a
  shell can't trap a signal that was ignored when it started. The tests now
  start their processes with the default action for SIGHUP, and run a second
  time with SIGHUP ignored.

#### Not covered

- **The running stack.** No job starts the head node's containers, so
  Grafana's provisioning, the path from nginx to Grafana, and Prometheus's
  scrapes are still checked only on a cluster.
- **What needs AWS:** `cognito/setup-grafana-client.sh`,
  `parallelcluster-setup/build-ami.sh`, the scripts in `test-clusters/`, and
  a smoke test on a live cluster.
- **arm64.** The harness and its downloads are x86_64 only.
- **Some cases of the installer**, which are left for the changes that
  settle how it handles them: an AWS PCS cluster whose API gives no
  slurmctld address, a `monitoring-role` tag with a value other than `login`
  or `compute`, an Amazon RES desktop with neither `ec2-user` nor `ubuntu`,
  an AWS PCS login node that can't read its instance ID, a download that
  fails once, a package manager lock on Ubuntu 22.04 and 24.04, and an
  Enterprise Linux 9 image that has `curl-minimal` instead of `curl`.
- **The installer's package fallbacks** on a node that has Docker but lacks
  jq or python3, and its wait loops.
- **Upstream versions.** Since this release, `pins.yml` checks every week
  that each pinned container image exists for both architectures, and that
  no pinned version is behind its upstream project: see "A watch on the
  pinned versions" above. Nothing watches the operating system images that
  the harness pins by digest in `tests/installer/images`, or what the
  installer takes from package repositories without a version: Docker, the
  NVIDIA Container Toolkit and the operating systems' packages.
- **The docs' content:** external links, and the commands and version
  numbers that the docs give, apart from the Prometheus reload command
  and, since this release, the release that the install snippets name and
  the versions in the README's Components table.

### Upgrade notes

- **New clusters:** use the snippets of this release's README, which name
  `v3.4.5`. Give the head node `AmazonSSMManagedInstanceCore` and the
  rendered policy, and an AWS PCS login node only its rendered policy.
- **Running clusters:** run the upgrade under Security on the
  ParallelCluster head node or the AWS PCS login node, then change the
  role's policy as the Security entry on the node's role says. Nothing has
  to be run on a compute node. It gets this release when it installs it:
  when it is launched, where its queue or node group names `v3.4.5` or
  `latest`. Compute nodes that are running keep the release that they
  installed until they are replaced.
- **Clusters whose queues, node groups or user data name an earlier
  release** keep it on every node that launches: earlier tags are not
  changed. A node that installs v3.4.4, for example, still:
  - downloads the Docker Compose binary without a check and runs it as
    root, on Amazon Linux 2 and 2023;
  - installs Docker's packages without signature checks when the import
    of the key fails, on RHEL 9 and Rocky Linux 9;
  - pulls every image but nginx and dcgm-exporter by its tag, without a
    digest;
  - runs its containers without log rotation;
  - prints its install trace to standard output, where the script address
    names v3.4.4 too.

  The first two happen where the node installs Docker, which it does
  unless its AMI holds Docker and the Compose plugin. On a running
  cluster, nothing else brings those two fixes: the upgrade of the head or
  login node doesn't install Docker again.

  Move the version to `v3.4.5`, in the script address and in its argument:
  in each queue's `Script` and `Args` with `pcluster update-cluster`,
  which needs a `QueueUpdateStrategy` or a stopped compute fleet for that
  change, and on AWS PCS in the compute node groups' node lifecycle
  action or user data. The same holds for Amazon RES desktops, in the
  project's launch script. Nodes that are running keep their release
  until they are replaced. The Check of the Security entry on the install
  snippets prints the release that a node installed.
- **The AWS PCS login node group is the exception.** A change of its
  version or of its arguments is an update of the node group, for which
  AWS PCS replaces the login node, and the new one starts without the
  monitoring history: see "What a replaced login node loses" in the
  README. So the upgrade under Security runs on the login node itself,
  and the node group keeps what it names. Whenever AWS PCS replaces the
  login node, the new one installs what the node group names, without
  what an installer run saved on the old one:
  - a node group that names an earlier release installs that release
    again: run the upgrade on the new login node too;
  - a node group without `--pushgateway=on` among its arguments, or in
    its user data, leaves the new login node without the Pushgateway once
    it runs this release. If you push metrics of your own, pass the
    option to the upgrade again, or turn the Pushgateway on as the
    Security entry on it says.

  Or change the node group at a time when a new login node is acceptable:
  its version to `v3.4.5`, with `--pushgateway=on` among its arguments if
  you push metrics of your own.
- **Custom AMIs** hold the images of the release that their build
  installed: for v2.12 to v3.4.4, node_exporter v1.13.1 and, on a GPU
  AMI, dcgm-exporter 4.9.0. A GPU node on such an AMI that installs this
  release pulls dcgm-exporter 4.10.0 when it is launched: rebuild the AMI
  (`docs/custom-ami.md`) so that nodes don't pull the new image.
  node_exporter's version is the same, and this release names it by its
  digest. Compute nodes that held the image from v3.4.4's install, as such
  an AMI does, didn't pull it again when they installed this release:
  Compose started the container from the image on the disk, and on the GPU
  node no DNS query for the registry was seen. A node of a custom AMI was
  not tried. Queues in the offline boot mode stay on the release that their
  AMI holds: to move them, rebuild the AMI and change the queue, as
  "Upgrades" in `docs/custom-ami.md` says.
- **The Pushgateway goes,** with its container, its scrape job and its
  nginx route, unless you pass `--pushgateway=on`. `/pushgateway/` then
  answers 404. v3.4.4's third Verify command no longer lists port 9091
  unless the Pushgateway is on.
- **Every container of the head or login node is recreated once.** The
  landing page and Grafana pause, Prometheus misses some scrapes, and the
  containers' old logs go.
- **The upgrade removes the images that it replaces:** from v3.4.4,
  Prometheus v3.16.0, Grafana 13.3.2 and the Pushgateway's. It keeps the
  images that this release still runs under the same version. Images that
  earlier upgrades left stay. To see them, with the images in use:

  ```bash
  sudo docker image ls --digests --format '{{.Repository}}:{{.Tag}} {{.Digest}} {{.ID}} {{.Size}}' | grep -E '^(prom/(prometheus|pushgateway|cloudwatch-exporter)|grafana/grafana|quay.io/prometheus/node-exporter|nginx|nvcr.io/nvidia/k8s/dcgm-exporter):'
  ```

  A line whose digest is one that the first Verify command prints is an
  image in use; this release's own pulls show `<none>` as their tag. Every
  other line is an older image: `sudo docker image rm <ID>` removes it,
  and Docker refuses when a container uses it.
- **Container logs are rotated:** at most three files of 10 MB per
  container.
- **Grafana:**
  - it sends no usage reports and checks for no updates, and of its apps
    it loads only Metrics Drilldown, at version 3.4.0. It no longer loads
    the Traces, Logs and Profiles Drilldown apps and Advisor; their files
    stay in the data volume of a node that had them;
  - its session cookie is `Secure`: it works over HTTPS only, which is how
    nginx serves Grafana.
- **Prometheus:**
  - it sends no CORS header, so a web page of another origin can't read
    its API. Grafana is not affected;
  - it refuses a scrape of a compute node or RES desktop over 50,000
    samples or 10 MB. If you export that much from one node through
    node_exporter's textfile collector, the node shows as down and
    `ComputeNodeNotMonitored` fires: export less from that node;
  - its targets page has a new scrape pool on ParallelCluster,
    `ec2_instances_head_node`. The series of the head node keep
    `job="ec2_instances"`;
  - if you maintain your own `prometheus.yml`, take over the two limits of
    the `ec2_instances` and `res_instances` jobs, the head node's scrape
    configuration, and the `# BEGIN pushgateway` and `# END pushgateway`
    lines, between which the installer puts the Pushgateway's job.
- **nginx's TLS key and certificate are kept** across installer runs and
  upgrades, and belong to root. A browser that accepted the certificate
  keeps it.
- **`/run/grafana-secrets` belongs to root,** with the group 472 and the
  modes 0750 and 0640. Besides root, only a process with the group 472 can
  read it, as Grafana's container does; uid 472 alone no longer can.
- **`/run/prometheus-ec2-creds/credentials` is gone.** The containers read
  `process.json` since v3.4.2. A script of your own that read the old file
  must use `process.json`, through `credential_process`, as
  `/etc/aws-parallelcluster-monitoring/aws/config` does.
- **The install trace is no longer on standard output:** not in
  `cfn-init.log`, CloudWatch Logs, the AWS PCS lifecycle log or
  `cloud-init-output.log`. It is in
  `/var/log/parallelcluster-monitoring-install.log`, for root. A failed
  install prints the last 80 lines of the installer's output, not of the
  trace.
- **On RHEL 9 and Rocky Linux 9, an install fails when the key of Docker's
  repository can't be imported,** after three attempts. It used to go on
  without signature checks. On compute nodes, `--compute-failure=continue`
  keeps such a failure like any other.
- **On Amazon Linux, a new node that installs this release gets the
  Compose plugin v5.8.1,** checked against its SHA-256. A node that has
  Docker and a working Compose plugin keeps it: a head or login node at
  the upgrade, and a node on a custom AMI that holds both.
- **The IAM policies changed.** The policies that existing roles have keep
  working with this release. The new ones take rights away: see the
  Security entry on the node's role for the commands. With a customer
  managed key on the Cognito parameter, add `kms:Decrypt` on that key
  first. On AWS PCS, the login node's role then has the rendered policy
  and no `AmazonSSMManagedInstanceCore`, as on a new cluster. With the
  rendered policy alone, Session Manager, port forwarding and Run Command
  work on the login node. Other Systems Manager features, such as State
  Manager, Patch Manager and Inventory, need actions of the managed policy
  that the rendered policy doesn't have: a login node that uses them gets
  those actions in a policy of your own, as step 2 of that entry says.
- **The docs' snippets name a release.** A cluster created from them
  installs that release at every boot, until you change the version. A
  cluster created with `main` and `latest` keeps following the newest
  release.
- **`test-clusters/`:** `pc-create.sh`, its dry run included, creates the
  IAM policy `PREFIX-pc-monitoring`, and `pcs-create.sh` creates
  `PREFIX-pcs-login`. `teardown.sh` deletes both.

### Validation

This release was validated live on 2026-12-19 in us-east-1, on five
clusters: three with Amazon Linux 2023 and two with RHEL 9.9. The
ParallelCluster head nodes were c6i.large, with `Imds.Secured: true`:

- ParallelCluster 3.16.3, Amazon Linux 2023, native Slurm metrics,
  CloudWatch logs on, a static c6i.large compute node and a static
  g4dn.xlarge GPU node with a Tesla T4: created with v3.4.4 and upgraded
  in place;
- AWS PCS, Slurm 26.05, standard configuration, the AWS PCS sample AMI for
  Amazon Linux 2023, a login node and a static c6i.large compute node:
  created with v3.4.4 and upgraded in place. Both node groups then got the
  README's node lifecycle files with `update-compute-node-group`, and AWS
  PCS replaced both nodes, which installed this release;
- ParallelCluster 3.16.3, Amazon Linux 2023, native Slurm metrics,
  CloudWatch logs on, a static c6i.large compute node and a static
  g4dn.xlarge GPU node: created with this release from the README's
  quickstart;
- ParallelCluster 3.16.3, RHEL 9.9, native Slurm metrics, no compute node:
  created with v3.4.4 and upgraded in place;
- ParallelCluster 3.16.3, RHEL 9.9, native Slurm metrics, no compute node:
  created with this release.

The two RHEL 9.9 head nodes served the checks of the item "RHEL 9, and
Docker's repository" below. Every other check ran on the three clusters
with Amazon Linux 2023.

The commands of this section, and those that this release adds or changes
in the README and the docs, ran as printed, but for two, whose subjects
the list at the end names: the launch script of an Amazon RES project in
the README, and the load balancer's command in `docs/public-access.md`.
They ran by the cluster's default user on the nodes, by root for the user
data blocks, and from a workstation for the AWS CLI and `pcluster`
commands, with the branch under test in place of v3.4.5, the placeholders
replaced, and the compute nodes' policy under another name. The test
fixtures were a test exporter on port 9400 of the compute nodes without a
GPU, where nothing of the stack listens, marker series pushed to the
Pushgateway while it was on, and on one RHEL node the state that an
earlier install left when the import of Docker's key failed. These checks
passed:

- **The upgrade from v3.4.4.** On the ParallelCluster head node and on the
  AWS PCS login node, the upgrade command ended without an error and
  recreated every container once. Probed every 0.2 seconds, the landing
  page didn't answer for at most 0.5 seconds, and Grafana's health endpoint
  for at most 9.8 seconds. The Pushgateway's container, image, scrape job
  and nginx route were gone. Both nodes kept Prometheus's history,
  Grafana's database, and nginx's key and certificate, with the same
  fingerprint. The Verify commands printed what Security describes, on the
  upgraded nodes, on the new cluster and on the new login node, and before
  the upgrade what it says of v3.4.4. On the new cluster's head node, a
  size cap set with `--prometheus-retention-size=20GB` was still in place
  after the upgrade command ran again without the option, and that run
  recreated no container.
- **Scrape limits.** On each cluster, the test exporter served 49,000
  samples, which Prometheus stored, and then 51,000: Prometheus refused the
  scrape with `sample limit exceeded`, the target showed as down, and
  nothing of that scrape was stored. On the new cluster a body of 12 MB got
  `body size limit exceeded`. The head node's own scrape configuration had
  no limit, and its series kept `job="ec2_instances"`.
- **The node's role.** On the upgraded ParallelCluster cluster after the
  commands of step 1, and on AWS PCS after those of step 2, the check of
  step 3 printed `explicitDeny` twice, where it had printed `allowed`
  twice. A real `put-parameter --overwrite` with the node's role, with the
  value that the parameter already had, succeeded with the earlier policy
  and failed with an explicit deny with the new one, and the role could not
  create the Cognito parameter. On the new cluster and on the new login
  node, whose roles had the new policy from the start, the installer
  created the admin password: CloudTrail recorded one `PutParameter` by the
  node's role, without overwrite. IAM Access Analyzer reported no finding
  for either rendered policy. With the rendered policy alone on the AWS PCS
  login node's role, Run Command, a Session Manager session and a port
  forward to port 443 worked, on the upgraded login node, on the new one
  and after its reboot. With the new policies the refresh timers ran
  without an error, and so did the cost collector, on AWS PCS once the
  policy had the fix described below. The Cluster Logs dashboard's queries
  answered, and the head node's role read a Cognito parameter under the
  default key, after which Grafana's sign-in page showed the Cognito link.
- **The Pushgateway.** After the upgrade, port 9091 had no listener,
  Prometheus no `pushgateway` job and nginx no route: `/pushgateway/`
  answered 404 on the node and from a compute node. The upgrade command
  with `--pushgateway=on`, and on AWS PCS `PUSHGATEWAY=on` with
  `install.sh`, started only the Pushgateway's container, v1.11.5 by its
  digest, and paused nothing else. `/pushgateway/` then answered 200 on the
  node and 403 from a compute node. Of a push by the default user,
  Prometheus kept the marker series under `node_*` and under names of their
  own, and dropped those under the stack's names. A later installer run
  kept the choice, and `PUSHGATEWAY=off` removed the container, its image,
  the job and the route.
- **The install snippets.** The cluster created from the README's
  quickstart installed this release on its three nodes. The Check printed
  this release's heading on every node that installed it, and v3.4.4's on a
  node that had not. `pcluster update-cluster`, with a
  `QueueUpdateStrategy`, moved one queue to this release: its node was
  replaced and installed it, and the other queue's node kept v3.4.4.
- **Downloads.** On Amazon Linux 2023, the six nodes that installed
  Docker with this release logged
  `Verified SHA-256 of docker-compose-linux-x86_64` and ran the Compose
  plugin v5.8.1, and the upgraded head and login nodes kept their plugin,
  v5.8.0. Every container of every node that installed this release ran an
  image named by its version and its digest.
- **RHEL 9, and Docker's repository.** The RHEL 9.9 head node created
  with this release installed it without an error. Its install log showed
  one import of the key of Docker's repository, before `dnf` installed
  Docker's packages, and the RPM database held the key. On both RHEL
  nodes the first command of the check under Security printed `0`, and
  the second changed nothing in the repository file. On the node created
  with v3.4.4, the line that the earlier installer ran when the import
  failed then set `gpgcheck=0` in the file's four sections, and Docker's
  key was taken out of the RPM database, as on a node where the import
  had failed. The upgrade command ended without an error there, skipped
  the step that installs Docker, and left the file as it was: the first
  command printed `4`. In that state `dnf` reinstalled a package of the
  repository without a key in the RPM database. The second command gave
  the file the content that it had after the install, and the first
  printed `0`. At the next reinstall of that package, `dnf` imported the
  key from the address that the file names, and the RPM database held it
  again. On that node the upgrade recreated every container once, the
  landing page didn't answer for at most 0.9 seconds and Grafana's health
  endpoint for at most 14.3 seconds, and the installer logged that it
  kept nginx's key and certificate, which then belonged to root. The
  Verify commands printed what Security describes on both nodes, and
  before the upgrade what it says of v3.4.4.
- **The trace and the secrets.** On the nodes that installed this release,
  `cfn-init.log` and its CloudWatch Logs stream, `cloud-init-output.log`
  and the AWS PCS lifecycle action's log held no line of the installer's
  trace: with v3.4.4, the lifecycle action's log of the login node held 545
  trace lines. The install log, with the trace, had mode 600 and belonged
  to root. On the two nodes where the installer created the admin password,
  and on the upgraded head node, the password's value was in none of these
  logs, in the journal or in the containers' logs. A process with uid 472
  and another group could not read the password file, and one with the
  group 472 could. nginx's key and certificate belonged to root, and an
  installer re-run logged that it kept them.
- **Grafana.** The DNS queries of the new cluster's head node were captured
  from before its install on. At its first start Grafana looked up
  grafana.com and storage.googleapis.com, for the download of Metrics
  Drilldown, and neither name in the 42 minutes after it, in which
  installer runs recreated the Grafana container. On the upgraded head
  node, a capture from 14 to 27 minutes after the upgrade saw no such
  query. Grafana loaded one app, Metrics Drilldown 3.4.0, also on the
  upgraded nodes, whose volumes keep the files of the five. Its two session
  cookies had the `Secure` attribute, and the sign-in worked through SSM
  port forwarding. Its log held none of the two errors of Fixed, and four
  on v3.4.4, two for each start.
- **Container logs and replaced images.** 120,000 requests to nginx left
  three log files, the two full ones of 10 MB each, and `docker logs` kept
  working. The upgrade's log named the three images that it removed and the
  two that it kept, as the Check of Fixed prints them, and Docker refused
  to remove an image that a container used. A compute node and a GPU node
  that held v3.4.4's images, as a custom AMI of v3.4.4 does, installed this
  release in place: Compose started node_exporter from the image on the
  disk and pulled only dcgm-exporter 4.10.0.
- **The AWS PCS settings and the password commands.** The README's settings
  command ran on the AWS PCS cluster, whose settings held `MinJobAge` and
  the two metrics settings. The cluster was active again within 4 minutes,
  and the Check listed each of the three names once. On both platforms, the
  README's command for the admin password printed the value of the node's
  password file, compared by their SHA-256. After the README's
  `delete-parameter` command, the new login node created the parameter
  again.
- **Component versions.** On the new cluster's GPU node, dcgm-exporter
  4.10.0 exported the same 37 metric names as 4.9.0 on the upgraded
  cluster's, and the GPU dashboards answered. Prometheus was v3.17.0 and
  Grafana 13.3.3 on every head and login node that installed this release.
- **The credentials' expiry.** On the upgraded head node and the upgraded
  login node, with the refresh timer stopped, the containers' credentials
  file got an expiry 5 minutes ahead, and 2 minutes later a made-up key.
  Prometheus, Grafana and cloudwatch-exporter used the key that they had
  loaded until it expired, and then read the file again without a restart:
  each one's AWS calls began to fail between 290 and 309 seconds after the
  start, with the made-up key. Prometheus's calls worked again once the
  file held the role's key again, about 395 seconds after the start, and
  cloudwatch-exporter's and Grafana's between 530 and 544 seconds, when the
  made-up key had expired. No container restarted. v3.4.4 had behaved the
  same on both nodes before the upgrade.
- **A replaced AWS PCS login node, and its reboot.** The new login node
  started as the README says: without Prometheus's history, with a new
  Grafana database, with cost totals from zero, and without the
  Pushgateway, which was on when the old node was replaced. After `sudo
  "$(command -v scontrol)" reboot` with the node's name from `scontrol show
  nodes`, the instance was the same and booted 13 seconds after the
  command. Its five containers had started again 50 seconds after the
  command, and its five timers were active. Prometheus's oldest data was
  older than the reboot, Grafana's data volume was the same, and no install
  ran again. Seven minutes later AWS PCS had not replaced the node.
- **The docs.** The security group commands of `docs/public-access.md`
  created a group that admits port 443 from the VPC's address range only,
  its check printed `401` and `403` from a compute node against the head
  node's private address, and its cleanup commands removed the group.
  `test-clusters/pc-create.sh --dryrun` passed and gave the head node
  `AmazonSSMManagedInstanceCore` and the rendered policy only, and
  `teardown.sh` deleted its policies. `check-pins.py images` found the
  seven images at their digests for both architectures, and `check-pins.py
  upstream` no pin behind its upstream version.
- **No regression.** v3.4.2's and v3.4.4's Verify commands, v3.4.3's Check
  commands and v3.4.4's check of the queue policy printed what those notes
  describe, on the upgraded nodes, on the new cluster and on the new login
  node. v3.4.4's third Verify command listed port 9091 only while the
  Pushgateway was on, and its check of Amazon RES discovery printed `0`: no
  node had discovery on. Across the upgrade, the only metric names that
  went were those of the Pushgateway's own target and of what had been
  pushed to it, and the label sets of `up` differed only by that target.
  Run through Grafana minutes before the upgrade and again after it, the
  424 panel queries of the ParallelCluster cluster and the 337 of AWS PCS
  failed in neither run and lost no series. Signed in as admin through
  nginx with a session cookie, every dashboard rendered without an error
  before and after the upgrade, on the new cluster and on the new login
  node: 13 on ParallelCluster and 12 on AWS PCS. The landing page, the
  redirect from `http://`, Grafana's health and login pages and
  `/prometheus/` (200 on the node and through SSM port forwarding, 403
  through the node's private address) answered as before.

Validation found one defect in this release, in the new policy of the AWS
PCS login node, and fixed it. The policy allowed
`pcs:ListComputeNodeGroups` on the cluster, which is the resource that
AWS's service reference names for the action. AWS PCS checks the action
against the cluster's node groups, and denied the call. On the new login
node, whose role had the rendered policy alone, the cost collector's `pcs`
stage failed at every attempt, and Cluster Costs showed the node group's ID
in place of its name. The upgraded login node had passed the same check
minutes after its role got the policy: it still held the list of node
groups, which the collector reads again once an hour. The policy now names
the cluster and its node groups for that action. With it the call was
allowed, at every attempt from 6 minutes after the change, the stage
passed, and the checks of the role passed again. Two more changes came out
of the validation. GitHub's code scanning flagged a regular expression of a
new unit test, which the test now does without: no node runs it. And the
README's line on Grafana's one download now names both hosts that the
capture saw.

Not validated live: Amazon Linux 2, Ubuntu, RHEL 10 and Rocky Linux, where
the installer harness runs the installer in CI, with the import of Docker's
key on Rocky Linux 9 in its full matrix; on RHEL 9, a compute node and
every check other than those of its item above; arm64; ParallelCluster 3.14
and 3.15, and with them the Slurm exporter path, which the unit tests and
the harness's `slurm-metrics` scenario cover; a real Amazon RES environment
with the launch script of its project, the limit of its `res_instances` job
and RES discovery across the upgrade, which the unit tests and the harness
cover; GPUs other than a Tesla T4, and GPU nodes on AWS PCS; a key of the
instance role that expires at its own time; a sign-in through Amazon
Cognito, whose settings were made up for the test; a customer managed key
on the Cognito parameter; the load balancer, its certificate, its DNS
record and its sign-in in `docs/public-access.md`; State Manager, Patch
Manager and Inventory on a login node with a policy of your own; the AWS
GovCloud (US) and China Regions, for which the unit tests render both
policies; a boot from a custom AMI, the AMI build and the offline boot
mode; a cluster configuration, a launch template or a node group created
with the README's examples of `--compute-failure=continue`,
`--prometheus-retention-size` and `--pushgateway=on`, whose options ran
through the user data blocks and the upgrade command; a failed install, a
Compose download that doesn't match its checksum, and a new key and
certificate for nginx after 30 days or a change of the node's names, which
the unit tests and the harness cover; the AWS PCS settings command on a
cluster with other `CommunicationParameters` values, which a unit test
covers; `test-clusters/pcs-create.sh`, and `pc-create.sh` beyond its dry
run; and upgrades from releases other than v3.4.4.

## v3.4.4 — 2026-12-18

Security fixes, and two bug fixes. Prometheus no longer keeps series under
the stack's own names from scrape targets that the stack doesn't control: a
process on a compute node, a Slurm job included, could add to the
cluster-wide Slurm and storage panels. Prometheus now scrapes the services
on its own node at 127.0.0.1 and not at `localhost`, which leads to `[::1]`
first on some operating systems. An upgrade now brings the nginx that the
release names, 1.30.9: until now a node kept the nginx patch release of its
first install. The docs no longer give queues
`AmazonSSMManagedInstanceCore`, which lets every Slurm job read the Grafana
admin password and the Cognito settings: a new policy file gives compute
nodes SSM access without that. The installer creates nginx's TLS key with
mode 0600 on Amazon Linux 2 too. The bug fixes: this release installs on
Amazon Linux 2 head nodes again, where v3.4.2 and v3.4.3 fail, and an
upgrade no longer removes Amazon RES discovery. Upgrade every
ParallelCluster head node and AWS PCS login node. Clusters created from the
docs of v2.0 to v3.4.3 also need a change of their queues' IAM roles, which
needs no upgrade: see the Security entry on the queue policy. Compute nodes
need nothing.

### Security

- **Upgrade.** Run this release's installer on each ParallelCluster head
  node and AWS PCS login node:

  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.4.4/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" v3.4.4
  ```

  From v3.4.2 or v3.4.3 it recreates the nginx container and no other, so
  the landing page and `/grafana/` don't answer for a moment. As on every
  run, nginx gets a new self-signed certificate, and Prometheus reloads.
  Amazon RES discovery stays on without `RES_ENVIRONMENT_NAME` (see Fixed).
  From v3.4.1 or earlier, see Upgrade notes. `latest` resolves to v3.4.4
  once it is released.
- **Verify**, after the upgrade, on the head or login node:

  ```bash
  sudo docker exec nginx nginx -v
  curl -s http://127.0.0.1:9090/api/v1/status/config | grep -o '__tmp_drop' | wc -l
  curl -s http://127.0.0.1:9090/api/v1/targets | grep -oE '"scrapeUrl":"http://(localhost|127\.0\.0\.1):[0-9]+' | sort | uniq -c
  sudo stat -c '%a' /opt/aws-parallelcluster-monitoring/nginx/ssl/nginx.key
  ```

  1. The first command prints `nginx version: nginx/1.30.9`.
  2. The second prints `5`, or `10` with Amazon RES discovery on: the
     five rules of each job that scrapes compute nodes or RES desktops.
     v3.4.3 prints `0`.
  3. The third prints one line per port, each with `127.0.0.1` and none
     with `localhost`: 9090, 9091 and 9106 everywhere, 6820 (5 targets) or
     9092 on ParallelCluster, and 9100 on AWS PCS.
  4. The fourth prints `600`.
- **Series from scrape targets that the stack doesn't control reached the
  cluster-wide panels, the recording rules and an alert.** Prometheus kept
  every series that a scrape target served, under any metric name. The
  Slurm and storage panels read their series without naming a source: 65
  panel queries on Cluster Summary, Slurm Detail and Compute Node List
  read `slurm_*` series that way, and 23 queries of the Storage dashboard
  read `aws_efs_*` and `aws_fsx_*` series. Ten recording rules, the
  fallback branch of the 19 node-state rules and the
  `MonitoringInstallFailed` alert read their series from every target too.
  So a series under one of these names, from any target, was added to the
  real ones.
  - **Who, and from where.**
    - Any process on a compute node or an Amazon RES desktop that listens
      on a scraped port while its exporter doesn't, a Slurm job included.
      Prometheus scrapes port 9400 on every compute node, and nothing
      listens there on a node without a GPU. On a GPU node the port is
      free for some seconds after a reboot, before dcgm-exporter listens:
      7 and 14 seconds were measured. Port 9100 is free where
      node_exporter isn't running: on a compute node whose failed install
      was kept with `--compute-failure=continue`, in a queue or node group
      without the installer, and on a RES instance that didn't run the
      launch script.
    - On the head or login node, any local account, and any SSM
      port-forwarding client, through the Pushgateway. It takes pushes
      without authentication, and its scrape job keeps the labels of a
      push, so a pushed series can carry the labels of any target. v3.0
      and v3.4 dropped pushed cost and snapshot series; every other name
      passed.
  - **Impact.** Such a process could add series to the Slurm panels (job
    counts, node states, top users and accounts, pending reasons and RPC
    statistics), to the job column of Compute Node List and to the Storage
    dashboard, make a panel fail with duplicate series, and raise
    `MonitoringInstallFailed`. It could also serve any number of series:
    Prometheus sets no limit. It could not change a cost figure: the cost
    rules and panels already read only the monitoring node's own
    node_exporter. It gave no access to a credential, a file or a command:
    it changed what the dashboards show.
  - **Affected releases.** Every release up to v3.4.3, on ParallelCluster
    and AWS PCS:
    - The Slurm panels have read their series without a source, and the
      Pushgateway's scrape job has kept the labels of a push, since the
      first release.
    - Port 9400 is scraped on every compute node since v2.2 on
      ParallelCluster and since v2.1 on AWS PCS. Before, only on GPU
      instance types.
    - RES desktops are scraped since v2.10.
    - The ten rules exist since v2.3, and ParallelCluster head nodes load
      them since v3.2. The storage panels exist since v2.6 and
      `MonitoringInstallFailed` since v3.3.
  - **The fix.**
    - The jobs that scrape compute nodes and RES desktops (`ec2_instances`
      and `res_instances`) keep from them only what an exporter serves
      about its own node. From port 9400, only `DCGM_*` series. From port
      9100, everything except the names that only the monitoring node may
      supply: `slurm_*`, `cluster_cost_*`, `cluster:*`, `aws_efs_*` and
      `aws_fsx_*`. node_exporter's own series pass, and so do the series
      of your own textfiles. The ParallelCluster head node's own
      node_exporter, which serves the Slurm snapshot and the cost figures,
      keeps every name.
    - The Pushgateway's scrape job also drops pushed series named
      `slurm_*`, `cluster:*`, `aws_efs_*`, `aws_fsx_*`,
      `aws_parallelcluster_monitoring_*` or `up`.
    - The rules read Slurm's native series only from the jobs that scrape
      slurmctld, and `MonitoringInstallFailed` reads only port 9100 of a
      compute node. The dashboards are unchanged.
  - **No manual fix.** The fix is in three Prometheus configuration files
    and two rule files, and every run of an older release's installer
    writes them again.
  - **Verify:** the second Verify command.
  - **What the stack still trusts.** This replaces the list in v3.4.2's
    notes. That list said that a process on port 9400 could serve only
    `DCGM_*` series, which reached no recording rule: up to v3.4.3
    Prometheus kept every series from that port, under any name, and ten
    rules read them. After this release:
    - A process that listens on port 9400 of a compute node or RES
      desktop while dcgm-exporter doesn't can serve `DCGM_*` series under
      that node's labels. They reach the panels that read GPU metrics.
    - A process that listens on port 9100 of a compute node or RES desktop
      whose node_exporter isn't running can serve that node's own series,
      but none of the reserved names. They reach the panels that read
      node metrics, and it can raise the two alerts for its own node.
    - Prometheus sets no limit on how many series a target sends.
    - On ParallelCluster, AWS principals that can tag instances decide
      what is scraped as a compute node or as the head node. The role
      that ParallelCluster 3.16 gives compute nodes can't tag.
    - On the head or login node, as before: a local process can answer on
      a loopback port (9090, 9091, 9106, 9092) while its service restarts,
      and on node_exporter's port 9100. The Pushgateway still takes pushes
      from every local account under any labels: per-node names (`node_*`,
      `DCGM_*`) and your own names pass.
    - On AWS PCS login nodes, every local account can use the node's role
      (see the entry on the queue policy).
- **Scrape targets on the monitoring node were named `localhost`.** The 14
  static targets of the head or login node's own services were written
  `localhost:<port>`. Where `/etc/hosts` maps `localhost` to `::1` as well
  as to 127.0.0.1, Prometheus dials `[::1]` first. The stack's services
  listen on 127.0.0.1 only, and slurmctld on 0.0.0.0, so nothing of the
  stack listens on `[::1]`, and every local account can.
  - **What was seen,** on a RHEL 9.9 head node on v3.4.3: at every scrape
    of ports 6820 and 9106, which get a new connection each time,
    Prometheus tried `[::1]` first, was refused, and then connected to
    127.0.0.1. Nothing listened on `[::1]` in this test.
  - **Who, and from where.** Any account that can run a process on the head
    or login node. A process that listens on `[::1]:<port>` gets
    Prometheus's scrapes in place of the service, from the next new
    connection on, while the service keeps running. On port 6820 (Slurm's
    native metrics) or 9092 (the Slurm exporter) it supplies the series of
    the Slurm panels and rules, on 9106 those of the Storage dashboard, on
    9091 what a push could bring, and on 9090 Prometheus's own metrics.
    nginx and Grafana reach Prometheus at 127.0.0.1, so `/prometheus/` and
    the panels' queries were not affected. Neither were the cost figures:
    on AWS PCS, node_exporter listens on every address.
  - **Affected releases.** v2.12 to v3.4.3, on operating systems whose
    hosts file maps `localhost` to `::1`. That was seen on RHEL 9.9, and
    the RHEL 10.2 and Rocky Linux 10.3 base images have the mapping.
    Amazon Linux 2023 and Ubuntu 22.04 and 24.04 don't. Since v2.12 the
    services listen on 127.0.0.1 only; the targets on port 6820 exist
    since v3.2.
  - **The fix.** The 14 targets are written `127.0.0.1:<port>`, each with
    the label `instance="localhost:<port>"` that the name gave it. So every
    series keeps its labels, and dashboards, rules and stored data are not
    disturbed.
  - **No manual fix,** for the same reason: the targets are in the
    Prometheus configuration files, which every run of an older release's
    installer writes again.
  - **Verify:** the third Verify command.
- **An upgrade left nginx at the patch release of the node's first
  install.** `compose/head.yml` named the tag `nginx:1.30-alpine`, which
  moves with every 1.30.x patch release, and Docker Compose pulls an image
  only when the node doesn't have it. So a head or login node kept the
  nginx that it pulled at its first install, through every later installer
  run and upgrade.
  - **Impact.** Nodes whose image was pulled before 2026-12-14 run nginx
    1.30.8 or an earlier 1.30 release. nginx 1.30.9 fixes six security
    advisories (<https://nginx.org/en/security_advisories.html>). One of
    them, CVE-2026-141128, "Segmentation fault in TLS 1.3 keepalive
    connections", applies to what the stack's nginx does: it serves TLS on
    port 443. It lets a remote client make an nginx worker process
    restart.
  - **Who, and from where.** A client that can open a TLS connection to
    port 443 of the head or login node: what the node's security groups
    admit. On ParallelCluster's default head node security group, that
    includes the cluster's compute nodes, so any Slurm job.
  - **Affected releases.** v2.12 to v3.4.3, which name `nginx:1.30-alpine`.
    A node installed since 2026-12-14 got 1.30.9, and would have kept it
    through later nginx releases.
  - **The fix.** The image is pinned by patch release and by digest,
    `nginx:1.30.9-alpine@sha256:83cc137b…`. The image string changes, so
    the upgrade pulls that image and recreates the nginx container. The
    other images already name an exact version. CI now requires an exact
    version of every image, and a digest of nginx's.
  - **Manual fix,** for a head or login node that stays on v2.12 to v3.4.3
    for now:

    ```bash
    sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head pull nginx
    sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head up -d nginx
    ```

    It pulls the image that the tag names today and recreates the nginx
    container, and no other. Run it again after each nginx patch release:
    only the upgrade ends that.
  - **Verify:** the first Verify command.
- **With the documented queue policy, every Slurm job could read the
  Grafana admin password and the Cognito settings.** The README's
  quickstart, `parallelcluster-setup/pcluster.yaml`, `docs/custom-ami.md`
  and `iam/README.md` gave each queue `AmazonSSMManagedInstanceCore`, "only
  for SSM access to its nodes". That policy allows `ssm:GetParameter` and
  `ssm:GetParameters` on every parameter. On a compute node, the instance
  metadata service answers every process, so every Slurm job can use the
  queue's role. The installer stores the Grafana admin password as a
  SecureString parameter under the default key, and `cognito/README.md`
  stores the Cognito settings the same way. Every principal of the account
  may use that key through Parameter Store.
  - **Who, and from where.** Any Slurm job, on a cluster whose queues, or
    AWS PCS compute node groups, have `AmazonSSMManagedInstanceCore`. It
    could read `/parallelcluster/<cluster>/grafana/admin-password` and
    `/parallelcluster/<cluster>/grafana/cognito`, or `/pcs/<cluster-id>/…`
    on AWS PCS, for its own cluster and for every other cluster in the
    account. With the password it could sign in to Grafana as admin:
    compute nodes reach Grafana's sign-in page. It could not change the
    parameters.
  - **Affected.** Clusters whose queues were configured as the docs of
    v2.0 to v3.4.3 say: the password is in Parameter Store since v2.0. The
    issue is in the cluster's IAM configuration, not in the installed
    release, so an upgrade alone doesn't end it.
  - **The fix.** A new file, `iam/monitoring-compute-node-policy.json`,
    one policy for the queues of every cluster and for AWS PCS compute
    node groups:
    - it allows what the SSM agent needs for Session Manager and Run
      Command, a subset of `AmazonSSMManagedInstanceCore` without any
      parameter action, so it adds no permission;
    - it denies every `ssm` action on the Grafana parameters of every
      cluster, and reads by path above them. A queue that keeps the
      managed policy for other Systems Manager features gets both
      policies: the deny wins.

    The docs, the example configuration and `test-clusters/` give queues
    this policy in place of the managed one. See
    [iam/README.md](iam/README.md#compute-nodes).
  - **Existing clusters.** Do this without waiting for an upgrade.
    1. Create the policy, once per account, at the top of a checkout of
       this release:

       ```bash
       aws iam create-policy --policy-name pcluster-monitoring-compute-nodes \
           --policy-document file://iam/monitoring-compute-node-policy.json
       ```

    2. On ParallelCluster, put
       `arn:aws:iam::<account-id>:policy/pcluster-monitoring-compute-nodes`
       in place of `arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore`
       under `Iam/AdditionalIamPolicies` of each queue in the cluster
       configuration, then update the cluster. ParallelCluster applies
       this change without a stop of the compute fleet:

       ```bash
       pcluster update-cluster --region <region> --cluster-name <cluster-name> --cluster-configuration <file>
       ```

       On AWS PCS, change the role of each compute node group:

       ```bash
       aws iam attach-role-policy --role-name <compute-node-group-role> \
           --policy-arn arn:aws:iam::<account-id>:policy/pcluster-monitoring-compute-nodes
       aws iam detach-role-policy --role-name <compute-node-group-role> \
           --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
       ```

    3. Check the roles with the IAM policy simulator. On ParallelCluster:

       ```bash
       for role in $(aws iam list-roles --path-prefix /parallelcluster/<cluster-name>/ --query 'Roles[].Arn' --output text); do
           echo "${role}"
           aws iam simulate-principal-policy --policy-source-arn "${role}" \
               --action-names ssm:GetParameter ssm:GetParameters \
               --resource-arns \
                   arn:aws:ssm:<region>:<account-id>:parameter/parallelcluster/<cluster-name>/grafana/admin-password \
                   arn:aws:ssm:<region>:<account-id>:parameter/parallelcluster/<cluster-name>/grafana/cognito \
               --query 'EvaluationResults[].ResourceSpecificResults[].EvalResourceDecision' --output text
       done
       ```

       It prints each role of the cluster, then a line of four decisions.
       Only the head node's role, whose name holds `RoleHeadNode`, may
       print `allowed`. A queue's role prints `explicitDeny` four times
       with the new policy, and `implicitDeny` without any Systems Manager
       policy. On AWS PCS:

       ```bash
       aws iam simulate-principal-policy --policy-source-arn <compute-node-group-role-arn> \
           --action-names ssm:GetParameter ssm:GetParameters \
           --resource-arns \
               arn:aws:ssm:<region>:<account-id>:parameter/pcs/<cluster-id>/grafana/admin-password \
               arn:aws:ssm:<region>:<account-id>:parameter/pcs/<cluster-id>/grafana/cognito \
           --query 'EvaluationResults[].ResourceSpecificResults[].EvalResourceDecision' --output text
       ```

       It prints `explicitDeny` four times.
    4. Replace the secrets that a job could have read. To see whether a
       queue's role read them, look up `GetParameter` and `GetParameters`
       in AWS CloudTrail's event history, which keeps 90 days: each event
       names the role session that called. For the Grafana admin
       password, from a workstation, with `parallelcluster` or `pcs` as
       the platform:

       ```bash
       aws ssm put-parameter --region <region> --type SecureString --overwrite \
           --name /<platform>/<cluster>/grafana/admin-password \
           --value "$(openssl rand -hex 16)" --query Version --output text
       ```

       The head or login node applies the new password within 5 minutes.
       To apply it at once, and to see that it was applied, on the node:

       ```bash
       sudo systemctl start grafana-password-refresh.service
       sudo journalctl -u grafana-password-refresh.service -n 3 --no-pager
       ```

       The journal shows `Admin password updated in Grafana DB`. Sessions
       that are already signed in to Grafana are not ended by the new
       password. With Cognito SSO, replace the client secret too: create
       a new app client with `cognito/setup-grafana-client.sh`, store its
       ID and secret in the parameter, re-run the installer on the head or
       login node, then delete the old app client, as
       [cognito/README.md](cognito/README.md) describes.
  - **AWS PCS login nodes.** A related exposure that this release
    documents and doesn't change: on a login node, the instance metadata
    service answers every local process, and AWS PCS has no setting like
    ParallelCluster's `Imds.Secured`. So every account on a login node can
    use the node's role, and with it read and replace the Grafana admin
    password and the Cognito settings. No document said so. Never use the
    login node's instance profile for a compute node group. See
    [IAM instance profile permissions](README.md#3-iam-instance-profile-permissions)
    in the README.
- **On Amazon Linux 2, nginx's TLS key was readable by every local
  account.** The installer ran `openssl req` under its own umask, 022.
  OpenSSL 1.0.2, which Amazon Linux 2 has, then creates the key with mode
  0644. Later OpenSSL versions create it 0600, but writing over an
  existing key keeps that file's mode on every version.
  - **Who, and from where.** Any account on an Amazon Linux 2 head node
    could read `/opt/aws-parallelcluster-monitoring/nginx/ssl/nginx.key`,
    the private key of nginx's self-signed certificate.
  - **Affected releases.** v3.4.1 and earlier, on Amazon Linux 2 head
    nodes, so on ParallelCluster 3.15 and earlier. v3.4.2 and v3.4.3 don't
    install there (see Fixed).
  - **The fix.** The installer removes the old key and creates the new one
    under umask 077, so its mode is 0600 on every OpenSSL. The
    certificate's mode stays 0644. Every installer run makes a new key
    and certificate, so the upgrade replaces a key that others could
    read.
  - **No manual fix is given:** such a key should be replaced, not only
    protected, and the upgrade does both.
  - **Verify:** the fourth Verify command.

### Fixed

- **v3.4.2 and v3.4.3 didn't install on an Amazon Linux 2 head node.** The
  entry of `/etc/tmpfiles.d/aws-parallelcluster-monitoring.conf` that
  v3.4.2 added names the owner of Grafana's socket directory by number,
  472. systemd 219, which Amazon Linux 2 has, looks a numeric owner up in
  the user database, finds no user and rejects the entry. The journal
  showed
  `[/etc/tmpfiles.d/aws-parallelcluster-monitoring.conf:9] Unknown user '472'.`,
  the install log ended with
  `[monitoring-install][ERROR] systemd-tmpfiles could not create /run/aws-parallelcluster-monitoring/grafana, the directory of Grafana's socket`,
  and ParallelCluster failed the cluster's creation.
  - **Affected releases.** v3.4.2 and v3.4.3, on Amazon Linux 2 head
    nodes, so on ParallelCluster 3.14 and 3.15. v3.4.1 installs there, so
    those clusters couldn't take the security fixes of v3.4.2 and later.
    Compute nodes don't run this step.
  - **The fix.** Where `systemd-tmpfiles` refuses the entry and no user
    has uid 472, the installer creates the system group and user
    `monitoring-grafana` (uid and gid 472, no home directory, the shell
    `/sbin/nologin`, a locked password) and runs `systemd-tmpfiles` again.
    The entry itself is unchanged, so it also creates the directory at
    every boot. Nobody can sign in as this account, and it adds no
    access: Grafana's container already runs as uid 472. On every other
    operating system `systemd-tmpfiles` accepts the entry, and the
    installer creates no account.
  - **Upgrade.** Run the upgrade under Security on the head node. From
    v3.4.1, v3.4.2's Upgrade notes apply too. v3.4.2 and v3.4.3 have no
    workaround there: install this release.
  - **Check:** `getent passwd 472` prints
    `monitoring-grafana:x:472:472:…` on Amazon Linux 2. On the other
    operating systems the installer creates no account.
- **An upgrade removed Amazon RES discovery.** The installer added the
  `res_instances` scrape job only when `RES_ENVIRONMENT_NAME` was set for
  that run. A `post-install.sh` re-run replaces `prometheus.yml` with the
  template, and on AWS PCS every installer run copies its own template.
  So a re-run without the variable removed the job, without a message.
  The upgrade commands in the notes of v3.4.1, v3.4.2 and v3.4.3 are such
  re-runs: a cluster with RES discovery on that ran one of them lost it.
  - **Affected releases.** v2.10 to v3.4.3, on head and login nodes with
    RES discovery on.
  - **The fix.** The installer saves the environment name in
    `/etc/aws-parallelcluster-monitoring/res.env`, and every later run
    adds the job again from it, without the variable, on ParallelCluster
    and on AWS PCS. Before this release's `post-install.sh` replaces
    `prometheus.yml`, it reads the name from the job that is there and
    saves it. So the upgrade to this release keeps a job that is still
    there.
  - **Where the job is gone,** turn discovery on again, once, as the
    README's
    [Monitoring Amazon RES desktops](README.md#monitoring-amazon-res-desktops)
    says: re-run the installer with `RES_ENVIRONMENT_NAME` set. This
    release then keeps it.
  - **Check**, on the head or login node:

    ```bash
    grep -c "job_name: 'res_instances'" /opt/aws-parallelcluster-monitoring/prometheus/prometheus.yml
    cat /etc/aws-parallelcluster-monitoring/res.env
    ```

    With discovery on, it prints `1` and `RES_ENVIRONMENT_NAME=<name>`.

### Added

- **`iam/monitoring-compute-node-policy.json`,** the policy for
  ParallelCluster queues and AWS PCS compute node groups (see Security).
- **CI.** `.github/ci/check-configs.sh` also checks `prometheus.yml` with
  the native Slurm scrape jobs, runs the new rule test
  `prometheus/tests/source_anchoring_test.yml`, in which series under the
  stack's names from port 9400, a RES desktop and a push are recorded by
  no rule and raise no alert, and fails when nginx's image has no patch
  release and digest, or any image no exact version.
- **Unit tests.**
  - `cost/tests/test_scrape_trust.py` applies the relabel rules of the
    three jobs as Prometheus does, checks that every metric name that a
    dashboard or a rule reads is one that the filter reserves, a per-node
    name or one of three listed names, that every static target is an
    address with the label of its old name, and that every selector of
    `pcs-compat.yml` names its source.
  - `cost/tests/test_res_discovery.py` runs the two new installer
    functions with bash, on the job as v2.10 wrote it and as this release
    writes it.
  - `cost/tests/test_iam_policies.py` checks the policy's three
    statements against the parameters that the installer names, and that
    it allows nothing beyond `AmazonSSMManagedInstanceCore`.
  - `cost/tests/test_release_docs.py` checks that no example gives a
    queue the managed policy, and that the commands in the README and in
    this section are the same.
  - `cost/tests/test_nginx.py` runs the socket directory's install with
    stub commands, and the TLS key's creation with a stub `openssl` that
    writes its files as OpenSSL 1.0.2 does.

### Documentation

- README:
  - the quickstart gives queues `pcluster-monitoring-compute-nodes` and
    says why, and the AWS PCS quickstart says the same for compute node
    groups;
  - a new paragraph says what every account on an AWS PCS login node can
    do with the node's role;
  - the Amazon RES section says that the name is saved, how to check
    discovery and how to turn it off;
  - the Components table names NGINX 1.30.9;
  - the Security section has new bullets on scrape targets, queue roles
    and AWS PCS login nodes;
  - the pinning note uses v3.4.4 and says to pin v3.4.4 or later.
- `iam/README.md` has a new section, Compute nodes, and the checks of the
  new policy with the IAM policy simulator.
- `cognito/README.md` says who else can read the Cognito parameter.
- `docs/slurm-metrics.md` and `docs/cost-estimates.md` describe the scrape
  targets at 127.0.0.1 and what Prometheus drops at the scrape.
- `docs/imds-secured-design.md` says that nothing limits the metadata
  service on AWS PCS login nodes.
- `docs/custom-ami.md`, `parallelcluster-setup/pcluster.yaml` and
  `test-clusters/` use the new policy on queues and compute nodes, and
  `pcluster.yaml` pins v3.4.4 instead of v3.4.3.

### Upgrade notes

- **New clusters:** use `latest`, or pin `v3.4.4` in both the Script URL and
  Args, as `parallelcluster-setup/pcluster.yaml` does. Give queues
  `pcluster-monitoring-compute-nodes`, not `AmazonSSMManagedInstanceCore`.
- **Running clusters:** run the upgrade under Security on the
  ParallelCluster head node or the AWS PCS login node, and change the
  queues' roles as the Security entry on the queue policy says. Compute
  nodes need nothing.
- **Clusters pinned to an older tag** keep the issues above: earlier tags
  are not changed. Move the pin to v3.4.4, in the Script URL and in Args (on
  AWS PCS, in the node lifecycle action or the user data), and run the
  upgrade on the running head or login node.
- **The upgrade recreates the nginx container,** because its image
  changes, and no other container from v3.4.2 or v3.4.3. From v3.4.1 or
  earlier, the Upgrade notes of the releases in between apply too: from
  v3.4.1 the upgrade recreates four containers, as v3.4.2's notes
  describe.
- **Prometheus drops some series at the scrape.**
  - From compute nodes and RES desktops: every series named `slurm_*`,
    `cluster_cost_*`, `cluster:*`, `aws_efs_*` or `aws_fsx_*`, and from
    port 9400 every series not named `DCGM_*`. If you export your own
    series from these nodes, for example through node_exporter's textfile
    collector, name them outside those five families.
  - From the Pushgateway: also every series named `slurm_*`, `cluster:*`,
    `aws_efs_*`, `aws_fsx_*`, `aws_parallelcluster_monitoring_*` or `up`.
  - Series that Prometheus stored before the upgrade stay until they are
    15 days old or the size cap removes them.
  - If you maintain your own `prometheus.yml`, take over the
    `metric_relabel_configs` of the `ec2_instances`, `res_instances` and
    `pushgateway` jobs, and the static targets at 127.0.0.1 with their
    `instance` labels.
- **The scrape URLs of the monitoring node's own services show
  `127.0.0.1`,** in Prometheus's target list and in its API. The series'
  `job` and `instance` labels are unchanged, `instance="localhost:<port>"`
  included.
- **`MonitoringInstallFailed` fires only for port 9100 of a compute
  node,** where node_exporter serves the failure that
  `post-install.sh --compute-failure=continue` kept.
- **Amazon RES discovery stays on through every installer run,** on AWS
  PCS and on a `post-install.sh` re-run too, without
  `RES_ENVIRONMENT_NAME`. New file on nodes with discovery on:
  `/etc/aws-parallelcluster-monitoring/res.env`. To turn discovery off:

  ```bash
  sudo rm -f /etc/aws-parallelcluster-monitoring/res.env
  sudo sed -i '/^# BEGIN res_instances/,/^# END res_instances/d' /opt/aws-parallelcluster-monitoring/prometheus/prometheus.yml
  sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
  ```

- **The docs' policy for queues changed,** from
  `AmazonSSMManagedInstanceCore` to `pcluster-monitoring-compute-nodes`.
  Nothing changes the roles of an existing cluster: do it as the Security
  entry on the queue policy says. With the new policy alone, Session
  Manager, port forwarding and Run Command work on compute nodes. Other
  Systems Manager features, such as State Manager, Patch Manager and
  Inventory, need the managed policy next to it.
- **Amazon Linux 2 head nodes get a local account,** `monitoring-grafana`
  (uid and gid 472, no login). No other operating system gets it.
- **nginx's TLS key has mode 0600 on every operating system.** On Amazon
  Linux 2 it was 0644. The key's owner is unchanged, the cluster's default
  user, and nginx reads it as before.
- **`test-clusters/`:** `pc-create.sh`, its dry run included, and
  `pcs-create.sh` create the IAM policy `PREFIX-compute-nodes` when it
  doesn't exist, and `teardown.sh` deletes it.

### Validation

This release was validated live on 2026-12-18 in us-east-1, on six clusters
and an EC2 instance that stood in for an Amazon RES desktop. The
ParallelCluster head nodes were c6i.large, with `Imds.Secured: true`:
- ParallelCluster 3.16.3, Amazon Linux 2023, native Slurm metrics,
  CloudWatch logs on, a static c6i.large compute node and a static
  g4dn.xlarge GPU node: created with v3.4.3 and upgraded in place;
- ParallelCluster 3.16.3, RHEL 9.9, native Slurm metrics, no compute node:
  created with v3.4.3 and upgraded in place;
- ParallelCluster 3.15.1, Amazon Linux 2, the Slurm exporter path, no
  compute node: created with v3.4.1 and upgraded in place;
- AWS PCS, Slurm 26.05, the AWS PCS sample AMI for Amazon Linux 2023, a
  login node and a static c6i.large compute node: created with v3.4.3 and
  upgraded in place;
- ParallelCluster 3.16.3, Amazon Linux 2023, the Slurm exporter path,
  CloudWatch logs on, a static c6i.large compute node: created with this
  release from the README's quickstart;
- ParallelCluster 3.15.1, Amazon Linux 2, the Slurm exporter path, no
  compute node: created with this release.

On the three nodes created with v3.4.3, nginx was first set back to 1.30.8
under the tag `nginx:1.30-alpine`, as on a node installed before
2026-12-14. The first and the fourth cluster had Amazon RES discovery on.
Test fixtures served marker series under the five reserved families and
under other names: a test exporter on port 9400 of the CPU compute nodes
and on ports 9100 and 9400 of the RES stand-in, two files in
node_exporter's textfile directory of those compute nodes, and a push to
the Pushgateway. The commands of this section ran as printed, by the
cluster's default user on the nodes, and from a workstation for the AWS CLI
and `pcluster` commands, with the branch under test in place of v3.4.4 in
the upgrade command, the placeholders replaced and a prefix added to the
IAM policies' names. These checks passed:
- **Series from scrape targets.** Before the upgrade, Prometheus stored
  every marker series except the three that were pushed under
  `cluster_cost_*`, `slurm_snapshot_*` and `node_textfile_*`, names that
  v3.4.3's Pushgateway rule already drops: 37 on the first cluster, and 30
  on AWS PCS, where nothing was pushed. After it, it kept only what the fix
  lets pass: from port 9400, the `DCGM_*` marker; from port 9100 and the
  textfiles, the markers outside the reserved names; from the push, the
  `node_*` marker and the one under a name of its own, and not the pushed
  `up`. The fresh install kept the same. Every other target kept every
  metric name, the GPU node's 42 on port 9400 and the head node's 390 on
  port 9100 included. Run through Grafana before and after the upgrade, the
  424 panel queries of the first cluster and the 337 of AWS PCS returned
  the same series, and none failed.
- **Same-node targets.** On the RHEL 9.9 head node on v3.4.3, Prometheus
  tried `[::1]` 16 times in 180 seconds, on ports 6820 and 9106, and 18
  times in 180 seconds across a restart of its container, also on 9090 and
  9091. Each attempt was refused, and Prometheus then connected to
  127.0.0.1. After the upgrade, captures of the same length saw no attempt
  to `[::1]`. On the four upgraded clusters, the label sets of `up` were
  the same before and after the upgrade.
- **nginx.** On the three nodes with 1.30.8, the upgrade recreated the
  nginx container and no other, and nginx then printed 1.30.9. Probed every
  0.2 seconds, the landing page and Grafana's health endpoint didn't answer
  for at most 0.8 seconds. The manual fix, run on the RHEL node on v3.4.3,
  also recreated only nginx, which then ran 1.30.9. From v3.4.1 the upgrade
  recreated four containers, as v3.4.2's notes describe.
- **The queue policy.** On the cluster created from the README, the IAM
  policy simulator printed `allowed` for the head node's role and
  `explicitDeny` four times for the queue's role. On its compute node, with
  the queue's role, a read of either Grafana parameter, and a read by path
  from `/` or `/parallelcluster`, failed with an explicit deny. On the
  first cluster, created with v3.4.3's docs, the queue roles printed
  `allowed`. After the change under step 2, `pcluster update-cluster` ended
  within 4 minutes, with the compute fleet running and no instance
  replaced, and both queue roles printed `explicitDeny`. The same reads
  then failed. On AWS PCS, after the two commands on the compute node
  group's role, the simulator printed `explicitDeny` four times and the
  reads failed the same way, by path from `/pcs` too. A queue without `Iam`
  printed `implicitDeny`. Every compute node with the new policy stayed
  online in Systems Manager, and answered Run Command and a Session Manager
  port forward. CloudTrail's event history listed each denied call with the
  role session that made it. No call read a parameter.
- **The admin password.** After the two commands under step 4, the journal
  showed `Admin password updated in Grafana DB`. Through nginx the old
  password got 401 and the new one 200, and a session signed in before the
  change was still signed in. On AWS PCS, without the second command, the
  login node applied a new password 51 seconds after it was put, at the
  timer's next run.
- **Amazon RES discovery.** On the RHEL node, on v3.4.3 with discovery on,
  v3.4.3's own upgrade command removed the `res_instances` job, as Fixed
  describes. On ParallelCluster and on AWS PCS, this release's upgrade
  without `RES_ENVIRONMENT_NAME` kept the job, and the Check printed `1`
  and the name. On AWS PCS, a later installer run without the variable kept
  the job too. On the new Amazon Linux 2023 cluster, the README's command
  turned discovery on, and a later upgrade kept it. The commands to turn it
  off removed the job and the saved name.
- **Amazon Linux 2.** The upgrade from v3.4.1 and the fresh install
  finished without an error, and the installer created the account
  `monitoring-grafana`. With that account removed, v3.4.3's upgrade command
  failed on the same node with the two messages that Fixed quotes, and this
  release's upgrade then completed. Grafana's socket directory was
  `472:472` with mode 755, also after a reboot of each head node. The TLS
  key had mode 600, where v3.4.1 left 644, and an account outside the
  `docker` group couldn't read it. No other operating system got the
  account.
- **The test harness.** `pc-create.sh --dryrun` passed and gave both queues
  the compute nodes' policy, which `teardown.sh` then deleted.
- **No regression.** The Verify commands under Security printed what
  Security describes on all six clusters, and `0` on v3.4.3. v3.4.2's
  Verify commands printed what v3.4.2's Security entry describes on all six
  clusters. On the first cluster and on AWS PCS, the fifth printed the same
  start times before the upgrade and more than an hour after it, after the
  instance role's key had changed, the queue policy had been applied and
  the admin password replaced. v3.4.3's Check commands printed what
  v3.4.3's notes describe. The landing page, the redirect from `http://`,
  Grafana's health and login pages, `/prometheus/` and `/pushgateway/` (200
  on the node and through SSM port forwarding, 403 through the node's
  private IP) and `/slurmexporter/` (nginx's 404) gave the same results
  before and after the upgrade, and on the new clusters. Signed in as admin
  through nginx with a session cookie, every dashboard rendered without an
  error after the upgrade and on the new clusters: 13 with CloudWatch logs
  on, 12 on the others.

Validation found no defect in the stack. A new unit test failed on GitHub's
runners: it compared the inode numbers of the old and the new TLS key, and
ext4 gives a freed inode number to the next file created. The test now
keeps the old key open. No node runs it.

Not validated live: the Slurm exporter's port 9092 on an operating system
whose hosts file maps `localhost` to `::1`, which the unit tests cover with
the other 13 targets; RHEL 10, Rocky Linux 10 and Ubuntu; arm64; a real
Amazon RES environment, for which an instance with RES's tag stood in; GPU
nodes on AWS PCS; Amazon Cognito, though the queue role was denied the read
of its parameter by name; the AWS GovCloud (US) and China Regions, which
the policy simulator covers; a rule that limits the metadata service on an
AWS PCS login node; `test-clusters/pcs-create.sh`; ParallelCluster 3.14;
upgrades from releases other than v3.4.3 and, on Amazon Linux 2, v3.4.1;
custom AMIs and the offline boot mode; and `MonitoringInstallFailed` from a
compute node, which the rule tests cover.

## v3.4.3 — 2026-12-17

Bug fixes. On ParallelCluster clusters with CloudWatch logs off, the
installer now leaves out the Cluster Logs dashboard, whose 7 panels failed
there, and an upgrade removes it from Grafana. In AWS GovCloud (US) and the
China Regions, the dashboard's log group ARN now names the Region's
partition. Every release from v2.9 to v3.4.2 is affected. A new command
reloads Prometheus by hand, in place of the one in v3.4.2's Upgrade notes,
which could signal other processes when the prometheus container was
stopped. Upgrade the head node of clusters with CloudWatch logs off, and of
clusters with logs on in AWS GovCloud (US) or the China Regions. Other head
and login nodes on v3.4.2 need nothing. Head and login nodes on v3.4.1 or
earlier need the upgrade anyway, for the security fixes of later releases.
Compute nodes need nothing.

### Fixed

- **The Cluster Logs dashboard showed 7 errors on clusters with CloudWatch
  logs off.** With `Monitoring/Logs/CloudWatch/Enabled: false`,
  ParallelCluster writes the log group name `NONE` and
  `cw_logging_enabled` `false` to `/etc/chef/dna.json`. The installer took
  `NONE` for a log group and logged
  `Cluster Logs dashboard wired to NONE`. Each of the dashboard's 7 panels
  then failed with
  `ResourceNotFoundException: Log group 'NONE' does not exist`.
  - **Affected releases.** v2.9 to v3.4.2:
    - v2.7 and v2.8 had the same test in the installer, but didn't install
      the dashboard on ParallelCluster.
    - In v2.9 to v2.11, the panels failed on clusters with logs on too,
      until v2.12 filled in the region of each query.
  - **Who.** The head nodes of ParallelCluster clusters with CloudWatch
    logs off. ParallelCluster turns these logs on by default. Also the head
    nodes of clusters with logs on in AWS GovCloud (US) and the China
    Regions, if the installer wired their dashboard to an ARN in the `aws`
    partition. AWS PCS login nodes have no Cluster Logs dashboard, and
    compute nodes and RES desktops run no Grafana.
  - **The fix.**
    - When the cluster has no log group, the installer takes its existing
      path for that case: it logs
      `WARN: could not resolve PC log group (logging disabled?); removing Logs dashboard`
      and removes the dashboard's file. Grafana then deletes the dashboard
      within seconds.
    - With logs on, the dashboard stays wired to the cluster's log group,
      as before.
    - Also, the log group's ARN now names the partition of the head node's
      role, which `aws sts get-caller-identity` returns. That call needs no
      IAM permission. The ARN used to name the `aws` partition in every
      Region, which is wrong in AWS GovCloud (US) and the China Regions.
  - **Upgrade.** Run this release's installer on the head node:

    ```bash
    tmp="$(mktemp)" &&
        curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.4.3/post-install.sh -o "${tmp}" &&
        sudo bash "${tmp}" v3.4.3
    ```

    As on every run, nginx reloads with a new self-signed certificate, and
    Prometheus reloads. From v3.4.2, no container is recreated. From v3.4.1
    or earlier, see Upgrade notes. `latest` resolves to v3.4.3 once it is
    released.
  - **Check**, on the head node:

    ```bash
    sudo grep -E '^\[monitoring-install\] (Cluster Logs dashboard wired to |WARN: could not resolve PC log group)' /var/log/parallelcluster-monitoring-install.log
    ```

    It prints:
    - with logs off,
      `[monitoring-install] WARN: could not resolve PC log group (logging disabled?); removing Logs dashboard`;
    - with logs on,
      `[monitoring-install] Cluster Logs dashboard wired to /aws/parallelcluster/<cluster>-<timestamp>`;
    - on an affected v3.4.2 node,
      `[monitoring-install] Cluster Logs dashboard wired to NONE`.

    Grafana's dashboard list then shows Cluster Logs only on clusters with
    logs on.
- **The reload by hand in v3.4.2's Upgrade notes could signal other
  processes.** The command, `sudo kill -s HUP "$(sudo docker inspect …)"`,
  sends SIGHUP to the PID that `docker inspect` prints. For a stopped
  container, that PID is `0`, and `kill -s HUP 0` signals every process in
  the command's process group. Typed in a shell, it ends only that command.
  Run from a script, it can end the script and its other processes.
  - **Affected.** v3.4.2's Upgrade notes. No release's installer runs this
    command.
  - **Who.** Anyone who runs it while the prometheus container is stopped,
    on a ParallelCluster head node or an AWS PCS login node.
  - **The fix.** Reload Prometheus with this command instead. The README
    now gives it too, in
    [Reloading Prometheus by hand](README.md#reloading-prometheus-by-hand),
    and it also works on v3.4.2:

    ```bash
    sudo sh -c 'if pid="$(docker inspect -f "{{.State.Pid}}" prometheus)" &&
            [ "$(cat "/proc/${pid}/comm" 2>/dev/null)" = prometheus ]; then
        kill -s HUP "${pid}" && echo "Sent SIGHUP to Prometheus (pid ${pid})"
    else
        echo "The prometheus container is not running: nothing was signaled" >&2
        exit 1
    fi'
    ```

    It sends SIGHUP only to the process that Docker reports for the
    `prometheus` container, and only when that process is Prometheus. When
    the container isn't running, it signals nothing, prints
    `The prometheus container is not running: nothing was signaled` and
    exits with status 1. Don't use `docker kill -s HUP`: Docker then
    records the container as stopped by hand and doesn't start it again at
    the next boot.
  - **Check:**

    ```bash
    curl -s http://127.0.0.1:9090/api/v1/status/runtimeinfo | grep -o -e '"reloadConfigSuccess":[a-z]*' -e '"lastConfigTime":"[^"]*"'
    ```

    It prints `"reloadConfigSuccess":true` and, in `lastConfigTime`, the
    time of the last successful load, in UTC.

### Added

- **Unit tests.** `cost/tests/test_logs_dashboard.py` runs the installer's
  `pc_log_group_name` and `configure_logs_dashboard` with bash on temp
  files and a stub `aws`. The dashboard is wired with logs on, in the
  `aws`, `aws-us-gov` and `aws-cn` partitions, and removed with logs off,
  without an answer from STS and with an invalid `dna.json`. The tests also
  check that `install.sh` runs `configure_logs_dashboard` on
  ParallelCluster only.
  `cost/tests/test_manual_reload.py` checks that every reload by hand in
  README.md, the docs and this section is the command under Fixed, byte
  for byte, and that no block runs `docker kill`. It runs the command from
  a script, with stubs of sudo and docker: the command signals only
  Prometheus, and with a stopped container, no container or the PID of
  another process, it signals nothing and exits with status 1. With the
  same stubs and a stopped container, v3.4.2's command ends the script.

### Documentation

- README: the Features list, the Dashboards table and the dashboard list
  say that Cluster Logs needs CloudWatch logs on. A new section,
  [Reloading Prometheus by hand](README.md#reloading-prometheus-by-hand),
  gives the command under Fixed, and the pinning note uses v3.4.3.
- `parallelcluster-setup/pcluster.yaml` pins v3.4.3 instead of v3.4.2.

### Upgrade notes

- **New clusters:** use `latest`, or pin `v3.4.3` in both the Script URL and
  Args, as `parallelcluster-setup/pcluster.yaml` does.
- **Running clusters with CloudWatch logs off:** run the upgrade under Fixed
  on the head node. It removes the Cluster Logs dashboard, and Grafana
  deletes it within seconds. Links and bookmarks to it then open Grafana's
  "Dashboard not found" page.
- **Clusters with CloudWatch logs on in AWS GovCloud (US) or the China
  Regions:** run the upgrade under Fixed on the head node. The ARN of the
  log group in the Cluster Logs dashboard then names the Region's
  partition.
- **Other head and login nodes on v3.4.2, AWS PCS included:** the upgrade
  is optional. Apart from what every run does, it changes nothing: nginx
  reloads with a new self-signed certificate, which browsers ask you to
  accept again, and Prometheus reloads. No container is recreated. Compute
  nodes need nothing.
- **Head and login nodes on v3.4.1 or earlier, AWS PCS included:** run the
  upgrade command under Fixed on them, for the security fixes of later
  releases, such as v3.4.2's. The Upgrade notes of each release in between
  apply too. For example, the upgrade from v3.4.1 recreates four
  containers, and `/grafana/` answers 502 for a few seconds, as v3.4.2's
  Upgrade notes describe.
- **Reloading Prometheus by hand:** use the new command under Fixed. It
  prints a line, and exits with status 1 when it signals nothing.

### Validation

This release was validated live on 2026-12-17 in us-east-1, on
ParallelCluster 3.16.3, on three new Amazon Linux 2023 clusters, each with
a c6i.large head node, `Imds.Secured: true` and no compute node:
- a cluster with CloudWatch logs off, with this release installed at
  creation;
- a cluster with CloudWatch logs off, created with v3.4.2 and upgraded in
  place;
- a cluster with CloudWatch logs on, with this release installed at
  creation, then v3.4.2's upgrade command, then this release's.

The commands under Fixed ran as printed, by the cluster's default user,
with the branch under test in place of v3.4.3 in the upgrade command. These
checks passed:
- **The issue, on v3.4.2,** as described under Fixed: the Check command
  printed `[monitoring-install] Cluster Logs dashboard wired to NONE`, each
  of the 7 Cluster Logs queries failed through Grafana with
  `ResourceNotFoundException: Log group 'NONE' does not exist`, and the
  dashboard rendered with 7 error badges.
- **The upgrade from v3.4.2** of that running head node finished without
  an error in 11 seconds. The Check command then printed the `WARN` line.
  Grafana deleted the dashboard within seconds: polled every 2 seconds, it
  answered 404 4 seconds after its file was first seen gone. Grafana then
  listed 12 dashboards, and a link to Cluster Logs opened "Dashboard not
  found". No container was recreated: all six kept their IDs and start
  times. nginx reloaded with a new certificate, and Prometheus reloaded.
- **The fresh install with logs off:** the Check command printed the
  `WARN` line, and Grafana had 12 dashboards, without Cluster Logs.
- **Logs on.** The fresh install, then v3.4.2's upgrade command, then this
  release's left the same dashboard file each time, wired to the cluster's
  log group with an ARN in the `aws` partition, and the Check command
  printed the `wired to` line with that group. In each state Grafana had
  13 dashboards, and the 7 Cluster Logs queries succeeded through Grafana,
  with log lines on the 5 panels whose logs exist without a compute node.
- **The reload by hand**, as the README prints it:
  - With Prometheus running, typed in an interactive shell and run from a
    script, it printed `Sent SIGHUP to Prometheus (pid …)`, and Prometheus
    loaded its configuration again without a restart. The check command
    printed `"reloadConfigSuccess":true` and the new time. After a reboot,
    Docker started Prometheus again. The command also worked on v3.4.2,
    before the upgrade.
  - With a configuration that Prometheus rejected, Prometheus kept running,
    and the check printed `"reloadConfigSuccess":false` with the earlier
    time.
  - With the container stopped by `docker stop`, typed and from a script,
    it printed
    `The prometheus container is not running: nothing was signaled` and
    exited with status 1. The shell and the script went on, and a process
    in the script's process group got no signal.
  - v3.4.2's command, run the same way with the container stopped, ended
    with SIGHUP when typed, and the shell went on. Run from a script, it
    ended the script, and the process in the script's process group got
    SIGHUP.
- **Dashboards.** Signed in as admin through nginx with a session cookie,
  every dashboard rendered without an error after the fix: 12 on the two
  clusters with logs off, and 13 on the cluster with logs on.
- **No regression.** v3.4.2's Verify commands printed what v3.4.2's
  Security entry describes, on all three clusters. On the upgraded cluster,
  the fifth printed the same start times before and after the upgrade, and
  again more than an hour after the first run, after a rotation. The
  landing page, the redirect from `http://`, Grafana's health and login
  pages, `/prometheus/` and `/pushgateway/` (200 on the node and through
  SSM port forwarding, 403 through the node's private IP) and
  `/slurmexporter/` (nginx's 404) gave the same results before and after
  the upgrade, and on the two other clusters.

Validation found no defect in this release.

Not validated live: AWS PCS, whose login node doesn't run the changed
installer code, has no Cluster Logs dashboard, and runs the same
prometheus container that the reload command signals; Ubuntu, RHEL and
Rocky Linux head nodes, though the unit tests run the reload command under
dash, Ubuntu's `sh`; the AWS GovCloud (US) and China Regions, which the
unit tests cover; ParallelCluster 3.14 and 3.15; upgrades from releases
before v3.4.2; the reload command with a PID that isn't Prometheus's,
which the unit tests cover; a compute node, so the slurmd and computemgtd
panels had no logs to show; and GPU nodes and the compute node images,
which this release doesn't change.

## v3.4.2 — 2026-12-17

Security fix. On head and login nodes, Grafana, Prometheus and
cloudwatch-exporter no longer restart about once an hour when the instance
role's credentials rotate, and Grafana now serves nginx over a Unix socket
instead of 127.0.0.1:3000. Each of those restarts left the container's port
free for a moment, and any local user could take Grafana's port and answer
at the Grafana origin. Installer runs no longer restart Prometheus either.
Every release from v2.7 to v3.4.1 is affected. Upgrade the ParallelCluster
head node or the AWS PCS login node: there is no manual fix. Compute nodes
need nothing.

### Security

- **About once an hour, the ports of Grafana, Prometheus and
  cloudwatch-exporter were free for a moment, and any local user could
  take them.** On head and login nodes, `prometheus-creds-refresh.timer`
  runs `refresh-ec2-credentials.sh` every 5 minutes. When the instance
  role's access key had changed, which happens about once an hour, the
  script ran `docker restart` on the prometheus, cloudwatch-exporter and
  grafana containers, so that they would read the new key. While a
  container restarted, its port on 127.0.0.1 was free, and every account
  can listen on a port from 1024 up.
  - **What was measured,** on a v3.4 head node, by an account without sudo
    and outside the `docker` group, which only read `/proc/net/tcp`: at
    each rotation, 127.0.0.1:3000 (Grafana) was free for 3.9 to 5.2 s,
    127.0.0.1:9090 (Prometheus) for 0.30 to 0.36 s and 127.0.0.1:9106
    (cloudwatch-exporter) for 0.25 to 0.30 s. The first of these restarts
    came 41 minutes after launch, with nobody acting, and they then come
    about an hour apart. v3.4.1 behaves the same. No takeover was
    attempted.
  - **Impact.** nginx forwarded `/grafana/` to 127.0.0.1:3000. A process
    that held that port would answer every `/grafana/` request, at the
    Grafana origin, and receive the users' Grafana session cookies and
    whatever they type into its pages, such as a password entered into a
    copy of the login form. A process on 9090 would answer every Grafana
    panel, cost and Slurm panels included, and serve its own content at
    `/prometheus/` to local and SSM port-forwarding clients. A process on
    9106 would serve the CloudWatch series of the Storage panels. While
    such a process holds the port, the real service can't start again.
  - **Who, and from where.** Any account that can run a process on the head
    or login node, without root or sudo: cluster users who log in to submit
    jobs, and SSM session users. A network client alone can't. Every client
    of nginx was exposed: SSM port forwarding, hosts in the VPC, and a
    public IP or the ALB of `docs/public-access.md` where used.
  - **Affected releases.** v2.7 to v3.4.1, on ParallelCluster head nodes
    and AWS PCS login nodes:
    - Grafana and cloudwatch-exporter have restarted on rotation since
      v2.7, and Prometheus since v2.10.2.
    - In v2.7 to v2.11 the services listened on every interface, and nginx
      proxied to `localhost:3000`, `:9090` and `:9091`: the same window
      applies.
    - v2.6.5 and earlier restart nothing on rotation.
  - **The fix.**
    - The containers get each new key without a restart. The timer now
      also writes `/run/prometheus-ec2-creds/process.json`, with the
      credentials' expiry time from IMDS. The three containers read it
      through `credential_process`
      (`/etc/aws-parallelcluster-monitoring/aws/config`), keep each key
      until it expires, and then read the file again. The script runs no
      `docker` command any more.
    - Grafana no longer listens on a TCP port. It serves HTTP only on the
      Unix socket `/run/aws-parallelcluster-monitoring/grafana/grafana.sock`,
      in a directory that only root and Grafana's user (uid 472) can write,
      and nginx proxies `/grafana/` to that socket. No other local account
      can create or replace the socket, whether Grafana runs or not.
    - The upgrade starts the new nginx before it stops the old Grafana, so
      nothing forwards to 127.0.0.1:3000 once that port is free.
    - Installer runs reload Prometheus instead of restarting it, and
      restart the Slurm exporter only when it changed (see Changed).
  - **Upgrade.** Run this release's installer on the ParallelCluster head
    node or the AWS PCS login node:

    ```bash
    tmp="$(mktemp)" &&
        curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.4.2/post-install.sh -o "${tmp}" &&
        sudo bash "${tmp}" v3.4.2
    ```

    It recreates four containers, and `/grafana/` answers 502 for a few
    seconds (see Upgrade notes). `latest` resolves to v3.4.2 once it is
    released.
  - **No manual fix.** Stopping the restarts alone would break the stack:
    the containers would keep credentials that expire about 6 hours later,
    and EC2 service discovery and the Storage and Cluster Logs panels would
    then stop working, the failure that the restarts were added for. The
    working fix changes the refresh script, `compose/head.yml`, nginx's
    configuration and the installer, adds two files and recreates four
    containers, and every later run of an older tag's installer would undo
    it. That is the upgrade above. Until you can upgrade, let only trusted
    accounts run processes on the head or login node.
  - **Verify**, after the upgrade, on the head or login node:

    ```bash
    sudo ss -Hltnp | grep -c grafana
    ls -ln /run/aws-parallelcluster-monitoring/grafana/grafana.sock
    curl -sk -o /dev/null -w '%{http_code}\n' https://127.0.0.1/grafana/api/health
    sudo docker inspect -f '{{.Name}}{{range .Config.Env}}{{if eq (index (split . "=") 0) "AWS_CONFIG_FILE"}} {{.}}{{end}}{{end}}' prometheus grafana cloudwatch-exporter
    sudo docker inspect -f '{{.Name}} {{.State.StartedAt}}' prometheus grafana cloudwatch-exporter
    ```

    1. The first command prints `0`: Grafana listens on no TCP port.
    2. The second prints a line that starts with `srw-rw-rw-`, with owner
       `472` and group `0`.
    3. The third prints `200`: nginx reaches Grafana through the socket.
    4. The fourth prints `/prometheus`, `/grafana` and
       `/cloudwatch-exporter`, each followed by
       `AWS_CONFIG_FILE=/etc/aws-parallelcluster-monitoring/aws/config`.
    5. The fifth prints the three containers' start times. Run it again
       an hour later or more, after the next rotation: it prints the same
       times.
  - **Clusters pinned to an older tag.** Earlier tags are not changed: the
    fix is in v3.4.2 and later.
    1. Move the pin to v3.4.2, in the Script URL and in Args (on AWS PCS, in
       the node lifecycle action or the user data), and run the upgrade
       above on the running head or login node.
    2. If the pin must stay, the exposure stays: let only trusted accounts
       run processes on the head or login node.
  - **Nothing to do** on compute nodes, RES desktops and the compute node
    images of `docs/custom-ami.md`: they run neither the timer nor these
    containers.
  - **What the stack still trusts.** After this release, a local process
    can still stand in for these endpoints:
    - Prometheus (127.0.0.1:9090), the Pushgateway (127.0.0.1:9091),
      cloudwatch-exporter (127.0.0.1:9106) and, on ParallelCluster without
      native Slurm metrics, the Slurm exporter (127.0.0.1:9092). Each port
      is free while its service restarts, at an image upgrade, a Docker
      restart or a crash, and a local process could answer in its place
      then.
    - node_exporter's port 9100, as `docs/cost-estimates.md` describes.
    - Port 9400 on compute nodes without a GPU. Nothing listens there, and
      Prometheus scrapes it on every compute node. Any process there, a
      Slurm job included, can serve `DCGM_*` series under that node's
      labels. They reach the Cluster Summary, GPU Node Details, GPU Health,
      GPU Node List and RES Node List dashboards, but no recording rule or
      cost figure.

### Added

- **CI: no restart on rotation, and no TCP port for Grafana.** The compose
  check of `.github/ci/check-configs.sh` fails when:
  - Grafana doesn't serve on its Unix socket, sets a TCP address or port,
    publishes a port, runs as another user, or starts without the wrapper
    that removes a stale socket;
  - a container other than prometheus, grafana and cloudwatch-exporter
    gets an AWS configuration, or one of them gets its credentials other
    than through the read-only `credential_process` configuration;
  - any service reads the static credentials file or takes AWS keys from
    its environment;
  - Prometheus mounts anything other than the install tree's `prometheus`
    directory, read-only, at `/etc/prometheus`.
- **CI: nginx may proxy to a Unix socket only when nothing else can
  replace it.** `.github/ci/check-nginx-proxy.py` accepts
  `http://unix:PATH:` when a service of `compose/head.yml` creates the
  socket in a read-write mount of its directory at the same path, nginx
  mounts that directory read-only, and no other service mounts it, or a
  directory above it, read-write.
- **Unit tests.** `cost/tests/test_credentials.py` runs
  `refresh-ec2-credentials.sh` against a stub IMDS: both files, their
  modes, no `docker` call on a new key, and the last good files kept on an
  incomplete answer. It needs jq, so the unit tests' Python images skip
  it, and a new step of CI's configs job runs it with jq.
  `cost/tests/test_installer_restarts.py` covers the Prometheus reload,
  the Slurm exporter's restart rule, and that the installer runs no
  `docker kill`, and `cost/tests/test_nginx.py` the socket rules and the
  socket directory's tmpfiles.d entry.

### Changed

- **Prometheus, Grafana and cloudwatch-exporter read AWS credentials
  through `credential_process`.** `compose/head.yml` sets
  `AWS_CONFIG_FILE=/etc/aws-parallelcluster-monitoring/aws/config`, which
  the installer installs from `compose/aws-config` and the three containers
  mount read-only, and `AWS_SHARED_CREDENTIALS_FILE=/nonexistent`. The
  config file is on persistent disk so that it exists when Docker starts
  the containers at boot: without it, an SDK would fall back to IMDS, which
  `Imds.Secured` closes to the containers. See
  `docs/imds-secured-design.md`.
- **Grafana serves HTTP only on a Unix socket, and its container starts
  through a wrapper.** The socket is
  `/run/aws-parallelcluster-monitoring/grafana/grafana.sock`, mode 0666.
  The wrapper removes a socket that an unclean stop left, which would
  otherwise make Grafana exit and restart in a loop, then runs the image's
  own entrypoint, so the `GF_*__FILE` secrets are read as before.
- **The installer:**
  - creates the socket's directory with a tmpfiles.d entry, which also
    creates it at every boot, and checks its owner and mode;
  - starts nginx before the other containers;
  - reloads Prometheus with SIGHUP, sent to its process, instead of
    restarting it. Prometheus mounts the install tree's `prometheus`
    directory, which a reload reads through, instead of `prometheus.yml`
    and `rules/` separately. A rejected configuration still fails the
    install;
  - restarts the Slurm exporter only when its binary or unit changed, or
    when it isn't running.
- **`refresh-ec2-credentials.sh` checks IMDS's answer.** Without `Code`
  `Success` and non-empty `AccessKeyId`, `SecretAccessKey`, `Token` and
  `Expiration`, it exits with an error and keeps the files of its last
  good run. It used to write `null` values.

### Documentation

- README: the Security section says how the containers get credentials
  and where Grafana serves, and a new bullet says what the stack still
  trusts on head and login nodes. The architecture diagram shows Grafana's
  socket, two sections say that the installer reloads Prometheus, the
  Cognito section no longer says that Grafana's CloudWatch plugin reads
  the credentials file, and the pinning note uses v3.4.2 and says to pin
  v3.4.2 or later.
- `docs/imds-secured-design.md` describes `credential_process` as the
  chosen design, why the config file is on persistent disk and why the
  credentials keep IMDS's expiry time, and adds a note for maintainers on
  the files that a container reads only when it starts.
- `docs/cost-estimates.md`: the installer reloads Prometheus, with no
  scrape gap.
- `parallelcluster-setup/pcluster.yaml` pins v3.4.2 instead of v3.4.1.

### Upgrade notes

- **New clusters:** use `latest`, or pin `v3.4.2` in both the Script URL and
  Args, as in `parallelcluster-setup/pcluster.yaml`.
- **Running clusters:** run the upgrade under Security on the
  ParallelCluster head node or the AWS PCS login node. It recreates the
  four containers below. As on every run, nginx reloads, and browsers ask
  you to accept the new self-signed certificate. Compute nodes need
  nothing.
- **Clusters pinned to an older tag:** see Security.
- **Grafana no longer answers on 127.0.0.1:3000, or on any TCP port.** It
  serves HTTP only on
  `/run/aws-parallelcluster-monitoring/grafana/grafana.sock`. Local scripts
  that called `http://127.0.0.1:3000/…` switch to
  `https://127.0.0.1/grafana/…`, or to
  `curl --unix-socket /run/aws-parallelcluster-monitoring/grafana/grafana.sock http://localhost/…`.
  Through nginx nothing changes: the URLs, the root URL, the cookies, the
  Cognito callback and the ALB health check.
- **Grafana, Prometheus and cloudwatch-exporter no longer restart about
  once an hour.** The 4 to 5 seconds of 502 on `/grafana/`, and the gaps in
  Prometheus's own series, at those times are gone.
- **Edits by hand wait for a restart that you run.** The hourly restart
  also applied, within the hour, edits to files that cloudwatch-exporter
  and Grafana read only when they start: `cloudwatch-exporter/config.yml`
  and Grafana's data source provisioning. Restart the container yourself
  now, for example `sudo docker restart cloudwatch-exporter`. Dashboards
  still reload on their own. Prometheus reloads with
  `sudo kill -s HUP "$(sudo docker inspect -f '{{.State.Pid}}' prometheus)"`.
  Run it only while the prometheus container is running: for a stopped
  container, `docker inspect` prints `0` as the PID, and `kill -s HUP 0`
  signals the process group that the command runs in instead of
  Prometheus. Don't use `docker kill -s HUP`: Docker then records the
  container as stopped by hand and doesn't start it again at the next
  boot.
- **The three containers read credentials through `credential_process`.**
  New files: `/etc/aws-parallelcluster-monitoring/aws/config`, and
  `/run/prometheus-ec2-creds/process.json`, `0640 root:monitoring-creds`.
  `/run/prometheus-ec2-creds/credentials` is still written every 5 minutes,
  with the same owner, group and mode, but the stack no longer reads it. A
  process of your own that reads that file must read it again when the key
  changes, because nothing restarts on rotation any more.
- **New on head and login nodes:**
  `/etc/tmpfiles.d/aws-parallelcluster-monitoring.conf`, and the
  directories `/run/aws-parallelcluster-monitoring/` (root, 0755) and
  `/run/aws-parallelcluster-monitoring/grafana/` (uid 472, 0755).
- **Grafana's container starts through a wrapper,** which removes a socket
  left by an unclean stop and then runs the image's `/run.sh`.
  `docker inspect grafana` shows this entrypoint.
- **An upgrade from v3.4.1 recreates four containers,** because their
  definitions change: nginx first, then grafana, prometheus and cloudwatch-exporter.
  `/grafana/` answers 502 for a few seconds. Prometheus and
  cloudwatch-exporter restart once, as at an image upgrade.
- **The installer reloads Prometheus instead of restarting it.** It sends
  SIGHUP to Prometheus's process, so a re-run leaves no gap in
  Prometheus's data. A rejected configuration still fails the install, and
  Prometheus keeps the previous one. The container mounts the install
  tree's `prometheus` directory at `/etc/prometheus`, read-only, instead of
  `prometheus.yml` and `rules/` separately.
- **The Slurm exporter restarts less often.** The installer restarts it
  only when its binary or unit changed, or when it isn't running. This
  applies to ParallelCluster without native Slurm metrics.
- **`refresh-ec2-credentials.sh` refuses an incomplete answer from IMDS.**
  It exits with status 1 and keeps the last good files.

### Validation

This release was validated live on 2026-12-16 and 2026-12-17 in us-east-1,
on ParallelCluster 3.16.3, on three head nodes with `Imds.Secured: true`:
- a new Amazon Linux 2023 cluster with this release installed at creation,
  on the Slurm exporter path;
- an Amazon Linux 2023 cluster created with v3.4.1, on native metrics
  (`MetricsType=metrics/openmetrics`), and upgraded in place;
- a RHEL 9.9 head node with SELinux enforcing and no compute node.

The two Amazon Linux clusters ran Slurm 25.11.8, with a c6i.large head
node, one static c6i.large compute node and CloudWatch logs on. On both,
an account without sudo and outside the `docker` group watched the
listening sockets by reading `/proc/net`, and bound nothing. These checks
passed:
- **The fresh install** finished without an error. Grafana listened on no
  TCP port and served HTTP only on its socket, in a directory that only
  root and uid 472 can write. The watching account could connect to the
  socket, but couldn't write in its directory or read the credentials
  files. nginx served `/grafana/` through the socket on the head node, to
  the compute node and through SSM port forwarding. The Verify commands
  under Security, run by the cluster's default user, printed what Security
  describes.
- **The upgrade from v3.4.1**, with the upgrade command under Security, run
  by the cluster's default user on the running head node, finished without
  an error. The new nginx proxied `/grafana/` to the socket before the old
  Grafana stopped, and from then on nothing proxied to 127.0.0.1:3000 and
  nothing listened there. `/grafana/` answered 502 for about 8 seconds,
  until the new Grafana listened on its socket. Each port that was free
  during the upgrade belonged to a container that it recreated: 80 and 443
  for at most 0.29 s, 9090 for at most 1.16 s and 9106 for at most 0.62 s.
  The upgrade ran twice, each time from v3.4.1.
- **Credential rotations.** With nobody acting, the instance role's key
  changed 8 times on the new cluster in 6 h 47 min of observation, and once
  on the upgraded cluster after its upgrade. No port or socket of the stack
  was free in these periods, and Docker logged no container stop, start or
  restart. EC2 service discovery, Grafana's CloudWatch data source, the
  Cluster Logs queries and cloudwatch-exporter worked afterwards. The fifth
  Verify command, run again more than an hour later and after a rotation,
  printed the same start times.
- **The key's expiry.** The key that the three containers loaded when they
  started expired about 6.5 hours after launch, with nothing restarted. In
  the 30 minutes around the expiry, EC2 service discovery had no failure
  and cloudwatch-exporter no scrape error. 15 minutes after it, Grafana's
  CloudWatch data source and the 7 Cluster Logs queries succeeded. So each
  of the three had loaded a new key from `process.json` without a restart.
- **Dashboards and the admin password.** Signed in as admin through nginx
  with a session cookie, all 13 dashboards rendered without an error. After
  a new admin password was put in SSM Parameter Store,
  `grafana-password-refresh.service` applied it: the new password signed
  in, and the old one got 401.
- **No regression.** On the upgraded cluster, the landing page, the
  redirect from `http://`, Grafana's health and login pages, `/prometheus/`
  and `/pushgateway/` (200 on the node and through SSM port forwarding, 403
  from the compute node), `/slurmexporter/` (nginx's 404), the 13
  dashboards, the data sources and the Prometheus targets gave the same
  results before and after the upgrade. Only Grafana's listener, the four
  recreated containers and the certificate changed. The new cluster's
  client paths gave the same results.
- **An installer re-run** on the new cluster: no port or socket of the
  stack was free, Compose recreated nothing, Prometheus reloaded its
  configuration without a restart, and the Slurm exporter wasn't
  restarted.
- **The reload by hand.** The Upgrade notes' command to reload Prometheus,
  run by the cluster's default user, reloaded it without a restart, and
  Docker started Prometheus again at the next boot.
- **Reboots with the final code.** After a reboot of each head node, every
  container came back, Prometheus included, and Grafana listened on its
  socket again, in the directory that the tmpfiles.d entry creates at boot.
  On the two Amazon Linux clusters, the three containers reached AWS within
  about 3 minutes of boot.
- **Both Slurm paths.** The installer took the Slurm exporter path on the
  new cluster and native metrics on the upgraded one. Every Prometheus
  target was up on both, except port 9400 on the compute nodes, which have
  no GPU.
- **SELinux.** The RHEL 9 image ships with SELinux disabled, so it was set
  to enforcing, with a full relabel, before the install. `getenforce`
  printed `Enforcing` before the install and after the last check. The
  fresh install, which also installed Docker CE 29.10.2, finished without
  an error. Grafana created its socket in its bind mount, and nginx reached
  it: the health endpoint, the login page, an admin sign-in and 12
  dashboards without an error. The thirteenth, Cluster Logs, fails on a
  ParallelCluster cluster with CloudWatch logs off, as this one has. That
  defect predates this release, which doesn't change it. The kernel logged
  no SELinux denial for the stack from the install's start to the last
  check, or after either of two reboots: the only denials were the image's
  four at boot, from `systemd-modules-load`. No denial scan covers the
  re-run with the final code, which finished without an error.

Validation found one defect before the release. The installer reloaded
Prometheus with `docker kill -s HUP`, which makes Docker record the
container as stopped by hand, so Docker didn't start Prometheus again at
the next boot. The installer now signals Prometheus's process (see
Changed). These checks ran again with the final code: the upgrade from
v3.4.1, installer re-runs on the new cluster and on the RHEL 9 node, the
reload by hand, and the reboots. The other checks ran with the code before
that fix, whose installer differs from the final one only in that reload.

Not validated live: AWS PCS, whose login node takes the same installer
code, files and credential path as a ParallelCluster head node; RHEL 10,
Rocky Linux 10 and Ubuntu, so SELinux ran on RHEL 9 only and AppArmor not
at all; Docker with SELinux labeling turned on, which the installer
doesn't do; upgrades from releases before v3.4.1; a sign-in through Amazon
Cognito; the Upgrade notes' example
`sudo docker restart cloudwatch-exporter`; and GPU nodes and the compute
node images, which this release doesn't change.

## v3.4.1 — 2026-12-15

Security fix. nginx on head and login nodes no longer proxies
`/slurmexporter/`, a path that forwarded to a port nothing in the stack
serves, and the installer now reloads nginx so that an in-place upgrade
applies the fix. Every release from v0.1-alpha to v3.4 is affected. Upgrade
the ParallelCluster head node or the AWS PCS login node, or apply the manual
fix under Security. Compute nodes need nothing.

### Security

- **nginx forwarded `/slurmexporter/` to `localhost:8080`, where any local
  user could answer.** Since the first release, `nginx/conf.d/nginx.conf`
  has had `location /slurmexporter/ { proxy_pass http://localhost:8080/; }`,
  with no `allow` or `deny`. Nothing in the stack has listened on port 8080
  since v1.0-rc1, so the path returned 502 until someone on the node
  listened there. Any user can listen on an unprivileged port. A process of
  any account on the head or login node could therefore answer every
  request under `https://<node>/slurmexporter/`, at the origin that serves
  Grafana.
  - **What was confirmed.** On a v3.4 head node, an account without sudo
    listened on 127.0.0.1:8080 with a static test page. nginx served the
    page at `/slurmexporter/` on the head node, to a compute node and
    through SSM port forwarding, and passed the request's headers to it,
    `Cookie` included.
  - **Impact.** Such a page has Grafana's origin, and it receives the
    cookies that the browser sends for its path. Browsers don't isolate the
    paths of one origin, so scripts on the page could act in Grafana as any
    signed-in user who opened it.
  - **Who, and from where.** Any account that can run a process on the head
    or login node, without root or sudo. A network client alone can't. The
    content reached every client of nginx: SSM port forwarding, hosts in
    the VPC, and a public IP or the ALB of `docs/public-access.md` where
    used.
  - **Affected releases.** All, from v0.1-alpha to v3.4:
    - v1.0-rc1 to v3.4: nothing in the stack listens on 8080. The Slurm
      exporter of these releases listens on 9092.
    - v0.1-alpha to v0.9: the route served the Slurm exporter of those
      releases, which listened on 8080 on every interface without
      authentication. Every client of nginx could read its metrics at
      `/slurmexporter/metrics`: CPU and node states, CPU and memory per
      node, partition, queue, scheduler and fair-share statistics, and job
      counts per account and per user. In those releases nginx also served
      the same series through `/prometheus/` without authentication.
  - **The fix.** The location is gone, and requests under `/slurmexporter/`
    get nginx's 404. A CI check now fails when nginx proxies to anything
    that the stack doesn't serve (see Added).
  - **Upgrade.** Run this release's installer on the ParallelCluster head
    node or the AWS PCS login node:

    ```bash
    tmp="$(mktemp)" &&
        curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.4.1/post-install.sh -o "${tmp}" &&
        sudo bash "${tmp}" v3.4.1
    ```

    The installer now reloads nginx (see Changed). `latest` resolves to
    v3.4.1 once it is released.
  - **Manual fix, for nodes that can't upgrade yet.** On the head or login
    node, delete the block from the installed configuration and reload
    nginx. These commands find the file through Docker, keep a copy of it
    as `nginx.conf.before-fix` beside `conf.d`, and change nothing when run
    again:

    ```bash
    conf_dir="$(sudo docker inspect nginx --format '{{range .Mounts}}{{if eq .Destination "/etc/nginx/conf.d"}}{{.Source}}{{end}}{{end}}')"
    conf="${conf_dir}/nginx.conf"
    backup="${conf_dir%/conf.d}/nginx.conf.before-fix"
    [ -n "${conf_dir}" ] && sudo test -f "${conf}" &&
        { sudo test -e "${backup}" || sudo cp -p "${conf}" "${backup}"; } &&
        sudo sed -i '/location \/slurmexporter\/ {/,/}/d' "${conf}" &&
        sudo docker exec nginx nginx -t &&
        sudo docker exec nginx nginx -s reload
    ```

    The installed file is:

    | Releases | nginx configuration on the head node, and on the AWS PCS login node from v2.1-rc1 |
    |---|---|
    | v2.6.4 to v3.4 | `/opt/aws-parallelcluster-monitoring/nginx/conf.d/nginx.conf` |
    | v0.9 to v2.6.3, and the v1.0-rc1, v2.0-rc1 and v2.1-rc1 release candidates | `/home/<cluster user>/aws-parallelcluster-monitoring/nginx/conf.d/nginx.conf` |
    | v0.3-beta to v0.8-beta | `/home/<cluster user>/<directory>/nginx/conf.d/nginx.conf`, where the directory is the cloned repository's name (v0.3-beta to v0.5-beta) or the second argument of `post-install.sh` (v0.6-beta to v0.8-beta): `aws-parallelcluster-monitoring` in the documented setup |
    | v0.1-alpha and v0.2-beta | `/home/<cluster user>/nginx/conf.d/nginx.conf` |
  - **Verify**, after the upgrade or the manual fix:

    ```bash
    curl -sk -o /dev/null -w '%{http_code}\n' https://127.0.0.1/slurmexporter/metrics
    sudo docker logs --tail 20 nginx 2>&1 | grep 'slurmexporter/metrics'
    ```

    The first command prints `404`, and the second prints a line with
    `open() "/usr/share/nginx/html/slurmexporter/metrics" failed (2: No such file or directory)`.
    nginx writes that line only when it looks for a file, so the request
    wasn't proxied. A line with `upstream:`, or another status, means that
    nginx still proxies the path.
  - **Clusters pinned to an older tag.** Earlier tags are not changed: the
    fix is in v3.4.1 and later.
    1. Move the pin to v3.4.1, in the Script URL and in Args (on AWS PCS, in
       the node lifecycle action or the user data), and run the upgrade
       above on the running head or login node.
    2. If the pin must stay, apply the manual fix on the running node, and
       again after every later run of that tag's installer and on every
       head or login node created from it. Each run puts the tag's
       nginx.conf, with the block, back on disk. nginx keeps the
       configuration that it runs until its next restart, and then loads
       the block again.
  - **Nothing to do** on compute nodes, RES desktops and the compute node
    images of `docs/custom-ami.md`: they run no nginx.

### Added

- **CI: nginx may proxy only to services of the head node stack.**
  `.github/ci/check-nginx-proxy.py`, which the nginx check of
  `.github/ci/check-configs.sh` runs on `nginx -T` and on the rendered
  `compose/head.yml`, requires every `proxy_pass` target to be
  `http://IP:PORT`, with `IP:PORT` a listen address that `compose/head.yml`
  gives a service. Any other target fails the build, a host name such as
  `localhost` included, because it can also resolve to `::1`.

### Changed

- **The installer reloads nginx at every run on head and login nodes.**
  nginx reads its configuration and certificate only when it starts or
  reloads, and Docker Compose doesn't recreate the container when only
  these mounted files change. After an in-place upgrade, nginx used to keep
  the old configuration until its next restart, which on an upgrade from
  v3.4 or earlier still proxied `/slurmexporter/`. If the reload fails, the
  install fails and nginx keeps serving what it had. The installer writes a
  new self-signed certificate at every run, and nginx now serves it from the
  end of that run instead of from its next restart, so browsers ask you to
  accept the certificate again after an upgrade or a re-run.

### Documentation

- README: the Security section's Network bullet says what nginx serves, and
  the pinning note uses v3.4.1 and says to pin v3.4.1 or later.
- `docs/public-access.md`: every installer run makes a new certificate,
  which nginx serves from the end of that run.
- `parallelcluster-setup/pcluster.yaml` pins v3.4.1 instead of v3.0.

### Upgrade notes

- **New clusters:** use `latest`, or pin `v3.4.1` in both the Script URL and
  Args, as in `parallelcluster-setup/pcluster.yaml`.
- **Running clusters:** run the upgrade under Security on the
  ParallelCluster head node or the AWS PCS login node. As on every run,
  Prometheus restarts. nginx reloads, and browsers ask you to accept the new
  self-signed certificate. Compute nodes need nothing.
- **Clusters pinned to an older tag:** see Security.

### Validation

This release was validated live on 2026-12-15 in us-east-1, on
ParallelCluster 3.16.3 with Amazon Linux 2023 and Slurm 25.11.8 on native
metrics, with a head node and one compute node:
- **The issue, on v3.4,** as described under Security: an account without
  sudo served a static test page on 127.0.0.1:8080, and nginx served it at
  `/slurmexporter/` on the head node, to the compute node and through SSM
  port forwarding.
- **The manual fix**, as printed above, run by the cluster's default user:
  `/slurmexporter/` returned nginx's 404 on all three paths, the test
  listener got no more requests, and nginx kept running without a restart.
  The verification printed `404` and the `open() … failed` line. A second
  run changed nothing. Offline, the `sed` command removes exactly the block
  from the nginx.conf of every earlier release, and nginx accepts the
  result.
- **v3.4's installer, run again afterwards,** put the block back on disk,
  and nginx served the test page again after its next restart.
- **The upgrade**, from that state, with this release's code: the install
  log shows the reload, `/slurmexporter/` returned 404 on all three paths
  while the test listener still ran, and the nginx container kept its start
  time.
- **No regression:** the landing page, the redirect from `http://`,
  Grafana's health and login pages, the 13 dashboards, the data sources,
  and `/prometheus/` and `/pushgateway/` (200 on the node and through SSM
  port forwarding, 403 from the compute node) gave the same results as on
  v3.4, and the Prometheus targets had the same health. Only the
  certificate changed.

Not validated live: AWS PCS, whose login node runs the same nginx
configuration from the same path through the same installer code; Ubuntu
and RHEL; ParallelCluster with the Slurm exporter; and the manual fix on
releases before v3.4.

## v3.4 — 2026-11-30

Adds one shared Slurm snapshot per minute on every ParallelCluster head node
and AWS PCS login node. It fills the Slurm panels that native metrics leave
empty, makes the node states exact, and brings the stack's Slurm queries
down to the limit that the AWS PCS team gave: `squeue` and the node query at
most once a minute each, on AWS PCS and on ParallelCluster with native
metrics. On ParallelCluster head nodes with the Slurm exporter, the
exporter's own calls add one `squeue` and one `sinfo` a minute (D8). A new
program, `slurm-snapshot`, runs `scontrol show nodes --json`,
`squeue --json` and `sdiag --json` once a minute, and it is now the only
part of the stack, apart from the Slurm exporter, that runs Slurm commands.
On AWS PCS and on ParallelCluster with native metrics, recording rules give
the dashboards its data under the names they already query: Pending Jobs by
Reason, Top Pending Reasons (now), Top RPC Message Types (avg time), Top
Users by RPC Count, the CPU Load column of Partitions, and the memory
columns of Top Users, Top Accounts and Account Quota Utilization now show
data, and the node-state panels and CPUs Idle count each node as `sinfo`
shows it. The snapshot also writes the job-to-node mapping, in place of
v3.3's `slurm-job-nodes` collector, and the Slurm data that the cost
collector reads. Prometheus scrapes the native Slurm endpoints and the Slurm
exporter every 60 s instead of 30 s. No metric is removed or renamed. Two
dashboard queries changed: the second column of each RPC table now reads
the same 15 message types or users as the first.
[docs/slurm-metrics.md](docs/slurm-metrics.md#the-slurm-snapshot)
describes the snapshot.

### Added

- **`slurm-snapshot`** (`cost/slurm_snapshot.py`, installed as
  `/usr/local/bin/slurm-snapshot`, root:root 0755). Python 3.7 or later,
  standard library only. Each run:
  - finds the Slurm client with the cost collector's lookup, which moves
    here from `cluster_cost.py`: `/opt/slurm/bin` on ParallelCluster; on
    AWS PCS the symlink `/etc/aws/pcs/scheduler/slurm`, the tree of the
    cluster's cached Slurm version, then the only tree under
    `/opt/aws/pcs/scheduler`; then `PATH`. `SLURM_SNAPSHOT_BIN_DIR`
    replaces the lookup;
  - runs `scontrol show nodes --json`, `squeue --json` (with
    `SLURM_BITSTR_LEN=0`, so that a pending job array lists every task) and
    `sdiag --json`, each once, in this order, with a 30 s timeout. `sdiag`
    runs only with `SLURM_METRICS_SOURCE=native`. A failed command fails
    only its own data, and the other commands still run;
  - writes `snapshot.json`, `slurm_jobs.prom` and `slurm_snapshot.prom`
    (below), each through a temporary name that doesn't end in `.prom`,
    with fsync and rename;
  - logs one line, such as `run done: scontrol ok in 0.214 s, squeue ok in
    0.402 s, sdiag ok in 0.031 s; 7 nodes, 8 jobs`, and one WARNING per
    failed command.

  It exits with 0 when it wrote its files (failed commands included) or
  when another run holds its lock, 1 when a file couldn't be written, and 2
  when the configuration is invalid or a directory isn't root-owned or is
  writable by group or others. `--dry-run` prints both textfiles, takes no
  lock and writes nothing. `SLURM_SNAPSHOT_DEBUG=1` turns on DEBUG logging.
- **`slurm-snapshot.timer` and `slurm-snapshot.service`.** A oneshot service
  that runs as root, every 60 s and 30 s after boot (`OnBootSec=30s`,
  `OnUnitActiveSec=60s`, `AccuracySec=1s`), with
  `/etc/aws-parallelcluster-monitoring/slurm-snapshot.env` (0644) as its
  environment file: `PLATFORM` and `SLURM_METRICS_SOURCE`, which is `native`
  on AWS PCS and the source that the installer chose on ParallelCluster.
  The installer's new `install_slurm_snapshot` creates the directories,
  writes the env file, installs the program and the units, removes v3.3's
  job-to-node collector, enables the timer, and waits up to 60 s for the
  first snapshot. When none comes, it warns that the cost collector reports
  `SlurmSnapshotUnavailable` until the first one, and continues.
- **`/var/lib/aws-parallelcluster-monitoring/slurm-snapshot/snapshot.json`**
  (root:root 0600, in a root:root 0700 directory). One JSON object, schema
  1: when the run started, the Slurm client it used, each command's
  `argv`, result code, message and duration, the document that
  `scontrol show nodes --json` printed, and the document that
  `squeue --json` printed, reduced to the jobs that hold resources
  (RUNNING, CONFIGURING or COMPLETING). The cost collector reads it.
- **`/var/lib/prometheus/node-exporter/slurm_snapshot.prom`** (0644), the
  `slurm_snapshot_*` gauges. Always: `slurm_snapshot_command_ok` and
  `slurm_snapshot_command_duration_seconds`, per command. With
  `SLURM_METRICS_SOURCE=native`, for the commands that succeeded:
  - from `scontrol`: `slurm_snapshot_nodes{state}`,
    `slurm_snapshot_partition_nodes{partition,state}`,
    `slurm_snapshot_partition_node_cpus{partition,state}`,
    `slurm_snapshot_partition_cpus{partition,state}` (`allocated`, `idle`,
    `other`, `total`) and `slurm_snapshot_partition_cpu_load{partition}`;
  - from `squeue`: `slurm_snapshot_pending_jobs{reason}`,
    `slurm_snapshot_user_memory_bytes{username}` and
    `slurm_snapshot_account_memory_bytes{account}`;
  - from `sdiag`: `slurm_snapshot_rpc_type_count{type}`,
    `slurm_snapshot_rpc_type_avg_time_microseconds{type}`,
    `slurm_snapshot_rpc_type_total_time_microseconds{type}`,
    `slurm_snapshot_rpc_user_count{user}` and
    `slurm_snapshot_rpc_user_total_time_microseconds{user}`.
- **Recording rules** in `prometheus/rules/pcs-compat.yml`: the guards
  `slurm_snapshot:fresh` (`slurm_snapshot.prom` written in the last 150 s)
  and `slurm_snapshot:nodes_fresh` (fresh, with node data), and a new group,
  `slurm_snapshot`, that records `slurm_pending_reason_total`, the five
  `slurm_rpc_*` names, `slurm_partition_cpu_load`, `slurm_user_mem_alloc`
  and `slurm_account_job_state_mem_alloc` from the snapshot. They read the
  snapshot's series only from the monitoring node's own node_exporter.
- **Tests.** `cost/tests/test_slurm_snapshot.py` and
  `cost/tests/test_slurm_snapshot_series.py` (62 tests), with `sdiag`
  fixtures for data_parser v0.0.44 and v0.0.45;
  `prometheus/tests/slurm_snapshot_test.yml`, a promtool test of the rules,
  including the switch between the snapshot and the native series; and
  tests of the scrape intervals, the rules and the dashboard notes in
  `cost/tests/test_slurm_metrics.py`. The cost collector's tests, end to end
  included, read a snapshot that `slurm-snapshot` writes from the Slurm
  fixtures. The unit tests number 368, against 293 in v3.3. The ports of
  Slurm's `node_state_string_compact()` and `job_state_string()` matched
  the C functions of Slurm 25.11.8 on 478,752 node and 786,432 job flag
  sets.

### Changed

- **Prometheus scrapes the native Slurm endpoints every 60 s instead of
  30 s**: `/metrics/nodes`, `/metrics/jobs`, `/metrics/partitions` and
  `/metrics/scheduler`, on AWS PCS (`prometheus/prometheus-pcs.yml`) and on
  ParallelCluster (`prometheus/scrape-slurm-native.yml`).
  `/metrics/jobs-users-accts` stays at 120 s, with its 60 s timeout.
- **Prometheus scrapes the Slurm exporter every 60 s instead of 30 s**
  (`prometheus/prometheus.yml` and `prometheus/scrape-slurm-exporter.yml`),
  with the same 30 s timeout.
- **The Pushgateway drop rule also drops `slurm_snapshot_*`.** The `pushgateway`
  job's regex in `prometheus/prometheus.yml` and
  `prometheus/prometheus-pcs.yml` is now
  `cluster_cost_.+|cluster:cluster_cost_.+|slurm_snapshot_.+|node_textfile_.+`,
  so a local user can't push look-alikes of the snapshot's series into the
  rules that read them.
- **The job-to-node mapping comes from `slurm-snapshot`, every 60 s instead
  of every 30 s.** `slurm_jobs.prom` keeps v3.3's
  `slurm_job_node{jobid,nodename,node_addr,user,jobname,state}` series, with
  the same labels and HELP and TYPE lines. The nodes come from each job's
  allocation in `squeue --json`, or from its node list, expanded by the
  program instead of one `scontrol show hostnames` per job. `node_addr`
  comes from `scontrol show nodes` instead of `sinfo`. The Slurm client is
  found with the lookup above, which asks no login shell. When `squeue`
  fails, the file is left as it is, as before.
- **The cost collector reads Slurm's nodes and jobs from `snapshot.json`**
  and no longer runs `scontrol` and `squeue`. It accepts a root-owned
  regular file with schema 1, written at most 150 s before its run and at
  most 60 s after it. Otherwise its `slurm` stage fails with the new code
  `SlurmSnapshotUnavailable`, and the WARNING says why. When a command of
  the snapshot failed, the stage fails with that command's code
  (`SlurmNotFound`, `Timeout`, `SlurmCommandFailed` or `SlurmJsonInvalid`)
  and message, as before. Parsing, node mapping, the mapping check and
  allocation are unchanged, with one exception in the job set: a RUNNING
  job with a state flag, such as SIGNALING or RESIZING, which v3.0's
  `squeue --states=RUNNING,CONFIGURING,COMPLETING` left out, now holds its
  nodes, so while the flag lasts they count as allocated to the job's user
  instead of idle. `last-run.json` lists one `slurm snapshot` call,
  with its code and the snapshot's age, instead of the two Slurm calls, and
  its `slurm` section adds `snapshot_taken_at` and
  `snapshot_age_seconds`. The failure line is now
  `slurm failed: <code>: <message>`. `CLUSTER_COST_SLURM_BIN_DIR`, which was
  never documented, is no longer read.
- **The node-state rules choose their source at each evaluation.** The
  nine rules of the group `pcs_slurm_partitions` now run in
  `pcs_slurm_nodes`, with the same outputs, and `pcs_slurm_partitions` is
  gone. Each of the 19 node-state rules records from the snapshot while
  `slurm_snapshot:nodes_fresh` is present, and from v3.2's expression on
  Slurm's per-partition counts otherwise, in one expression, so exactly one
  source records at every evaluation. Two more rules record the compact
  states that v3.2 had no rule for, such as `down~`, `drain*` or `comp`.
  `pcs-compat.yml` now holds 42 rules, against 29 in v3.3.
- **Slurm Detail texts.** Pending Jobs by Reason and Top Pending Reasons
  (now) read "No pending jobs, or no Slurm snapshot in the last 150 s" when
  empty, because the snapshot writes no pending series when nothing is
  pending, and none reach the panels when it is stale or its `squeue`
  failed. Top RPC Message Types (avg time)
  and Top Users by RPC Count read "No data: neither the Slurm snapshot nor
  the Slurm exporter reports RPC statistics". The descriptions of these four
  panels, and of Partitions, Top Users, Top Accounts and Account Quota
  Utilization, say where their data comes from. Of their queries, only the
  second query of each RPC table changed (see Fixed).

### Fixed

On AWS PCS and on ParallelCluster with native metrics, these panels and
columns were empty since v3.2 and now have data from the snapshot:
- **Pending Jobs by Reason**: pending jobs per Slurm pending reason. Each
  task of a pending job array counts, as `squeue -r` and native
  `slurm_jobs_pending` count it.
- **Top Pending Reasons (now)**: the same counts, now.
- **Top RPC Message Types (avg time)**: `sdiag`'s average time in
  microseconds and count per message type, since its last reset.
- **Top Users by RPC Count**: `sdiag`'s count and total time in microseconds
  per user.
- **The CPU Load column of Partitions**: the sum of the CPU load of the
  partition's nodes, which `sinfo -N -o '%R %O'` shows per node.
- **The Mem Alloc (B) column of Top Users**: the memory of the user's
  RUNNING jobs, from each job's allocated memory TRES, or its requested one
  where Slurm doesn't schedule memory (`CR_CPU`), in bytes.
- **The Mem Alloc (B) column of Top Accounts**: the same per account.
- **The Mem Used (B) column of Account Quota Utilization**: the same per
  account.

Each sub-item of the v3.2 known issue "Native metrics: the node states stay
approximate in some cases" is fixed while the snapshot is fresh:
- **A drained node that is also down, in a partition with idle nodes**, made
  Nodes Idle read one low and Nodes Down/Drain one high. It now counts in
  the state that `sinfo` shows, `drain` or `drain*`, so both are exact.
- **A powered-down node that is also down or drained (`down~`, `drain~`)**
  moved one idle node to `idle~`. It now counts in its own state, so Idle
  node-hours (last 24h) is exact.
- **Draining nodes were taken out of `mix` before `alloc`.** Each node now
  counts in its own state, `drng`, `alloc` or `mix`, so Node States splits
  the busy nodes as `sinfo` does.
- **The CPUs of powered-down nodes were estimated from each partition's CPUs
  per node.** They are now the CPUs of the `idle~` nodes, so Idle CPU-hours
  (last 24h) is exact with mixed instance types.
- **CPUs Idle counted the free CPUs of drained, draining and down nodes.**
  They now count as other, as in `sinfo`.

Also:
- **Total Nodes counted a node in several partitions once per partition.**
  It now counts each node once, while the snapshot is fresh.
- **A job name with a backslash or a newline made node_exporter drop the
  whole `slurm_jobs.prom`**, so the Compute Node List lost every job until
  that job ended. Label values are now escaped.
- **Partitions, Top RPC Message Types (avg time) and Top Users by RPC Count
  split their rows**, with the Slurm exporter since v2.3, and on AWS PCS and
  on ParallelCluster with native metrics once this release filled them.
  CPU Load sat in extra rows below the partitions, and the RPC tables gave
  each message type and each user one row per value, with a stray
  `__name__` column, and `instance` and `job` columns with the exporter.
  Each table merges several queries, and rows that kept the metric name,
  which differs from query to query, couldn't merge. The tables now drop
  `__name__`, `instance` and `job` before the merge, so each shows one row
  per partition, message type or user.
- **Top RPC Message Types (avg time) and Top Users by RPC Count showed rows
  with an empty cell** when Slurm reported more than 15 message types or
  users, with the Slurm exporter since v2.3, and on AWS PCS and on
  ParallelCluster with native metrics once this release filled them. Each
  table merged two separate top-15 lists, so a message type or user in only
  one of them showed one value and an empty cell, in up to 30 rows. The
  small clusters of the live validation reported 16 to 18 message types.
  The second query now reads the same 15 keys as the first:
  `slurm_rpc_msg_type_count and on(type) topk(15, slurm_rpc_msg_type_avg_time)`
  and
  `slurm_rpc_user_total_time and on(user) topk(15, slurm_rpc_user_count)`.
  Each table shows at most 15 rows, each with both values.

### Design decisions

- **D1. A new program, `slurm-snapshot`, runs every Slurm command of the
  stack, once a minute.** It runs `scontrol show nodes --json`,
  `squeue --json` and `sdiag --json` from a oneshot systemd timer, as root,
  on every head and login node. Reasons:
  - one process with one timer makes "each command at most once a minute"
    true by construction;
  - `scontrol show nodes` sends the same two RPCs as `sinfo -N`:
    REQUEST_NODE_INFO, with the node write lock and the allocation
    recompute that the PCS team named, and REQUEST_PARTITION_INFO. Its
    JSON has every per-node field the consumers need, the cost collector
    already parses it, and it counts against the `sinfo` limit;
  - JSON, as v3.0 chose for the cost collector: the cost collector needs
    `job_resources`, which only `--json` prints, one `squeue` call can feed
    every consumer only in that format, and v3.3's job-to-node collector
    needed one `scontrol show hostnames` process per job;
  - a program of its own, not a mode of the cost collector, so the
    job-to-node mapping and the Slurm panels keep working when the cost
    collector rejects its configuration (for example in an AWS China
    Region), spends its time budget on AWS calls, or is disabled;
  - in `cost/`, next to `cluster_cost.py`, it shares the constraints, the
    test harness and the Slurm fixtures, and CI covers it on Python 3.7 and
    3.14 without a workflow change;
  - a oneshot timer, like the cost, EFA and v3.3 job-to-node collectors:
    systemd schedules it, logs it to the journal and never runs two
    instances at once.

  Rejected: extending the cost collector, which ties the Slurm panels to
  AWS, pricing and the cost configuration; keeping the bash collector and
  parsing more CLI text; slurmrestd (D2).
- **D2. The Slurm CLI tools on the node, not slurmrestd's `/nodes`, `/diag`
  and `/jobs` endpoints.** Reasons:
  - **same controller cost:** slurmrestd is stateless and each request is
    synchronous with slurmctld. `GET /nodes`, `/diag` and `/jobs` send the
    same REQUEST_NODE_INFO, REQUEST_STATS_INFO and REQUEST_JOB_INFO RPCs as
    `scontrol`, `sdiag` and `squeue`, and SchedMD recommends a caching proxy
    in front of slurmrestd against lock contention. The load goal is met by
    calling once a minute and sharing the result, which the snapshot does.
    `/nodes` answers 304 when no node changed since `update_time`, which
    saves little on a busy cluster, whose node table changes every minute;
  - **same data:** slurmrestd returns the data_parser JSON that `--json`
    prints, so the parsers validated on ParallelCluster 3.16.3 (v0.0.44)
    and AWS PCS 25.11 and 26.05 (v0.0.44, v0.0.45) apply as they are;
  - **no new daemon, listener or credential:** on AWS PCS, slurmrestd needs
    the REST API enabled on the cluster, port 6820 open in the cluster
    security group, and JWTs signed with a key from Secrets Manager, so a
    new `secretsmanager:GetSecretValue` permission on the login node and a
    credential to keep out of logs and files, over a connection without
    TLS. On ParallelCluster, slurmrestd doesn't run by default and the
    cluster has no JWT key, so we would run and secure our own daemon on
    the head node. The CLI tools are already on every head and login node,
    authenticated by the cluster's own Slurm authentication.

  To revisit if the stack ever runs off the cluster, where slurmrestd would
  be the only way in.
- **D3. One root-only snapshot document, and two world-readable
  textfiles.** `snapshot.json` (0600, in a 0700 directory under
  `/var/lib/aws-parallelcluster-monitoring/slurm-snapshot/`) holds the run's
  metadata, each command's result, the `scontrol` document and the `squeue`
  document reduced to the jobs that hold resources. `slurm_jobs.prom` and
  `slurm_snapshot.prom` (0644) go in node_exporter's directory, which stays
  root:root 0755. Every file is written through a temporary name, fsynced
  and renamed. Reasons:
  - one file for both documents, so the cost collector never pairs the
    nodes of one run with the jobs of another;
  - root-only, because `squeue`'s JSON holds each job's command, working
    directory and output paths, which `PrivateData` can hide from other
    users. `sdiag`'s output isn't stored, because only the snapshot uses it;
  - `/var/lib`, not `/run`: on a large cluster the documents take tens of MB,
    and `/run` is in memory. Readers check the age (D4), so a file left from
    before a reboot is never used;
  - the reduced job list: pending jobs make up most of a large queue, and
    the cost collector never used them. The snapshot parses them once, for
    the pending reasons;
  - the textfiles are 0644 because node_exporter reads them as nobody, and
    their temporary names don't end in `.prom`, so node_exporter ignores
    them.
- **D4. Each consumer reads what it needs, and checks its age.**
  node_exporter serves the two textfiles, with no container or listener
  change. The recording rules read the `slurm_snapshot_*` series only from
  the monitoring node's own target (job `ec2_instances` or `login_node`,
  `instance_name="HeadNode"`), and only while `slurm_snapshot.prom` was
  written in the last 150 s, as the cost freshness gate does. The cost
  collector reads `snapshot.json` when it is a root-owned regular file with
  schema 1, written at most 150 s before its run, and fails its `slurm`
  stage with the snapshot's own code, or with `SlurmSnapshotUnavailable`.
  Reasons:
  - 150 s tolerates one missed run of a 60 s timer;
  - recording rules, rather than new dashboard queries, keep one set of
    dashboards for every source, as v3.2 does;
  - reading only the monitoring node's target keeps look-alike series that a
    compute node or a RES desktop serves out of the panels.
- **D5. `slurm_jobs.prom` keeps v3.3's series, and `slurm_snapshot.prom`
  adds the panel families only on the native path.** The health families
  are always written. The node, pending-job, memory and RPC families are
  written only with `SLURM_METRICS_SOURCE=native`, and only for the
  commands that succeeded in that run. Reasons:
  - the Compute Node List and custom queries keep working on
    `slurm_job_node`, unchanged;
  - with the Slurm exporter, the exporter feeds those panels;
  - a failed command's families are absent rather than 0, as v3.0 chose for
    the cost figures, so a failure never reads as an idle cluster.
- **D6. Node states are exact: each node gets the state and the CPUs that
  `sinfo` gives it.** The state is Slurm's `node_state_string_compact()`,
  ported and computed from the node's JSON state flags. The CPUs are
  `sinfo`'s CPUS(A/I/O/T): a node's free CPUs count as other when it is
  drained, draining or down. The snapshot sums them per partition and state,
  and counts each node once for the cluster. Nodes without a partition and
  FUTURE nodes are left out, as `sinfo` and v3.2 leave them out. The rules
  use the snapshot while it is fresh and holds node data, and v3.2's rules
  otherwise. Reasons:
  - it fixes each sub-item of the v3.2 known issue on node states (see
    Fixed);
  - the panels keep data while the snapshot is unavailable, with v3.2's
    approximations, rather than going empty;
  - the `state` label takes `sinfo`'s compact states, as with the Slurm
    exporter, which the dashboards' regexes already classify. The seven
    states of v3.2 are always present, so panels read 0 where v3.2 read 0.
- **D7. The series stay bounded on large clusters.** No series per node or
  per job; pending reasons are Slurm's fixed set; one series per RPC message
  type; at most 100 users with RPCs (the top 99 and `(other)`), and at most
  500 users and 500 accounts with running jobs (the 499 largest and
  `(other)`, the cost collector's label for its cap); label values cut to
  128 characters and escaped. Reasons:
  - about 1,500 series for 20 partitions and 500 users, where
    `/metrics/jobs-users-accts` serves 29 series per user and per account;
  - the RPC panel shows the top 15 users, and node lists in pending-reason
    descriptions never become labels;
  - `slurm_job_node` keeps one series per job and node, as in v3.3, because
    the Compute Node List needs it.
- **D8. The Slurm exporter's own calls on ParallelCluster head nodes without
  native metrics don't go through the snapshot, and Prometheus scrapes the
  exporter every 60 s instead of 30 s.** On a scrape, the exporter fetches
  fresh `squeue` and `sinfo` data when its cache is older than 10 s, and
  runs `sdiag` every time, so it now runs each once a minute instead of
  twice. There the snapshot skips `sdiag` and writes no panel families. Per
  minute, such a head node runs `squeue` twice (snapshot and exporter), a
  node query twice (the snapshot's `scontrol show nodes` and the exporter's
  `sinfo`) and `sdiag` once, where v3.3 ran `squeue` 5 times, a node query 5
  times and `sdiag` twice. Reasons:
  - routing the exporter through the snapshot would mean answering its exact
    command lines from our documents, which puts at risk every panel it
    feeds today;
  - the exporter never runs on AWS PCS, only on ParallelCluster head nodes,
    where slurmctld runs on the cluster's own head node;
  - native metrics, on ParallelCluster 3.15 and later, remove the exporter
    and its calls;
  - 60 s keeps every panel: no dashboard query on the exporter's series uses
    a range shorter than 5 minutes.
- **D9. The exporter path's job counts stay a known issue.** "ParallelCluster
  with the Slurm exporter: the job counts still read 0" isn't fixed in this
  release. Reasons:
  - shipping fast comes first;
  - the fix needs the snapshot to count finished jobs too
    (`squeue --states=all`), nine more rules that run only on the exporter
    path, and a live validation of their own;
  - native metrics already fix it on ParallelCluster 3.15 and later;
  - with the snapshot in place, it is a small follow-up.
- **D10. The native endpoints' scrape interval matters for the controller
  load: 60 s instead of 30 s, as AWS's guide to the AWS PCS managed
  collector recommends.** This covers `/metrics/nodes`, `/metrics/jobs`,
  `/metrics/partitions` and `/metrics/scheduler`, on both platforms.
  `/metrics/jobs-users-accts` stays at 120 s. Reasons:
  - the endpoints take the locks that the PCS team warned about:
    `/metrics/nodes` takes the node write lock and recomputes node
    allocation, as `sinfo`'s RPC does; `/metrics/partitions` takes the job
    read, node write and partition read locks; `/metrics/jobs` and
    `/metrics/jobs-users-accts` take the job read lock; only
    `/metrics/scheduler` takes none. A scrape costs less than a `squeue` or
    `sinfo`, 0.9 to 1.5 ms on a 5-node cluster, but at 30 s they took the
    node write lock 4 times a minute, and at 60 s twice;
  - every Slurm source then refreshes once a minute, like the snapshot, and
    no dashboard query on these series uses a range shorter than 5 minutes;
  - `/metrics/jobs-users-accts` stays, although AWS's guide says not to
    scrape it: its series feed the CPU and job columns of Top users (CPUs
    allocated), Top Users, Top Accounts and Account Quota Utilization,
    existing users may query them, and it takes only the job read lock,
    once every 2 minutes. The snapshot could replace it in a later release.
- **D11. No new listener: the new series reach the same audiences as v3.0's
  per-user cost figures and v3.3's job-to-node mapping.** Who can read
  them: every host that can reach the monitoring node's port 9100, where
  node_exporter listens on all interfaces without authentication (on
  ParallelCluster every compute node, so any Slurm job; on AWS PCS, what
  the login node's security groups admit); every local user, through
  Prometheus on loopback; anyone with an SSM port-forwarding session,
  through nginx's `/prometheus/`; and every Grafana user who can open Slurm
  Detail or use Explore. Reasons:
  - they show what cluster users already see through `squeue`, `sinfo` and
    `sdiag`: pending jobs per reason, memory per user and per account, RPC
    statistics per user and per message type, and node states and CPU load
    per partition;
  - `PrivateData` doesn't apply to them, because the snapshot runs as root,
    as with the cost figures and the job-to-node mapping, and Slurm doesn't
    restrict `sdiag` to administrators;
  - the raw documents stay root-only (D3), and integrity is unchanged: the
    rules read only the monitoring node's textfile series, and the
    Pushgateway drop rule, which v3.0 added for the cost figures, now also
    drops pushed `slurm_snapshot_*` series;
  - no new IAM permission, credential or secret.

  A private alternative is a possible follow-up: bind node_exporter to
  127.0.0.1 on AWS PCS login nodes, and on ParallelCluster add a static
  localhost scrape of the head node and drop it from the `ec2_instances`
  job. It changes how Prometheus scrapes the head node, so it isn't in this
  release.
- **D12. The installer replaces v3.3's job-to-node collector in place.**
  `install_slurm_snapshot` runs where the job-to-node block of
  `installer/install.sh` ran, after the stack starts and before the cost
  collector is installed. On every run on a head or login node it creates
  the snapshot directory (0700), writes `slurm-snapshot.env`, installs the
  program and the units, and removes v3.3's job-to-node collector. That
  is, it disables and stops `slurm-job-nodes.timer` and
  `slurm-job-nodes.service` if their unit files exist, and deletes the two
  units, `/usr/local/bin/slurm-job-nodes.sh`, and the copies of all three
  that an in-place upgrade leaves in `/opt/aws-parallelcluster-monitoring`.
  Then it runs `systemctl enable --now slurm-snapshot.timer`, and waits up
  to 60 s for a snapshot. Reasons:
  - on a first install, a timer whose `OnBootSec` is past elapses at once,
    which gives the first run without a manual one; on a re-run, the timer
    is already active and nothing extra runs;
  - `slurm_jobs.prom` stays in place, and the snapshot overwrites it, so
    the Compute Node List keeps its jobs through the upgrade;
  - a missing first snapshot only delays the cost collector's Slurm data,
    so the installer warns and continues;
  - after a switch between native metrics and the exporter, the env file
    changes, and the snapshot applies it at its next run, within a minute;
  - `post-install.sh` extracts a new release over the install tree, and
    `installer/install.sh` copies `custom-metrics/` to `/usr/local/bin` on
    every run. Without deleting the copies in the tree, as v3.0 does for
    `cost-metrics.sh`, every later run would copy the script back and
    remove it again.

### Upgrade notes

- **The job-to-node mapping refreshes every 60 s instead of 30 s.** This is
  the Compute Node List's Job ID and Job Name columns, and
  `slurm_job_node`. `slurm-snapshot.service` writes it now, with the same
  series and labels. The installer removes `slurm-job-nodes.timer`,
  `slurm-job-nodes.service` and `/usr/local/bin/slurm-job-nodes.sh`, and
  their copies in `/opt/aws-parallelcluster-monitoring`.
- **Native Slurm metrics are scraped every 60 s instead of 30 s**, on AWS PCS
  and on ParallelCluster with native metrics. `/metrics/jobs-users-accts`
  stays at 120 s. Custom queries with a range shorter than 2 minutes on
  these series need a longer range.
- **The Slurm exporter is scraped every 60 s instead of 30 s**, with the same
  note.
- **The cost collector no longer runs `scontrol` and `squeue`.** It reads the
  snapshot, and a missing snapshot or one older than 150 s fails its `slurm`
  stage with the new code `SlurmSnapshotUnavailable`. Its Slurm data is up to
  about a minute older than its EC2 data. `last-run.json` lists one
  `slurm snapshot` call instead of the two Slurm calls.
  `CLUSTER_COST_SLURM_BIN_DIR` has no effect any more; set
  `SLURM_SNAPSHOT_BIN_DIR` in a drop-in of `slurm-snapshot.service` instead.
- **On AWS PCS and on ParallelCluster with native metrics, the node-state
  series come from the snapshot while it is fresh**:
  `slurm_node_count_per_state`, `slurm_partition_node_count`,
  `slurm_partition_alloc_cpus`, `slurm_partition_idle_cpus` and
  `slurm_cpus_per_state`.
  - Their values are exact. CPUs Idle and Idle CPU-hours read lower when
    nodes are drained, draining or down, and Total Nodes counts a node in
    several partitions once. The CPU panels still count such a node once
    per partition (see Known issues).
  - The `state` label also takes `sinfo`'s other compact states, such as
    `down~`, `drain*` or `comp`.
  - The series have no `job`, `instance` or `slurm_endpoint` label, which
    also removes the Partitions table's extra `slurm_endpoint` column.
- **On AWS PCS and on ParallelCluster with native metrics, the pending-reason,
  RPC, CPU Load and memory panels now have data.** Their usernames, accounts,
  RPC statistics and pending reasons are visible to the audiences in D11.
- **New files and units:** `/usr/local/bin/slurm-snapshot`,
  `slurm-snapshot.timer` and `slurm-snapshot.service`,
  `/etc/aws-parallelcluster-monitoring/slurm-snapshot.env`,
  `/var/lib/aws-parallelcluster-monitoring/slurm-snapshot/` (0700, holding
  `snapshot.json`, 0600), and
  `/var/lib/prometheus/node-exporter/slurm_snapshot.prom`.
- **Rule groups:** the rules of `pcs_slurm_partitions` now run in
  `pcs_slurm_nodes`, with the same outputs, and there is a new group,
  `slurm_snapshot`. Tooling that refers to the group
  `pcs_slurm_partitions` by name must use `pcs_slurm_nodes`.
- **v3.2's note "For 5 minutes after the switch to native metrics" now also
  covers the pending-reason, RPC, CPU Load and memory panels**: they can
  show the exporter's last values next to the snapshot's.
- **For up to 5 minutes after the upgrade, on AWS PCS and on ParallelCluster
  with native metrics, the node and CPU panels can read double.** Prometheus
  writes no staleness markers when it stops, and the installer restarts it
  when the snapshot is already fresh. v3.3's node-state series, which carry
  the `job`, `instance` and `slurm_endpoint` labels, then stay visible next
  to the snapshot's until they age out. A switch back to the Slurm exporter
  does the same with the snapshot's series. Not observed: the live
  validation's native and AWS PCS clusters were fresh installs.
- **Series pushed to the Pushgateway under a `slurm_snapshot_*` name are
  dropped**, as `cluster_cost_*` and `node_textfile_*` pushes are since
  v3.0. The stack pushes no such series. If you maintain your own
  `prometheus.yml`, add `slurm_snapshot_.+` to the drop rule of the
  `pushgateway` job.
- **Pending Jobs by Reason and Top Pending Reasons (now) read "No pending
  jobs, or no Slurm snapshot in the last 150 s" when empty**, instead of
  v3.3's text, on every path.
- **Partitions, Top RPC Message Types (avg time) and Top Users by RPC Count
  show one row per partition, message type or user**, on every path, and
  the RPC tables no longer show the `__name__`, `instance` and `job`
  columns.
- **Top RPC Message Types (avg time) and Top Users by RPC Count show at most
  15 rows, each with both values**, on every path: the 15 message types
  with the highest average time, with their counts, and the 15 users with
  the most RPCs, with their total times. A message type that was only among
  the 15 with the most RPCs, or a user only among the 15 with the most RPC
  time, no longer shows. The second query of each table changed (see
  Fixed).
- **No new IAM permission.**

### Known issues

- **ParallelCluster with the Slurm exporter: the job counts still read 0**
  (D9). Native metrics fix them.
- **Unchanged from v3.2, with native metrics:**
  - the CPUs of suspended jobs count as allocated in Top users (CPUs
    allocated), Top Users, Top Accounts and Account Quota Utilization;
  - Controller Threads reads 0 on an idle controller;
  - Jobs Completed, Jobs Failed and Failed (recent) count only the jobs that
    ended in the last `MinJobAge`, 300 s by default;
  - CONFIGURING jobs count as running in the job panels and in Top Users
    and Top Accounts;
  - without Slurm accounting, Top Accounts shows an empty account;
  - the default partition's name has no `*`.
- **New: in Top Users and Top Accounts, the memory column counts only the
  jobs that `squeue` shows as RUNNING.** The native CPUs Alloc and Jobs
  Running columns also count CONFIGURING jobs, and CPUs Alloc counts
  suspended jobs, so a job whose nodes are still starting shows in Jobs
  Running before its memory shows.
- **A node in several partitions still counts its CPUs once per
  partition** in CPUs Allocated, CPUs Idle, CPU Allocation and Idle
  CPU-hours (last 24h), as in v3.3 and with the Slurm exporter, because
  the CPU series exist only per partition. While the snapshot is fresh, the
  node counts count it once, so v2.12's known issue "A node in several
  partitions counts once in each in the node and CPU panels" is fixed for
  the node panels only.
- **While the snapshot is unavailable,** that is, when no
  `slurm_snapshot.prom` was written in the last 150 s or its last `scontrol`
  failed, the node panels fall back to v3.2's rules and approximations (D6).
- **On ParallelCluster head nodes with the Slurm exporter,** `squeue` and the
  node query run twice a minute: once for the snapshot and once for the
  exporter (D8).

### Documentation

- docs/slurm-metrics.md, now "Slurm metrics on ParallelCluster and AWS PCS":
  a new section, "The Slurm snapshot": what runs and where, the commands,
  the files and their modes, the series and their caps, the panels it feeds
  on each path, the node states and the fallback, how often the stack
  queries Slurm in v3.3 and v3.4 on each path and what each call locks, and
  troubleshooting. "What changes on the native path" lists the panels that
  the snapshot fills, the metric names it records, and the node-state
  approximations, which apply only while the snapshot is unavailable.
  "Security" says who can see the snapshot's series. "Cost" gives the 60 s
  scrapes.
- README: a Features bullet for the snapshot, "Native Slurm metrics" says
  that nothing is lost, `slurm-snapshot` in the architecture diagram, a
  Security bullet on the snapshot's series on port 9100 and who can read
  them, and the Documentation link.
- docs/cost-estimates.md: the collector reads Slurm from the snapshot (How
  it works, the stages, the new `SlurmSnapshotUnavailable` code, the Slurm
  codes, troubleshooting, who can see the figures, and the upgrade and
  accuracy notes).

### Validation

This release was validated live on 2026-11-30 in us-east-1, on:
- ParallelCluster 3.16.3 with Slurm 25.11.8 and Amazon Linux 2023, with a
  c6i.large head node and static and dynamic nodes in two queues:
  - a new cluster on native metrics (`MetricsType=metrics/openmetrics`,
    `CR_CPU`), with c6i.large and c6i.xlarge compute nodes;
  - a cluster on the Slurm exporter, created with v3.3 and upgraded in
    place with its jobs running;
- AWS PCS, size SMALL, with Slurm 26.05.5: a login node and two node groups
  of c6i.xlarge and c6i.2xlarge nodes on the Amazon Linux 2023 sample AMI.
  One node group was in two queues, so its nodes were in two partitions.

The workload had running, suspended, held, begin-time, dependent and
resource-blocked jobs, a job array that ran one task at a time, and dynamic
nodes powering up. One node was draining on every cluster. With native
metrics and on AWS PCS, other nodes were drained, one of them also down and
one also powered down. These checks passed:
- **Panels.** With native metrics and on AWS PCS, the Slurm CLI, run within
  0.2 s of a snapshot, gave the same values as `snapshot.json`, Prometheus
  and the panels:
  - the pending reasons: BeginTime 1, Dependency 1, JobArrayTaskLimit 3,
    JobHeldUser 1 and Resources 1;
  - the RPC statistics, which lay between the `sdiag` calls taken just
    before and just after the snapshot;
  - the CPU load per partition, as summed from `sinfo -N -o %O`;
  - the memory per user and per account, as `scontrol show job` gives it.

  No v3.2 note was left on any dashboard.
- **Node states.** The node and CPU panels equalled `sinfo`, also in the
  cases of the v3.2 known issue. On ParallelCluster, Nodes Idle read
  3, Nodes Down/Drain 3 and CPUs Idle 11, where v3.3's rules on the same
  series give 2, 4 and 17. On AWS PCS, Total Nodes read 10 and CPUs Idle 22,
  where v3.3's rules give 17 and 30. With the snapshot timer stopped on
  ParallelCluster, the node panels showed v3.3's values when the snapshot
  was 180 s old, the cost collector reported `SlurmSnapshotUnavailable`,
  and Total Nodes stayed 8. Every panel was back on the snapshot within
  46 s of the timer's restart.
- **Polling.** A trace of every program that the head or login node started
  counted, in 10 minutes:
  - with native metrics and on AWS PCS, `squeue`, `scontrol show nodes` and
    `sdiag` 10 times each, all from `slurm-snapshot`, 60 to 61 s apart, and
    no `sinfo`;
  - on the exporter path, `squeue` and `scontrol show nodes` 10 times each
    from the snapshot, and `squeue`, `sinfo` and `sdiag` 10 times each from
    the exporter. v3.3's stack ran `squeue` 48 times, `sinfo` 38, `sdiag`
    20 and `scontrol` 100, 90 of them the client-side
    `scontrol show hostnames`.

  The cost collector ran no Slurm command. `scontrol show nodes --json`
  sent REQUEST_NODE_INFO and REQUEST_PARTITION_INFO, as `sinfo -N` does.
  With native metrics and on AWS PCS, Prometheus scraped the four native
  endpoints every 60 s and `/metrics/jobs-users-accts` every 120 s.
- **No regressions.** On the three clusters, `slurm_jobs.prom` held the
  lines that v3.3's commands give, and the Compute Node List showed every
  job. The cost collector read the snapshot, ran no Slurm command, and
  found the expected users, accounts and idle nodes. On the exporter path,
  before and after the upgrade, every panel that the exporter feeds matched
  the CLI, and each panel query of the four dashboards returned data, or
  none, as on v3.3. A re-run of the installer left the env file, the units
  and `prometheus.yml` unchanged, and didn't restart the snapshot timer.
- **Security.** Prometheus and the Pushgateway listened on 127.0.0.1 only,
  and the upgrade opened no port. `snapshot.json` was 0600 root in a 0700
  directory, and the textfile directory stayed 0755 root. With native
  metrics and on AWS PCS, series pushed to the Pushgateway under
  `slurm_snapshot_*` names were dropped, and the recorded series kept
  their values.
- **Dashboards.** Cluster Summary, Slurm Detail, Compute Node List and
  Cluster Costs rendered in Grafana 13.3.2 on the three clusters without
  an error, and every panel query ran through Grafana without an error.
  With native metrics and on AWS PCS, 33 of Slurm Detail's 40 queries
  returned data, against 23 on AWS PCS in v3.2. The other 7 need Slurm
  accounting limits or licenses, which these clusters don't have.

The split rows of three Slurm Detail tables and the empty cells of the two
RPC tables, in Fixed, and the copies of v3.3's job-to-node collector that
an in-place upgrade leaves in the install tree, in D12, were found in this
validation.

Not validated live: ParallelCluster 3.14 and 3.15, Ubuntu and RHEL head
nodes, arm64, AWS PCS with Slurm 25.11 (its data_parser v0.0.44 ran on
ParallelCluster), Slurm accounting, memory-based scheduling (the AllocTRES
path of the memory columns is unit tested), large clusters (a unit test
covers 1,000 nodes and 7,000 jobs), switches between native metrics and the
exporter with the snapshot (the installer's choice is v3.2's, validated
then, and the env-file handling is unit tested), the stale-snapshot
fallback on AWS PCS, the 5-minute double count after an upgrade in the
Upgrade notes, and slurmrestd, which this release doesn't use (D2).

## v3.3 — 2026-11-29

Fixes two installer defects from the 2026-11-25 repo review and settles
three of its open decisions. Re-running the installer with
`RES_ENVIRONMENT_NAME` no longer gives Prometheus a duplicate scrape job.
Resolving `latest` no longer depends on the rate-limited GitHub REST API,
and there is no fallback to `main` any more: a failed lookup fails the
install with an error that names the URL. Prometheus data on head and login
nodes now has a size cap by default, so it can't fill the disk. An opt-in
setting keeps a failed install from failing a compute node's bootstrap, and
two new alert rules, which every head and login node now loads, flag
compute nodes whose kept install failed or that send no metrics. An opt-in
offline boot mode lets compute nodes on a custom AMI from `build-ami.sh`
start monitoring without contacting GitHub, a container registry or a
package repository. The README, docs/custom-ami.md and iam/README.md
describe all of it.

### Added

- **`post-install.sh --compute-failure=continue`** (the repo review's D5).
  With this option, a failed install on a compute node no longer fails the
  node's bootstrap: `post-install.sh` prints the failure and exits 0, and
  the node joins the cluster without monitoring, or with part of it. The
  failure stays visible in the error output of `post-install.sh` (the
  existing `monitoring install FAILED with exit <n>` banner and log tail,
  plus a `WARN: monitoring install failed …` line that names the failed
  component), in `/var/log/parallelcluster-monitoring-install.log` when the
  installer ran, in the journal (`journalctl -t aws-parallelcluster-monitoring`),
  and in monitoring. ParallelCluster keeps an `OnNodeConfigured` script's
  error output only when the script fails, so on ParallelCluster the WARN
  line of a kept failure is in the journal, not in the bootstrap output.
  `post-install.sh` records the failed component, such as `download`,
  `container-runtime` or `dcgm-exporter`, as
  `aws_parallelcluster_monitoring_install_failed{component="<component>"} 1`
  in `/var/lib/prometheus/node-exporter/monitoring_install.prom`, which
  node_exporter exports. While the node's node_exporter answers, the new
  `MonitoringInstallFailed` alert fires on that metric, for example on a
  GPU node whose dcgm-exporter didn't start. When node_exporter doesn't
  answer, the new `ComputeNodeNotMonitored` alert fires after 15 minutes
  instead. The next install on the node that succeeds deletes the file, and
  the alert resolves. Head and login nodes, nodes that couldn't be
  identified, and RES desktops, which `ComputeNodeNotMonitored` doesn't
  cover, still fail. The default, `--compute-failure=fail`, is unchanged:
  every failed install fails the bootstrap. On AWS PCS with a
  node lifecycle action whose error handling behavior is `TERMINATE`, the
  option keeps PCS from replacing a compute node whose install failed. On
  PCS, a failure before the installer identifies the node, such as a failed
  download, stays fatal. `post-install.sh` takes options anywhere in its
  arguments, as it took `--role` in v3.1. An argument that starts with `-`
  and isn't a known option now exits with status 2 and lists the valid
  ones; earlier releases took it for the version or the repository.
  `--role X` and `--role=X` work as in v3.1. An empty version argument
  still means `latest`, and a third positional argument is still ignored,
  now with a warning.
- **The `ComputeNodeNotMonitored` alert rule**
  (`prometheus/rules/monitoring-health.yml`). This is a behavior change for
  every install: Prometheus on every head and login node now loads it, on
  ParallelCluster through `rule_files` in `prometheus/prometheus.yml`, and on
  AWS PCS through the existing `rules/*.yml` glob. It fires, with
  `severity: warning`, for any running compute node whose node_exporter
  (port 9100) hasn't answered for 15 minutes: a failed install kept by the
  option, a queue or node group that doesn't run the installer, or a
  security group that blocks the port. No Alertmanager is configured, so it
  shows in Prometheus's Alerts page and in Grafana's alert rule list, and
  sends no notification.
- **The `MonitoringInstallFailed` alert rule**, in the same file, which
  every head and login node loads with `ComputeNodeNotMonitored`. It fires
  at once, with `severity: warning`, for every
  `aws_parallelcluster_monitoring_install_failed` series with the value 1,
  and its `component` label names the part of the install that failed.
  Only a failure kept by `--compute-failure=continue` writes that metric,
  and `installer/install.sh` deletes the file at the end of every install
  that succeeds, so the rule changes nothing for other installs.
- **A promtool test for both alerts,**
  `prometheus/tests/monitoring_health_test.yml` (`promtool test rules
  monitoring_health_test.yml`, from `prometheus/tests`).
- **`post-install.sh --offline`, an opt-in offline boot mode** (the repo
  review's D8), for ParallelCluster compute nodes on a custom AMI built with
  `parallelcluster-setup/build-ami.sh`. The node installs from the
  monitoring tree, Docker, Compose plugin and images in the AMI and, on GPU
  nodes, from the NVIDIA Container Toolkit in the AMI. It contacts no
  GitHub, container registry or package repository: `post-install.sh`
  downloads nothing, the installer runs no package manager, and Compose
  starts the containers with `--pull never`. On GPU nodes,
  `nvidia-ctk runtime configure` and the Docker restart still run, both
  locally. ParallelCluster accepts only `https://` and `s3://` script URLs,
  so an offline queue reads `post-install.sh` from an S3 bucket, through the
  queue's `Iam/S3Access`. The mode refuses, with a message that names the
  fix: an AMI without the bake marker, `latest` or a version other than the
  AMI's in `Args`, a head or login node, a node where Docker or Compose
  doesn't work, and a GPU node without the toolkit. A head node on the
  official AMI stops at the missing bake marker. A GPU AMI baked with
  `DCGM_EXPORTER_IMAGE` set can't boot offline: the boot can't pass the
  variable, so Compose asks for the default `dcgm-exporter` image, which
  the AMI lacks, and doesn't pull it. With `--compute-failure=continue`,
  these failures don't fail a compute node's bootstrap. Without
  `--offline`, nodes behave as before, and the compute node's
  `docker compose` command line is the same as in v3.0.
- **AMIs from `build-ami.sh` carry a bake marker,**
  `/opt/aws-parallelcluster-monitoring/.ami-bake`, with two lines:
  `MONITORING_REF=<tag>` and `MONITORING_REPO_SLUG=<owner/repo>`. The build
  component (`parallelcluster-setup/build-custom-ami-component.sh`) writes
  it as its last step, after the image pre-pull, so it exists only when the
  build installed everything, and logs `Wrote the bake marker …`. A
  `post-install.sh` run without `--offline` removes the marker before it
  extracts the tree it downloaded, so the marker never names a version that
  the node doesn't run.

### Changed

- **`latest` is read from the releases page** (the repo review's P1-11).
  `post-install.sh` and the AMI build component
  (`parallelcluster-setup/build-custom-ami-component.sh`) read the tag that
  `https://github.com/<repo>/releases/latest` redirects to, in up to 3
  attempts 5 s and 10 s apart. They no longer call the GitHub REST API,
  whose unauthenticated limit of 60 requests an hour per IP address a
  scale-out behind one NAT gateway can use up. When no attempt gives a
  release tag, the install, or the AMI build, fails with an error that names
  the URL, and nothing is downloaded. The code that was meant to fall back
  to `main` is gone. It never ran: under `set -o pipefail`, a failed API
  call ended the script first, with exit status 1 and no message. So with
  earlier releases, a node whose lookup was rate-limited (HTTP 403) failed
  its bootstrap without saying why.
- **Prometheus data has a size cap by default** on head and login nodes
  (the repo review's D4). Before, only the 15-day time limit applied, so a
  large or busy cluster could fill the disk that holds Docker's data, which
  is usually the root volume. The default cap is a quarter of that disk's
  size, computed at install: about 12 GiB on a 50 GiB root volume, and
  about 8 GiB on a 32 GiB one. That leaves the rest for the OS, the images,
  Slurm, logs and, on ParallelCluster, the `/home` that the head node
  exports. Set another cap with `post-install.sh
  --prometheus-retention-size=SIZE` (for example `20GB`), or with
  `PROMETHEUS_RETENTION_SIZE=SIZE` on an `installer/install.sh` re-run. The
  installer saves a value that you set in
  `/etc/aws-parallelcluster-monitoring/prometheus.env` and reuses it on
  later runs; delete the file to go back to the default. An invalid value
  stops the install: `post-install.sh` checks the option and the variable
  on every node before it downloads anything, and exits with status 2, and
  an `installer/install.sh` run stops before it changes `prometheus.yml` or
  restarts Prometheus. The cap and the time limit are now set in
  `prometheus.yml` (`storage.tsdb.retention`), where Prometheus 3.16
  expects them. The time limit is unchanged at 15 days.
  How much history is kept: 15 days, unless the data reaches the cap
  first. The cap counts the newest 2 to 3 hours, which Prometheus keeps in
  its write-ahead log at about 7.4 bytes per sample and never deletes to
  meet the cap; older data takes about 1.6 bytes per sample (both measured
  on ParallelCluster 3.16.3, see Validation). So the newest 3 hours take
  about samples per second × 7.4 × 10,800 bytes, and the rest of the cap
  keeps about rest ÷ (samples per second × 1.6 × 86,400) days. Compute
  nodes make most of the samples: Prometheus scrapes each one every 5
  seconds (the `ec2_instances` job). Measured on Amazon Linux 2023, a
  c5.large compute node gives about 146 samples per second (732 series), a
  g4dn.xlarge GPU node about 173 (864 series), and the head node and
  Prometheus itself about 400. node_exporter adds about 20 series per
  vCPU, so a node with 96 vCPUs gives about 520 samples per second (about
  2,600 series). For example, 100 c5.large compute nodes give about 15,000
  samples per second: the 12 GiB default then keeps about 5.7 days, and
  the 8 GiB default about 3.5 days. 10 such nodes give about 1,900 samples
  per second and keep 15 days with either default. The default cap holds
  less than the 24 hours that the Cluster Costs projection and the Cluster
  Summary idle panels read from about 410 c5.large compute nodes with the
  12 GiB default, and about 260 with the 8 GiB default, or from about 115
  and 70 nodes with 96 vCPUs. Give those clusters a bigger root volume on
  the head or login node, which raises the default cap, or a larger cap
  that the volume can hold.

### Fixed

- **Re-running the installer with `RES_ENVIRONMENT_NAME` keeps one RES
  scrape job** (P1-7). On ParallelCluster, `installer/install.sh` edits
  `prometheus.yml` in place, and it appended the `res_instances` job on
  every run with the variable. From the second such run on, Prometheus
  refused the configuration (`found multiple scrape configs with job name
  "res_instances"`) and didn't start. `prometheus/prometheus-res.yml` now
  starts with a `# BEGIN res_instances` line and ends with
  `# END res_instances`, and the installer deletes that block before it
  appends it again. Any number of runs leaves one job, for the last name
  given. A run without the variable keeps the job on ParallelCluster, as
  before. On AWS PCS, every run starts from `prometheus/prometheus-pcs.yml`,
  as before, so a run without the variable drops the job there.

### Documentation

- README: what `latest` means, and how to pin a version in both the Script
  URL and `Args` (on AWS PCS, in the node lifecycle action's script location
  and arguments, or in the user data's URL and argument). The RES
  section says that each re-run replaces the job and which runs need the
  variable again, and that RES desktops must always pass
  `RES_ENVIRONMENT_NAME`, because the launch templates that RES creates
  don't enable instance metadata tags.
- `parallelcluster-setup/pcluster.yaml` and docs/custom-ami.md describe the
  new `latest` lookup.
- README: a new "Installer options" section, which also lists v3.1's
  `--role`, with "Failed installs on compute nodes": the default,
  `--compute-failure=continue` on ParallelCluster and on AWS PCS with node
  lifecycle actions and with user data, where a failure shows (including
  the failure metric, its components and the two alerts; on ParallelCluster,
  `/var/log/parallelcluster/bootstrap_error_msg` and its CloudWatch log
  stream for a failed script, and the journal for a kept failure, whose
  error output ParallelCluster doesn't keep), and why head
  and login nodes stay fatal. `parallelcluster-setup/pcluster.yaml` lists
  the option. Both say that releases before v3.3 don't take the new
  options, so a pinned version must be v3.3 or later.
- README: "Prometheus disk use", under "Installer options": the default cap
  and why, how to set it at creation and on a running node, how to reset
  it, how to size it with the series, samples per second and bytes per
  sample measured on ParallelCluster 3.16.3, and where to see the cap in
  effect: `storageRetention`, because an `install.sh` re-run doesn't write
  the install log. `parallelcluster-setup/pcluster.yaml` lists the option.
- docs/custom-ami.md: a new "Offline boot mode" section: the requirements,
  why and how offline queues get `post-install.sh` from S3, the queue
  configuration with `Iam/S3Access`, that only administrators should be
  able to write the script's S3 prefix, what still runs at boot, each failure
  and its message (for a head node, both the official AMI's and a baked
  AMI's), that offline GPU AMIs need the default `dcgm-exporter` image,
  `--compute-failure=continue`, why head and login nodes stay on the
  default mode, and upgrades. The boot-impact table, the
  benefits and Step 5 now say what the default mode still contacts, and
  that the offline mode contacts no GitHub, container registry or package
  repository.
- README: `--offline` in "Installer options", a new "Offline boot from a
  custom AMI", and the queues' `Iam/S3Access` in "Keep the monitoring policy
  off the queues". iam/README.md: the optional S3 statement is for the
  HeadNode's `post-install.sh`, and a new "Compute queues in the offline
  boot mode", which Option 1 points to, says that those queues read the
  script through `Iam/S3Access`, not through the monitoring policy.
  `parallelcluster-setup/pcluster.yaml` lists the option.

### Upgrade notes

- If the Prometheus data on a head or login node is already larger than
  the new default cap, Prometheus deletes the oldest blocks above the cap
  when it restarts during the upgrade. To keep more, pass
  `--prometheus-retention-size=SIZE` on the `post-install.sh` run that
  upgrades the node, or set `PROMETHEUS_RETENTION_SIZE=SIZE` for that run.
  The installer of earlier releases ignores the setting, so setting it
  before the upgrade has no effect. Later runs reuse the value. A value
  that isn't valid stops that run before the download, and the node keeps
  the release it runs.
- To use the offline boot mode, rebuild your custom AMIs with
  `build-ami.sh` (or the build component) of this release or later, and
  upload the `post-install.sh` of the release that the AMI holds to S3.
  AMIs built by earlier releases have no bake marker, and `--offline`
  refuses them. Custom AMIs used without `--offline` keep working as before.

### Validation

This release was validated live on 2026-11-29 in us-east-1, on
ParallelCluster 3.16.3 with Slurm 25.11.8 and Amazon Linux 2023: two
clusters with a c5.xlarge head node on the official AMI, static c5.large
compute nodes in three queues and a dynamic one, and a c5.large and a
g4dn.xlarge (Tesla T4) compute node on custom AMIs built with
`build-ami.sh`. AWS PCS was covered by the local test harness only. Every
check passed:

- **RES re-run.** Four runs on a head node, with `RES_ENVIRONMENT_NAME`
  set to one name, then to another, then unset, then on a `post-install.sh`
  re-run, each left one `res_instances` job for the last name given.
  promtool accepted the configuration, and Prometheus restarted ready
  every time.
- **`latest`.** With api.github.com unreachable, a compute node resolved
  `latest` to v3.2 through the releases page and installed the v3.2
  tarball, with no branch download. With github.com unreachable too, the
  install failed after 3 attempts with the error that names the URL, and
  downloaded nothing. v3.2's `post-install.sh`, with only the API
  unreachable, exited 1 with no message, as Changed describes.
- **Size cap.** On the 50 GiB root volume, the default was 12780MB, and
  Prometheus reported `15d or 12GiB492MiB`. A value set with the variable
  or the option was saved, kept by `install.sh` re-runs and by a
  `post-install.sh` re-run, and replaced by a new one; deleting
  `prometheus.env` restored the default. `20G` was refused by
  `post-install.sh`, with exit status 2 and nothing downloaded or changed,
  and by `install.sh`, before it changed `prometheus.yml` or restarted
  Prometheus. With 107 MB of backfilled blocks and a 64MB cap, Prometheus
  deleted the oldest blocks until the rest, 34 MB, fit. The series,
  samples per second and bytes per sample in Changed were measured on
  these clusters.
- **Failed install, default.** A dynamic node whose image pulls were
  blocked failed its `OnNodeConfigured` script, with the banner in
  ParallelCluster's `bootstrap_error_msg`. ParallelCluster terminated it
  and launched a replacement, which failed the same way, and the fleet
  stayed RUNNING.
- **Failed install, kept.** With `--compute-failure=continue`, a node whose
  image pulls were blocked joined the cluster and ran jobs, and
  `ComputeNodeNotMonitored` fired for it, and only for it, in Prometheus
  and in Grafana's alert rule list. On a healthy node, a failed download
  kept by the option raised `MonitoringInstallFailed` with
  `component="download"` within seconds, and the next install that
  succeeded cleared it. Without the option, and on the head node with it,
  the failure stayed fatal, and the head node's containers were untouched.
- **Offline boot.** With GitHub, the container registries and the package
  repositories unreachable, a CPU and a GPU node on the custom AMIs booted
  with `--offline` and `post-install.sh` from S3. The install downloaded
  nothing, ran no package manager and pulled no image, and both nodes'
  exporters, dcgm-exporter on the NVIDIA runtime, were up on the head
  node. Every connection that left the VPC went to an AWS address in the
  Region. `latest`, another version, and a head node without the bake
  marker were refused with their messages.
- **Default behavior.** Without the new options, head nodes, stock compute
  nodes and custom-AMI compute nodes installed as before: the same images
  and compute `docker compose` command, every target up, the cost rule
  loaded, and no alert for a healthy node.

## v3.2 — 2026-11-27

Uses Slurm's native metrics on ParallelCluster head nodes whose slurmctld
serves them, as AWS PCS already does, and keeps the Slurm exporter
(rivosinc/prometheus-slurm-exporter) on every other ParallelCluster head
node. With native metrics, the job panels show data instead of 0, and the
head node no longer runs the exporter, which a maintainer has proposed to
retire. Some panels that the exporter feeds have no data with native
metrics, and they say so. The shared compatibility rules also place
powered-down and draining nodes as `sinfo` does, on AWS PCS too.
[docs/slurm-metrics.md](docs/slurm-metrics.md) describes both sources.

### Added

- **Native Slurm metrics on ParallelCluster.** On every run on a
  ParallelCluster head node, the installer requests
  `http://127.0.0.1:6820/metrics/jobs`; 6820 is the first port of
  ParallelCluster's `SlurmctldPort` range. slurmctld answers with HTTP 200
  and the `slurm_jobs` series on ParallelCluster 3.15 and later when
  `Scheduling/SlurmSettings/CustomSlurmSettings` sets
  `MetricsType: metrics/openmetrics`. The installer then:
  - has Prometheus scrape the five native endpoints on `localhost:6820`
    (`/metrics/nodes`, `jobs`, `partitions`, `scheduler` and
    `jobs-users-accts`), with the scrape jobs that PCS uses;
  - stops and disables `slurm_exporter.service`, and deletes its unit and
    `/usr/bin/prometheus-slurm-exporter`, if they exist.

  In every other case it installs the Slurm exporter, as before. Each run
  prints the source and the reason, for example
  `Slurm metrics source: native (slurmctld serves them on 127.0.0.1:6820)`
  or `Slurm metrics source: exporter (HTTP 200 without the slurm_jobs
  series: MetricsType is not metrics/openmetrics)`, and the install log
  keeps the line of the last `post-install.sh` run.
- `prometheus/scrape-slurm-native.yml` and
  `prometheus/scrape-slurm-exporter.yml`, the Slurm scrape jobs of each
  source.
- Tests: promtool tests for the compatibility rules and the node panels'
  queries (`prometheus/tests/slurm_compat_test.yml`), and unit tests for the
  scrape block, the installer's rewrite of it and the dashboard notes
  (`cost/tests/test_slurm_metrics.py`).

### Changed

- **The compatibility rules place powered-down and draining nodes as
  `sinfo` does**, on AWS PCS too. `prometheus/rules/pcs-compat.yml` records
  a powered-down node as `idle~` and a draining node (drain flag, jobs still
  running) as `drng`, from Slurm's per-partition
  `slurm_partition_nodes_powered_down` and
  `slurm_partition_nodes_draining`, and the CPUs of powered-down nodes as
  `slurm_cpus_per_state{state="idle~"}`. The dashboards' queries already
  read these states, so with native metrics, on both platforms:
  - Nodes Idle is unchanged, because it counts `idle~` as idle;
  - Idle node-hours and Idle CPU-hours (last 24h) leave powered-down nodes
    out, so on PCS they read lower where node groups have powered-down
    nodes;
  - a draining node counts under Nodes Down/Drain, not Nodes Allocated, on
    Cluster Summary, and under Nodes Down/Drain, not Nodes Busy, in the
    Slurm Detail Partitions table. Node States draws it as Drain.

  The file keeps its name. ParallelCluster's `prometheus.yml` now loads it
  too. With the Slurm exporter, whose series have other names, the rules
  record nothing.
- **The Slurm panels say what each source can't feed.** On Slurm Detail,
  Pending Jobs by Reason and Top Pending Reasons (now) show "No pending
  jobs, or native Slurm metrics, which have no pending reasons" instead of
  "No data" when they are empty, and Top RPC Message Types (avg time) and
  Top Users by RPC Count show "No data: native Slurm metrics have no RPC
  statistics". When these panels have data, their empty cells stay empty.
  The descriptions of these four panels, of the nine job panels, of
  Controller Threads, and of the Partitions, Top Users, Top Accounts and
  Account Quota Utilization tables say which source feeds them or their
  empty column. No query changed.
- **Slurm Detail "Failed (since boot)" is now "Failed (recent)".** With
  native metrics, as on PCS, it counts the failed jobs that slurmctld still
  holds, for `MinJobAge` after they end (300 s by default). With the Slurm
  exporter it reads 0.
- **ParallelCluster's `prometheus.yml` marks its Slurm scrape jobs** with
  the lines `  # BEGIN slurm_metrics` and `  # END slurm_metrics`, and the
  installer replaces the lines between them on every run. A `prometheus.yml`
  without both lines, such as one you maintain yourself, keeps its Slurm
  jobs: the installer logs a warning and uses the Slurm exporter.
- The landing page's subtitle reads "Grafana + Prometheus + Slurm metrics".

### Fixed

- **ParallelCluster: the job counts read 0** (a v2.12 known issue), on
  clusters with native metrics. Cluster Summary **Jobs Running**, **Jobs
  Pending**, **Jobs Completed**, **Jobs Failed** and **Jobs Over Time**, and
  Slurm Detail **Total Pending Now**, **Total Running Now**, **Failed
  (recent)** and **Suspended** read Slurm's `slurm_jobs_*` series, which the
  Slurm exporter doesn't export. With the exporter they still read 0 (see
  Known issues).
- **AWS PCS: Idle node-hours and Idle CPU-hours (last 24h) counted
  powered-down nodes** (a v2.12 known issue). They leave them out now, as
  they already did on ParallelCluster with the Slurm exporter.
- **AWS PCS: a draining node counted under Nodes Allocated, and under Nodes
  Busy in the Slurm Detail Partitions table** (part of a v2.12 known issue).
  It counts under Nodes Down/Drain now, as `sinfo` shows it. CPUs Idle still
  counts the free CPUs of drained, draining and down nodes (see Known
  issues).

### Design decisions

- **How the installer chooses the source.** It requests `/metrics/jobs` on
  port 6820 and uses native metrics only when the response is HTTP 200 with
  the `slurm_jobs` series. In every other case it uses the Slurm exporter.
  Without an HTTP response, it tries 6 times, 5 s apart, in case slurmctld
  is restarting. Where slurmctld gives no HTTP response, as on
  ParallelCluster 3.14, this adds 25 to 55 s to each install on the head
  node. Reasons:
  - The request tests what Prometheus will scrape, so every case found in
    testing falls back correctly, with no version check and no
    configuration parsing: an empty 200 without `MetricsType`, 401 with
    `PrivateData`, and no response with Slurm 24.11, `disable_http`, a
    missing http-parser library or another `SlurmctldPort`.
  - Reading `MetricsType` from `scontrol show config` would choose native
    metrics when `PrivateData` or `disable_http` makes the endpoints
    unusable.
  - A ParallelCluster version check would get Amazon Linux 2023 on 3.15
    wrong, because that case depends on the cookbook's http-parser fix, not
    on the Slurm version.
  - An installer option would add a second switch next to `MetricsType`, and
    could select native metrics where they don't work.
- **Existing clusters don't switch on their own.** A head node switches at
  its next installer run (a re-run or an upgrade), not when `MetricsType`
  changes. An upgrade is an installer run, so a cluster that already sets
  `MetricsType` switches at the upgrade (see Upgrade notes). Reasons:
  - `pcluster update-cluster` doesn't re-run `OnNodeConfigured`: in
    testing, it restarted slurmctld, and the installer didn't run.
  - Switching on its own would need a periodic re-probe, which is a new
    timer that stops services and rewrites Prometheus's configuration in
    the background, or an `OnNodeUpdated` action, which re-runs the whole
    installer at every cluster update and needs a cluster-config change of
    its own. Either one would change the metric names under custom
    dashboards and alerts without the operator asking.
  - One rule for creation, re-runs and upgrades, "native metrics whenever
    slurmctld serves them", is predictable.
  - A re-run takes about a minute, and it's how every other monitoring
    setting is applied today (Cognito, RES, the Docker network).
- **Native metrics only, where slurmctld serves them.** The Slurm exporter
  doesn't run next to them to fill the panels they can't feed. Reasons:
  - it removes the exporter, which a maintainer has proposed to retire,
    wherever native metrics work, and it is the simplest option;
  - the panels without data are the ones that are empty on AWS PCS today;
  - keeping the exporter for the missing series would keep every cluster
    dependent on it.

  Filling those panels from `squeue`, `sinfo` and `sdiag` in this project's
  own collector would be a separate feature.

### Upgrade notes

- **A cluster that already sets `MetricsType` switches to native metrics at
  the upgrade, and these panels lose their data:** Slurm Detail **Pending
  Jobs by Reason**, **Top Pending Reasons (now)**, **Top RPC Message Types
  (avg time)** and **Top Users by RPC Count**, the **CPU Load** column of
  **Partitions**, and the memory columns of **Top Users**, **Top Accounts**
  and **Account Quota Utilization**. The nine job panels show data instead
  of 0.
- With native metrics, the installer stops, disables and deletes
  `slurm_exporter.service` and `/usr/bin/prometheus-slurm-exporter`, and the
  series of the scrape job `slurm_exporter` stop. Custom dashboards and
  alerts on the exporter's metric names must move to the native names;
  [docs/slurm-metrics.md](docs/slurm-metrics.md#metric-names) maps each one.
- To keep the Slurm exporter, remove `MetricsType` from the cluster config
  and run `pcluster update-cluster` before you upgrade.
- To switch either way later, change `MetricsType` with
  `pcluster update-cluster`, then re-run the installer on the head node
  (`sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh`).
  Until the re-run, a head node that scrapes native metrics reads 0 on its
  Slurm panels once `MetricsType` is gone. The re-run prints the source it
  chooses but doesn't write the install log, so check the switch with
  `systemctl` or Prometheus's targets
  ([docs/slurm-metrics.md](docs/slurm-metrics.md#check-which-source-a-head-node-uses)).
- **For 5 minutes after the switch to native metrics, the Slurm panels show
  both sources.** Prometheus restarts without the `slurm_exporter` job and
  keeps returning that job's last samples for its 5-minute lookback. Total
  Nodes and the other node and CPU counts read double, and the panels that
  native metrics can't feed show the exporter's last values. Seen at every
  switch in the validation, on Amazon Linux 2023 and Ubuntu 24.04; the
  panels were correct once the 5 minutes had passed.
- Never set `MetricsType` on ParallelCluster 3.14: its Slurm 24.11 rejects
  the key, and slurmctld doesn't start.
- Clusters without `MetricsType` keep the Slurm exporter and every panel
  they have today.

### Known issues

- **ParallelCluster with the Slurm exporter: the job counts still read 0**,
  as in earlier releases. Native metrics fix them.
- **Native metrics, on ParallelCluster and AWS PCS:**
  - the CPUs of suspended jobs count as allocated in Top users (CPUs
    allocated), Top Users, Top Accounts and Account Quota Utilization;
  - Controller Threads reads 0 on an idle controller, where it reads 1 with
    the Slurm exporter, whose own sdiag request counts as a thread;
  - Jobs Completed, Jobs Failed and Failed (recent) count only the jobs that
    ended in the last `MinJobAge`, 300 s by default;
  - a job whose nodes are still starting, which `squeue` shows as
    CONFIGURING, counts as running in Jobs Running, Total Running Now, Jobs
    Over Time, Top Users and Top Accounts;
  - without Slurm accounting, Top Accounts shows an empty account, where the
    Slurm exporter shows `(null)`;
  - the default partition's name has no `*` in Top partitions (CPUs
    allocated) and the Partitions table, where the exporter shows `cpu*`.
- **Native metrics: the node states stay approximate in some cases**,
  because Slurm counts nodes per partition and per state flag, not per node
  (the comments of `prometheus/rules/pcs-compat.yml` give the details):
  - a drained node that is also down, in a partition with idle nodes, makes
    Nodes Idle read one low and Nodes Down/Drain one high (a v2.12 known
    issue);
  - a powered-down node that is also down or drained (`down~`, `drain~`), in
    a partition with powered-up idle nodes, moves one idle node to `idle~`,
    so Idle node-hours (last 24h) counts one idle node too few;
  - draining nodes are taken out of `mix` before `alloc`, so Node States can
    split the busy nodes differently from `sinfo`; Nodes Allocated is exact;
  - the CPUs of powered-down nodes, which Idle CPU-hours (last 24h) leaves
    out, are estimated from each partition's CPUs per node, which is exact
    when all nodes of a partition have the same CPU count;
  - CPUs Idle also counts the free CPUs of drained, draining and down nodes,
    which `sinfo` counts as other (a v2.12 known issue).

### Documentation

- New [docs/slurm-metrics.md](docs/slurm-metrics.md): the two sources, the
  requirements, how to enable native metrics at creation and on a running
  cluster, how the installer chooses, how to check and switch back, the
  metric names, labels and panels that change, security and cost.
- README: the Features bullet, a "Native Slurm metrics (ParallelCluster
  3.15 and later)" section after the ParallelCluster quickstart, the
  Supported platforms row, the architecture diagram, the Components row, a
  Security bullet on the unauthenticated endpoints, and the Documentation
  link.
- `parallelcluster-setup/pcluster.yaml` carries the `MetricsType` setting,
  commented out, with the 3.15 requirement and the 3.14 warning.

### Validation

This release was validated live on 2026-11-27 in us-east-1, on:
- ParallelCluster 3.16.3 with Slurm 25.11.8: an Amazon Linux 2023 and an
  Ubuntu 24.04 cluster that ran v3.0 with `MetricsType` set, upgraded in
  place, with static and dynamic c6i.large nodes in two queues; and a new
  Amazon Linux 2023 cluster created from `parallelcluster-setup/pcluster.yaml`
  with its `SlurmSettings` block uncommented;
- AWS PCS, size SMALL, with Slurm 26.05.5: a login node group and a CPU node
  group of 1 to 3 c6i.large nodes on the Amazon Linux 2023 sample AMI, with
  launch templates and the README's user data.

Every check passed:
- **Upgrade to native metrics.** On both operating systems, the installer
  chose native metrics and removed the exporter's unit and binary, and
  nothing listened on port 9092 any more. The marked block held the five
  native scrape jobs, promtool accepted the configuration, the five targets
  were up, the 29 compatibility rules were healthy and `cluster_cost` was
  loaded. On the new cluster, the installer chose native metrics at
  creation and never installed the exporter.
- **Values.** Under a workload with running, suspended, held, begin-time,
  completed, failed and cancelled jobs, and dynamic nodes powering up, the
  nine job panels matched `squeue`, and the node, CPU and Partitions panels
  matched `sinfo`, also with a draining node and a drained powered-down
  node. Every difference was one of the known issues above.
- **Switching both ways** (Ubuntu). After `pcluster update-cluster` removed
  `MetricsType`, slurmctld answered with empty bodies, the targets stayed up
  without samples, and Total Nodes read 0 until the installer re-ran. The
  re-run chose the Slurm exporter and reinstalled it with its checksum
  check, and the panels showed what v3.0 shows: pending reasons, RPC
  statistics, CPU load and memory, and 0 on the job panels. A second re-run
  left `prometheus.yml` unchanged, byte for byte. With `MetricsType` set
  again, the head node kept the exporter, with no double count, until a
  re-run switched it to native metrics. Running and suspended jobs kept
  running through that update.
- **Dashboards.** Cluster Summary and Slurm Detail rendered in Grafana
  13.3.2 without an error, on both paths and on AWS PCS, and every panel
  query ran through Grafana without an error. With native metrics, the four
  notes showed in place of "No data", and Grafana served the new panel
  descriptions.
- **AWS PCS.** The installs succeeded on the login and compute nodes, and
  the 29 rules were healthy. The job panels matched `squeue`. Nodes Idle
  counted the two powered-down nodes, and Idle node-hours (last 24h) left
  them out: its sum read 1 node, where v3.1's rules give 3. A draining node
  counted under Nodes Down/Drain, where v3.1's rules count it under Nodes
  Allocated. The 18 other rules returned the same series as v3.1's, and no
  dashboard query changed.
- **On top of v3.1.1.** After the rebase onto v3.1.1, an in-place upgrade
  of the Amazon Linux 2023 head node kept native metrics, with the five
  native targets up and the 29 rules healthy. Grafana ran with v3.1.1's root
  URL from `cognito.env`, and its local admin login worked through nginx.
  Cluster Summary and Slurm Detail rendered without an error, and their job,
  node and CPU panels matched `squeue` and `sinfo`.

The 5-minute double count after a switch to native metrics, in the Upgrade
notes above, was found in this validation.

Not validated live: ParallelCluster 3.14 and 3.15, RHEL 9 and Ubuntu 22.04
with the monitoring stack, arm64, and Slurm accounting. `PrivateData` and
`CommunicationParameters=disable_http` were tested on slurmctld, and the
installer's choice against a local test server, not with the installer on a
cluster.

## v3.1.1 — 2026-11-27

Makes Cognito SSO for Grafana work as documented (the repo review's P1-8),
on ParallelCluster and AWS PCS, through SSM port forwarding and through the
ALB of `docs/public-access.md`, also after a reboot. Clusters without
Cognito keep the local admin login as before, but their Grafana root URL
changes (see Changed).

### Fixed

- **Cognito sign-in couldn't complete, because Grafana's callback URL was
  wrong.** Grafana builds the OAuth `redirect_uri` from its root URL, which
  `compose/head.yml` set to `http://localhost/grafana/`. So Grafana asked
  Cognito to return users to `http://localhost/grafana/login/generic_oauth`,
  which is not where users reach Grafana and which the documented setup
  didn't register. The root URL now defaults to
  `https://localhost:8443/grafana/`, the README's SSM port forwarding URL,
  and the new optional `root_url` key of the Cognito parameter sets another
  URL, such as an ALB's.
- **`cognito/setup-grafana-client.sh` failed for every host but
  localhost, and hid why.** It registered an `http://` callback URL next to
  the `https://` one, and Cognito accepts `http://` only for localhost. The
  error went to `/dev/null`. The script now registers only
  `https://<host>/grafana/login/generic_oauth` and the sign-out URL
  `https://<host>/grafana/`, prints Cognito's errors and exits non-zero,
  checks that the user pool has a domain before it creates the client, and
  prints the root URL to store.
- **Managed login: the sign-in pages weren't available to the app
  client.** Cognito gives no branding style to app clients created through
  the API, and serves managed login pages, the console's default for new
  user pools, only to clients that have one. When the pool's domain uses
  managed login, the setup script now creates a style with Cognito's
  defaults, and deletes the client if that fails.
- **SSO broke when the head or login node rebooted.** The client secret
  file is on tmpfs, and only the installer wrote it. After a reboot, Docker
  started Grafana with an empty client secret, and sign-in failed until
  someone re-ran the installer. The new `grafana-cognito-refresh.service`
  writes the file again at every boot and restarts Grafana, which Docker
  starts before the file is back.
- **Custom domains.** The installer built the Cognito endpoints as
  `https://<domain>.auth.<region>.amazoncognito.com` for every `domain`,
  also for the custom domain that the setup script printed, such as
  `auth.example.com`. A `domain` with a dot is now used as the host name as
  it is. A prefix still gets `.auth.<region>.amazoncognito.com`.
- **Sign-out failed at Cognito.** Grafana sent users to Cognito's
  `/logout` with `client_id` only, and Cognito requires a `logout_uri` or a
  `redirect_uri`. Grafana now passes the root URL as `logout_uri`, which
  the setup script registers as the sign-out URL.
- **The installer hid errors in the Cognito parameter.** It took any
  failure to read it, such as `AccessDeniedException`, for "no Cognito
  config". An invalid JSON value stopped the install with a bare `jq`
  error, and a missing key wrote `null` into Grafana's settings. Now only a
  missing parameter means no Cognito. Other read errors and invalid values
  print an `ERROR` line that names the parameter, and a warning, and the
  install goes on with the local admin login only.
- **AWS PCS: the install log's command for the admin password named the
  ParallelCluster path.** It now names
  `/pcs/<cluster-id>/grafana/admin-password` on PCS.

### Changed

- **Grafana's root URL is `https://localhost:8443/grafana/` by default**,
  instead of `http://localhost/grafana/`, also without Cognito. It comes
  from `/run/grafana-secrets/cognito.env` instead of `compose/head.yml`,
  where a value would override the file's. Grafana builds the OAuth
  callback URL and the absolute links it makes, such as shortened URLs,
  from the root URL, and sign-out returns to it. The local admin login
  works at any URL, as before.
- **Cognito sign-in works at the root URL only.** Grafana has one root
  URL, so a node serves Cognito sign-in through SSM port forwarding or
  through an ALB, not both. The local admin login works on both.
- **The installer restarts Grafana when the client secret changes.** The
  image's entrypoint reads the secret only when the container starts, so a
  new secret used to need `sudo docker restart grafana` after the
  installer. The v2.11 rotation steps still work, and their restart is no
  longer needed.
- **`cognito.env` always sets `GF_SERVER_ROOT_URL`**, and the secret file
  is deleted when Cognito isn't configured.
- **`setup-grafana-client.sh` output:** `COGNITO_DOMAIN` is the full host
  name of the user pool domain, a new `GRAFANA_ROOT_URL` line gives the
  root URL, and progress messages go to stderr, so that stdout can be
  `eval`ed.
- **New files on head and login nodes:**
  - `/usr/local/bin/refresh-grafana-cognito.sh`, which reads the parameter
    and writes `cognito.env` and the secret file, for the installer and for
    the service;
  - `/etc/systemd/system/grafana-cognito-refresh.service`, enabled, which
    runs it at every boot;
  - `/etc/aws-parallelcluster-monitoring/grafana-cognito.env`, the
    parameter's name and region for the service.

### Documentation

- `cognito/README.md` is rewritten: how the URL that users open, the root
  URL and the registered callback URL must match; a table of the access
  paths; the parameter's name on each platform; every key of its value;
  managed login and custom domains; the boot service; troubleshooting; and
  the secret file's real owner, `472:472`, not `root:nobody`.
- README: the Cognito section uses each platform's parameter name, stores
  `root_url`, and drops the manual Grafana restart.
- `docs/public-access.md`: step 6 sets `root_url` for Cognito through the
  ALB. It used to edit `compose/head.yml`, which the next install undid,
  and named an SSM setting that didn't exist.
- `iam/README.md`: the boot service also reads the Cognito parameter.

### Upgrade notes
For clusters that use Cognito SSO:
1. **Set `root_url` if users don't open Grafana at
   `https://localhost:8443/grafana/`.** Grafana now builds its callback URL
   from the root URL, so add `root_url` to the Cognito parameter before you
   upgrade: for example `https://grafana.example.com/grafana/` when Grafana
   is reached through a public host name (the ALB of
   `docs/public-access.md`), or `https://localhost:<port>/grafana/` for
   another local port. Use the host name that users type, not the ALB's
   DNS name.
2. **Update the app client's URLs.** The app client must list
   `<root URL>login/generic_oauth` as a callback URL and the root URL,
   with its final `/`, as a sign-out URL, both `https://`. Clients created
   by earlier releases' setup script don't: that script could only create
   clients for localhost, with `http://` and `https://localhost/grafana/...`
   callback URLs (no port) and the sign-out URL `https://<host>/grafana`
   without the final `/`, and on a managed login domain without a style.
   The simplest fix is a new client: run this release's
   `cognito/setup-grafana-client.sh` for the host that users open, store
   the client ID, secret and printed `GRAFANA_ROOT_URL` in the parameter,
   and delete the old client after the upgrade. A client created by hand
   can be kept if you replace any `http://` callback URL with the
   `https://` one above, and add the sign-out URL.
3. **Upgrade the node.** Run this release's `post-install.sh` on the head
   or login node, as the v2.12 upgrade notes show, with this release's
   tag, or replace the node. `installer/install.sh` alone re-runs the
   installed release. The installer recreates Grafana with the new root
   URL and enables `grafana-cognito-refresh.service`.
Without Cognito, nothing needs to be done. The local admin login works at
any URL.
### Validation

This release was validated live on 2026-11-27 in us-east-1, with Grafana
13.3.2 and real Cognito user pools, on ParallelCluster 3.16.3 (Amazon Linux
2023, Slurm 25.11.8) and on AWS PCS (Slurm 25.11.8, a login node group on
the Amazon Linux 2023 sample AMI). Each platform read its own parameter,
`/parallelcluster/<cluster-name>/grafana/cognito` or
`/pcs/<cluster-id>/grafana/cognito`. Headless Chrome signed in through
Cognito's managed login pages on both platforms, with the parameter's
`domain` as the full host name and as the prefix only:

- through SSM port forwarding, at the default root URL
  `https://localhost:8443/grafana/`;
- through an ALB set up as in `docs/public-access.md`, with `root_url` set
  to the ALB's URL.

It also signed in at `https://localhost:9443/grafana/`, set with
`root_url`, on PCS, and through the classic hosted UI on ParallelCluster.
Each sign-in reached Grafana as a Viewer, and sign-out ended the Cognito
session. These checks passed too:

- **Reboots.** After an EC2 reboot of the ParallelCluster head node, once
  with each root URL, and a `scontrol reboot` of the PCS login node,
  `grafana-cognito-refresh.service` wrote the secret again and restarted
  Grafana. Sign-in worked without an installer re-run.
- **Setup script.** Cognito accepted the app client, its callback and
  sign-out URLs, and the managed login style. For a pool without a domain,
  an unknown pool, a denied `CreateUserPoolClient` and a denied
  `CreateManagedLoginBranding`, the script printed Cognito's error and
  exited non-zero. After the denied style, it deleted the client it had
  created. v3.0's script, run for a host other than localhost, printed only
  `could not create user pool client`. The error it hid was Cognito's
  `cannot use the HTTP protocol`.
- **Installer.** A missing parameter, an invalid value and a denied
  `ssm:GetParameter` each printed the message the docs quote, and Grafana
  then offered only the local admin login. The v2.11 secret rotation steps
  worked without their manual Grafana restart. On v3.0, Grafana sent
  `redirect_uri=http://localhost/grafana/login/generic_oauth`, which Cognito
  rejected. After an upgrade to this release, sign-in worked.
- **Local admin login** worked through SSM port forwarding and through the
  ALB at either root URL, and with Cognito off or misconfigured.
- **`allowed_domains`**, with domains separated by a comma and a space, let
  in only users with an email in those domains.
- **AWS PCS standard configuration (v3.1).** After the rebase onto v3.1,
  the checks ran again on a PCS login node group without a launch template,
  with the README's login node lifecycle action, on the Amazon Linux 2023
  sample AMI. The node had no instance tags in IMDS. The installer took the
  cluster from the lifecycle action and read
  `/pcs/<cluster-id>/grafana/cognito`. Sign-in through SSM port forwarding
  and the local admin login worked, also after a `scontrol reboot`, when
  the lifecycle action didn't run again and the boot service restored the
  secret. A re-run of `installer/install.sh` used the saved identity and
  applied a new `allowed_domains`. The launch-template login node and the
  ParallelCluster head node passed the earlier checks again on the rebased
  code.
- **The client secret** appeared in none of the install log, the journal,
  `/var/log`, `docker inspect` and `docker exec grafana env`. Only the
  Grafana server and CloudWatch plugin processes hold it, as documented.

`docs/public-access.md` steps 1 (ACM DNS validation) and 5 (the Route 53
alias record) weren't run live, because the test account has no public
domain. Instead, the ALB's listener used a self-signed certificate for the
ALB's own DNS name, imported into ACM, and the browser opened Grafana at
that name. Cognito custom domains also need a domain, so they are covered
by stub tests only.

## v3.1 — 2026-11-27

Adds support for AWS PCS compute node groups in standard configuration,
which have no launch template. Since 2026-11-12 the PCS console creates
node groups this way by default. Their nodes get no user data, and only a
custom launch template can set instance metadata options such as instance
tags, which the installer needed to find the cluster and the node's role:
it stopped with `Cannot detect platform`. `post-install.sh` now runs there
as a PCS node lifecycle action, on login, CPU and GPU nodes. Node groups
that use a launch template with user data keep working with the same
configuration.

It also ships the CI and the `test-clusters/` changes that landed on
`main` after v3.0. Neither changes what the installer deploys.
### Added

- **Install as a node lifecycle action.** Add `post-install.sh` to a node
  group at the `nodeBootstrapped` stage, with the arguments
  `--role login latest` on the login node group and `latest` on compute
  node groups. The README gives the console fields and the
  `--node-lifecycle-actions` JSON. The installer takes the cluster and the
  compute node group from the `PCS_CLUSTER_ID` and
  `PCS_COMPUTE_NODE_GROUP_ID` variables that the PCS agent exports to
  lifecycle scripts. It needs PCS agent 1.5.0-1 or later.
- **`post-install.sh --role login|compute`** (also `--role=<role>`,
  anywhere among the arguments) sets the node's role. Any other value exits
  with status 2 before anything is downloaded. Without `--role`, the role
  comes from the `monitoring-role` instance tag as before, else the node is
  a compute node. The positional `[ref] [repo_slug]` arguments are
  unchanged.
- **The installer saves each PCS node's identity** in
  `/etc/aws-parallelcluster-monitoring/pcs-node.env` (root, 0644): the
  instance ID, cluster ID, compute node group ID and role. A re-run of
  `sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh`, for
  Cognito SSO or RES, uses it when the lifecycle action's variables and the
  instance tags are missing, so a standard-configuration login node stays a
  login node. The file is parsed, never sourced, and only counts on the
  instance that wrote it, so the instances of an AMI baked from a monitored
  node don't inherit its role. The install log names the source it used:
  `PCS identity from node lifecycle action`, `instance tags` or
  `saved identity`.


- **CI.** A GitHub Actions workflow, `.github/workflows/ci.yml`, runs on
  every push to `main` and on every pull request. It needs no AWS account
  and no secrets, and runs:
  - shellcheck on every shell script, yamllint on every YAML file, and
    actionlint on the workflow;
  - `promtool check config` on `prometheus/prometheus.yml` and
    `prometheus/prometheus-pcs.yml`, rendered as the installer renders them,
    each with and without the RES snippet; `promtool check rules` on
    `prometheus/rules/` and on every Prometheus query in the dashboards; and
    `promtool test rules` on the rule unit tests;
  - `docker compose config` on the three compose files, with checks that the
    head node's services keep listening on 127.0.0.1 and that only
    Prometheus, Grafana and cloudwatch-exporter get the group that reads the
    credentials file; `nginx -t` on `nginx/conf.d/`; and cloudwatch-exporter's
    `--check-config` on its rendered configuration;
  - checks that every dashboard is valid JSON, that the UIDs are unique in
    the ParallelCluster and the AWS PCS layout, and that every
    `/grafana/d/<uid>` link on the landing page and in the dashboards opens
    a dashboard of the same layout;
  - a check of the relative links and anchors in the Markdown files;
  - the cost collector's unit tests, on Python 3.7 and 3.14.

  The tools are pinned by version and SHA-256, and the checkout action by
  commit SHA. The workflow's token can only read the repository. The
  Prometheus, nginx and cloudwatch-exporter checks run the images that
  `compose/head.yml` pins. The check scripts are in `.github/ci/` and also
  run locally.

### How a login node is identified in standard configuration

This was an open design decision. **A node is a login node when its node
group's lifecycle action passes `--role login`.** The login node then
records its own compute node group, and Prometheus EC2 service discovery
and the cost collector treat every instance of that node group as a login
node.

Why: standard configuration gives a node no user data, no launch-template
tags and no instance metadata tags, so nothing on the node or in EC2 can
carry a role, and the PCS API has no role field for a node group. Lifecycle
actions are configured per node group and take arguments, so the role
belongs there, and the PCS agent exports the node group ID that ties the
role to the fleet. This needs no tags and no new IAM permission, and
Prometheus and the collector classify instances the same way.

Rejected:
- **Queue membership** (a node group in no queue is a login group). It
  needs `pcs:ListQueues` and `pcs:GetQueue` on the login node's role, which
  v3.0 deferred as a change for existing users. It also isn't final when the
  login node installs: the console lets a node group join a queue only once
  it is active, so a compute node group created with the login group would
  still be in no queue when the login node writes its Prometheus
  configuration, and would be left out of monitoring.
- **The node group's name**, such as `login`: a naming convention, not a
  contract.
- **Tagging itself** with `ec2:CreateTags`: a write permission on EC2 for
  the login node's role.
- **Node group tags**: PCS doesn't document that they reach the instances.

### Changed

- **PCS detection no longer looks for `/etc/aws-pcs`**, a path that PCS
  doesn't create. A node is a PCS node when it has `PCS_CLUSTER_ID` from a
  lifecycle action, an identity saved on this instance, or the `aws:pcs:*`
  or `pcs-cluster-id` instance tags.
- **The cluster and node group IDs are checked.** They must consist of
  letters, digits, `_` and `-` (every PCS ID does), because they go into
  the Prometheus configuration and env files. The install now stops with a
  message naming the source, for example on an empty `pcs-cluster-id` tag.
- **Prometheus: EC2 service discovery drops the login node's own node
  group.** The `ec2_instances` job of `prometheus-pcs.yml` has a second drop
  rule, on `aws:pcs:compute-node-group-id`, with the ID that the installer
  substitutes, or `none` (which matches no node group) for a login node
  launched outside PCS. Without it, a standard-configuration login node was
  scraped a second time as `Compute`, with duplicate `node_uname_info`
  series (#45). The static `login_node` job still serves the login node as
  `instance_name=HeadNode`, so the dashboards are unchanged. With a launch
  template, the instances of the login node's group already carry
  `monitoring-role=login`, so the same instances are dropped as before.
- **Cluster Costs: the login node's own node group counts as login.**
  `cluster-cost.env` has a new key, `LOGIN_NODE_GROUP_ID`: the login node's
  compute node group on PCS, empty on ParallelCluster and on a login node
  launched outside PCS. The collector counts that group's instances as login
  nodes. Before, a login node without `monitoring-role=login` counted as an
  idle compute node in its group's queue line. The total is unchanged; the
  login, compute and idle figures move. An env file without the key keeps
  v3.0's classification until the installer runs again.
- **The Grafana password refresh** reads the cluster ID from
  `pcs-node.env` first, then from the instance tags as before, so it works
  on nodes without tags.
- **Ubuntu head and login nodes with Docker preinstalled**, such as the
  PCS-ready DLAMI: the `apt-get install` of a missing `jq`, `bc` or
  `python3` waits up to 10 minutes for the dpkg lock
  (`DPkg::Lock::Timeout=600`) instead of failing, as v2.13 did for the NVIDIA
  Container Toolkit. A lifecycle action runs minutes after boot, when
  unattended-upgrades can hold that lock.


- **`test-clusters/` has no account-specific values.** The scripts no longer
  contain subnet, VPC, FSx, key pair or AMI IDs, or a Region. They read
  their parameters from `test-clusters/config.env`, which git ignores, or
  from the environment: `REGION` and `SUBNET_ID` are required, and `REF`
  and `REPO` choose what the nodes install (`main` by default). The VPC
  comes from the subnet, and the AMIs from a lookup by name. The old values
  remain in the git history.
- **`test-clusters/` matches the current platforms.**
  - `pc-create.sh` writes the ParallelCluster configuration to
    `.state/pc-cluster.yaml`, which replaces `pc-cluster.yaml`, and
    `--dryrun` validates it without creating anything. The head node gets
    the README's quick-start policies, `AmazonEC2ReadOnlyAccess` included.
    The Python virtual environment that pcluster 3.15 needed is gone.
  - On AWS PCS, the cluster runs Slurm 26.05 by default. The login and CPU
    nodes use the newest AWS PCS sample AMI and the GPU node the newest
    PCS-ready DLAMI, which has the NVIDIA driver. The login node is a node
    group in no queue instead of a separate instance. The IAM roles have the
    permissions that the README lists, and the instance tags come from the
    launch templates, as in the README's quickstart.
  - `test-clusters/README.md` describes the parameters, the resources and
    their prices.

### Known limitations

- **One login node group in standard configuration.** Only the monitoring
  login node's own node group is known. Instances of another
  standard-configuration login node group show in Compute Node List, and in
  Cluster Costs as idle compute nodes in their group's queue line; their
  cost is in the total either way. With a launch template, tag them
  `monitoring-role=login` as before.
- **`DCGM_EXPORTER_IMAGE` needs a launch template.** Node lifecycle actions
  can't set environment variables, so the dcgm-exporter override is only
  available through user data.
- **No instance tags in standard configuration.** PCS documents instance
  metadata options as configurable only with a custom launch template, so
  `--role` is the only way to set the role on these node groups, and
  `monitoring-role=none` has no equivalent there: to skip a node group,
  leave the lifecycle action off it.

### Documentation

- README, "Quickstart — AWS PCS": step 2 is now "Install on your node
  groups", with a "Standard configuration (node lifecycle actions)"
  subsection (console fields, the `--node-lifecycle-actions` JSON for login
  and compute node groups, updates, requirements, how the login node is
  identified and the limitation, logs, re-runs, debugging with
  `STOP_SEQUENCE`) and the existing launch-template text under "Launch
  template configuration (user data)". Step 3 says both configurations need
  the same permissions, plus `s3:GetObject` when the script is hosted in S3.
  "Testing from a fork" adds the lifecycle form, and the PCS row of
  Supported platforms names both configurations.
- `docs/cost-estimates.md`: "PCS login node groups" (formerly "PCS login
  node groups without `monitoring-role=login`") gives the three rules and
  the limitation; "How it works" lists `LOGIN_NODE_GROUP_ID`; an upgrade
  note covers env files without it.


- **Roadmap.** The CI item is done. hadolint is dropped from it, because
  the repository has no Dockerfiles.
- **v3.0 on RHEL 10, Rocky Linux 10 and Ubuntu 26.04.** After its release,
  on 2026-11-27, v3.0 was validated live on these operating systems on AWS
  PCS with Slurm 26.05.5, with a login node and a CPU compute node each.
  [docs/cost-estimates.md](docs/cost-estimates.md) moves them from "Covered
  by unit tests only" to "Validated live", and the README's section on them
  says what the v3.0 and v2.13 validations covered.

### Validation

This release was validated live on 2026-11-27 in us-east-1, on an AWS PCS
cluster of size SMALL with Slurm 26.05.5, accounting off, and PCS agent
1.6.0-1:
- **Standard configuration**, set up from the README's two JSON blocks: a
  login node group (t3.large), a CPU node group (c6i.large) and a GPU node
  group (g4dn.xlarge, Tesla T4, driver 595.112.07) on the PCS-ready DLAMI
  (Ubuntu 24.04, Docker 29.9.3), which is the console's default, and a CPU
  node group on the Amazon Linux 2023 sample AMI, where the action
  installed Docker 25.0.14. The actions took 105 s on the login node, 20 s
  and 35 s on the CPU nodes, and 71 s on the GPU node, where the installer
  updated the NVIDIA Container Toolkit from 1.20.1 to 1.20.2 and started
  dcgm-exporter.
- **Launch templates** with the README's unchanged user data: a CPU node
  group and, later, a login node group tagged `monitoring-role=login`, both
  on the Amazon Linux 2023 sample AMI.

Every check passed:
- **Install.** Every lifecycle action exited 0. Each install log named the
  source of the node's identity (`node lifecycle action` or
  `instance tags`), and each `pcs-node.env` held the node's instance,
  cluster, node group and role.
- **Login node identified.** Prometheus on the login node dropped its own
  node group from EC2 service discovery and served the login node once, as
  `HeadNode`. The four compute nodes were `Compute`, with no duplicate
  `node_uname_info` series. Login Node List and Compute Node List showed
  exactly those rows. The cost collector counted 1 login and 4 compute
  nodes. An independent calculation, which took the login node groups from
  the PCS queues (a node group in no queue), matched all 87 figures within
  $0.000001 per hour. Eight dashboards ran every panel query through
  Grafana without an error.
- **Re-run and reboot.** A re-run of `install.sh` without the lifecycle
  action's variables used the saved identity. It left `prometheus.yml`,
  `cluster-cost.env`, `pcs-node.env` and the containers unchanged. The
  Grafana password refresh worked, and so did an admin login with the
  password from SSM. After `scontrol reboot`, the CPU node kept its
  instance, the action didn't run again, and Prometheus scraped the node
  again after 43 s.
- **Launch templates.** Both launch-template nodes found their identity in
  the instance tags, as before. With both login nodes up, the
  standard-configuration login node dropped the launch-template login node
  by its tag and counted it as a login node. The launch-template login
  node showed the other one as a compute node in its node group's queue
  line, which is the known limitation above. After the
  standard-configuration login node group was deleted, the launch-template
  login node passed the same checks on its own.
- **v3.0**, run on the same standard-configuration node, stopped with
  `Cannot detect platform`.
- **No instance tags in IMDS.** On every standard-configuration node,
  `meta-data/tags/instance` returned 404. The launch templates that PCS
  creates for these node groups don't enable instance tags in metadata, and
  the node group's own tags don't reach the instances. The
  `aws:pcs:cluster-id` and `aws:pcs:compute-node-group-id` EC2 tags are
  present, and EC2 service discovery and the collector rely on them.
  `/etc/aws-pcs` existed on no node.

Not validated live: Slurm 25.11, arm64, RHEL 10, Rocky Linux 10 and
Ubuntu 26.04 custom AMIs in standard configuration, more than one
standard-configuration login node group, and node groups that scale
(minimum below maximum). The dpkg lock wait didn't run either: the
PCS-ready DLAMI already has `jq`, `bc` and `python3`, so the installer
called no `apt-get`.

## v3.0 — 2026-11-27

Rebuilds the Cluster Costs feature, collector and dashboard, on
ParallelCluster and AWS PCS. The new collector prices every running cluster
instance at its purchase option, counts the EBS volumes actually attached,
adds every AWS PCS fee, splits compute node cost among Slurm users and
accounts, and reports its own health instead of showing failures as zeros.
It also fixes four dashboard defects that v2.12 lists under Known issues.
[docs/cost-estimates.md](docs/cost-estimates.md) describes the model, the
health states and the troubleshooting.

### Breaking changes

- **Metric names and labels change.** `cluster_cost_per_hour` and
  `cluster_cost_accumulated` are removed. Custom dashboards or alerts on
  them must move to the new names, in which S is
  `job=~"ec2_instances|login_node",instance_name="HeadNode"`:

  | Old | New |
  |---|---|
  | `cluster_cost_per_hour{component="total"}` | `cluster:cluster_cost_usd_per_hour:sum{job=""}` |
  | `cluster_cost_per_hour{component="headnode"}` | `sum(cluster_cost_usd_per_hour{S, component="instance", node_role=~"head\|login"})`. On PCS it now covers every login node, not only the monitoring node. |
  | `cluster_cost_per_hour{component="compute"}` | `sum(cluster_cost_usd_per_hour{S, component="instance", node_role="compute"})` |
  | `cluster_cost_per_hour{component="ebs"}` | `sum(cluster_cost_usd_per_hour{S, component="ebs"})` |
  | `cluster_cost_per_hour{component="pcs_controller"}` | `sum(cluster_cost_usd_per_hour{S, component="pcs_controller"})` |
  | `cluster_cost_accumulated` | `sum(cluster_cost_accumulated_usd{S, period="since_start"})` |

  S limits a query to the monitoring node's own figures. The new series come
  from the monitoring node's node_exporter (job `ec2_instances` on
  ParallelCluster, `login_node` on PCS), not from the Pushgateway group
  `job="cost"`, so they carry that target's labels. To group cost by
  instance type, use `ec2_instance_type`. `instance_type` on these series is
  the monitoring node's own type.
- **The cost cron job goes away.** The installer removes the
  `cost-metrics.sh` entry from root's crontab and keeps every other line. If
  only the `MAILTO=""` line that old releases added remains, it removes
  root's crontab. If other entries remain, that `MAILTO=""` line stays, so
  cron mail stays off for them; remove it to get cron mail back.
  `/usr/local/bin/cost-metrics.sh` is deleted. Collection runs from
  `cluster-cost.timer` and `cluster-cost.service`, every 60 seconds.
- **Accumulated cost starts again from zero** at the upgrade. The old
  accumulator and price cache in `/var/lib/prometheus/cost-cache` are
  deleted, and so is the old Pushgateway group `job="cost"`. The collector
  no longer uses the Pushgateway, and Prometheus no longer ingests the old
  group's series even if the deletion fails (next item).
- **Prometheus drops some series pushed to the Pushgateway.** On both
  platforms, the `pushgateway` scrape job drops series named
  `cluster_cost_*`, `cluster:cluster_cost_*` or `node_textfile_*`, so that
  no local user can push cost figures or a fake freshness signal. Other
  pushes are unaffected. Anyone who pushes their own series with these name
  prefixes must rename them. Users who maintain their own `prometheus.yml`
  must add the rule to keep the figures protected.

### Added

- **`cluster-cost-collector`** (`cost/cluster_cost.py`), a Python 3 collector
  with the standard library only, run as root by `cluster-cost.timer` on the
  ParallelCluster head node or the PCS login node. Each run, bounded to
  120 seconds:
  - finds the running cluster instances and their attached EBS volumes;
  - prices them from the Pricing API (On-Demand, EBS, AWS PCS) and the Spot
    price history, with the prices cached in
    `/var/lib/aws-parallelcluster-monitoring/cost/prices.json`;
  - reads Slurm's nodes and running jobs as JSON and splits each compute
    node's cost among its jobs by their largest share of CPU, GPU or
    (when Slurm schedules it) memory;
  - accumulates the totals since start and for the UTC month in
    `state.json`, with a backup copy;
  - writes `cluster_cost.prom` to node_exporter's textfile directory, and a
    run report, `last-run.json`.
- **A new Cluster Costs dashboard** (same uid and URL): a notice on what the
  figures are; collector health (status, last update, unpriced resources,
  unaccounted time, unpriced resource-hours, and the stages with their
  error codes); totals (cost per hour, since start, this month, projected);
  breakdowns by component, queue (PCS: node group), instance type and
  purchase option, now and this month; idle and unallocated cost; per-user
  and per-account estimates; and the rates over time.
- **Recording rules** in `prometheus/rules/cost.yml`: the freshness signal
  `cluster_cost_collector:fresh`, the total rate
  `cluster:cluster_cost_usd_per_hour:sum` and the projection
  `cluster:cluster_cost_projected_month_usd:avg_24h`.
- **Tests**: unit tests in `cost/tests` (run with
  `python3 -m unittest discover -s cost/tests -t cost` on Python 3.7 or
  later) and promtool tests for the rules and the dashboard queries in
  `cost/tests/promtool`.

### Changed

- **The numbers change, mostly upwards.** Compute is priced for every
  instance type. On PCS, compute no longer depends on `Name=Compute`. Spot
  nodes use the Spot price. EBS uses the real attached volumes, including
  gp3 IOPS and throughput above the baseline. PCS adds the node management
  and accounting fees. The PCS controller uses the list price for the
  cluster's actual size: $0.5825 per hour for Small in us-east-1, where the
  old script used a fixed $0.59.
- **Failures are shown, not hidden.** When an AWS or Slurm call fails, the
  dashboard reads "Degraded" and names the failing stage and an error code,
  in every run until the call succeeds again. The affected figures are
  missing or come from a cached price. The old script reported zeros.
- **New IAM permissions.**
  - `ec2:DescribeSpotPriceHistory` is new on both platforms.
  - `ec2:DescribeVolumes`, and `pcs:ListComputeNodeGroups` on PCS, come
    back. v2.12 removed them as unused, so users who applied v2.12's policy
    or list need them again. `pricing:GetProducts`, and `pcs:GetCluster` on
    PCS, stay required.
  - Users of the managed-policy alternative need `AmazonEC2ReadOnlyAccess`
    added, because none of the listed policies, and not the head-node role
    ParallelCluster creates, grants `ec2:DescribeSpotPriceHistory`. The
    README's quick start, the commented quick start in
    `parallelcluster-setup/pcluster.yaml` and `iam/README.md` all list it,
    so there are five managed policies instead of four.
  - Without these permissions, Spot nodes or other parts are unpriced and
    the dashboard reads "Degraded", naming the missing parts, instead of
    showing zeros.
- **python3 3.7 or later is required on head and login nodes.** The
  installer installs it from the OS repositories if it's missing. If it
  can't, the node's bootstrap fails before the monitoring stack is
  configured. `bc` stays installed, although nothing uses it any more.
- **The installer restarts Prometheus on head and login nodes, on every
  run.** This loads `rules/cost.yml`, which is new on ParallelCluster, and
  the Pushgateway drop rule. The restart leaves a scrape gap of a few
  seconds, or of several minutes on a large Prometheus while it replays its
  write-ahead log. It also applies other `prometheus.yml` changes that
  re-runs make, such as the RES job, which until now waited for a manual
  restart. The README's RES steps drop that manual restart.

  The install now fails when Prometheus doesn't stay up after that restart,
  for example because `prometheus.yml` is invalid (after a second RES re-run
  on ParallelCluster) or another process holds port 9090. That shows within
  a few seconds, and the log then holds the port's listeners and the end of
  `docker logs prometheus`. When Prometheus runs but isn't ready 300 s after
  the restart, for example while it replays a very large write-ahead log,
  the install only warns, and Prometheus loads the cost rules when it is
  ready. It also only warns when Prometheus is up but hasn't loaded the cost
  rules. This is the rule of v2.13's `wait_for_prometheus`. The restart is
  the installer's last step on these nodes, so everything else is installed
  by then.
- **The Cluster Costs dashboard keeps its uid and URL**, with an entirely
  new layout. As with every release, local edits to the provisioned
  dashboard are overwritten at install. The landing page's Cluster Costs
  card describes the new dashboard.
- **On PCS, the queue breakdown shows compute node group names**, because a
  PCS queue can span several node groups.
- **Per-user and per-account cost estimates are new data, and wide audiences
  can see them.** They are visible to:
  - every Grafana user who can open the dashboard, including Cognito
    self-signups;
  - every local user on the monitoring node, through Prometheus on
    loopback;
  - anyone who can open an SSM port-forwarding session to the node, through
    nginx's `/prometheus/`. v2.12's loopback-only lock-down gives network
    clients 403 there;
  - every host that can reach the monitoring node's port 9100, where
    node_exporter listens on all interfaces without authentication. On
    ParallelCluster the head node's security group admits all traffic from
    the compute nodes, so any Slurm job can read them. On PCS the login
    node's security groups decide. The same port already serves
    `slurm_jobs.prom`, with usernames and job names.

  Grafana OSS can restrict who opens the dashboard, but not who queries the
  data source. Only root and the cluster's default user
  (`cfn_cluster_user` on ParallelCluster; `ec2-user`, `ubuntu` or `rocky` on
  PCS) on the monitoring node can change the figures, as long as only
  node_exporter answers on the node's port 9100. The installer has made
  that user root-equivalent since earlier releases, through the `docker`
  group and its ownership of the monitoring files.
- **New files on monitoring nodes:**
  - `/etc/aws-parallelcluster-monitoring/cluster-cost.env`;
  - `/var/lib/aws-parallelcluster-monitoring/cost/` (state, price cache,
    last-run report);
  - `/var/lib/prometheus/node-exporter/cluster_cost.prom`;
  - `/usr/local/bin/cluster-cost-collector`.

  Every install sets `/var/lib/prometheus/node-exporter` to root:root 0755.
  The collector stops writing (exit 2, "Not reporting") when that directory
  belongs to another user or its group or others can write to it. Textfile
  writers that don't run as root must write elsewhere or run as root.
- **AWS China regions are rejected.** The collector exits with "AWS China
  regions are not supported: their price lists are in CNY", and the
  dashboard reads "Not reporting". The old script reported zeros there.
  GovCloud and the European Sovereign Cloud are not validated.
- **The collector uses only the instance profile, and needs a drop-in to use
  a proxy.** The old cron script ran with root's cron environment, so it
  could pick up root's `~/.aws` profile and keys and, on OSes whose cron
  reads `/etc/environment`, a proxy set there. The new collector ignores
  root's `~/.aws` files (it sets `AWS_CONFIG_FILE` and
  `AWS_SHARED_CREDENTIALS_FILE` to `/nonexistent`), and also ignores
  credential variables such as `AWS_ACCESS_KEY_ID` and `AWS_PROFILE`
  exported in a root shell, `--dry-run` included. A systemd service doesn't
  read `/etc/environment`. A cluster that reached AWS only through a proxy
  configured that way reads Degraded with `EndpointUnreachable` or
  `Timeout` until it adds
  `/etc/systemd/system/cluster-cost.service.d/proxy.conf`
  ([docs/cost-estimates.md](docs/cost-estimates.md#endpointunreachable-or-timeout)).

### Fixed

- **Cluster Costs under-reported** (the repo review's P1-4). Compute read $0
  for instance types that started after the daily price cache was built,
  PCS compute read $0 unless the operator set `Name=Compute`, Spot nodes
  were priced at On-Demand, EBS was a fixed 35 GB of gp3 per instance, two
  of the three PCS fees were missing, and failures pushed zeros. The cron
  job also ran with cron's default `PATH`, `/usr/bin:/bin`. Now every
  instance type is priced in the run where it first appears, at its
  purchase option, the attached volumes and all PCS fees are counted, and a
  failure shows as Degraded. The unit's `PATH` covers `/usr/local/bin` and
  `/usr/bin`, where the supported AMIs install the AWS CLI.
- **The cost collector no longer needs a root cron job** (P1-6, for this
  feature). v2.12 moved the cron entry's edit from a fixed `/tmp` file into
  a pipe, but kept the job in root's crontab. The installer now only removes
  the old entry, without temporary files and with tracing suspended, so no
  line of root's crontab reaches the install log, and none of the new
  install steps uses a path under `/tmp`.
- **ParallelCluster: HeadNode Details could open on a compute node.** Its
  hidden instance selector now lists only the head node, so the dashboard
  opens on the head node. If you override the head node's `Name` tag, the
  panels read "No data" instead of another node's data.
- **ParallelCluster: Compute Node Details could open on a node's previous
  instance.** The hidden `node_instance_id` variable now lists the node's
  instances newest first. It reads only the node's own `node_uname_info`
  series, one step every 15 s of the range. The links from Compute Node
  List and Login Node List add `var-node_instance_id` to the URL, so a click
  opens exactly the instance of that row. After ParallelCluster replaces a
  static node, the dashboard opens on the replacement.
- **Cluster Summary: Idle node-hours and Idle CPU-hours (last 24h)
  overstated idle capacity**, on both platforms. The steps without an idle
  node, or without data, now count as 0. The values drop, often by far, to
  the idle time actually recorded: v2.12's validation measured 24.0
  node-hours where the right value was 0.25. On a head or login node with
  less than 24 hours of data, the stats cover only the recorded time, and
  their descriptions say so. Alerts or reports built on the old values need
  new thresholds.
- **Storage: the EFS Storage Bytes graph had no Infrequent Access line.**
  Series C now asks for `storage_class="IA"`, the name CloudWatch uses, and
  the IA line appears.

As with every release, local edits to these provisioned dashboards are
overwritten at install.

### Documentation

- New [docs/cost-estimates.md](docs/cost-estimates.md): what the dashboard
  shows, sources and formulas with a worked example, the per-user model,
  idle and unallocated cost, what's left out, accumulation, health states,
  stages and error codes, troubleshooting (including the proxy drop-in),
  IAM, the metric reference with the old-to-new mapping, who can see and
  change the figures, PCS login node groups, supported partitions, upgrade
  notes and validation.
- README: the Features bullet, the Dashboards row and the Cluster Costs
  section describe the new dashboard; the managed-policy quick start adds
  `AmazonEC2ReadOnlyAccess`; the PCS login-node permissions add
  `ec2:DescribeVolumes`, `ec2:DescribeSpotPriceHistory` and
  `pcs:ListComputeNodeGroups`; the RES steps drop the manual Prometheus
  restart; the custom-AMI requirements for RHEL 10, Rocky Linux 10 and
  Ubuntu 26.04 name the cost collector and `python3` 3.7; the architecture
  diagram shows the `cluster-cost` timer.
- `iam/README.md`: the policy replaces five managed policies, and the EC2
  statement grants `ec2:DescribeVolumes` and `ec2:DescribeSpotPriceHistory`
  too.
- `parallelcluster-setup/pcluster.yaml` pins this release and lists
  `AmazonEC2ReadOnlyAccess` in its commented quick start.

### Validation

This release was validated live on 2026-11-26 in us-east-1, on:

- ParallelCluster 3.16.3 with Slurm 25.11.8: Amazon Linux 2023 with
  On-Demand c6i.large, Spot c6i.large and g4dn.xlarge GPU queues, upgraded
  in place from v2.13; and Ubuntu 24.04, installed fresh;
- AWS PCS, size SMALL with accounting `STANDARD`: Slurm 25.11.8, upgraded in
  place to 26.05.5, with a login node group (Amazon Linux 2023 sample AMI),
  On-Demand, Spot and GPU node groups (the GPU node on the PCS-ready
  DLAMI), and a standalone login node.

Every check passed on both platforms:

- **In-place upgrade from v2.13.** The cost cron entry, the old script,
  `cost-cache` and the Pushgateway `job="cost"` group were removed, other
  root crontab lines were kept, and `cluster-cost.timer` ran every 60–61 s
  with every stage OK.
- **Figures.** An independent calculation from the same AWS responses and
  Slurm allocations matched every instance price, cost line, breakdown, PCS
  fee, user, account, idle and unallocated figure within $0.000001 per
  hour: 59 checks on ParallelCluster, and 82 to 85 on PCS for each of
  Slurm 25.11, Slurm 26.05 and the standalone login node. Users, idle and
  unallocated cost added up to the compute cost.
- **Failures.** With `ec2:DescribeInstances`, `ec2:DescribeVolumes`,
  `ec2:DescribeSpotPriceHistory`, `pricing:GetProducts`, `pcs:GetCluster`
  or `pcs:ListComputeNodeGroups` denied, a silent Pricing endpoint or an
  unroutable proxy, the dashboard read Degraded, named the stage and its
  error code, and no cost line read 0. Cached prices stayed in use where
  documented. Runs stayed within their time budget, and every run without
  an injected timeout took under 20 s.
- **Integrity.** Non-root users couldn't change the collector's file, and
  a forged Pushgateway push and a fake exporter on a compute node didn't
  change the figures. After the collector had been stopped for more than 5
  minutes, the dashboard read "Not reporting".
- **Accumulation.** The since-start and this-month totals kept growing
  across a 5-minute stop, a reboot, an installer re-run, a restart of
  node-exporter and Prometheus, and the PCS Slurm 26.05 upgrade. Replacing
  the PCS login node restarted tracking, as documented.
- **Dashboards.** On Grafana 13.3.2 every Cluster Costs query returned
  data, and headless Chrome rendered Cluster Costs, HeadNode Details,
  Compute Node Details, Cluster Summary and Storage with no error badge.
  The landing-page card opened Cluster Costs. The four fixes (HeadNode
  Details, the Compute Node Details links, the 24-hour idle stats and the
  EFS Infrequent Access line) showed the right data.
- **IAM.** The IAM policy simulator allowed every collector call for the
  README quick start, the commented quick start in
  `parallelcluster-setup/pcluster.yaml` and the least-privilege policy, and
  a head node with only the least-privilege policy and
  `AmazonSSMManagedInstanceCore` reported every stage OK.
- **AWS CLI error formats.** The error samples of AWS CLI 2.40.3 (the
  ParallelCluster head node) and 2.41.0 (the PCS login node) map to the
  expected error codes. They are unit-test fixtures now, with the Slurm JSON
  captured on both platforms.

RHEL 10, Rocky Linux 10 and Ubuntu 26.04 are covered by unit tests only: the
smoke test on a v2.13 operating system didn't run, because its AMI no longer
exists. Multi-node GPU jobs are covered by unit tests only.

## v2.13 — 2026-11-26

Adds AWS PCS support for RHEL 10, Rocky Linux 10 and Ubuntu 26.04. On the
operating systems that were already supported, the installer runs the same
steps as before, apart from the behavior changes below.

Behavior changes:
- On head and login nodes, the installer stops and disables `cockpit.socket`
  when it listens on port 9090, which Prometheus needs. Rocky Linux EC2
  images enable it.
- A port conflict on 9090 now fails the install instead of passing
  silently (see Changed).
- On Ubuntu GPU nodes (22.04, 24.04 and 26.04), the NVIDIA Container
  Toolkit's `apt-get install` waits up to 10 minutes for the dpkg lock
  instead of failing (see Fixed).

### Added

- **RHEL 10, Rocky Linux 10 and Ubuntu 26.04 on AWS PCS**, for login and
  compute nodes, CPU and GPU. AWS PCS added these operating systems on
  2026-11-11, and the installer stopped on them with `Unsupported OS`.
  ParallelCluster 3.16 doesn't offer them, so this applies to AWS PCS only.
  - `installer/os/rhel10.sh` and `installer/os/ubuntu26.sh` install Docker CE
    and the Docker Compose plugin from Docker's repository, as the RHEL 9 and
    Ubuntu 24.04 scripts do. The installer also sends AlmaLinux 10 and CentOS
    Stream 10 to `rhel10.sh`, as it does for 9.x; those two are not validated.
  - Unlike `rhel9.sh`, `rhel10.sh` doesn't turn off signature checking for
    Docker's repository when the key import fails. That fallback works around
    a GPGME failure on some RHEL 9 AMIs (#41). On EL10, `rpm` verifies
    signatures with rpm-sequoia, so a failed import now stops the install.
  - GPU nodes install the NVIDIA Container Toolkit from NVIDIA's repository,
    with the same commands as on the other operating systems.
  - On EL10, the netfilter modules that Docker's iptables rules need
    (`xt_conntrack`, `br_netfilter`, `nft_compat` and others) ship in
    `kernel-modules-extra`, which `iptables-nft` only recommends. Left to
    dnf, that package came from the newest kernel in the repositories and
    pulled that kernel in, so the running kernel had no modules and
    `dockerd` failed with `RULE_APPEND failed (No such file or directory):
    rule in chain PREROUTING` until a reboot. The live validation hit this on
    Rocky Linux 10.3 (running kernel 6.12.0-264.20.1, newest 6.12.0-264.21.1).
    `rhel10.sh` now installs `kernel-modules-extra` for the running kernel
    when the modules are missing.
  - The `apt-get install` calls in `ubuntu26.sh` wait up to 10 minutes for
    the dpkg lock (`DPkg::Lock::Timeout=600`). On a node booted from an AMI
    that is more than a day old, `apt-daily-upgrade.timer` starts
    unattended-upgrades, which can hold that lock, in the first minutes
    after boot.
  - The Rocky Linux EC2 images enable `cockpit.socket` on port 9090, where
    Prometheus listens, so Prometheus restarted in a loop on Rocky login
    nodes. Before it starts the containers on a head or login node, the
    installer now stops and disables `cockpit.socket` when it listens on
    9090; it reads the socket unit, because `ss` shows systemd as the owner.
    Cockpit on another port is left alone. If you use Cockpit on a login
    node, move it to another port before you install.
  - AWS PCS provides no AMI for these operating systems. The README lists what
    a custom AMI must include: the AWS CLI on login nodes, and the NVIDIA
    driver and a way to detect the GPU on GPU nodes.

### Changed

- **Head and login nodes: the install fails when Prometheus can't serve.**
  `docker compose up` succeeds even when Prometheus can't bind
  127.0.0.1:9090 and restarts in a loop, and the install used to report
  success with every dashboard empty. After it starts the containers, the
  installer now waits up to 60 s for Prometheus to answer `/-/ready`. The
  install fails when the Prometheus container isn't running or restarts
  during the wait, for example because another process holds port 9090, and
  prints the port 9090 listeners and the Prometheus log. When Prometheus runs
  but isn't ready yet, for example while it replays a large write-ahead log
  on a re-run, the installer only warns.

### Fixed

- **PCS nodes on Rocky Linux AMIs failed before the installer started.**
  Rocky Linux AMIs have a `rocky` user and no `ec2-user`, so `post-install.sh`
  stopped at `chown: invalid user: 'ec2-user:ec2-user'`. `post-install.sh` and
  `installer/platform/pcs.sh` now use `rocky` when `ec2-user` doesn't exist.
  Nodes that have `ec2-user`, or `ubuntu` with `/home/ubuntu`, keep the user
  they had.
- **Ubuntu GPU nodes: the NVIDIA Container Toolkit install could fail when
  another apt process held the dpkg lock.** `apt-get install` stopped at
  once with `Could not get lock /var/lib/dpkg/lock-frontend`. In the live
  validation, unattended-upgrades held the lock on an Ubuntu 26.04 GPU node a
  few minutes after boot; the same step runs on Ubuntu 22.04 and 24.04 GPU
  nodes. The toolkit's `apt-get install` now waits up to 10 minutes for the
  dpkg lock (`DPkg::Lock::Timeout=600`).

This release was validated live on 2026-11-26 on AWS PCS with Slurm 26.05
(x86_64), one cluster per operating system, on custom AMIs of RHEL 10.3,
Rocky Linux 10.3 and Ubuntu 26.04.1 with the PCS agent 1.6.0-1. Each
cluster had a login node and a CPU compute node (m6i.large), and a GPU
compute node (g4dn.xlarge, NVIDIA T4, driver 620.70.10). At boot every node
installed Docker CE 29.10.1 and the Docker Compose plugin 5.8.0, and the GPU
nodes the NVIDIA Container Toolkit 1.20.2. arm64, Slurm 25.11 on these
operating systems, AlmaLinux 10 and CentOS Stream 10 were not validated.

## v2.12 — 2026-11-26

Security fixes, the latest stable component versions, fixes for the AWS PCS
compatibility rules, the Slurm dashboards' node, CPU and job panels, the
Storage stats and the Cluster Logs queries, and corrected IAM documents.
It fixes the problems listed under Known issues in v2.11; only the memory
columns of the Slurm user and account panels can stay empty (see Fixed).
Known issues lists what is still open.

Behavior changes:
- The monitoring services on the head/login node listen on 127.0.0.1 only,
  and nginx serves `/prometheus/` and `/pushgateway/` only to local clients,
  which includes SSM port forwarding. Other clients get HTTP 403 on those
  two paths, and pushes to the Pushgateway from other hosts stop working.
  Grafana and the landing page are unchanged.
- dcgm-exporter 4.9.0 exports the GPU metrics under their DCGM 4.7 names
  and units, with a `hostname` label instead of `Hostname`. The dashboards
  are updated; your own GPU queries and alerts need the new names. A
  `DCGM_EXPORTER_IMAGE` override must be dcgm-exporter 4.9.0 or later.
- On ParallelCluster Ubuntu 24.04 head nodes, the installer stops and
  disables `apache2` when it holds port 80 or 443.
- The head/login node stack now creates a Docker bridge network, which
  takes an address range from Docker's default pools, usually
  172.18.0.0/16 (see cloudwatch-exporter under Changed).

### Security
- **Every local user could read the instance role's credentials.**
  `refresh-ec2-credentials.sh` writes them to `/run/prometheus-ec2-creds/`
  for the containers that call AWS. The directory was 0755 and the file
  0644, both `root:root`, so any user on the head or login node could read
  credentials that, on ParallelCluster, carry everything ParallelCluster
  attaches to the head node plus your `AdditionalIamPolicies`. That also
  defeated `Imds.Secured`, which limits IMDS to root. The directory is now
  0750 and the file 0640, both `root:monitoring-creds`, a system group
  that the installer creates. Only the prometheus, grafana and
  cloudwatch-exporter containers get the group, and cluster users get
  "Permission denied". To fix a running cluster, re-run the installer on
  the head/login node (see Upgrade notes): it creates the group, rewrites
  the file and recreates the containers with the group.
- **`/prometheus/` and `/pushgateway/` answered any client that could reach
  nginx, and the monitoring services listened on every interface.**
  Neither Prometheus nor the Pushgateway has authentication, and the
  Pushgateway accepts writes and deletes. Grafana (3000), Prometheus (9090),
  the Pushgateway (9091), the Slurm exporter (9092) and cloudwatch-exporter
  (9106) now listen on 127.0.0.1 only. nginx serves `/prometheus/` and
  `/pushgateway/` only to the node itself
  (`allow 127.0.0.1; allow ::1; deny all;`), which includes SSM port
  forwarding, because the SSM agent connects from 127.0.0.1. HTTP basic
  auth was rejected: it would make the Grafana admin password a second
  credential to distribute and rotate, add browser credential prompts, and
  exclude Cognito users. What changes:
  1. Clients that reach nginx over the network get HTTP 403 on
     `/prometheus/` and `/pushgateway/`. That covers README Option A (public
     IP), the ALB setup in `docs/public-access.md`, and other hosts in the
     VPC, compute nodes included. Use SSM port forwarding (README Option B),
     or Grafana's Explore view for PromQL queries.
  2. Pushes to the Pushgateway from other hosts stop working. The stack's
     own pushes go to 127.0.0.1:9091 and are unaffected.
  3. Grafana and the landing page don't change. The landing page's
     Prometheus card says that it needs SSM port forwarding.

  Ports 3000, 9090, 9091, 9092 and 9106 no longer answer on the network.
  nginx (80/443) and node_exporter (9100, which Prometheus scrapes at the
  node's private IP) still do.
- **Root used predictable `/tmp` paths.** `post-install.sh` and the
  custom-AMI component downloaded the tree to fixed `/tmp` names, the
  installer copied root's crontab through `/tmp/crontab.tmp`, and the README
  user-data snippets ran `/tmp/post-install.sh`. A local user who created
  such a path first could change it between root's write and read, and so
  add lines to root's crontab or have root run a modified tarball or
  script. Downloads now go to a `mktemp -d` directory that is removed on
  exit, the crontab is edited in a pipe, and the documented snippets use
  `mktemp`.
- **The Slurm exporter download wasn't verified.** The installer now checks
  the rivosinc `prometheus-slurm-exporter` 1.8.0 tarball with
  `sha256sum -c` against the SHA-256 that the release publishes, pinned in
  `installer/common.sh`, before it extracts it. On a mismatch the install
  fails.
- **The README put the monitoring policy on compute nodes too.** Its
  ParallelCluster Quickstart showed the policy in a snippet for both
  `HeadNode` and each `SlurmQueue`. Compute nodes make no AWS calls for
  monitoring, and on a compute node the policy lets any job read and change
  the Grafana admin password. If you followed that snippet, remove the
  policy from your queues' `AdditionalIamPolicies` and keep it on the
  `HeadNode`. If untrusted users run jobs on the cluster, also rotate the
  Grafana admin password, as in step 1 of the v2.11 notes below.

### Changed
- **Component versions**, the latest stable releases on 2026-11-25:

  | Component | v2.11 | v2.12 |
  |---|---|---|
  | Grafana | 13.0.2 | 13.3.2 |
  | Prometheus | v3.12.0 | v3.16.0 |
  | Pushgateway | v1.11.3 | v1.11.4 |
  | Node Exporter | v1.11.1 | v1.13.1 |
  | NGINX | `1.27-alpine` | `1.30-alpine` (stable branch, 1.30.8 at release) |
  | NVIDIA DCGM Exporter | `4.2.0-4.1.0-ubuntu22.04` | 4.9.0 (`4.7.0-4.9.0`, DCGM 4.7.0, pinned by digest) |
  | CloudWatch Exporter | v0.16.0 | v0.19.0 |
  | Docker Compose plugin (Amazon Linux 2/2023) | 5.1.4 | 5.8.0 |
  | prometheus-slurm-exporter | 1.8.0 | 1.8.0, now SHA-256 verified |

  On Ubuntu and RHEL, the Compose plugin still comes from the docker-ce
  repository.
- **dcgm-exporter 4.9.0 uses the DCGM 4.7 field names and units.**
  `dcgm/counters.csv` and the GPU dashboards use the new names. For
  example, `DCGM_FI_DEV_GPU_UTIL` (percent) is now
  `DCGM_FI_DEV_GPU_UTIL_RATIO` (0–1), `DCGM_FI_DEV_SM_CLOCK` (MHz) is
  `DCGM_FI_DEV_SM_CLOCK_HERTZ` (Hz), `DCGM_FI_DEV_FB_USED` (MiB) is
  `DCGM_FI_DEV_FB_USED_BYTES` (bytes), and `DCGM_FI_DEV_THERMAL_VIOLATION`
  (µs) is `DCGM_FI_DEV_GPU_THERMAL_THROTTLE_SECONDS_TOTAL` (s). Every series
  has a `hostname` label instead of `Hostname`. The dashboard panels show
  the same numbers and units as before. If you have your own queries,
  recording rules or alerts on the old names or on `Hostname`, update them:
  `dcgm/counters.csv` lists the 48 fields with their new names and units,
  and `git diff v2.11 v2.12 -- dcgm/counters.csv` shows each old name next
  to its replacement.
- **A `DCGM_EXPORTER_IMAGE` override must be dcgm-exporter 4.9.0 or later**,
  because older images don't know the DCGM 4.7 field names. The default
  image now covers B300 (p6-b300), so most clusters need no override.
- **cloudwatch-exporter runs as a non-root user, on a bridge network.**
  v0.19.0 runs as uid 65534 and reads the credentials file through the
  `monitoring-creds` group. It takes a listen port but no address, so it
  left the host network and is published on 127.0.0.1:9106 only. Docker
  Compose creates the bridge network for it, `monitoring-head_default`,
  the first Docker network of the head/login node stack. Docker gives it a
  subnet from its default address pools, usually 172.18.0.0/16, and the
  node then routes that subnet to the bridge, so it can no longer reach
  hosts in that range elsewhere, such as in a peered VPC, a secondary VPC
  CIDR or an on-premises network. Run
  `docker network inspect monitoring-head_default` to see the subnet. If
  you use that range, move the network to an unused one with
  `default-address-pools` in `/etc/docker/daemon.json`, as the README
  Security section shows.
- **Grafana 13.3.2.** The dashboards and datasources provision as before.
  Grafana 13.3 runs the CloudWatch datasource as a separate plugin process,
  which gets Grafana's environment only when the plugin is listed in
  `GF_PLUGINS_FORWARD_HOST_ENV_VARS`. `compose/head.yml` sets it to
  `cloudwatch`, so that the plugin reads the credentials file named by
  `AWS_SHARED_CREDENTIALS_FILE`; without it, the CloudWatch datasource and
  the Cluster Logs dashboard fail on ParallelCluster head nodes with
  `Imds.Secured`. That environment also holds the Grafana admin password
  and, with Cognito, the OAuth client secret, because the image's
  entrypoint turns each `GF_*__FILE` setting into a variable that holds
  the file's content. The plugin runs as Grafana's user in the Grafana
  container, which can read both files anyway. `compose/head.yml` also
  sets `GF_PLUGINS_PREINSTALL_AUTO_UPDATE=false`, so Grafana runs the
  plugins that the image bundles, among them CloudWatch 12.11.3 and
  Prometheus 13.2.7; by default Grafana 13.3 updates them from grafana.com
  when it starts. It still downloads the default app plugins that its data
  volume doesn't have yet, such as the Drilldown apps, from grafana.com.
  The image no longer contains `bash`, and `grafana-cli` is not on its
  `PATH`; use `sh` and `grafana cli` in your own `docker exec` commands.
- **The Slurm exporter collects Slurm's diagnostics** (ParallelCluster).
  `slurm_exporter.service` passes `-slurm.collect-diags`, so the exporter
  also reports the backfill, RPC, controller thread and DBD queue series
  that the Slurm Detail dashboard uses.

### Fixed
- **ParallelCluster, Ubuntu 24.04 head node: the landing page and Grafana
  were unreachable.** The official ParallelCluster Ubuntu 24.04 AMIs run
  `apache2` on port 80, so the monitoring nginx couldn't bind, while the
  install still reported success. Before it starts the containers, the
  installer now stops and disables `apache2` when it holds port 80 or 443,
  as `ss` shows; `apache2` on other ports is left alone. If you use
  `apache2` on the head node, move it off ports 80 and 443 before you
  install. After it starts the containers, the installer waits up to 60 s
  for nginx to serve `https://127.0.0.1/`. If nginx doesn't, the install
  fails and prints the port 80/443 listeners and the nginx log. Closes the
  v2.11 known issue "ParallelCluster, Ubuntu 24.04 head node: the landing
  page and Grafana are unreachable".
- **AWS PCS: a node's install could fail with "Cannot detect platform".**
  Under `set -o pipefail`, a `producer | grep -q` pipeline fails when
  `grep` exits at the first match and `SIGPIPE` kills the producer. The
  platform check, the GPU check and the Grafana password refresh now match
  against here-strings. Closes the v2.11 known issue "AWS PCS: a node's
  install can fail with 'Cannot detect platform'".
- **AWS PCS: the job-to-node mapping was empty.** `slurm-job-nodes.sh` now
  finds `squeue` on PCS: after the usual paths, it asks a root login shell,
  which has the `PATH` that PCS sets, and then uses
  `/opt/aws/pcs/scheduler/slurm-<version>/bin` if there is exactly one. A
  node without Slurm exits quietly. Each `slurm_job_node` series also gets
  the job's node address, `node_addr`, which is the instance's private IP,
  and the Compute Node List joins jobs to instances on that address: on PCS
  the Slurm node name, such as `cpu-1`, is not the host name. The join keeps
  only the job's labels, so the **Job ID**, **User** and **Job Name**
  columns fill in on the node's row on both platforms. On ParallelCluster
  they used to show on rows of their own, because the job series carried
  the head node's labels. Closes the v2.11 known issue "AWS PCS: the
  job-to-node mapping is empty".
- **AWS PCS: panels that depend on the compatibility rules were empty.**
  `prometheus/rules/pcs-compat.yml` read three names that Slurm doesn't
  emit (`slurm_partition_cpus_alloc`, `slurm_partition_cpus_idle` and
  `slurm_bf_last_depth_cycle`) and wrote lowercase job states. It now maps
  the names that Slurm 25.11 and 26.05 emit, adds per-state partition node
  counts, per-user and per-account CPU allocation, the controller thread
  count and the DBD queue, and writes the job states the ParallelCluster
  exporter reports (`RUNNING`, `PENDING`). On PCS, Cluster Summary **Top
  users** and **Top partitions**, and the Slurm Detail **Partitions** table
  (except CPU load), **Top Users**, **Top Accounts**, **Controller
  Threads**, **DBD Agent Queue** and **Last Backfill Depth** now show data.
  The memory columns stay empty on PCS, because the unit of Slurm's
  per-user memory series is unclear.
- **Dashboard panels that stayed empty.** Closes the v2.11 known issue
  "Some dashboard panels stay empty, because their queries don't match the
  metrics the stack collects":
  - **Load / Core** in the Compute Node List and the RES Node List, on
    every platform: the query now matches the per-node CPU count on
    `instance_id`.
  - ParallelCluster: Cluster Summary **Top users (CPUs allocated)**, and
    Slurm Detail **Top Users**, **Top Accounts** and the usage series of
    **Account Quota Utilization**: the panels filter on the job states the
    exporter reports (`RUNNING`, `PENDING`). Their memory columns stay
    empty when the exporter reports no per-user or per-account memory, as
    on the v2.11 validation clusters.
  - ParallelCluster: Slurm Detail **Backfill Cycles per Minute**: the
    exporter now runs with `-slurm.collect-diags` (see Changed). The panel
    and **Backfill Cycles (since boot)** read the cycle count,
    `slurm_backfill_cycle_counter`, not the exporter's
    `slurm_backfill_cycle_count`, which is the summed duration of the
    cycles in microseconds (sdiag `bf_cycle_sum`). On PCS, the
    compatibility rules record Slurm's cycle count under the same name,
    `slurm_backfill_cycle_counter`, instead of
    `slurm_backfill_cycle_count`.
- **Cluster Summary: Nodes Allocated and Nodes Down/Drain always showed
  0.** Each added two series whose `state` labels differ, and such series
  never match. They now count the nodes in the `alloc` and `mix` states,
  and in the `down`, `drain` and `drng` (draining) states. The node-state
  queries also match the flag that `sinfo` appends to a state, such as `*`
  (not responding), `~` (powered down) or `#` (powering up), so a drained
  node that stops responding (`drain*`) counts under Down/Drain, and a
  powered-down dynamic node (`idle~`) under Idle, as `sinfo` counts them.
  The same goes for **Nodes Idle** and **Node States**. **Idle node-hours
  (last 24h)** matches the flags too, except `~`: a powered-down node has
  no instance, so it isn't idle capacity, and v2.11 left it out as well.
  **Top partitions (CPUs allocated)** no longer filters on the node state,
  so it counts every allocated CPU.
- **ParallelCluster: the Slurm Detail Partitions table showed 0 Nodes
  Busy** unless the partition also had idle nodes and down or drained
  nodes. The column subtracted those counts from the partition's total,
  but a PromQL subtraction keeps only the partitions found on both sides,
  and the Slurm exporter reports only the states that have nodes. Nodes
  Busy now counts the nodes in every state other than idle, down, drain
  and `drng`. Earlier releases have this too. Nodes Down/Drain now also
  counts `drng`, so on ParallelCluster a draining node (`drng`: drain
  flag, jobs still running) counts under Nodes Down/Drain in both Cluster
  Summary and Slurm Detail. On AWS PCS it counts under Nodes Allocated and
  Nodes Busy (see Known issues).
- **ParallelCluster: node names longer than 30 characters merged into one
  node.** The Slurm exporter's default `sinfo` format cuts node names at
  30 characters and partition names at 15, and the exporter keys nodes by
  that name. On the example cluster in
  `parallelcluster-setup/pcluster.yaml`, the nodes
  `queue0-dy-queue0-compute-resource-0-1` to `-4` became one node, so the
  node, CPU and partition panels were wrong. `slurm_exporter.service` now
  passes the same format with both fields 100 characters wide
  (`-slurm.sinfo-cli`). Earlier releases have this too.
- **ParallelCluster: CPUs Allocated and CPUs Idle left out mixed nodes.**
  The exporter files each node's CPUs under the node's state, so panels
  that read the `alloc` and `idle` states missed every partly allocated
  node. **CPUs Allocated**, **CPUs Idle**, **CPU Allocation** and **Idle
  CPU-hours (last 24h)** now sum the allocated and idle CPUs per partition
  (`slurm_partition_alloc_cpus`, `slurm_partition_idle_cpus`), which add
  up to `sinfo -o %C`; Idle CPU-hours leaves out the CPUs of powered-down
  nodes. On PCS, the compatibility rules record the same two series.
  Earlier releases have this too.
- **AWS PCS: Total Nodes, Nodes Idle and CPUs Idle counted the login node,
  and a drained node as idle.** PCS registers the login node as a Slurm
  node without a partition, and Slurm's cluster-wide node counts include
  it; they also count a drained node both in its base state, usually idle,
  and as drained. The compatibility rules now sum Slurm's per-partition
  series and count a drained node as drain only, as `sinfo` does, also in
  the Slurm Detail **Partitions** table; Known issues lists the one case
  they get wrong. Earlier releases have this too.
- **ParallelCluster: every Cluster Logs panel failed** with `invalid input
  region __AWS_REGION__`. The installer substitutes the log group name and
  ARN in the dashboard's queries, and now the region too. Earlier releases
  have this too.
- **The Storage stat panels were empty.** cloudwatch-exporter stamped each
  sample with CloudWatch's time for it, about 11 minutes in the past
  because the exporter asks for data 10 minutes old by default, so
  Prometheus's instant queries, which look back 5 minutes, found nothing.
  `cloudwatch-exporter/config.yml` now sets `set_timestamp: false`, so
  Prometheus stamps the samples when it scrapes them. The values still lag
  CloudWatch by about 10 minutes, and the Storage graphs plot them at
  scrape time. Earlier releases have this too.
- **Single-value panels showed a second 0 next to their value.** A query
  of the form `X or vector(0)` returns X and a separate 0 whenever X has
  data. These panels now sum X first, so they show one value: on Cluster
  Summary, the node, CPU and job counts, **Idle CPU-hours (last 24h)** and
  **Jobs Over Time**; on Slurm Detail, **Failed (since boot)**,
  **Suspended**, **Controller Threads**, **DBD Agent Queue**, **Backfill
  Cycles (since boot)** and **Last Backfill Depth**.

### IAM
- **The least-privilege ParallelCluster policy didn't grant what the stack
  calls.** With only the rendered policy, cloudwatch-exporter couldn't read
  the FSx and EFS metrics of the Storage dashboard, the Cluster Logs
  dashboard couldn't run its Logs Insights queries, and the Grafana
  CloudWatch datasource health check failed (`cloudwatch:ListMetrics`
  denied). `iam/monitoring-head-node-policy.json` now grants
  `cloudwatch:ListMetrics` and `cloudwatch:GetMetricStatistics` in the
  cluster's region, `logs:StartQuery` and `logs:GetLogGroupFields` on the
  cluster's log groups, and `logs:DescribeLogGroups`, `logs:GetQueryResults`
  and `logs:StopQuery` in the cluster's region. It no longer grants what
  nothing calls: the CloudFormation and FSx statements,
  `ec2:DescribeVolumes`, `pricing:DescribeServices` and
  `logs:DescribeLogStreams`. If you created the policy from an earlier
  release, render it again and make the new document the default version:
  ```bash
  ./iam/render-policy.sh <cluster-name> <region> [account-id] [s3-bucket] > my-policy.json
  aws iam create-policy-version \
      --policy-arn arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name> \
      --policy-document file://my-policy.json --set-as-default
  ```
  `iam/README.md` lists each statement and what calls it.
- **The PCS permission list was incomplete and too broad.** The README now
  lists what the login node calls: `pcs:GetCluster`,
  `ec2:DescribeInstances`, `ssm:GetParameter`, `ssm:PutParameter` and
  `ssm:AddTagsToResource` on `/pcs/<cluster-id>/grafana/*`, `kms:Decrypt`
  through SSM, `pricing:GetProducts`, and `cloudwatch:ListMetrics` and
  `cloudwatch:GetMetricStatistics`. Compute node groups need only
  `pcs:RegisterComputeNodeGroupInstance`, which PCS itself requires.
  `ec2:CreateTags`, `ec2:DescribeVolumes` and `pcs:ListComputeNodeGroups`
  are no longer listed. Check your login node role against the new list.

### Documentation
- README: the ParallelCluster Quickstart puts the monitoring policy on the
  `HeadNode` only. Option A opens port 443 to your own address range
  instead of `0.0.0.0/0`, and says that `/prometheus/` and `/pushgateway/`
  return 403 there. The Architecture diagram marks the localhost-only
  services and adds cloudwatch-exporter, the Security section describes the
  credentials file and the services that listen on the network, and the
  Components table matches the pins.
- `docs/imds-secured-design.md` gives the credentials-file permissions and
  the containers that read it, says how Grafana's CloudWatch plugin gets
  the file's path, and no longer says that the credentials are limited to
  the monitoring policy.
- `docs/public-access.md`: through the ALB, `/prometheus/` and
  `/pushgateway/` return 403; use SSM port forwarding for them.
- `docs/custom-ami.md`: the default dcgm-exporter image covers B300, and is
  about 49 MB to download and about 150 MB on disk; the Compose plugin is
  about 34 MB.
- `iam/README.md` describes the new policy, and keeps it on the `HeadNode`.
- `parallelcluster-setup/pcluster.yaml` pins `v2.12` and no longer needs
  the apache2 workaround on Ubuntu 24.04.

### Upgrade notes
- **New clusters:** pin `v2.12` in both the `Script` URL and `Args`, as in
  `parallelcluster-setup/pcluster.yaml`. `latest` resolves to v2.12 once
  it is released.
- **Running clusters:** re-run the installer from v2.12 on the
  ParallelCluster head node or the PCS login node:
  ```bash
  tmp="$(mktemp)" &&
      curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v2.12/post-install.sh -o "${tmp}" &&
      sudo bash "${tmp}" v2.12
  ```
  Then replace the compute nodes, so that they run node_exporter v1.13.1
  and dcgm-exporter 4.9.0. Until they do, the GPU panels stay empty for
  them, because the dashboards query the DCGM 4.7 names. If your cluster
  config or user data pins an older ref, change it to `v2.12` first.
  Custom AMIs built for v2.11 hold the v2.11 images; rebuild them
  (`docs/custom-ami.md`) so that nodes don't pull the new images at boot.
- **Least-privilege policy:** render it again and create a new default
  version, as shown under IAM.
- **`DCGM_EXPORTER_IMAGE`:** remove an old override. If you need one, it
  must be dcgm-exporter 4.9.0 or later.

### Known issues
Found while preparing v2.12.
- **AWS PCS: CPUs Idle also counts the free CPUs of drained and down
  nodes**, which `sinfo` reports as other, because Slurm's per-partition
  series count them as idle. Earlier releases count them too. A draining
  node, one with the drain flag and jobs still running, counts under Nodes
  Allocated, and under Nodes Busy in the Slurm Detail Partitions table, as
  in Slurm's own counts, while `sinfo` shows it as draining.
  A node in several partitions counts once in each in the node and CPU
  panels.
- **AWS PCS: a drained node that is also down can count as idle.**
  Slurm's per-partition series don't say whether a drained node is idle
  or down, and the compatibility rules take drained nodes out of the idle
  count first. So in a partition that also has idle nodes, each drained
  down node makes Nodes Idle read one low and Nodes Down/Drain one high,
  in Cluster Summary and in the Slurm Detail Partitions table.
- **AWS PCS: Idle node-hours and Idle CPU-hours (last 24h) count
  powered-down nodes**, which have no instance. Slurm counts a
  powered-down node as idle in its per-partition series, and the
  compatibility rules have no power state that the panels could leave out.
  Earlier releases count them too.
- **ParallelCluster: the job counts read 0.** Earlier releases have this
  too. Cluster Summary **Jobs
  Running**, **Jobs Pending**, **Jobs Completed**, **Jobs Failed** and
  **Jobs Over Time**, and Slurm Detail **Total Pending Now**, **Total
  Running Now**, **Failed (since boot)** and **Suspended** read the
  `slurm_jobs_*` series, which the ParallelCluster Slurm exporter (rivosinc
  `prometheus-slurm-exporter` 1.8.0) doesn't export. On AWS PCS, Slurm
  exports them and the panels show data. The Slurm Detail **Top Users** and
  **Top Accounts** panels show the running and pending jobs per user and
  account on both platforms.

Seen in the v2.12 validation. Earlier releases have these too, and they
will be fixed in a later release:
- **ParallelCluster: HeadNode Details can open on a compute node.** The
  dashboard selects the first instance ID, in sort order, of all the nodes
  that Prometheus scrapes, not the head node, and its instance selector is
  hidden. In the v2.12 validation it opened on the head node on two of four
  clusters. On the other two it opened on a compute node that no longer had
  an instance: 7 and 16 of its 17 panels showed "No data", and the others
  showed that node's last values under the HeadNode title. To see the head
  node, add `&var-instance_id=<head node instance ID>` to the dashboard's
  URL.
- **ParallelCluster: Compute Node Details can open on a node's previous
  instance.** When a node name moves to a new instance, as when
  ParallelCluster replaces a static node, the name maps to both instances
  for some time, and the dashboard selects the first instance ID in sort
  order. The link from the Compute Node List passes only the node name. If
  the old instance comes first, most panels show "No data": 23 of 25 in the
  v2.12 validation, 74 minutes after the replacement. Add
  `&var-node_instance_id=<instance ID>` to the dashboard's URL, with the
  Instance ID that the Compute Node List shows.
- **Idle node-hours and Idle CPU-hours (last 24h) overstate idle
  capacity.** Both panels average the idle count over the 5-minute steps of
  the last 24 hours that have a value, then multiply by 24. A step has no
  value when no node, or no CPU, is idle (ParallelCluster), and when
  Prometheus has no data for it yet, as in the first 24 hours of a head or
  login node (both platforms). Measured in the v2.12 validation: on the
  example cluster in `parallelcluster-setup/pcluster.yaml`, after one
  25-minute job, Idle node-hours read 24.0 where its 5-minute samples add
  up to 0.25, and Idle CPU-hours read 17.6 against 0.92. On AWS PCS, on a
  login node with 35 minutes of data, Idle node-hours read 10.3 against
  0.25.
- **Storage: the EFS Storage Bytes graph has no Infrequent Access line.**
  Its query asks for `storage_class="InfrequentAccess"`, but CloudWatch,
  and so cloudwatch-exporter, names that storage class `IA`. The Total and
  Standard lines are correct.

This release was validated live on 2026-11-26. On ParallelCluster 3.16.3:
Amazon Linux 2023 (the head node with `Imds.Secured`, and CPU and GPU
nodes, T4 and L4, on the stock AMI and on custom AMIs built with
`build-ami.sh`), Ubuntu 24.04 (the head node, and CPU and T4 GPU nodes),
the example cluster in `parallelcluster-setup/pcluster.yaml` with only the
least-privilege policy, and a v2.11 cluster upgraded in place as the
Upgrade notes say. On AWS PCS: Slurm 25.11 (login and CPU nodes on the
AL2023 sample AMI, and a GPU node on the PCS-ready DLAMI), upgraded in
place to 26.05, before and after the nodes were replaced.

## v2.11 — 2026-11-25

Keeps secrets out of the install trace, speeds up compute-node boot on
custom AMIs, and corrects the docs. Includes the #55 GPU metrics fix that
shipped in v2.10.3. No breaking changes; the install log is now readable by
root only. Problems that validation found, which earlier releases share, are
listed under Known issues at the end.

### Security
- **The install trace exposed the Grafana admin password and the Cognito
  client secret** (v2.0 through v2.10.3). `post-install.sh` runs the
  installer under `bash -x`. The trace printed the generated Grafana admin
  password and, when Cognito SSO is configured, the Cognito JSON with the
  app client secret. It was written to:
  - `/var/log/parallelcluster-monitoring-install.log`, which was
    world-readable (0644);
  - on ParallelCluster, the head node's `/var/log/cfn-init.log`, which ships
    to CloudWatch Logs by default and is shown in the cfn-init panel of the
    Cluster Logs dashboard;
  - on AWS PCS, the login node's `/var/log/cloud-init-output.log`.

  So local users on the head or login node, principals that can read the
  cluster's CloudWatch log group, and Grafana users who can open the Cluster
  Logs dashboard (v2.7 and later) could read both secrets. With Cognito SSO,
  that includes every user who can sign in, because Grafana creates an
  account on first sign-in. Deleting a ParallelCluster cluster doesn't end
  the exposure: ParallelCluster keeps the cluster's log group
  (`/aws/parallelcluster/<cluster>-<timestamp>`) unless the cluster config
  sets `DeletionPolicy: Delete` under `Monitoring/Logs/CloudWatch`, and the
  group keeps its events for 180 days by default. v2.11 suspends the trace
  around the code that handles the two secrets, keeps the rest of the
  trace, and makes the install log readable by root only, also when it
  replaces a log from an older version.

#### If you deployed v2.0 through v2.10.3

In these commands, `<platform>` is `parallelcluster` or `pcs`, and
`<cluster>` is the cluster name (on PCS, the cluster ID). Run the `aws`
commands with credentials for the cluster's account.

1. **Rotate the Grafana admin password.**
   ```bash
   aws ssm put-parameter --region <region> --overwrite --type SecureString \
       --name "/<platform>/<cluster>/grafana/admin-password" \
       --value "$(openssl rand -hex 16)"
   ```
   `grafana-password-refresh.timer` on the head/login node applies the new
   value within 5 minutes. To apply it at once, run
   `sudo systemctl start grafana-password-refresh.service` on that node.
   Also check Grafana's users and service accounts for entries you didn't
   create.
2. **If you use Cognito SSO, rotate the app client secret.** An app client
   holds at most two secrets, and Cognito accepts both until you delete
   one. So add a new secret, load it on every node that uses the app
   client, check each node, and only then delete the old secret.
   - **2a. Add a new secret and store it.** In `PARAMS`, list the Cognito
     parameter of every cluster that uses this app client, one quoted entry
     per cluster, so that they all get the same new secret. Fill in the
     first four lines, then run the block unchanged, in bash or zsh, with
     `aws`, `jq` and `sha256sum` installed:
     ```bash
     REGION=<region>
     POOL_ID=<pool-id>
     CLIENT_ID=<client-id>
     PARAMS=("/<platform>/<cluster>/grafana/cognito")
     (
         set -euo pipefail
         printf '' | sha256sum >/dev/null
         for p in "${PARAMS[@]}"; do
             json=$(aws ssm get-parameter --region "${REGION}" --name "${p}" \
                 --with-decryption --query Parameter.Value --output text)
             jq -e --arg c "${CLIENT_ID}" '.client_id == $c' <<<"${json}" >/dev/null ||
                 { echo "Stopped: ${p} is not for client ${CLIENT_ID}" >&2; exit 1; }
         done
         new_secret=$(aws cognito-idp add-user-pool-client-secret \
             --region "${REGION}" --user-pool-id "${POOL_ID}" \
             --client-id "${CLIENT_ID}" --output json |
             jq -er '.ClientSecretDescriptor.ClientSecretValue')
         [ -n "${new_secret}" ]
         new_hash=$(printf '%s' "${new_secret}" | sha256sum)
         echo "sha256 of the new secret: ${new_hash%% *}"
         for p in "${PARAMS[@]}"; do
             json=$(aws ssm get-parameter --region "${REGION}" --name "${p}" \
                 --with-decryption --query Parameter.Value --output text)
             json=$(jq -c --arg s "${new_secret}" '.client_secret = $s' <<<"${json}")
             aws ssm put-parameter --region "${REGION}" --overwrite \
                 --type SecureString --name "${p}" --value "${json}" >/dev/null
             echo "Stored the new secret in ${p}"
         done
     )
     ```
     The block checks the tools and every parameter before it changes
     anything, and stops at the first error. If it stops before it prints
     the hash, nothing has changed. If it stops after that, the app client
     has a new secret that no node uses yet: delete the newest secret with
     the commands in 2d, then run the block again. If
     `add-user-pool-client-secret` fails because the app client already has
     two secrets, finish or undo that earlier rotation first.
   - **2b. Load the new secret on each node.** On each head or login node
     of the clusters in `PARAMS`, re-run the installer, then restart
     Grafana, which reads the secret only when it starts. On v2.6.4 and
     later, the installer is in `/opt`:
     ```bash
     sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
     sudo docker restart grafana
     ```
     On v2.0 through v2.6.3, it is in the home directory of the cluster's
     default OS user (`<cluster-user>`, such as `ec2-user` or `ubuntu`):
     ```bash
     sudo bash /home/<cluster-user>/aws-parallelcluster-monitoring/installer/install.sh
     sudo docker restart grafana
     ```
   - **2c. Check each node.** The installer must print
     `Cognito env file written to /run/grafana-secrets/cognito.env`, and
     this command must print the hash from 2a:
     ```bash
     sudo sha256sum /run/grafana-secrets/cognito-client-secret
     ```
     Signing in through Cognito doesn't show which secret a node uses,
     because Cognito accepts both secrets until you delete one.
   - **2d. Delete the old secret** once every node passes 2c. The list shows
     each secret's ID and creation date; delete the older one:
     ```bash
     aws cognito-idp list-user-pool-client-secrets --region <region> \
         --user-pool-id <pool-id> --client-id <client-id> \
         --query 'ClientSecrets[].[ClientSecretId,ClientSecretCreateDate]' --output text
     aws cognito-idp delete-user-pool-client-secret --region <region> \
         --user-pool-id <pool-id> --client-id <client-id> --client-secret-id <older-id>
     ```
3. **Remove the old copies of the trace.** After steps 1 and 2 they hold
   only revoked values.
   - On the head/login node, delete the old install log:
     `sudo rm -f /var/log/parallelcluster-monitoring-install.log`.
   - On ParallelCluster, the head node's `/var/log/cfn-init.log` and its
     `<hostname>.<instance-id>.cfn-init` stream in the cluster's log group
     (`/aws/parallelcluster/<cluster>-<timestamp>`) hold the trace. To
     remove the stream:
     ```bash
     aws logs describe-log-streams --region <region> --log-group-name <log-group> \
         --query "logStreams[?ends_with(logStreamName, '.cfn-init')].logStreamName" --output text
     aws logs delete-log-stream --region <region> --log-group-name <log-group> \
         --log-stream-name <stream>
     ```
   - On AWS PCS, the login node's `/var/log/cloud-init-output.log` holds the
     same trace.
4. **If you deleted a ParallelCluster cluster that ran v2.0 through
   v2.10.3, clean up what it left behind.** The installer's SSM parameters
   are not part of the cluster stack, so they survive the deletion. A new
   cluster with the same name reuses the stored admin password, also on
   v2.11.
   - Before you reuse the cluster name, delete the stored password, or
     rotate it with step 1 once the new cluster is running:
     ```bash
     aws ssm delete-parameter --region <region> \
         --name "/parallelcluster/<cluster>/grafana/admin-password"
     ```
   - If the cluster used Cognito SSO and its app client still exists,
     rotate the app client's secret once, with step 2. If a running cluster
     uses the app client, for example a new cluster with the same name, run
     all of step 2 once for that app client, with 2b and 2c on the running
     cluster; if you already did that in step 2, there is nothing more to do
     for the secret. If no running cluster uses the app client, run only
     2a, with the deleted cluster's Cognito parameter in `PARAMS`, and then
     2d.
   - Delete the retained log group, or only its head node's `*.cfn-init`
     stream with the commands in step 3. Each earlier cluster with that name
     left a group named `/aws/parallelcluster/<cluster>-<timestamp>`. The
     prefix also lists clusters whose names start with `<cluster>-`, so
     check the names before you delete:
     ```bash
     aws logs describe-log-groups --region <region> \
         --log-group-name-prefix "/aws/parallelcluster/<cluster>-" \
         --query 'logGroups[].logGroupName' --output text
     aws logs delete-log-group --region <region> --log-group-name <log-group>
     ```
5. **Use v2.11 from now on.** `latest` resolves to v2.11 once it is
   released; pin `v2.11` in both the `Script` URL and `Args` to make that
   explicit. If you re-run `post-install.sh` on an existing head or login
   node, use v2.11 or later: older versions write the Cognito secret to the
   trace again.

### Added
- **Custom compute-node AMI guide + tooling.** `docs/custom-ami.md` documents
  building a ParallelCluster custom AMI with the monitoring stack pre-baked so
  compute nodes stop doing network-bound install work on every scale-up.
  Ships `parallelcluster-setup/build-ami.sh` (resolves the official base AMI
  and runs `pcluster build-image`), the CPU/GPU build templates
  (`build-image-cpu.yaml` / `build-image-gpu.yaml`), and an EC2 Image Builder
  component (`build-custom-ami-component.sh`) that reuses the installer's own
  OS scripts and pre-pulls the pinned images from `compose/*.yml`.

### Changed
- **Idempotent Docker/Compose bootstrap.** The AL2/AL2023 OS scripts fetched
  the ~32 MB Docker Compose plugin binary with `curl` on every boot. The
  pinned version now lives in `installer/common.sh` and
  `install_compose_plugin_binary()` skips the download when that version is
  already present.
- **Pre-baked-AMI fast path.** `installer/install.sh` now skips the whole
  per-OS bootstrap when the docker daemon + compose plugin are already usable
  (custom AMI or a prior run), via `docker_runtime_ready()`. The skipped
  bootstrap is also what installs `jq` and `bc`, so on head and login nodes
  the fast path installs whichever of them is missing: the Cognito setup and
  the credential refresh need `jq`, and the cost metrics need `bc`. It makes no
  package-manager call when both are present, and compute nodes skip this
  step.

### Fixed
- **Two landing-page quick links pointed at missing dashboards.** The
  Compute Node List and Cluster Costs links used dashboard UIDs that no
  longer exist. They now open `compute-node-list` and `cluster-costs`.

### Documentation
- **The README's complete example now boots.** It linked
  `test-clusters/pc-cluster.yaml`, which downloads the installer from a
  branch that doesn't exist (HTTP 404). It now links
  `parallelcluster-setup/pcluster.yaml`, refreshed and pinned to `v2.11` in
  both `Script` and `Args`. The dead branch refs in `test-clusters/` now
  point at `main`.
- **Supported platforms.** ParallelCluster 3.14–3.16; 3.10–3.13 are past
  their AWS end-of-support date. Amazon Linux 2 only on 3.14–3.15, because
  ParallelCluster 3.16 dropped it. On AWS PCS, Ubuntu 22.04/24.04 PCS AMIs,
  such as the PCS-ready DLAMI (Ubuntu 24.04), are listed next to the AL2023
  sample AMIs.
- **Custom-AMI guide.** `docs/custom-ami.md` no longer claims that a custom
  AMI removes every per-boot network dependency. Nodes still download the
  installer from GitHub on every boot, and GPU nodes still contact the
  NVIDIA repository and restart Docker. The guide also states that the fast
  path needs v2.11 or later, and gives the measured `dcgm-exporter` image
  size (about 142 MB to download, about 410 MB on disk) instead of
  "~1.4 GB".

Validated live on ParallelCluster 3.15.1 / Amazon Linux 2023 (July 2026): a
custom-AMI CPU node reached `node-exporter`-running ~17 s faster than a
stock-AMI control with zero Compose downloads and zero image pulls at boot;
a GPU node served both `node-exporter` and the `dcgm-exporter` image (about
410 MB on disk) from the pre-baked cache with zero pulls. This release was
validated again on ParallelCluster 3.16.3 with Amazon Linux 2023 (the head
node, and CPU and GPU nodes on the stock AMI and on custom AMIs) and on AWS
PCS with Slurm 25.11 (login and CPU nodes on the AL2023 sample AMI, and a GPU
node on the PCS-ready DLAMI). Ubuntu 24.04 head nodes on ParallelCluster need
the workaround under Known issues.

### Known issues
These problems were found while validating v2.11. Earlier releases have them
too; none comes from a v2.11 change. They are planned to be fixed in the next
release (v2.12).

- **ParallelCluster, Ubuntu 24.04 head node: the landing page and Grafana
  are unreachable.** The official ParallelCluster Ubuntu 24.04 AMIs (checked
  on 3.15.1 and 3.16.3) run `apache2` on port 80. The monitoring `nginx`
  container uses the host network, so it can't bind port 80 and keeps
  restarting; `sudo docker logs nginx` shows
  `bind() to 0.0.0.0:80 failed (98: Address in use)`. The install still
  reports success and the cluster reaches `CREATE_COMPLETE`. Compute nodes
  aren't affected. On the head node, stop and disable `apache2`, then
  restart `nginx`:
  ```bash
  sudo systemctl disable --now apache2
  sudo docker restart nginx
  ```
  If you use `apache2` on the head node, move it off ports 80 and 443
  instead.
- **AWS PCS: a node's install can fail with "Cannot detect platform".** The
  platform check pipes the instance's tag list into `grep -q` under
  `set -o pipefail`. When `grep` exits early, `SIGPIPE` can kill the `echo`
  that feeds it, and the check fails even though the `aws:pcs:cluster-id`
  tag is present. This happened on 1 of 4 PCS node boots during validation.
  The install stops, so the node runs none of the monitoring containers, and
  `/var/log/parallelcluster-monitoring-install.log` ends with a
  `Cannot detect platform` error. Re-run the installer on that node:
  ```bash
  sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
  ```
- **AWS PCS: the job-to-node mapping is empty.** On the login node,
  `slurm-job-nodes.service` fails on every run. It looks for `squeue` in
  `/opt/slurm/bin`, `/opt/aws-pcs/slurm/bin` and the service's `PATH`, but
  PCS installs it in `/opt/aws/pcs/scheduler/slurm-<version>/bin`. So the
  **Job ID** and **Job Name** columns of the Compute Node List stay empty on
  PCS. There is no tested workaround.
- **Some dashboard panels stay empty, because their queries don't match the
  metrics the stack collects:**
  - Compute Node List, on every platform: the **Load / Core** column. Its
    query divides `node_load1` by a per-node CPU count without
    `on(instance_id)`, so no series match.
  - ParallelCluster: Cluster Summary **Top users (CPUs allocated)**, and
    Slurm Detail **Top Users**, **Top Accounts** and the usage series of
    **Account Quota Utilization**. These panels filter on `alloc|mix` or on
    lowercase `running`/`pending`, but the Slurm exporter (rivosinc 1.8.0)
    reports uppercase job states such as `state="RUNNING"`. It also doesn't
    export the per-user and per-account memory series that some of them
    use.
  - ParallelCluster: Slurm Detail **Backfill Cycles per Minute**. The Slurm
    exporter reports no backfill metrics, so the other two backfill panels
    show 0.

## v2.10.3 — 2026-11-25

GPU metrics fix, backported from `main`. Patch on top of v2.10.2. No breaking
changes. Changes one file (`compose/compute.gpu.yml`).

### Fixed
- **GPU nodes exported zero `DCGM_*` metrics** (#55). The `nvidia-dcgm`
  container started but had no NVML inside: the runtime registered by
  `nvidia-ctk runtime configure` is not the default, and the Compose
  `deploy.resources` device reservation did not inject the GPU, so
  dcgm-exporter logged "NVML doesn't exist on this system" and every GPU
  panel stayed empty. `compose/compute.gpu.yml` now pins
  `runtime: nvidia` on the dcgm-exporter service.

## v2.10.2 — 2026-06-22

Prometheus EC2 service-discovery credential-rotation fix. No breaking changes.
Changes one file (`custom-metrics/refresh-ec2-credentials.sh`).

### Fixed
- **Prometheus EC2 service discovery silently stopped finding compute nodes
  ~6h after container start.** `refresh-ec2-credentials.sh` restarted
  `cloudwatch-exporter` and `grafana` on IMDS key rotation but not
  `prometheus`, on the (incorrect) assumption that Prometheus re-reads the
  credentials file on every `ec2_sd` refresh. It does not: the AWS SDK for
  Go used by `ec2_sd_config` reads `AWS_SHARED_CREDENTIALS_FILE` once at
  startup and caches the provider in-process, so when the IMDS role token
  expires (~every 6h) `DescribeInstances` fails with `RequestExpired`
  (misreported as a clock-skew error) and EC2 service discovery drops every
  EC2-discovered target — node-exporter (`:9100`) and dcgm-exporter
  (`:9400`) — so the node/GPU/EFA dashboards go blank. The login/head-local
  static targets (Slurm exporter, HeadNode node-exporter) keep reporting, so
  Grafana still looks healthy and the breakage is easy to miss. `prometheus`
  is now restarted alongside the other two AWS-credential consumers on key
  rotation, and only when the access key actually changed, so there is no
  extra churn (~4 restarts/day; ~1s downtime, TSDB persists via volume). (#53)

## v2.10.1 — 2026-06-12

RES tag correction. Patch on top of v2.10.

### Fixed
- **RES Node List: removed the always-empty Owner column.** v2.10 sourced an
  Owner column from a `res:Owner` instance tag, but RES does not tag VDI
  instances with the desktop owner — the owner is held in RES's database
  (`idea_session_owner`), not as an EC2 tag (confirmed against the RES source,
  `aws/res`). The column would have been permanently blank. The list now shows
  **Project** (`res:Project`, which RES propagates to every project instance)
  and **Desktop** (the instance `Name` tag) for attribution. The `res_owner`
  relabel was dropped from `prometheus/prometheus-res.yml`.

## v2.10 — 2026-06-12

Amazon RES (Research and Engineering Studio) VDI monitoring, plus a GPU
clock-unit fix. No breaking changes; RES support is fully opt-in and inert
unless `RES_ENVIRONMENT_NAME` is set.

### Added
- **RES desktop monitoring.** RES VDI desktops can now be monitored on the
  same stack already running on a ParallelCluster/PCS head node. They are
  treated as compute nodes (node_exporter + dcgm-exporter on GPU desktops)
  and discovered by their `res:EnvironmentName` tag. (#52)
  - `prometheus/prometheus-res.yml`: a `res_instances` scrape job
    (ports 9100 + 9400) that filters on `tag:res:EnvironmentName` and
    relabels matched instances with a constant `instance_name="RES"`, plus
    `res_project` / `res_owner` / `res_desktop` labels from RES tags. The
    installer appends and templates this snippet **only** when
    `RES_ENVIRONMENT_NAME` is set on the monitoring node — no-op otherwise.
  - `grafana/dashboards/res-node-list.json` (**RES Node List**): fleet table
    of RES desktops — Owner, Project, Instance Type, CPU/Mem/GPU/Disk gauges,
    network, uptime — with click-through to per-node details. GPU% surfaces
    idle GPU desktops for rightsizing (e.g. an overprovisioned g5.48xlarge).
  - `grafana/dashboards/res-node-details.json` (**RES Node Details**):
    per-desktop deep-dive, mirroring Compute Node Details.
  - `installer/platform/res.sh` + platform detection: `post-install.sh` can
    run on a RES desktop as a compute node, detected via `RES_ENVIRONMENT_NAME`
    or the `res:EnvironmentName` IMDS instance tag. Wire it into the RES
    project launch script.

### Fixed
- **GPU Details: SM/Memory clock graphs showed Hz instead of GHz.** The two
  timeseries clock panels applied Grafana's `hertz` unit to the raw DCGM
  value, which is reported in **MHz** — so ~1980 MHz rendered as ~2 kHz. They
  now scale by `1e6` before the unit is applied, matching the (already
  correct) stat panels. `dcgm/counters.csv` documents both clocks as MHz.

## v2.9.1 — 2026-06-04

GPU image configurability. No breaking changes. Contributed by
[@DaisukeMiyamoto](https://github.com/DaisukeMiyamoto), validated on real
B300 (p6-b300) and B200 (p6-b200) hardware.

### Added
- `compose/compute.gpu.yml`: the dcgm-exporter image is now overridable via
  the `DCGM_EXPORTER_IMAGE` environment variable, defaulting to the existing
  `4.2.0-4.1.0-ubuntu22.04` pin. The installer exports it (empty when unset,
  so the inline compose default applies) before the GPU `docker compose up`.
  Lets newer GPUs that need DCGM ≥ 4.4.0 (e.g. B300) run a capable build —
  supplied by digest to bypass the Docker 29.x OCI-index pull failure (#47) —
  without forking. Fully backward compatible. (#50 via #51)
- README: documented the `DCGM_EXPORTER_IMAGE` override (by-digest example)
  in the compute-node launch-template section.

## v2.9 — 2026-06-04

Grafana 11 → 13 upgrade. The deferred major bump from the v2.8 dependency
refresh, handled as its own release given the two-major jump.

### Changed
- Grafana `11.2.2` → `13.0.2`.

### Fixed
- **Installer: platform dashboards never deployed on ParallelCluster.**
  The dashboard-deploy step copied from `grafana/dashboards/${PLATFORM}`,
  but `PLATFORM` is `parallelcluster` while the subdir is named
  `pcluster`. The copy silently no-op'd (hidden by `2>/dev/null`) and the
  follow-up `rm -rf` then deleted `pcluster/`, so `logs.json` (Cluster
  Logs) and `head-node-details.json` (HeadNode Details) were lost on every
  clean PC install. PCS was unaffected (`PLATFORM=pcs` matched `pcs/`).
  Now maps `parallelcluster`→`pcluster`. (Surfaced during Grafana 13
  validation; v2.7 appeared to work only because those dashboards were
  hand-deployed during that session.)

### Compatibility audit
- No Angular panels (removed in v12): all dashboards use modern React
  panel types (timeseries, stat, table, gauge, bargauge, logs); schema
  version 39 throughout.
- No legacy alerting (removed in v11/v12) — this project ships no alert
  rules.
- Datasources are file-provisioned and referenced by name, so the v13
  removal of deprecated numeric-id data source APIs and the RBAC/Terraform
  data-source-permission changes do not apply.
- Leftover `valueName` keys on a few `stat` panels are harmless dead
  fields (the live config is in `options.reduceOptions`); left as-is.
- Grafana `GF_*` env vars and Cognito OAuth keys unchanged across 11→13.

## v2.8 — 2026-06-04

Dependency refresh. Bumps the low-risk pinned components to current
upstream releases. No functional changes. Grafana is intentionally held
at 11.2.2 (the 11→13 jump needs a separate dashboard-compatibility pass)
and DCGM exporter stays at 4.2.0-4.1.0 (Docker 29.x pull constraint, #47;
configurability tracked in #50).

### Changed
- Prometheus `v3.1.0` → `v3.12.0`
- node_exporter `v1.9.0` → `v1.11.1` (all compose files)
- Pushgateway `v1.11.2` → `v1.11.3`
- Docker Compose plugin `v2.29.7` → `v5.1.4` (AL2 / AL2023 binary install;
  Ubuntu/RHEL continue to use the distro `docker-compose-plugin` package)
- README Components table synced; dropped stale "v2" wording from the
  Compose label and installer comments.

## v2.7 — 2026-06-03

EFA fabric metrics and a searchable CloudWatch Logs dashboard. No breaking
changes. Closes the main gaps identified against the AWS HPC blog's
`observability_for_pcs` solution.

### Added
- **EFA hardware counters** via a new textfile collector
  (`custom-metrics/efa-metrics.sh` + `systemd/efa-metrics.{service,timer}`).
  node_exporter's `--collector.infiniband` only reads the standard IB
  `counters/` directory; the EFA-specific counters
  (RDMA read/write bytes, SRD retransmits, work-request errors) live in
  `/sys/class/infiniband/<dev>/ports/<port>/hw_counters/`, which it does
  not read. The collector surfaces them as `node_amazonefa_*` metrics
  (matching the upstream awsome-distributed-training EFA exporter names),
  scraped via node_exporter's textfile collector on compute and head/login
  nodes. Emits an empty file on non-EFA instances (no-op).
- **Compute Node Details**: four new EFA panels — RDMA Read Throughput,
  RDMA Write Throughput, SRD Retransmitted Packets, and Work-Request
  Errors — alongside the existing bandwidth/packet-rate panels. The
  existing bandwidth/packet panels were also migrated from the stock
  `node_infiniband_*` metrics to `node_amazonefa_*`: on real EFA hardware
  node_exporter's infiniband collector emits no `node_infiniband_*`
  series, so those panels previously stayed empty on EFA instances.
- New **Cluster Logs** dashboard (`grafana/dashboards/pcluster/logs.json`,
  ParallelCluster only): searchable CloudWatch Logs for slurmctld, slurmd,
  clustermgtd, computemgtd, cfn-init, and cloud-init, plus an all-streams
  panel. Includes a `log_group` picker (CloudWatch `logGroups` template
  variable, auto-discovers `/aws/parallelcluster/*`) and a free-text
  filter — no per-cluster token substitution needed. Replaces the old
  `logs.json.disabled` stub.

### Changed
- `compose/compute.yml` and `compose/compute.gpu.yml`: node_exporter now
  runs the textfile collector (`--collector.textfile`) so EFA metrics are
  scraped on compute nodes (head node already had it).
- `compose/head.yml`: the Grafana container now mounts the host-refreshed
  AWS credentials file (`/run/prometheus-ec2-creds`) so the CloudWatch
  datasource can read Logs under `Imds.Secured=true`.
- `custom-metrics/refresh-ec2-credentials.sh`: the credentials file is now
  world-readable (0644, tmpfs-only) so all three consumer containers can
  read it — prometheus (uid 65534), cloudwatch-exporter (uid 0), and
  grafana (uid 472/gid 0). The previous `root:65534 0640` blocked Grafana.
- `grafana/datasources/datasource.yml`: CloudWatch `defaultRegion` is now
  substituted from the cluster region (was hardcoded to an invalid
  `us-east`); the installer also `sed`s `__AWS_REGION__` here.
- `installer/install.sh`: on ParallelCluster, wires the Cluster Logs
  dashboard to the cluster's CloudWatch log group by substituting the log
  group name (from `/etc/chef/dna.json`) and ARN (built from region +
  account). Drops the dashboard if logging is disabled.

### Notes
- EFA metrics require EFA-capable instances (p4/p5/hpc6a/c5n/...). The
  required CloudWatch Logs IAM permissions are already in
  `iam/monitoring-head-node-policy.json`.
- `node_amazonefa_*` counters intentionally omit the Prometheus `_total`
  suffix to stay name-compatible with the upstream EFA node exporter.
- The Logs dashboard pins the log group ARN at install time rather than
  using a template variable: Grafana's CloudWatch logs query requires the
  ARN, and the PC log group name carries a creation-timestamp suffix that
  can't be hardcoded.
- Validated end-to-end on a live PC cluster (hpc8a.96xlarge + g6e.16xlarge,
  both EFA-enabled): EFA `node_amazonefa_*` metrics scraped with correct
  `instance_id` labels, and the Logs dashboard panels return slurmctld /
  slurmd / computemgtd rows.

## v2.6.5 — 2026-06-03

GPU monitoring fixes for AWS PCS on Docker 29.x. No breaking changes.
Contributed and validated on real PCS GPU hardware by
[@DaisukeMiyamoto](https://github.com/DaisukeMiyamoto).

### Fixed
- `compose/compute.gpu.yml`: repin dcgm-exporter from
  `4.5.2-4.8.1-ubuntu22.04` to `4.2.0-4.1.0-ubuntu22.04`. From tag
  4.2.3 onward NVCR publishes an OCI image index with attestation/SBOM
  manifests that Docker 29.x cannot pull (`error from registry:
  Incorrect Repository Format`), leaving GPU compute nodes with no
  dcgm-exporter and empty GPU dashboards. `4.2.0-4.1.0` is the newest
  tag whose manifest is a plain Docker manifest-list v2; it pulls
  cleanly on Docker 29.x and emits the same `DCGM_FI_DEV_*` fields the
  dashboards use. (#47 via #49)
- `grafana/dashboards/gpu-health.json`: remove the "GPUs with thermal
  throttle" and "GPUs with power throttle" summary tiles. They counted
  `rate(DCGM_FI_DEV_*_VIOLATION[1h]) > 0`, but those are monotonic
  accumulated-throttle-time counters, so any GPU that has ever
  throttled reads non-zero — healthy H100s were flagged red essentially
  always (16/16 on an idle cluster). The per-node throttle time-series
  panels below are kept as relative trends. (#47 via #49)

### Notes
- The earlier GPU Health XID summary-tile false-positive (also #47) was
  fixed in v2.6.4: `count_over_time(DCGM_FI_DEV_XID_ERRORS[1h]) > 0`
  (sample count, always true) → `max_over_time(...) > 0`.

## v2.6.4 — 2026-06-03

AWS PCS reliability fixes. No breaking changes. Contributed and
validated on real PCS hardware by
[@DaisukeMiyamoto](https://github.com/DaisukeMiyamoto).

### Fixed
- `prometheus/prometheus-pcs.yml`: fix Login Node dashboard HTTP 422
  (`many-to-many matching not allowed`). A PCS-managed login node
  carries the `aws:pcs:cluster-id` tag, so it was discovered by both
  the static `login_node` job and EC2 service discovery, producing
  duplicate `node_uname_info` series for one `instance_id` that broke
  the dashboard `* on(instance_id) group_left(...)` joins. Node-type
  selection now keys on the existing `monitoring-role` tag and drops
  `monitoring-role=login` from EC2 SD, so the login node is scraped
  only once. (#45 via #46)
- First-boot `Stale file handle` race: the installer extracted,
  `chown`ed, and `sed`ed the monitoring tree under the shared `/home`
  filesystem (FSx/NFS on PCS). Concurrent login + compute bootstrap
  clobbered each other's inodes, intermittently failing with
  `error reading input file: Stale file handle` and leaving nodes
  unmonitored. The tree now installs on node-local `/opt`
  (`post-install.sh`, `installer/install.sh`); compose bind-mounts
  resolve via a `__MONITORING_HOME__` token and the per-platform
  compose env file is dropped. (#48)

### Changed
- node-type selection on PCS is now decoupled from the user-facing
  `Name` tag — `Name` is free for arbitrary operator use. Everything
  left in EC2 SD after the `monitoring-role=login` drop is reported as
  `instance_name=Compute`. Backward compatible: nodes without a
  `monitoring-role` tag are treated as compute, and legacy
  `Name=Compute` nodes resolve to the same value.

## v2.6.3 — 2026-05-31

Ubuntu support for AWS PCS AMIs. No breaking changes. Contributed and
validated on the PCS Ubuntu 24.04 DLAMI base by
[@DaisukeMiyamoto](https://github.com/DaisukeMiyamoto).

### Fixed
- Enable a clean install on Ubuntu-based PCS AMIs, where the OS user is
  `ubuntu` rather than `ec2-user`:
  - `installer/install.sh`: remove an illegal top-level `local`
    declaration in the PCS login-node branch. Under Ubuntu's bash with
    `set -euo pipefail` this raised `local: can only be used in a
    function` and aborted the install (AL2023's environment happened to
    tolerate it).
  - `installer/platform/pcs.sh` and `post-install.sh`: auto-detect the
    platform user (`ubuntu` when `/home/ubuntu` exists and the `ubuntu`
    user is present, otherwise the existing `ec2-user` default).

### Notes
- Fully backward compatible with Amazon Linux 2023: when `/home/ubuntu`
  is absent, the `ec2-user` default is preserved. No changes to the
  ParallelCluster (`pcluster`) code path. (#43 via #44)

## v2.4 — 2026-05-13

DCGM coverage expansion. New GPU Health dashboard plus the Datacenter
Profiling (DCP) metrics that ML workloads need to see whether tensor
cores are doing useful work. No breaking changes.

### Added
- New **GPU Health** dashboard (`grafana/dashboards/gpu-health.json`,
  24 panels) — fault-focused view distinct from the workload-focused
  GPU Node Details:
  - Cluster-wide health summary: GPUs with XID / thermal throttle /
    power throttle / row-remap-failure (last hour)
  - XID error rate timeseries + recent-XID-events table
  - Throttle violations: thermal, power, sync-boost, board limit,
    reliability — all with per-GPU breakdown
  - Memory health: ECC SBE/DBE rates, retired pages (SBE/DBE/pending),
    remapped rows (correctable/uncorrectable), row-remap failure flag
  - Interconnect errors: NVLink CRC FLIT/DATA, replay, recovery; PCIe
    replay counter
- **GPU Node Details** ("Compute Pipeline Activity" row): SM Active /
  SM Occupancy stats, Tensor pipe activity, DRAM activity, per-precision
  pipe activity (FP64 / FP32 / FP16). Tells ML users whether the
  tensor cores they're paying for are actually being utilized.
- New `dcgm/counters.csv` — bind-mounted into the dcgm-exporter
  container via `compose/compute.gpu.yml`. Inherits the dcgm-exporter
  defaults and enables (currently commented out by default upstream):
  - All throttle/violation counters (power, thermal, sync_boost,
    board_limit, reliability, low_util)
  - ECC counters (single + double bit, volatile + persistent)
  - Retired-page counters (SBE / DBE / pending)
  - NVLink replay error counter (other NVLink errors were already on)
  - DCP profiling: `SM_ACTIVE`, `SM_OCCUPANCY`, `PIPE_TENSOR_ACTIVE`,
    `PIPE_FP64/FP32/FP16_ACTIVE`, `DRAM_ACTIVE`
  - `PCIE_REPLAY_COUNTER`, `TOTAL_ENERGY_CONSUMPTION`
- Cross-dashboard links: GPU Node Details → GPU Health, GPU Health →
  GPU Node Details + GPU Node List.

### Changed
- `installer/install.sh`: GPU compute branch now substitutes
  `__MONITORING_DIR__` in `compose/compute.gpu.yml` and passes the
  `cfn_cluster_user` env (parity with the head node compose
  invocation). Required for the new dcgm counters bind-mount.

### Notes
- Profiling metrics (`DCGM_FI_PROF_*`) require Volta+ GPUs. All current
  AWS GPU instances (p3/p4/p5/g4dn/g5/g6) qualify; older p2 instances
  will simply not report them.
- All 58 PromQL expressions in the new and modified dashboards (excluding
  pre-existing `$__interval` Grafana-templated queries) pass
  `promtool check rules` validation.
- The XID code surfaced by `DCGM_FI_DEV_XID_ERRORS` is the raw NVIDIA
  XID number — refer to the
  [NVIDIA XID error guide](https://docs.nvidia.com/deploy/xid-errors/)
  for what each code means. Common ones to investigate first: 31 (GPU
  memory page fault), 43 (GPU stopped processing), 48 (DBE error),
  63/64/65 (row remap related), 79 (GPU has fallen off the bus).

## v2.3 — 2026-05-13

Slurm coverage expansion. New dashboard plus partition/user/account/scheduler
metrics on the existing Cluster Summary. No breaking changes.

### Added
- New **Slurm Detail** dashboard (`grafana/dashboards/slurm-detail.json`):
  - Per-partition table (nodes alloc/idle/down, CPUs alloc/idle, CPU load)
  - Pending-jobs-by-reason timeseries + bar gauge (`slurm_pending_reason_total`)
  - Top users table (CPUs/mem allocated, jobs running/pending)
  - Top accounts table (same shape)
  - Account quota utilization (CPU/mem/job limits vs allocated)
  - Scheduler health: controller threads, DBD agent queue size, backfill
    cycles, last backfill depth
  - Top RPC message types and top users by RPC count
    (`slurm_rpc_msg_type_*`, `slurm_rpc_user_*`)
  - Slurm license usage (only renders if licenses configured)
- **Cluster Summary** additions (existing dashboard):
  - Idle node-hours (last 24h) — quantifies wasted compute time
  - Idle CPU-hours (last 24h)
  - Top 5 users by allocated CPUs (bar gauge)
  - Top 5 partitions by allocated CPUs (bar gauge)
  - Dashboard link to "Slurm Detail" in the top-right of the page
- PCS scrape: added `/metrics/jobs-users-accts` endpoint scrape
  (every 120s — Slurm docs warn this endpoint is unbounded, see
  `prometheus/prometheus-pcs.yml` for tuning notes).
- PCS compat rules expanded: 16 recording rules now translate native
  Slurm 25.11 metric names (`slurm_user_jobs_*`, `slurm_account_jobs_*`,
  `slurm_partition_*`, `slurm_bf_*`, `slurm_sched_*`) to the rivosinc
  names the dashboards expect.

### Notes
- All 66 PromQL expressions across the modified dashboards pass
  `promtool check rules` validation.
- The new user/account panels on PCS depend on the unbounded
  `/metrics/jobs-users-accts` endpoint. If your slurmctld has 100k+
  users or accounts, comment out that scrape job in
  `prometheus/prometheus-pcs.yml`.
- Some scheduler panels (`Controller Threads`, `DBD Agent Queue`)
  show "No data" on PCS — Slurm's openmetrics plugin does not yet
  expose these as native metrics.

## v2.2 — 2026-05-13

Bug fixes and refactors on top of v2.1. No breaking changes.

### Fixed
- `slurm-job-nodes` textfile collector now finds `squeue`/`scontrol`
  on PCS AMIs (probes `/opt/slurm/bin` and `/opt/aws-pcs/slurm/bin`,
  falls back to PATH).
- `post-install.sh` default ref bumped from `v2.0` to `v2.1` to match
  documented version.

### Changed
- `prometheus.yml`: replaced 60-line GPU/accelerator instance-type
  allowlist with `parallelcluster:node-type` tag filter (present since
  PC 3.0). Discovery scoped to current cluster via
  `parallelcluster:cluster-name`.
- Example `pcluster.yaml` refreshed: pinned to v2.1, points at
  `iam/render-policy.sh` output, drops overbroad managed policies from
  compute fleet.

### Refactored
- `installer/common.sh`: dropped dead `*_IMAGE` env vars (compose files
  are the source of truth).

### Documentation
- `CHANGELOG.md` rewritten from v2.0/v2.1 commit messages.
- README Quickstart now includes Cognito SSO section.

## v2.1 — 2026-05-12

AWS PCS support, GPU Node List dashboard, dashboard polish. Layers on top
of v2.0; ParallelCluster behaviour unchanged.

### Added
- **AWS PCS** (Parallel Computing Service) support end-to-end:
  - Platform detection module (`installer/platform/{platform,pcs,parallelcluster}.sh`)
    exporting a uniform `PLATFORM`, `PLATFORM_NODE_TYPE`, `PLATFORM_CLUSTER_NAME`,
    `PLATFORM_REGION`, `PLATFORM_USER`. Detects PCS via `/etc/aws-pcs/`
    or `aws:pcs:*` IMDS instance tags.
  - `prometheus/prometheus-pcs.yml`: scrapes Slurm's native OpenMetrics
    endpoints on `slurmctld:6817` (`/metrics/{nodes,jobs,partitions,scheduler}`).
    Requires Slurm 25.11+ with `MetricsType=metrics/openmetrics` +
    `CommunicationParameters=enable_http`. No extra exporter process.
  - `prometheus/rules/pcs-compat.yml`: recording rules that translate
    `slurm_nodes_{idle,alloc,mixed,down,drain}` →
    `slurm_node_count_per_state{state=...}` so the existing dashboards
    work unchanged on PCS.
  - PCS-specific dashboard: `grafana/dashboards/pcs/login-node-list.json`.
- **GPU Node List** dashboard (`gpu-node-list.json`): fleet table view
  with click-through into the per-GPU `gpu.json` detail dashboard.
  Available on both platforms.
- Platform-specific dashboard layout: `grafana/dashboards/pcluster/`
  and `grafana/dashboards/pcs/` directories. Installer copies the right
  set based on detected platform.
- Documentation screenshots in `docs/screenshots/`.
- Dual-platform Quickstart in README.

### Changed
- README rewritten for dual-platform install.
- Cost-metrics and Grafana-password-refresh scripts detect platform via
  IMDS `aws:pcs:cluster-id` tag in addition to the legacy `cfnconfig`
  path.
- `compose/head.yml` mounts `prometheus/rules/` so recording rules load.
- `ParallelCluster.json` rebuilt against the dual-platform metric set
  (now uses `slurm_node_count_per_state` exclusively, no legacy field
  dependencies).

### Fixed
- HeadNode dashboard moved into `grafana/dashboards/pcluster/` so it
  doesn't surface on PCS clusters where it has no data.

## v2.0 — 2026-05-11

Ground-up rewrite. Validated on ParallelCluster 3.15 + Amazon Linux 2023.
No breaking changes to end-user pcluster.yaml structure.

### Added
- OS-aware installer (`installer/install.sh` + `installer/os/*.sh`)
  supporting Amazon Linux 2, Amazon Linux 2023, Ubuntu 22.04, Ubuntu 24.04,
  and RHEL / Rocky / Alma / CentOS Stream 9.
- Docker Compose v2 plugin installation on every supported OS.
- GPU detection via `lspci` / `/dev/nvidia0` — no longer depends on
  parsing the EC2 instance-type string (works with p4de, p5, p5e, p5en,
  g5, g6, g6e, and future families).
- `nvidia-container-toolkit` installation on GPU compute nodes
  (replaces deprecated `nvidia-docker2`).
- Per-cluster Grafana admin password in SSM Parameter Store
  (SecureString) at `/parallelcluster/<cluster>/grafana/admin-password`,
  materialized into a tmpfs file by `refresh-grafana-password.sh`.
  Handles the post-init `grafana cli admin reset-admin-password` flow
  so the SSM-managed password actually wins after the DB is initialized.
- Optional Cognito SSO via SSM SecureString JSON at
  `/parallelcluster/<cluster>/grafana/cognito` →
  `/run/grafana-secrets/cognito.env` env-file. See `cognito/README.md`.
- Least-privilege IAM policy (`iam/monitoring-head-node-policy.json` +
  `iam/render-policy.sh`) replacing four AWS-managed policies. Region-
  scoped, resource-scoped to the cluster's own stack and SSM path.
- `Imds.Secured=true` compatibility: host-side systemd timer
  (`refresh-ec2-credentials.sh`) writes IMDS role credentials to
  `/run/prometheus-ec2-creds/credentials` (tmpfs, 0640, owner
  `root:65534`) bind-mounted read-only into the Prometheus container.
  Architecture in `docs/imds-secured-design.md`.
- Slurm job-to-node textfile collector (`slurm-job-nodes.sh` + systemd
  timer) producing `slurm_job_node{jobid,nodename,user,jobname,state}`
  for the Compute Node List dashboard.
- Self-signed nginx TLS certificate with multi-SAN (localhost, private
  IP, private hostname). 4096-bit RSA, 10-year validity. Optional
  ALB+ACM path documented in `docs/public-access.md`.

### Changed
- `prometheus-slurm-exporter`: replaced unmaintained GPLv3
  `vpenso/prometheus-slurm-exporter` (built from source on every cluster
  boot) with Apache-2.0 `rivosinc/prometheus-slurm-exporter` v1.8.0
  prebuilt binary downloaded from GitHub releases.
- Pinned every container image to an explicit version tag; removed
  every `:latest` reference. Grafana 11.2.2, Prometheus v3.1.0,
  node_exporter v1.9.0, pushgateway v1.11.2, nginx 1.27-alpine,
  DCGM exporter 4.5.2.
- Removed the `version:` key from all compose files (ignored by
  Compose v2).
- Compose files moved from `docker-compose/` to `compose/` and
  renamed `master` → `head` to match ParallelCluster terminology.
- Cost-metrics: collapsed `1m-cost-metrics.sh` + `1h-cost-metrics.sh`
  into a single `cost-metrics.sh`. Pricing API responses cached for
  24 hours. Cron `MAILTO=""` set to silence email spam (closes #15).
- Dashboards now use Grafana template variables; the old sed token
  replacement for `<HOSTNAME>`, `<INSTANCE_ID>`, etc. is gone.
- `aws-region.py` migrated from deprecated `pkg_resources` to
  `pathlib`.

### Fixed
- S3 cost tier detection referenced an undefined `$VAR` variable
  (fell through to the `Inf` tier for all buckets > 50 TB).
- FSx cost script now handles the `PERSISTENT_2` deployment type.
- EBS cost script defaults to `gp3` (the PC 3.x default) instead of
  `gp2`.
- `install-monitoring.sh` was Amazon-Linux-only (`yum install docker`
  hardcoded) and failed on Ubuntu and AL2023.

### Removed
- `parallelcluster-setup/install-monitoring.sh` (replaced by
  `installer/install.sh`).
- `docker-compose/` directory (replaced by `compose/`).
- In-tree `git clone` + `go build` of the slurm exporter on the
  HeadNode. Removes the `golang-bin` install and the
  `go mod download && go build` step.

## v0.9 and earlier

See git history for pre-modernization releases.
