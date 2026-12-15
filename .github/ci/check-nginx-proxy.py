#!/usr/bin/env python3
"""Check that nginx proxies only to services of the head/login node stack.

compose/head.yml starts nginx, and with it the services that run wherever
nginx runs: on ParallelCluster head nodes and AWS PCS login nodes, with
native Slurm metrics or with the Slurm exporter. A proxy_pass to any other
address reaches nothing that the stack runs on that node. Any local user can
listen on an unprivileged port, and nginx then serves their content at the
origin of Grafana.

Every proxy_pass in the configuration that nginx loads must be
http://IP:PORT, with an optional path, where IP:PORT is a listen address
that compose/head.yml states for one of its services:

- a service on the host network with --web.listen-address=IP:PORT in its
  command (Prometheus, the Pushgateway);
- a service on the host network with GF_SERVER_HTTP_ADDR=IP in its
  environment (Grafana), on port GF_SERVER_HTTP_PORT, or on 3000, Grafana's
  default, when that is unset;
- a port that a service publishes on a host address (ports: IP:PORT:...).

The address must be the same text. A host name fails: localhost, for
example, can also resolve to ::1, where no service of the stack listens, so
a local user could listen there. Every other form of target fails too,
because it can't be matched to a service: https, a variable, an upstream
name, a UNIX socket. So does a configuration without any proxy_pass, because
the check would then prove nothing. Other *_pass directives (fastcgi_pass,
grpc_pass, uwsgi_pass and so on) are not checked: the stack uses none.

Usage: check-nginx-proxy.py NGINX_DUMP COMPOSE_JSON
  NGINX_DUMP    the output of `nginx -T`, which holds every file that nginx
                loads, or one nginx configuration file
  COMPOSE_JSON  the output of `docker compose config --format json` for the
                rendered compose/head.yml
Exits 1 when a target fails.
"""
import json
import re
import sys

# nginx's tokens: a comment (a # that starts a token, to the end of the
# line), a quoted string, which may hold any character and backslash
# escapes, one of ; { }, or a bare word.
TOKEN = re.compile(r"""\s+|#[^\n]*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[;{}]|[^\s;{}]+""", re.S)
TARGET = re.compile(r"http://(\d{1,3}(?:\.\d{1,3}){3}|\[[0-9A-Fa-f:.]+\]):(\d{1,5})(?:/.*)?")
LISTEN_FLAG = "--web.listen-address="
GRAFANA_DEFAULT_PORT = "3000"


def tokens(text):
    """The tokens of an nginx configuration, without comments and quotes."""
    found = []
    for m in TOKEN.finditer(text):
        t = m.group(0)
        if t.isspace() or t.startswith("#"):
            continue
        if len(t) >= 2 and t[0] in "\"'" and t[-1] == t[0]:
            t = t[1:-1]
        found.append(t)
    return found


def proxy_targets(text):
    """The argument of every proxy_pass directive of an nginx configuration."""
    toks = tokens(text)
    return [toks[i + 1] if i + 1 < len(toks) else "" for i, t in enumerate(toks) if t == "proxy_pass"]


def listeners(compose):
    """{IP:PORT: service} for the listen addresses that a compose file states,
    from its `docker compose config --format json` output."""
    found = {}
    for name, svc in sorted((compose.get("services") or {}).items()):
        if svc.get("network_mode") == "host":
            for arg in svc.get("command") or []:
                if arg.startswith(LISTEN_FLAG):
                    found[arg[len(LISTEN_FLAG):]] = name
            env = svc.get("environment") or {}
            if env.get("GF_SERVER_HTTP_ADDR"):
                port = env.get("GF_SERVER_HTTP_PORT") or GRAFANA_DEFAULT_PORT
                found["%s:%s" % (env["GF_SERVER_HTTP_ADDR"], port)] = name
        for port in svc.get("ports") or []:
            if port.get("host_ip") and port.get("published"):
                found["%s:%s" % (port["host_ip"], port["published"])] = name
    return found


def check(text, compose):
    """(the lines for the targets that pass, the errors) for the proxy_pass
    targets of an nginx configuration, against a compose file's services."""
    known = listeners(compose)
    passed, errors = [], []
    targets = proxy_targets(text)
    for target in targets:
        m = TARGET.fullmatch(target)
        if not m:
            errors.append("proxy_pass %s: not http://IP:PORT, so it can't be matched to a service "
                          "of compose/head.yml" % target)
            continue
        address = "%s:%s" % m.groups()
        if address in known:
            passed.append("proxy_pass %s: %s" % (target, known[address]))
        else:
            errors.append("proxy_pass %s: no service of compose/head.yml listens on %s" % (target, address))
    if not targets:
        errors.append("no proxy_pass in the nginx configuration, so the check would prove nothing")
    return passed, errors


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as fh:
        text = fh.read()
    with open(sys.argv[2], encoding="utf-8") as fh:
        compose = json.load(fh)
    passed, errors = check(text, compose)
    for line in passed:
        print("ok   " + line)
    for line in errors:
        print("ERROR " + line)
    if errors:
        print("The listen addresses that compose/head.yml states: "
              + ", ".join("%s (%s)" % item for item in sorted(listeners(compose).items())))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
