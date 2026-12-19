# Running the tests

Every check that CI runs can be run locally, from the repository root, with
the command that CI uses. None needs an AWS account or a secret.

| Check | Command | Needs |
|---|---|---|
| [Unit tests](#unit-tests) | `python3 -B -m unittest discover -s cost/tests -t cost` | Python 3.7 or later and bash; jq for some tests |
| [Installer harness](#installer-harness) | `tests/installer/matrix.sh pr` | An x86_64 Linux host with Docker |
| [Configuration files](#configuration-files-dashboards-and-links) | `.github/ci/check-configs.sh prometheus compose nginx cloudwatch` | Docker with the Compose plugin |
| [Dashboards and links](#configuration-files-dashboards-and-links) | `python3 .github/ci/check-dashboards.py`, `python3 .github/ci/check-markdown-links.py` | Python 3 |
| [Dashboard panels](#configuration-files-dashboards-and-links) | `python3 .github/ci/check-dashboard-panels.py` | Python 3 |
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
  the latest release, the download, `--offline`, the handoff to the
  installer, and what `--compute-failure` does with a failed install.
- **Platform and role detection** (`test_installer_platform.py`):
  `installer/platform/`, for AWS ParallelCluster, AWS PCS and Amazon RES.
- **Functions of `installer/common.sh`** (`test_installer_common.py`,
  `test_installer_restarts.py`, `test_logs_dashboard.py`): the choice of the
  OS script, the size cap on Prometheus data, the Slurm metrics source, the
  component that a kept failure names, the edit of root's crontab, the
  services that the installer disables, the checksum of the Slurm exporter,
  the Prometheus reload and the Cluster Logs dashboard.
- **The scripts in `custom-metrics/`** (`test_credentials.py`,
  `test_grafana_secrets.py`, `test_efa_metrics.py`).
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
that, the runs of the set `pr` have no network at all.

```bash
tests/installer/matrix.sh pr
tests/installer/matrix.sh full
```

| Set | Runs | What |
|---|---|---|
| `pr` | 52 | Every scenario that starts from a node with a container runtime, on Amazon Linux 2023, Amazon Linux 2 and Ubuntu 24.04. The containers run with `--network none` |
| `network` | 24 | The scenarios that install Docker, the Compose plugin and the NVIDIA Container Toolkit from package repositories: a first boot on each of the nine OS images, the AMI bake and the boots from a baked AMI |
| `full` | 76 | Both |

`matrix.sh` runs as many at a time as the host has CPUs; `--jobs 4` sets
another number. With 4 at a time, `pr` takes about one minute and `full`
about six. The first run takes a few minutes more, for the images.
`matrix.sh --list full` prints the runs, and `--ref v3.4.4` tests the tree of
a commit, branch or tag instead of the working tree.

The last line of the output is `# 52/52 runs passed`, and the exit status is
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
| `bake`, `offline-boot`, `baked-default` | The AMI build component, and boots from the AMI it bakes, with and without `--offline` |
| `offline-no-marker`, `offline-latest`, `offline-mismatch`, `offline-head`, `offline-runtime-down`, `offline-gpu-no-toolkit`, `offline-continue` | What `--offline` refuses |

**What stands in for what.** The container has no AWS, no Docker daemon and
no systemd. Stub commands in `tests/installer/stubs/` answer in their place
and record every call:

- `curl` answers for GitHub (the latest release and its tarball, which is
  the tree under test), for IMDS, and for the stack's own services on
  127.0.0.1. Requests to package repositories go to the real `curl`.
- `aws` answers for SSM Parameter Store, STS and the PCS API.
- `docker` records the calls. In the set `pr` it also answers as an
  installed Docker and Compose plugin do. A stand-in process takes the place
  of Prometheus, so that the installer can signal it.
- `systemctl`, `systemd-tmpfiles`, `crontab`, `logger`, `sleep`, `ss` and
  `modinfo` record their calls and do the least that the installer needs.
- `dnf`, `yum` and `apt-get` are the real ones, behind a spy that records
  each call.

**What the harness can't show.** No container of the stack starts, no systemd
unit runs, and nothing calls AWS. So it doesn't show that Grafana provisions
its dashboards, that nginx reaches Grafana, that Prometheus scrapes its
targets, or that the instance role's permissions are enough. Those need a
cluster: [test-clusters/](../test-clusters/) creates one.

To remove what the harness leaves on the host, the prepared images and the
two downloads:

```bash
docker image rm $(docker image ls --filter label=monitoring-installer-test=1 --format '{{.Repository}}:{{.Tag}}')
rm -r "${XDG_CACHE_HOME:-$HOME/.cache}/aws-parallelcluster-monitoring-tests"
```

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
  and of Slurm's own names in `.github/ci/metric-names/`;
- **rate**: `rate()`, `irate()` or `increase()` over a series that isn't a
  counter.

The dashboards have no violation, so the repository has no baseline file.
A baseline, `.github/ci/check-dashboard-panels.baseline`, lists violations
that are known and not fixed yet, one per line, and `--write-baseline`
writes it. With one, the check fails on a violation that the baseline
doesn't list and on a line that no longer occurs, so a fix deletes the lines
of what it fixes. `--no-baseline` reports every violation.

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
| [ci.yml](../.github/workflows/ci.yml) | Every push to `main`, every pull request, and every Monday | Lint; the configuration files; the dashboards and links; the unit tests on Python 3.7, 3.14 and 3.15 and in an Amazon Linux 2 image, which has bash 4.2 and gawk 4.0; the installer harness, set `pr` |
| [installer-full.yml](../.github/workflows/installer-full.yml) | Every Monday, on demand, and on pushes to `main` and pull requests that change the installer, the AMI build component or the harness | The installer harness, set `full`; the lookup and the download of the latest release from GitHub, with `post-install.sh`'s own functions |
| [pins.yml](../.github/workflows/pins.yml) | Every Monday, on demand, and on pull requests that change a compose file, `installer/common.sh`, a workflow or the check | `check-pins.py images`; on Mondays and on demand also `check-pins.py upstream` |

A weekly run that fails without a change in this repository shows that
something has changed upstream: a package, a repository, a download or
GitHub's redirect that a node boot depends on, an image that its registry
no longer serves as pinned, or a pinned version that has a newer release.

## What no test covers

- The running stack, as said above, and anything that needs AWS:
  `cognito/setup-grafana-client.sh`, `parallelcluster-setup/build-ami.sh` and
  the scripts in `test-clusters/`. Of `test-clusters/screenshots.js`, CI
  checks only that it parses.
- arm64. The harness and its downloads are x86_64 only.
- The package fallbacks of the installer on a node that has Docker but lacks
  jq or python3.
