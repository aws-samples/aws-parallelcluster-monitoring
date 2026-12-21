#!/usr/bin/env python3
"""Check that nginx proxies only to services of the head/login node stack,
and listens only on the ports of the web entry.

compose/head.yml starts nginx, and with it the services that run wherever
nginx runs: on ParallelCluster head nodes and AWS PCS login nodes, with
native Slurm metrics or with the Slurm exporter. A proxy_pass to any other
address reaches nothing that the stack runs on that node. Any local user can
listen on an unprivileged port, and nginx then serves their content at the
origin of Grafana.

Every proxy_pass in the configuration that nginx loads must have one of two
forms. The first is http://IP:PORT, with an optional path, where IP:PORT is
a listen address that compose/head.yml states for one of its services:

- a service on the host network with --web.listen-address=IP:PORT in its
  command (Prometheus, the Pushgateway);
- a service on the host network with GF_SERVER_HTTP_ADDR=IP in its
  environment and GF_SERVER_PROTOCOL unset or http (Grafana), on port
  GF_SERVER_HTTP_PORT, or on 3000, Grafana's default, when that is unset;
- a port that a service publishes on a host address (ports: IP:PORT:...).

The address must be the same text. A host name fails: localhost, for
example, can also resolve to ::1, where no service of the stack listens, so
a local user could listen there.

The second is http://unix:PATH:, with an optional path, where PATH is the
Unix socket of a service with GF_SERVER_PROTOCOL=socket and
GF_SERVER_SOCKET=PATH in its environment (Grafana). No local user can take
over a socket the way they can take a free port, as long as they can't
write in its directory. So:

- the service mounts the socket's directory read-write at the same path, so
  the socket is created in the host's directory;
- nginx mounts that directory read-only at the same path, so it reaches the
  socket and can't replace it;
- no other service mounts the directory, or one above it, read-write: a
  container that runs as root could replace the socket.

On the node, the directory belongs to the service's user, and only root and
that user can write in it. A compose file can't show that, so this check
doesn't: cost/tests/test_nginx.py checks the tmpfiles.d entry that creates
the directory, and the installer checks its owner and mode before it starts
the stack.

Every other form of target fails, because it can't be matched to a service:
https, a variable, an upstream name. So does a configuration without any
proxy_pass, because the check would then prove nothing. Other *_pass
directives (fastcgi_pass, grpc_pass, uwsgi_pass and so on) are not checked:
the stack uses none.

nginx runs on the host network, so each listen directive opens a port of the
node. The configuration must have exactly the two servers of the web entry:
one for port 80, which only redirects to port 443, and one for port 443,
which serves TLS. Each listens on the node's IPv4 and IPv6 addresses, so a
client of either family gets the same locations and the same rules. Any
other listen directive fails, and so does a port 443 without ssl, without
one of the two address families, or with a server per family: up to v3.5 it
listened on IPv4 only, while port 80 sent IPv6 clients there.

Usage: check-nginx-proxy.py NGINX_DUMP COMPOSE_JSON
  NGINX_DUMP    the output of `nginx -T`, which holds every file that nginx
                loads, or one nginx configuration file
  COMPOSE_JSON  the output of `docker compose config --format json` for the
                rendered compose/head.yml
Exits 1 when a target or a listen directive fails.
"""
import json
import posixpath
import re
import sys

# nginx's tokens: a comment (a # that starts a token, to the end of the
# line), a quoted string, which may hold any character and backslash
# escapes, one of ; { }, or a bare word.
TOKEN = re.compile(r"""\s+|#[^\n]*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[;{}]|[^\s;{}]+""", re.S)
TARGET = re.compile(r"http://(\d{1,3}(?:\.\d{1,3}){3}|\[[0-9A-Fa-f:.]+\]):(\d{1,5})(?:/.*)?")
UNIX_TARGET = re.compile(r"http://unix:(/[^:\s]+):(/.*)?")
LISTEN_FLAG = "--web.listen-address="
GRAFANA_DEFAULT_PORT = "3000"
# The servers of the web entry, by the arguments of their listen directives.
SERVERS = (("80 default_server", "[::]:80 default_server"), ("443 ssl", "[::]:443 ssl"))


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


def listens(text):
    """The listen directives of an nginx configuration, by server: for each
    server block that has one, in the order of the configuration, the
    arguments of its listen directives, one string per directive. A listen
    directive outside every server block is a list of its own."""
    toks = tokens(text)
    ends = (";", "{", "}")
    found, server, depth, server_depth = [], None, 0, None
    for i, t in enumerate(toks):
        if t == "{":
            depth += 1
            if server_depth is None and i > 0 and toks[i - 1] == "server" and (i == 1 or toks[i - 2] in ends):
                server, server_depth = [], depth
                found.append(server)
        elif t == "}":
            if depth == server_depth:
                server, server_depth = None, None
            depth -= 1
        elif t == "listen" and (i == 0 or toks[i - 1] in ends):
            end = i + 1
            while end < len(toks) and toks[end] not in ends:
                end += 1
            args = " ".join(toks[i + 1:end])
            if server is None:
                found.append([args])
            else:
                server.append(args)
    return [block for block in found if block]


def listen_text(block):
    return " and ".join("listen %s" % args for args in block)


def check_listens(text):
    """(the lines for the listen directives that pass, the errors) for an
    nginx configuration: its servers must listen as those of SERVERS do,
    each once, and no other server may listen."""
    found = [tuple(block) for block in listens(text)]
    passed = ["listen %s" % args for block in SERVERS if found.count(block) == 1 for args in block]
    errors = ["a server with %s: the web entry has one server with %s"
              % (listen_text(block), ", and one with ".join(listen_text(other) for other in SERVERS))
              for block in found if block not in SERVERS]
    for block in SERVERS:
        if found.count(block) != 1:
            errors.append("%d servers with %s in the nginx configuration, not 1"
                          % (found.count(block), listen_text(block)))
    return passed, errors


def binds(svc):
    """The bind mounts of a compose service, as (source, target, read-only),
    with normalized paths: a trailing slash can't hide a directory."""
    return [(posixpath.normpath(m.get("source") or ""), posixpath.normpath(m.get("target") or ""),
             bool(m.get("read_only")))
            for m in svc.get("volumes") or [] if m.get("type") == "bind"]


def socket_of(svc):
    """The Unix socket that a compose service serves HTTP on, or None: a
    socket-mode Grafana whose socket directory is a read-write bind mount at
    the same path."""
    env = svc.get("environment") or {}
    path = env.get("GF_SERVER_SOCKET") or ""
    if env.get("GF_SERVER_PROTOCOL") != "socket" or not path.startswith("/"):
        return None
    directory = posixpath.dirname(path)
    return path if (directory, directory, False) in binds(svc) else None


def listeners(compose):
    """{address: service} for the listen addresses that a compose file states,
    from its `docker compose config --format json` output: IP:PORT, or
    unix:PATH for a Unix socket."""
    found = {}
    for name, svc in sorted((compose.get("services") or {}).items()):
        env = svc.get("environment") or {}
        if svc.get("network_mode") == "host":
            for arg in svc.get("command") or []:
                if arg.startswith(LISTEN_FLAG):
                    found[arg[len(LISTEN_FLAG):]] = name
            # A socket-mode Grafana listens on no TCP port, even with an
            # address set.
            if env.get("GF_SERVER_HTTP_ADDR") and (env.get("GF_SERVER_PROTOCOL") or "http") == "http":
                port = env.get("GF_SERVER_HTTP_PORT") or GRAFANA_DEFAULT_PORT
                found["%s:%s" % (env["GF_SERVER_HTTP_ADDR"], port)] = name
        # A file of the host, whatever the service's network.
        path = socket_of(svc)
        if path:
            found["unix:" + path] = name
        for port in svc.get("ports") or []:
            if port.get("host_ip") and port.get("published"):
                found["%s:%s" % (port["host_ip"], port["published"])] = name
    return found


def exposes(source, directory):
    """Whether a bind mount of source gives access to directory: source is
    the directory or one above it. Both paths are normalized."""
    return directory == source or directory.startswith(source.rstrip("/") + "/")


def socket_errors(target, path, owner, services):
    """The errors of a proxy_pass to the Unix socket path that the service
    owner creates."""
    errors = []
    directory = posixpath.dirname(path)
    if (directory, directory, True) not in binds(services.get("nginx") or {}):
        errors.append("proxy_pass %s: the nginx service doesn't mount %s read-only at the same path"
                      % (target, directory))
    for name, svc in sorted(services.items()):
        if name != owner and any(not ro and exposes(source, directory) for source, _, ro in binds(svc)):
            errors.append("proxy_pass %s: %s mounts %s, or a directory above it, read-write, so it could "
                          "replace the socket of %s" % (target, name, directory, owner))
    return errors


def check(text, compose):
    """(the lines for the targets that pass, the errors) for the proxy_pass
    targets of an nginx configuration, against a compose file's services."""
    known = listeners(compose)
    services = compose.get("services") or {}
    passed, errors = [], []
    targets = proxy_targets(text)
    for target in targets:
        m = UNIX_TARGET.fullmatch(target)
        if m:
            address = "unix:" + m.group(1)
            if address not in known:
                errors.append("proxy_pass %s: no service of compose/head.yml listens on %s" % (target, address))
                continue
            problems = socket_errors(target, m.group(1), known[address], services)
            if problems:
                errors.extend(problems)
            else:
                passed.append("proxy_pass %s: %s" % (target, known[address]))
            continue
        m = TARGET.fullmatch(target)
        if not m:
            errors.append("proxy_pass %s: neither http://IP:PORT nor http://unix:PATH:, so it can't be matched "
                          "to a service of compose/head.yml" % target)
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
    listening, listen_errors = check_listens(text)
    for line in listening + passed:
        print("ok   " + line)
    for line in listen_errors + errors:
        print("ERROR " + line)
    if errors:
        print("The listen addresses that compose/head.yml states: "
              + ", ".join("%s (%s)" % item for item in sorted(listeners(compose).items())))
    return 1 if errors or listen_errors else 0


if __name__ == "__main__":
    sys.exit(main())
