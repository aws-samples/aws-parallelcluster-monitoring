# grafana/alerting

This directory is here so that it exists. `compose/head.yml` mounts
`grafana/` as Grafana's provisioning directory, and Grafana reads
`/etc/grafana/provisioning/alerting` at every start. Without the directory
it logs the error `can't read alerting provisioning files from directory`,
which means nothing and misleads whoever reads the log.

The stack provisions no Grafana alert rule, contact point or notification
policy: its alerts are Prometheus rules, in `prometheus/rules/`. So the
directory holds only this file, which Grafana doesn't read: it is not a
provisioning file.
