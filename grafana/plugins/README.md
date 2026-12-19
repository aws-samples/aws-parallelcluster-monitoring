# grafana/plugins

This directory is here so that it exists. `compose/head.yml` mounts
`grafana/` as Grafana's provisioning directory, and Grafana reads
`/etc/grafana/provisioning/plugins` at every start. Without the directory it
logs the error `Failed to read plugin provisioning files from directory`,
which means nothing and misleads whoever reads the log.

The stack provisions no app plugin, so the directory holds only this file,
which Grafana doesn't read: it is not a provisioning file.
