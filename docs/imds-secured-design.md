# Prometheus EC2 service discovery under `Imds.Secured=true`

## The problem

ParallelCluster 3.x defaults to `Imds.Secured: true` on the HeadNode, which
uses `iptables` (`owner` match) to restrict outgoing traffic to IMDS
(169.254.169.254) to a small allowlist of UIDs — typically `root` and a
few pcluster-internal users.

Prometheus runs inside a container as UID 65534 (`nobody`). That UID is
not on the allowlist, so any direct call to IMDS from inside the
container returns empty / times out. Prometheus's `ec2_sd_configs`
therefore fails with `NoCredentialProviders`.

Many customers (including AWS internal) cannot change `Imds.Secured`;
it's enforced by policy scanners and flipping it off generates tickets.
So we need the monitoring stack to work with `Imds.Secured: true` on
by default.

## The solution we chose

A systemd timer on the host (running as root — which IS on the IMDS
allowlist) fetches temporary role credentials via IMDSv2 every 5 minutes
and writes them to tmpfs, in `/run/prometheus-ec2-creds/process.json`,
with the `Expiration` that IMDS gives them. The containers that call AWS
mount that directory read-only and get their credentials through the AWS
SDKs' `credential_process`: a fixed AWS config file,
`/etc/aws-parallelcluster-monitoring/aws/config`, tells each SDK to run
`/bin/cat` on `process.json`. The SDK keeps the credentials until their
`Expiration`, then runs the command again and gets the key that the timer
wrote last. No container restarts when the key changes.

```
┌────────────────────────────────────────────────────────────┐
│  HeadNode (host)                                           │
│                                                            │
│  systemd timer (as root, every 5 min):                     │
│    refresh-ec2-credentials.sh                              │
│     └─ IMDSv2 PUT /api/token   (root UID — allowed)        │
│     └─ IMDSv2 GET .../security-credentials/<role>          │
│     └─ writes /run/prometheus-ec2-creds/process.json       │
│                      (file 0640, directory 0750, both      │
│                       root:monitoring-creds; tmpfs,        │
│                       atomic rename)                       │
│                                                            │
│  /etc/aws-parallelcluster-monitoring/aws/config            │
│    (root:root 0644, persistent disk, holds no secret):     │
│    [default]                                               │
│    credential_process = /bin/cat                           │
│        /run/prometheus-ec2-creds/process.json              │
│                                                            │
│  ┌──────────────────────────────────────────────────────┐  │
│  │  Prometheus container (UID 65534)                    │  │
│  │  group_add: GID of monitoring-creds                  │  │
│  │                                                      │  │
│  │  AWS_CONFIG_FILE=                                    │  │
│  │    /etc/aws-parallelcluster-monitoring/aws/config    │  │
│  │  AWS_SHARED_CREDENTIALS_FILE=/nonexistent            │  │
│  │  (both directories bind-mounted read-only)           │  │
│  │                                                      │  │
│  │  ec2_sd_configs: the SDK runs credential_process,    │  │
│  │  keeps the key until its Expiration, then runs it    │  │
│  │  again → DescribeInstances                           │  │
│  └──────────────────────────────────────────────────────┘  │
│                                                            │
│  cloudwatch-exporter (UID 65534 since v0.18) and grafana   │
│  (UID 472) get the same mounts, variables and group_add.   │
└────────────────────────────────────────────────────────────┘
```

In Grafana, the CloudWatch datasource calls AWS. Grafana 13.3 runs that
datasource as a separate plugin process, which gets Grafana's environment
only because `compose/head.yml` sets
`GF_PLUGINS_FORWARD_HOST_ENV_VARS=cloudwatch`. The plugin needs
`AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` from it, and `PATH`,
where its AWS SDK finds `sh` to run the `credential_process` command.
That environment also holds the Grafana admin password and, with Cognito,
the OAuth client secret, which the Grafana container can read anyway.

Up to v3.4.4 the timer also wrote `/run/prometheus-ec2-creds/credentials`,
a second copy of the key in the format of the shared credentials file.
Releases up to v3.4.1 gave that file to the containers, and nothing read it
after that. The timer no longer writes it, and every run deletes one that
an earlier release left.

### Why `credential_process` instead of restarts

Until v3.4.1 the containers read the static `credentials` file through
`AWS_SHARED_CREDENTIALS_FILE`. Their SDKs load a static key once and never
read the file again, so their AWS calls failed once the key expired (#53).
The timer therefore restarted all three containers whenever the key
changed, which IMDS does about once an hour. Each restart left the
container's loopback port free for a moment, 4 to 5 seconds for Grafana's
127.0.0.1:3000, and any local user could listen there and answer in the
service's place: for Grafana, at the origin that nginx serves Grafana at.

Credentials from `credential_process` carry an `Expiration`, and the SDKs
refresh them on their own. With the pinned images (Prometheus v3.17.0,
cloudwatch-exporter v0.19.0 and the CloudWatch plugin 12.11.5 of Grafana
13.3.3), each SDK keeps a key until its `Expiration` (the Java SDK of
cloudwatch-exporter 10 to 20 seconds before it), then runs the command
again.
A key that the timer writes earlier changes nothing until then. This was
the alternative rejected before, as "net cost without net benefit": it
still needs the root timer, because the command runs as the container's
user, which can't reach IMDS. The benefit is now concrete: nothing
restarts, so the ports stay bound.

### Why the config file is on persistent disk

The config file holds no secret, only the command. It must exist when
Docker starts the containers at boot, before the timer's first run. An SDK
that starts without it falls back to the next source of its chain, IMDS,
which `Imds.Secured` closes to the containers. Prometheus builds its EC2
client once, so it would keep that choice until it restarts, and nothing
restarts it any more. With the config file in place and `process.json`
still missing, the SDK simply fails its first attempts and gets the
credentials once the timer has run, 10 seconds after boot.

### Why IMDS's own `Expiration`

`process.json` carries the `Expiration` that IMDS gives, about 6.5 hours
after IMDS issued the key. A shorter one would make the SDKs come back
sooner, but an SDK refuses a key whose `Expiration` has passed. If the
timer then stopped for longer than that, the containers would lose AWS
access while the key was still valid. With IMDS's own, they keep working
as long as the last key that the timer wrote is valid, 5 hours or more, as
with the static file before.

`refresh-ec2-credentials.sh` writes `process.json` only when IMDS answers
with `Code` `Success` and non-empty `AccessKeyId`, `SecretAccessKey`,
`Token` and `Expiration`. Otherwise it exits with an error and keeps the
file of its last good run.

## Alternatives we considered and rejected

### Disabling `Imds.Secured`

Not acceptable — customer policy scanners would flag and page.

### Restarting the containers when the key changes

What v2.7 to v3.4.1 did, with the static credentials file (see above). It
left the containers' ports free for a moment about once an hour, where any
local user could listen.

### `credential_process` with SUID wrapper

A tiny C binary marked setuid-root that fetches IMDS on demand. Would
work but introduces setuid-root attack surface for marginal benefit
over a tmpfs file with tight ACLs.

### IMDS proxy on the host

Run a proxy (socat / nginx / custom Go) on the host that listens on
an internal IP and forwards IMDS requests to 169.254.169.254 when
they come from a container. Would let containers call IMDS "directly".
But requires iptables DNAT rules, network-namespace awareness, and
adds a new service to maintain. Complex for minimal gain.

### Container runs as root

Simplest but violates container-isolation principles. node_exporter
and prometheus both publish non-root as the recommended default.

## Security properties of the chosen solution

1. **No persistent-disk exposure**: `/run/` is tmpfs. Credentials never
   touch the EBS root volume and disappear on reboot. The config file on
   persistent disk holds no secret.
2. **ACL-restricted**: `0750` directory, `0640` file (`process.json`, the
   only copy of the key), owner `root`, group `monitoring-creds`. Only root
   and the containers that get the group through `group_add` can read the
   file: prometheus (UID 65534), cloudwatch-exporter (UID 65534 since
   v0.18) and grafana (UID 472). Cluster users get "Permission denied".
3. **Short-lived**: IAM role credentials from IMDSv2 expire about 6.5 hours
   after IMDS issues them, and IMDS issues a new key about once an hour.
   The timer refreshes the files every 5 minutes. Each container uses a key
   until its `Expiration`, then reads `process.json` again.
4. **Atomic updates**: `tmp + rename` means a container never sees a
   half-written file even mid-refresh.
5. **Same access as IMDS**: the file holds the instance role's
   credentials. On ParallelCluster those include everything
   ParallelCluster attaches to the head node's role plus the cluster's
   `AdditionalIamPolicies`, not only the monitoring policy. Reading the
   file is therefore equivalent to IMDS access, which `Imds.Secured`
   limits to root, ParallelCluster's administrative user and the cluster's
   default user. The file is restricted further: to root and the three
   containers (property 2).
   On AWS PCS login nodes nothing limits the metadata service by default:
   it answers every local process, so every account there can get the same
   credentials from it, and the file's restriction protects nothing. The
   installer option `--imds-root-only` limits it to root there (see
   [IAM instance profile permissions](../README.md#3-iam-instance-profile-permissions)
   in the README).
6. **What the role can do with the Grafana secrets**: whoever holds the
   role can read the cluster's Grafana admin password and Cognito settings
   from Parameter Store. With the policies of
   [iam/README.md](../iam/README.md), the role creates the admin password
   at the first install and can never replace or delete either parameter.
   The README's [Security](../README.md#security) section lists who can
   read them on each kind of node.
7. **No restarts**: a new key reaches the containers without a restart, so
   their ports stay bound and no local user can take one over when the
   key changes.

## A note for maintainers

Compose recreates a container only when its definition changes: its
image, environment, mounts and so on. Until v3.4.1, the restarts about once
an hour also applied, within the hour, changes to files that a container
reads only when it starts, such as cloudwatch-exporter's `config.yml` and
Grafana's data source provisioning. Nothing does that any more. A release
that changes such a file must restart that container itself, or change its
definition. The installer reloads Prometheus (SIGHUP) at every run.

## What would change this design

- **Slurm 25.11 native /metrics endpoints**: much of what we use EC2 SD
  for (discovering compute nodes) could be replaced by querying Slurm
  directly. If we drop `ec2_sd_configs`, Prometheus no longer needs AWS
  credentials at all. This is Phase 3 territory.
- **Container networking redesign**: if we ever move off `network_mode:
  host`, we could add a sidecar in the same pod/network namespace that
  runs privileged and proxies IMDS. But `network_mode: host` is
  deliberate for scraping host metrics, so this isn't on the near-term
  roadmap.
