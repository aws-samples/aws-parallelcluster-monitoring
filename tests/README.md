# Running the tests

Every check that CI runs can be run locally, from the root of a clone of
the repository, with the command that CI uses: the source archive of a
release leaves out the tests, the CI files and `test-clusters/`. None needs
an AWS account or a secret.

| Check | Command | Needs |
|---|---|---|
| [Unit tests](#unit-tests) | `python3 -B -m unittest discover -s cost/tests -t cost` | Python 3.7 or later and bash; jq for some tests |
| [Installer harness](#installer-harness) | `tests/installer/matrix.sh pr` | An x86_64 Linux host with Docker |
| [Head node stack smoke test](#head-node-stack-smoke-test) | `.github/ci/smoke-head-stack.sh` | An x86_64 Linux host with Docker and the Compose plugin, jq, openssl and ss |
| [Configuration files](#configuration-files-dashboards-and-links) | `.github/ci/check-configs.sh prometheus compose nginx cloudwatch` | Docker with the Compose plugin |
| [Dashboards and links](#configuration-files-dashboards-and-links) | `python3 .github/ci/check-dashboards.py`, `python3 .github/ci/check-markdown-links.py` | Python 3 |
| [Dashboard panels](#configuration-files-dashboards-and-links) | `python3 .github/ci/check-dashboard-panels.py` | Python 3 |
| [Identifiers](#identifiers) | `python3 .github/ci/check-identifiers.py` | Python 3 and git |
| [Lint](#lint) | shellcheck, yamllint, actionlint and `node --check` | The three tools, and Node.js |
| [Pinned versions](#pinned-versions) | `python3 .github/ci/check-pins.py images`, `python3 .github/ci/check-pins.py upstream` | Docker with buildx, git, and the network |

## Unit tests

```bash
python3 -B -m unittest discover -s cost/tests -t cost
```

The tests take about two minutes and use no network. To run one file:

```bash
python3 -B -m unittest discover -s cost/tests -t cost -p test_post_install.py
```

The tests of two scripts that parse JSON with jq are skipped when jq isn't
installed. With `MONITORING_TESTS_REQUIRE_JQ=1` they fail instead, which is
how CI makes sure that they run.

What they cover:

- **The cost collector and the Slurm snapshot** (`cost/cluster_cost.py`,
  `cost/slurm_snapshot.py`), with stubs of the AWS CLI and of Slurm's
  commands.
- **`post-install.sh`** (`test_post_install.py`): the arguments, the lookup of
  the latest release, the download and its retries, `--offline`, the proxy
  from the option and from the saved file, the installed version, the
  handoff to the installer, and what `--compute-failure` does with a failed
  install.
- **Platform and role detection** (`test_installer_platform.py`):
  `installer/platform/`, for AWS ParallelCluster, AWS PCS and Amazon RES:
  the role and its tag, the default user, and the address of the Slurm
  controller, also with IPv6 and when the PCS API gives none.
- **Functions of `installer/common.sh`** (`test_installer_common.py`,
  `test_installer_restarts.py`, `test_logs_dashboard.py`): the choice of the
  OS script, downloads and image pulls that fail and are tried again, the
  wait for apt's locks, the proxy and what gets it, the size cap on
  Prometheus data and the memory limit of its container, the check that the
  containers stay up, the version metric, the settings of dcgm-exporter, the
  kernel's IPv6 address family, the Slurm metrics source, the component that
  a kept failure names, the edit of
  root's crontab, the services that the installer disables, the checksum of
  the Slurm exporter, the Prometheus reload and the Cluster Logs dashboard.
- **The scripts in `custom-metrics/`** (`test_credentials.py`,
  `test_grafana_secrets.py`, `test_efa_metrics.py`,
  `test_imds_root_only.py`).
- **The images of the installer harness** (`test_harness_images.py`): each
  operating system's image is pinned by digest and has a second registry,
  and a pull that the first registry refuses goes to the second, with a
  stand-in for docker.
- **Files that must agree with each other**: the Prometheus configs, rules
  and dashboard queries, the systemd units, the nginx configuration, the IAM
  policy templates and what they allow, the pinned versions, and the
  commands and the release that the docs give.

The shell tests run the scripts that a node runs, unchanged, as an ordinary
user. A script that names absolute paths, such as `/etc` or `/opt`, runs from
a copy in which only those paths differ: they point into a temporary
directory (`cost/tests/shell_sandbox.py`). Stub commands come first on
`PATH` and record how they were called. The tests write nowhere else.

## Installer harness

`tests/installer/` runs the real `post-install.sh` and
`installer/install.sh` as root in a container of an operating system, as a
node runs them at boot, and checks what they leave: the installed files,
their owners and modes, the rendered configuration, the commands that the
installer ran and what it logged. `promtool` then checks every
`prometheus.yml` that the installer rendered.

It needs an x86_64 Linux host with Docker, bash, git and curl. It uses the
network to download the Compose plugin and the Slurm exporter once, to pull
the OS images, and to build one prepared image per operating system. After
that, the runs of the set `pr` have no network at all. Each OS image has two
registries that hold it under one digest, and the harness pulls from the
second as soon as the first refuses
([When a registry refuses a pull](#when-a-registry-refuses-a-pull)).

```bash
tests/installer/matrix.sh pr
tests/installer/matrix.sh full
```

| Set | Runs | What |
|---|---|---|
| `pr` | 80 | Every scenario that starts from a node with a container runtime, on Amazon Linux 2023, Amazon Linux 2 and Ubuntu 24.04. The containers run with `--network none` |
| `network` | 28 | The scenarios that install Docker, the Compose plugin and the NVIDIA Container Toolkit from package repositories: a first boot on each of the nine OS images, the AMI bake, the boots from a baked AMI, and Ubuntu's bootstrap while another process holds apt's locks |
| `full` | 108 | Both |

`matrix.sh` runs as many at a time as the host has CPUs; `--jobs 4` sets
another number. With 4 at a time, `pr` takes about two minutes and `full`
about seven. The first run takes a few minutes more, for the images.
`matrix.sh --list full` prints the runs, and `--ref v3.4.4` tests the tree of
a commit, branch or tag instead of the working tree. Without `--ref`, the
harness tests the working tree as the source archive of a release has it,
which is what a node downloads: it leaves out the paths that
`.gitattributes` marks `export-ignore`, as `git archive` does.

The last line of the output is `# 80/80 runs passed`, and the exit status is
0, when every run passes. For each failed run, `matrix.sh` prints its failed
checks and the end of its install log. Everything else is in the results
directory, which the output names (set `HARNESS_RESULTS` to choose it):

- `SUMMARY.txt`: one line per run;
- `<os>-<role>-<scenario>.txt`: the checks of a run, one `PASS` or `FAIL`
  line each;
- `logs/<os>-<role>-<scenario>/`: what each installer run printed, the
  install logs, the calls that the stubs recorded, and the rendered
  `prometheus.yml`.

To run one of them:

```bash
tests/installer/run.sh al2023 pc-head retention
tests/installer/run.sh --ref v3.4.4 ubuntu2404 pcs-login default
```

The arguments are an operating system, a role and a scenario.

**Operating systems** (pinned by digest in `tests/installer/images`):
`al2023`, `al2`, `ubuntu2204`, `ubuntu2404`, `ubuntu2604`, `rhel9`, `rhel10`,
`rocky9`, `rocky10`.

**Roles:**

| Role | Node |
|---|---|
| `pc-head`, `pc-compute`, `pc-gpu` | AWS ParallelCluster head node, compute node, and compute node with an NVIDIA GPU |
| `pcs-login`, `pcs-compute`, `pcs-gpu` | AWS PCS nodes with a launch template: the identity comes from the instance tags |
| `pcsla-login`, `pcsla-compute` | AWS PCS nodes in standard configuration: `post-install.sh` runs as a node lifecycle action |
| `res-desktop` | An Amazon RES desktop |

**Scenarios** (the header of `tests/installer/inside.sh` describes each one
in full):

| Scenario | What it runs |
|---|---|
| `default` | A first boot with the real OS bootstrap, then a re-run |
| `prebaked` | A first boot and a re-run on a node that has a container runtime: no package is installed |
| `res-twice` | Amazon RES discovery turned on, changed and left out on a head or login node |
| `latest-redirect`, `latest-unresolvable` | `latest`: the release lookup, and what happens when it fails |
| `fail-late`, `fail-early`, `fail-dcgm` | `--compute-failure=continue` when the install fails after or before the installer starts, or when only dcgm-exporter fails |
| `opts` | The arguments of `post-install.sh` |
| `retention` | The size cap on Prometheus data: the default, a given size, a saved size and an invalid one |
| `pushgateway` | The Pushgateway: off by default, turned on and kept on, turned off again, and an invalid choice |
| `logs` | The Cluster Logs dashboard with CloudWatch logs on and off, and in another partition |
| `credentials` | The containers' AWS credentials at boot, after the key rotates, and with IMDS down |
| `slurm-metrics` | The Slurm exporter, native Slurm metrics, and the change between them |
| `bake`, `offline-boot`, `baked-default` | The AMI build component, and boots from the AMI it bakes, with and without `--offline`. On a GPU node, also an offline boot that names the dcgm-exporter image |
| `offline-no-marker`, `offline-latest`, `offline-mismatch`, `offline-head`, `offline-runtime-down`, `offline-gpu-no-toolkit`, `offline-continue` | What `--offline` refuses |
| `download-retry`, `pull-retry` | Downloads from GitHub and image pulls that fail once, several times and for good: the waits, the messages, and what a failure leaves on the node |
| `apt-lock` | Ubuntu's bootstrap while another process holds the lock of the package lists and the lock of dpkg |
| `pcs-address` | The address of the Slurm controller on an AWS PCS login node: IPv4, IPv6, and an API that gives none |
| `role-tag` | The `monitoring-role` tag: a value that is none of `login`, `compute` and `none`, and `none` itself |
| `stay-up` | A container that doesn't stay up after Compose started it: the install fails on a head or login node and warns on a compute node. A container that Docker has not started again yet, with its port free: the install waits for that start |
| `imds-root-only` | `--imds-root-only` on an AWS PCS login node, and on the nodes where it changes nothing |
| `proxy` | A cluster whose only way out is a proxy: the saved file, `--proxy`, what gets the proxy, a download that the proxy answers itself with 503 or 403, the Docker daemon after a pull that fails, and an address with a password |
| `memory` | The memory limit of the prometheus container: the default, a given and a saved limit, an invalid one, and the upgrade of a node whose Prometheus runs without one |
| `gpu-options` | `--dcgm-exporter-image` and `--no-gpu-profiling` on a GPU compute node |
| `no-inet6` | A kernel without the IPv6 address family, as one booted with `ipv6.disable=1`: nginx listens over IPv4 only, at the first boot and at the upgrade of a node whose nginx restarts in a loop |
| `nginx-reload` | A reload of nginx that doesn't take effect, as when another process holds a port of the new configuration: the install fails, and says why |

**What stands in for what.** The container has no AWS, no Docker daemon and
no systemd. Stub commands in `tests/installer/stubs/` answer in their place
and record every call:

- `curl` answers for GitHub (the latest release and its tarball, which is
  the tree under test), for IMDS, and for the stack's own services on
  127.0.0.1. Requests to package repositories go to the real `curl`.
- `aws` answers for SSM Parameter Store, STS and the PCS API.
- `docker` records the calls. In the set `pr` it also answers as an
  installed Docker and Compose plugin do: it lists the images of a Compose
  file, pulls them, lists the containers that Compose started, and the
  processes of the nginx container, whose worker processes change at a
  reload. A stand-in process takes the place of Prometheus, and
  `docker exec prometheus kill -s HUP <pid>` signals it, as the installer
  has Prometheus signaled from inside its container. Every head and login
  run checks that each SIGHUP that the stand-in got came that way.
- `systemctl`, `systemd-tmpfiles`, `crontab`, `logger`, `sleep`, `ss`,
  `modinfo`, `iptables` and `ip6tables` record their calls and do the least
  that the installer needs. The two firewall stubs keep the rules of their
  chain in a file.
- `dnf`, `yum` and `apt-get` are the real ones, behind a spy that records
  each call.
- `nvidia-ctk-stub` stands for the NVIDIA Container Toolkit of a GPU AMI,
  in the one scenario that links it as `nvidia-ctk`.

A scenario changes what a stub answers with a switch, a file in the
container's `/w/state` that the stub reads: `flaky-downloads` makes the
first requests of each download fail, `pull-down` every image pull,
`crash-loop` makes a container restart in a loop, `listeners` gives `ss`
its output, `slurmctld-address` chooses what the PCS API returns,
`prometheus-memory` and `prometheus-rss` what Docker and Prometheus report
for a running Prometheus, and `nginx-reload-ignored` keeps nginx's worker
processes at a reload. The header of each stub lists its switches.
Without a switch a stub answers as on a node where nothing is wrong, so a
new switch changes no other run.

The container of the scenario `no-inet6` runs under the seccomp profile
`tests/installer/no-inet6.json`, in place of Docker's default one: every
socket of the IPv6 address family fails with `EAFNOSUPPORT`, as on a
kernel booted with `ipv6.disable=1`, and every other call is allowed. No
other run has it.

**What the harness can't show.** No container of the stack starts, no systemd
unit runs, and nothing calls AWS. So it doesn't show that Grafana provisions
its dashboards, that nginx reaches Grafana or that Prometheus scrapes the
targets on its node: the
[head node stack smoke test](#head-node-stack-smoke-test) does. It doesn't
show either that the units run, that Prometheus finds the compute nodes, or
that the instance role's permissions are enough. Those need a cluster:
[test-clusters/](../test-clusters/) creates one.

To remove what the harness leaves on the host, the prepared images and the
two downloads:

```bash
docker image rm $(docker image ls --filter label=monitoring-installer-test=1 --format '{{.Repository}}:{{.Tag}}')
rm -r "${XDG_CACHE_HOME:-$HOME/.cache}/aws-parallelcluster-monitoring-tests"
```

## Head node stack smoke test

```bash
.github/ci/smoke-head-stack.sh
```

It starts the containers of `compose/head.yml` that need no AWS, from the
working tree: nginx, Grafana, Prometheus and node_exporter, and the
Pushgateway where it is on. The tree is rendered as the installer renders
it, five times: for ParallelCluster (`pc`), for AWS PCS (`pcs`), for
ParallelCluster as `post-install.sh --pushgateway=on` renders it
(`pc-pushgateway`), for ParallelCluster on a node where IPv6 is switched off
(`pc-noipv6`), and for ParallelCluster on a kernel without the IPv6 address
family (`pc-noinet6`). `smoke-head-stack.sh pcs` runs one of them, and
`pcs-pushgateway`, `pcs-noipv6` and `pcs-noinet6` are three more. Then it
checks the stack through nginx, as a local client and as a client that is
not local, and prints one `ok` or `FAIL` line per check:

1. nginx serves the landing page;
2. `/grafana/api/health` answers: nginx reaches Grafana's Unix socket;
3. the admin signs in with the password file, and Grafana lists exactly
   the dashboards of the layout, one per JSON file;
4. Grafana's log has no provisioning error, and both data sources exist;
5. a query through Grafana's Prometheus data source returns series;
6. Prometheus is ready, every rule of `prometheus/rules/` is loaded and
   evaluates without an error, and the configuration loaded;
7. the targets on the node itself are up;
8. the Pushgateway is off, as it is by default: `/pushgateway/-/ready`
   answers 404, and Prometheus has no target on the Pushgateway's port.
   In a layout with the Pushgateway on, `/pushgateway/-/ready` answers
   200;
9. Prometheus runs under the memory limit of `compose/head.yml`: its Go
   memory limit is 90% of it;
10. a local client gets the same answers over IPv4 and over IPv6, at
    `127.0.0.1` and at `[::1]`: the landing page, the redirect from port
    80, Grafana's sign-in page, 401 from Grafana's API without a sign-in
    and its answer to the admin, and Prometheus and the Pushgateway as in
    check 8. In the layout without IPv6, nothing answers at `[::1]`;
11. a client that is not local gets the same, over IPv4 and over IPv6, but
    for Prometheus and the Pushgateway: 403 from `/prometheus/`, and from
    `/pushgateway/` 403 where the Pushgateway is on and 404 where it is
    off;
12. a reload gives a running nginx the IPv6 listener of port 443, in the
    same container, which is what an upgrade from a release without that
    listener does. In the layout without the IPv6 address family, the
    installer's `reload_nginx` of the rendered file takes effect, with new
    worker processes in the same container, and nginx listens over IPv4
    only;
13. the stack listens on ports 80 and 443 of every IPv4 and IPv6 address
    (nginx), on port 9100 of every address (node_exporter), on
    `127.0.0.1:9090` (Prometheus) and, with the Pushgateway on, on
    `127.0.0.1:9091`, and on no other port, also in the layout without
    IPv6. In the layout without the IPv6 address family: on ports 80, 443
    and 9100 of every IPv4 address, and on `127.0.0.1:9090`;
14. no container restarted or exited;
15. every `location` of the nginx configuration reaches a service;
16. no container is on the host network or publishes a port, and the host
    got no listening socket with the stack;
17. Grafana reports the version that `compose/head.yml` pins, and has its
    settings: no usage reports, no update checks, the `Secure` cookie,
    Metrics Drilldown at its version as the one preinstalled app, the four
    other apps off, and HTTP on its socket only. It runs before the stack
    is removed for check 16;
18. in the layouts with the IPv6 address family, a reload that can't take
    effect is not taken for one. nginx runs without the IPv6 listener of
    port 443, as nginx of v3.5 does, and another process holds `[::]:443`,
    IPv6 only: the installer's `reload_nginx` of the tree's file fails
    with its error, and nginx still serves. With that process gone,
    `reload_nginx` takes effect, and nginx listens on `[::]:443`. It runs
    after check 12, so that checks 13 and 14 see what it leaves;
19. the installer's signal for a reload reaches Prometheus:
    `prometheus_sighup` of `installer/common.sh` runs the `kill` of the
    Prometheus image inside the container (`docker exec`), with the PID that
    Docker reports, and Prometheus loads its configuration again in the
    same process. It runs before check 14;
20. Grafana Live is off: Grafana's frontend settings, which its pages read
    when they start, say `liveEnabled` false, so no page asks for the
    websocket of `/grafana/api/live/ws`, whose upgrade nginx doesn't
    forward.

The last line is `== 99 checks, 0 failed` when every check passes: 19 in
each of the five layouts, and check 18 in the four that have the IPv6
address family.

**Nothing listens on the host.** `compose/head.yml` puts the containers on
the host network. The test adds a Compose override that puts them in one
network namespace of their own, which has only a loopback interface, and
the checks run from a container that joins it. The override sets whether
that namespace has IPv6: Docker's own choice differs by version. In the
layout without IPv6 it is switched off as
`net.ipv6.conf.all.disable_ipv6=1` switches it off on a node. For the
client that is not local, a container adds one address of each family to
the loopback interface, `10.0.0.11` and `2001:db8::10`, as the node's own:
a request to one of them comes from it. The override also replaces
the host paths under `/run`, `/etc` and `/var` with directories of a
temporary one, so the test reads and changes nothing of a node that runs
the stack. It removes its containers, volumes and files when it ends.

In the layout without the IPv6 address family, the namespace has IPv6
switched off too, and every container of the stack runs under the seccomp
profile `tests/installer/no-inet6.json`, in place of Docker's default one:
every socket of the family fails with `EAFNOSUPPORT`, as on a kernel booted
with `ipv6.disable=1`, and every other call is allowed. `nginx.conf` is
rendered without its IPv6 listeners, as the installer renders it there.

Check 18, in the layouts with the address family, starts one more container
in the stack's namespace, from nginx's image, which listens on `[::]:443`
and closes every connection without an answer, and removes it before the
next check.

It needs Docker with the Compose plugin (`COMPOSE=<path>` names another
Compose binary), jq, openssl and ss. With the images on the host it takes
about four minutes. The first run pulls them, about 1.9 GB.
`SMOKE_PROJECT=<name>` names the Compose project, which is
`monitoring-smoke-<pid>` otherwise.

**What it doesn't cover:** cloudwatch-exporter and everything that calls
AWS, so EC2 service discovery, the CloudWatch data source and the Cluster
Logs dashboard; the systemd units; the installer's own rendering, which the
harness covers; and compute nodes and GPUs.

## Configuration files, dashboards and links

```bash
.github/ci/check-configs.sh prometheus compose nginx cloudwatch
python3 .github/ci/check-dashboards.py
python3 .github/ci/check-markdown-links.py
python3 .github/ci/check-dashboard-panels.py
```

`check-configs.sh` renders the Prometheus, Compose, nginx and
cloudwatch-exporter configurations as the installer does and checks each
with the image that `compose/head.yml` pins for it. Its header lists the
checks. It needs Docker with the Compose plugin; `COMPOSE=<path>` names
another Compose binary.

`check-dashboard-panels.py` reads every panel of the dashboards and fails
on five kinds of mistake:

- **import**: the metadata of a dashboard imported from grafana.com
  (`gnetId`, `__inputs`, `__requires`);
- **schema**: a panel key of an old Grafana schema, such as `yaxes` or
  `styles`;
- **unit**: a stat, gauge, bar gauge, time series or pie chart panel, or a
  table's value column, without a unit (counts use `none`);
- **source**: a metric name that nothing in this repository produces. The
  producers are the recording rules, the Slurm snapshot and the cost
  collector, node_exporter, the DCGM counters, the CloudWatch exporter's
  metrics, Prometheus's own series, and the lists of the Slurm exporter's
  names, of Slurm's own and of the two series that the installer writes,
  in `.github/ci/metric-names/`;
- **rate**: `rate()`, `irate()` or `increase()` over a series that isn't a
  counter.

The dashboards have no violation, so the repository has no baseline file.
A baseline, `.github/ci/check-dashboard-panels.baseline`, lists violations
that are known and not fixed yet, one per line, and `--write-baseline`
writes it. With one, the check fails on a violation that the baseline
doesn't list and on a line that no longer occurs, so a fix deletes the lines
of what it fixes. `--no-baseline` reports every violation.

## Identifiers

```bash
python3 .github/ci/check-identifiers.py
```

The repository is public, so its tests, fixtures and docs hold made-up
identifiers only. `check-identifiers.py` reads every text file that git
tracks and takes each value that has the shape of an identifier: IPv4 and
IPv6 addresses, `ip-…` and `ec2-…` host names, AWS resource IDs (an
instance, volume, snapshot, security group, subnet, VPC, AMI or another
kind of resource, with its prefix and 8 or 17 hexadecimal digits), AWS PCS
IDs, 12-digit numbers, UUIDs, MAC addresses, Amazon Cognito user pool IDs
and the account of an ARN. Each value must be on the closed list
`.github/ci/identifiers-allowed.txt`, which holds the made-up and public
values of the tree, one per line, in groups with a comment each. The check
fails on every other value, with the file, the line, the shape and the
value.

To use a new made-up value, add it to the list in the same change: a
reviewer then sees each new value. `--list` prints every value that the
check finds, with the first place where it is. The check doesn't see names,
which no list can tell from made-up ones, or what an image shows: those
stay with the review.

## Lint

```bash
git ls-files -z -- '*.sh' 'tests/installer/stubs/*' 'tests/installer/stand-ins/*' | xargs -0 shellcheck -x
git ls-files -z -- '*.yml' '*.yaml' | xargs -0 yamllint --strict -c .github/ci/yamllint.yml
actionlint
node --check test-clusters/screenshots.js
```

CI pins the versions: shellcheck and actionlint in
`.github/workflows/ci.yml`, yamllint in `.github/ci/requirements.txt`.
`node --check` parses the screenshot tool of `test-clusters/` and runs
nothing of it. CI uses the Node.js of its runner image; any version from
18 on does.

## Pinned versions

```bash
python3 .github/ci/check-pins.py images
python3 .github/ci/check-pins.py upstream
```

The stack pins its container images by tag and digest in `compose/*.yml`,
and its downloads and CI tools by version in `installer/common.sh` and
`.github/workflows/ci.yml`. `check-pins.py` is the check that such a pin
still holds and is not stale:

- `images` asks each registry what every pinned tag names now. It fails
  when a tag no longer resolves to the pinned digest, or when the image
  doesn't exist for both linux/amd64 and linux/arm64. It needs Docker with
  buildx, and pulls nothing.
- `upstream` compares every pin with the newest stable version of its
  upstream project, read from the project's git tags, and the newest Python
  of the unit tests with the `python:<version>-slim` images on Docker Hub.
  It fails when a pin is behind. nginx and Grafana are compared within
  their pinned minor version; a newer minor version is printed, and
  doesn't fail the check.

Both use the network, and no token. The unit tests in `test_pins.py` run
the comparisons on fixed lists, without the network.

[Dependabot](../.github/dependabot.yml) watches the pins that it can read:
the GitHub Actions of the workflows and the Python packages of
`.github/ci/requirements.txt`. It opens a pull request for a newer version.
It can't read the images of `compose/*.yml` or a version in shell, which is
why `check-pins.py` exists.

## What CI runs, and when

| Workflow | When | What |
|---|---|---|
| [ci.yml](../.github/workflows/ci.yml) | Every push to `main`, every pull request, and every Monday | Lint; the configuration files; the dashboards and links, and the identifiers; the unit tests on Python 3.7, 3.14 and 3.15 and in an Amazon Linux 2 image, which has bash 4.2 and gawk 4.0; the installer harness, set `pr`; the head node stack smoke test |
| [installer-full.yml](../.github/workflows/installer-full.yml) | Every Monday, on demand, and on pushes to `main` and pull requests that change the installer, the AMI build component or the harness | The installer harness, set `full`; the lookup and the download of the latest release from GitHub, with `post-install.sh`'s own functions |
| [pins.yml](../.github/workflows/pins.yml) | Every Monday, on demand, and on pull requests that change a compose file, `installer/common.sh`, a workflow or the check | `check-pins.py images`; on Mondays and on demand also `check-pins.py upstream` |

A weekly run that fails without a change in this repository shows that
something has changed upstream: a package, a repository, a download or
GitHub's redirect that a node boot depends on, an image that its registry
no longer serves as pinned, or a pinned version that has a newer release.

### When a registry refuses a pull

Every image that a job pulls is pinned by digest. A registry can refuse an
anonymous pull, and go on refusing for longer than a job can wait: Amazon
ECR Public has answered CI's runners with `429 Too Many Requests` and
`toomanyrequests: Data limit exceeded` for more than ten minutes. What each
job then does:

| Job | Images | Registry | When it refuses |
|---|---|---|---|
| Installer in OS containers; Installer in OS containers, with the OS bootstrap; Unit tests (Amazon Linux 2, bash 4.2 and gawk 4.0) | The operating systems' images of `tests/installer/images` | Amazon ECR Public for Amazon Linux and Ubuntu, Red Hat's registry for RHEL, Quay for Rocky Linux | The harness pulls the same digest from the image's second registry, Docker Hub, at once. It tries the two three times, 20 seconds apart, and then fails |
| The two installer jobs | Prometheus, for `promtool` | Docker Hub | Three tries, 20 seconds apart, then the job fails |
| Cost collector unit tests | `python:<version>-slim` | Docker Hub | The job pulls the same digest from Amazon ECR Public at once, and fails when both refuse |
| Prometheus, Compose, nginx and cloudwatch-exporter configs | Prometheus, nginx and cloudwatch-exporter | Docker Hub | Three tries, 20 seconds apart, then the job fails |
| Head node stack smoke test | nginx, Grafana, Prometheus and the Pushgateway; node_exporter | Docker Hub; Quay | Three tries, 20 seconds apart, then the job fails |
| Pinned versions against upstream | None: it reads the manifests of the images of `compose/*.yml` | Docker Hub, Quay and nvcr.io | Three tries, 5 seconds apart. Then the image counts as not checked, and the job fails |

The other jobs pull no image. The configuration checks and the smoke test
pull the stack's images by the names of `compose/head.yml`, from the
registry that a node pulls them from. A job that fails this way prints the
registry's answer, and nothing in the change under test caused it: run the
job again.

## What no test covers

- The parts of the running stack that the smoke test leaves out, as said
  above, and anything that needs AWS: `cognito/setup-grafana-client.sh`,
  `parallelcluster-setup/build-ami.sh` and the scripts in `test-clusters/`.
  Of `test-clusters/screenshots.js`, CI checks that it parses, and a unit
  test checks its table of identifiers.
- A real proxy, a real firewall rule for the instance metadata service and
  a real GPU: the harness checks the commands that the installer runs and
  the files that it writes for them.
- arm64. The harness and its downloads are x86_64 only.
- The package fallbacks of the installer on a node that has Docker but lacks
  jq or python3.
