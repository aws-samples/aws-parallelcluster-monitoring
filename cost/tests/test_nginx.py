"""nginx on head and login nodes (nginx/conf.d/nginx.conf, and
nginx/pushgateway.location when the Pushgateway is on).

.github/ci/check-nginx-proxy.py, which CI runs on the output of nginx -T,
fails when a proxy_pass target isn't the listen address or the Unix socket
of a service in compose/head.yml. These tests run its scan and its table of
listen addresses on strings and dicts, without Docker. They also run the
installer's reload_nginx with bash and a stub docker, and check the
directory of Grafana's socket, which the check can't see, how the installer
creates it, the mode of nginx's TLS key, the image pins of compose/*.yml
(an exact version and a digest for every image), and the settings that keep
Grafana from contacting grafana.com on its own.
"""
import copy
import glob
import importlib.util
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

from . import test_queries as q
from .test_units import shell_function

NGINX_CONF = os.path.join(q.REPO, "nginx", "conf.d", "nginx.conf")
# The Pushgateway's route, which the installer copies next to nginx.conf
# only when the Pushgateway is on.
PUSHGATEWAY_LOCATION = os.path.join(q.REPO, "nginx", "pushgateway.location")
INCLUDE_LOCATIONS = "include /etc/nginx/conf.d/*.location;"
SCRIPT = os.path.join(q.REPO, ".github", "ci", "check-nginx-proxy.py")
COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
HEAD_YML = os.path.join(q.REPO, "compose", "head.yml")
TMPFILES = os.path.join(q.REPO, "systemd", "aws-parallelcluster-monitoring-tmpfiles.conf")
COGNITO_SH = os.path.join(q.REPO, "custom-metrics", "refresh-grafana-cognito.sh")
SOCKET_DIR = "/run/aws-parallelcluster-monitoring/grafana"
SOCKET = SOCKET_DIR + "/grafana.sock"
SOCKET_TARGET = "http://unix:%s:/" % SOCKET
COMPOSE_FILES = os.path.join(q.REPO, "compose", "*.yml")
# nginx's image: the patch release and the digest.
NGINX_PIN_RE = re.compile(r"nginx:\d+\.\d+\.\d+-alpine@sha256:[0-9a-f]{64}")
# An image reference that names a version of three numbers, with or without
# a suffix, and then its digest.
EXACT_IMAGE_RE = re.compile(r".*:v?\d+\.\d+\.\d+([-.][0-9A-Za-z.-]+)?@sha256:[0-9a-f]{64}")
NOT_A_FORM = "neither http://IP:PORT nor http://unix:PATH:, so it can't be matched to a service of compose/head.yml"


def load_script():
    spec = importlib.util.spec_from_file_location("check_nginx_proxy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cnp = load_script()


def bind(source, target=None, read_only=False):
    """A bind mount as `docker compose config --format json` prints it: a
    read-write one has no read_only key."""
    mount = {"type": "bind", "source": source, "target": target or source}
    if read_only:
        mount["read_only"] = True
    return mount


# compose/head.yml as `docker compose config --format json` prints it with
# the Pushgateway on (COMPOSE_PROFILES=pushgateway), with the keys that the
# check reads. HEAD_DEFAULT, below, is the default: without the Pushgateway.
HEAD = {"services": {
    "pushgateway": {"network_mode": "host", "command": ["--web.listen-address=127.0.0.1:9091"]},
    "prometheus": {"network_mode": "host", "command": [
        "--config.file=/etc/prometheus/prometheus.yml", "--storage.tsdb.path=/prometheus",
        "--web.external-url=/prometheus/", "--web.route-prefix=/", "--web.listen-address=127.0.0.1:9090"]},
    "grafana": {"network_mode": "host", "environment": {
        "GF_SECURITY_ADMIN_PASSWORD__FILE": "/run/grafana-secrets/admin-password",
        "GF_SERVER_PROTOCOL": "socket", "GF_SERVER_SOCKET": SOCKET},
        "volumes": [{"type": "volume", "source": "grafana-data", "target": "/var/lib/grafana"},
                    bind("/run/grafana-secrets", read_only=True), bind(SOCKET_DIR)]},
    "prometheus-node-exporter": {"network_mode": "host", "command": [
        "--path.rootfs=/host", "--collector.textfile", "--collector.textfile.directory=/textfile"],
        "volumes": [bind("/", "/host", read_only=True)]},
    "nginx": {"network_mode": "host", "volumes": [
        bind("/opt/aws-parallelcluster-monitoring/nginx/conf.d", "/etc/nginx/conf.d/"),
        bind(SOCKET_DIR, read_only=True)]},
    "cloudwatch-exporter": {"ports": [
        {"mode": "ingress", "host_ip": "127.0.0.1", "target": 9106, "published": "9106", "protocol": "tcp"}]},
}}
HEAD_LISTENERS = {"unix:" + SOCKET: "grafana", "127.0.0.1:9090": "prometheus",
                  "127.0.0.1:9091": "pushgateway", "127.0.0.1:9106": "cloudwatch-exporter"}
# Without its profile, Compose has no pushgateway service.
HEAD_DEFAULT = {"services": {name: svc for name, svc in HEAD["services"].items() if name != "pushgateway"}}

# The last lines of v3.4's nginx.conf before its closing brace.
V34_BLOCK = ("  \n"
             "  location /slurmexporter/ {\n"
             "   proxy_pass http://localhost:8080/;\n"
             "   proxy_set_header Host $http_host;\n"
             "  }\n")


def location(target):
    return "location /x/ {\n  proxy_pass %s;\n}\n" % target


def with_pushgateway_location():
    """nginx.conf as nginx loads it with the Pushgateway on: the location
    file in place of the include line."""
    text = q.read(NGINX_CONF)
    if text.count(INCLUDE_LOCATIONS) != 1:
        raise AssertionError("nginx.conf doesn't include the location files once")
    return text.replace(INCLUDE_LOCATIONS, q.read(PUSHGATEWAY_LOCATION))


class RepositoryConfigTest(unittest.TestCase):

    def test_the_two_targets_are_services(self):
        # The default: no Pushgateway, and no route to its port.
        passed, errors = cnp.check(q.read(NGINX_CONF), HEAD_DEFAULT)
        self.assertEqual(errors, [])
        self.assertEqual(passed, ["proxy_pass %s: grafana" % SOCKET_TARGET,
                                  "proxy_pass http://127.0.0.1:9090/: prometheus"])
        # Outside its comments, nginx.conf doesn't name the Pushgateway's port.
        self.assertNotIn("9091", " ".join(cnp.tokens(q.read(NGINX_CONF))))

    def test_with_the_pushgateway_on_its_route_is_a_service_too(self):
        passed, errors = cnp.check(with_pushgateway_location(), HEAD)
        self.assertEqual(errors, [])
        self.assertEqual(passed, ["proxy_pass %s: grafana" % SOCKET_TARGET,
                                  "proxy_pass http://127.0.0.1:9090/: prometheus",
                                  "proxy_pass http://127.0.0.1:9091/: pushgateway"])

    def test_the_pushgateway_route_fails_without_the_pushgateway(self):
        # With the Pushgateway off, nothing of the stack listens on its
        # port, and any local account could: nginx would serve that
        # account's content at Grafana's origin. Up to v3.4.4 the route was
        # part of nginx.conf.
        passed, errors = cnp.check(with_pushgateway_location(), HEAD_DEFAULT)
        self.assertEqual(len(passed), 2)
        self.assertEqual(errors, ["proxy_pass http://127.0.0.1:9091/: no service of compose/head.yml listens on "
                                  "127.0.0.1:9091"])

    def test_the_location_file_is_the_route_with_the_local_only_rule(self):
        code = [line.strip() for line in q.read(PUSHGATEWAY_LOCATION).split("\n")
                if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(code, ["location /pushgateway/ {", "allow 127.0.0.1;", "allow ::1;", "deny all;",
                                "proxy_pass http://127.0.0.1:9091/;", "proxy_set_header Host $http_host;", "}"])

    def test_nginx_conf_includes_the_location_files_in_its_https_server(self):
        servers = re.findall(r"^server \{\n(.*?)^\}", q.read(NGINX_CONF), re.M | re.S)
        self.assertEqual(len(servers), 2)
        self.assertNotIn("include", servers[0])
        self.assertEqual([line.strip() for line in servers[1].split("\n") if line.strip().startswith("include")],
                         [INCLUDE_LOCATIONS])
        # In the directory that compose/head.yml mounts as nginx's conf.d,
        # where the installer copies the file.
        self.assertIn("      - '__MONITORING_HOME__/nginx/conf.d:/etc/nginx/conf.d/'\n",
                      service_block(q.read(HEAD_YML), "nginx"))
        # The image's own nginx.conf includes conf.d/*.conf at the http
        # level, where a location block would be an error: the file has
        # another suffix.
        self.assertFalse(PUSHGATEWAY_LOCATION.endswith(".conf"))
        self.assertEqual(sorted(os.listdir(os.path.dirname(NGINX_CONF))), ["nginx.conf"])

    def test_the_pushgateway_starts_only_with_its_profile(self):
        block = service_block(q.read(HEAD_YML), "pushgateway")
        self.assertIn("    profiles: ['pushgateway']\n", block)
        self.assertEqual(q.read(HEAD_YML).count("profiles:"), 1)

    def test_v3_4_route_fails(self):
        text = q.read(NGINX_CONF)
        text = text[:text.rindex("}")] + V34_BLOCK + "}"
        passed, errors = cnp.check(text, HEAD_DEFAULT)
        self.assertEqual(len(passed), 2)
        self.assertEqual(errors, ["proxy_pass http://localhost:8080/: " + NOT_A_FORM])


class TargetTest(unittest.TestCase):

    def test_targets_without_a_service(self):
        for target, address in (
                ("http://127.0.0.1:8080/", "127.0.0.1:8080"),   # nothing
                ("http://127.0.0.1:9092/", "127.0.0.1:9092"),   # the Slurm exporter, a systemd unit
                ("http://127.0.0.1:6820/", "127.0.0.1:6820"),   # slurmctld's metrics
                ("http://127.0.0.1:9100/", "127.0.0.1:9100"),   # node-exporter states no address
                ("http://127.0.0.1:3000/", "127.0.0.1:3000"),   # Grafana serves on its Unix socket only
                ("http://[::1]:3000/", "[::1]:3000"),           # and on no IPv6 address either
                ("http://unix:/run/grafana.sock:/", "unix:/run/grafana.sock")):  # a socket no service creates
            with self.subTest(target=target):
                passed, errors = cnp.check(location(target), HEAD)
                self.assertEqual(passed, [])
                self.assertEqual(errors, ["proxy_pass %s: no service of compose/head.yml listens on %s"
                                          % (target, address)])

    def test_targets_that_are_not_http_ip_port(self):
        for target in ("http://localhost:3000/", "https://127.0.0.1:3000/", "http://127.0.0.1:$grafana_port/",
                       "$backend", "http://grafana_upstream", "http://127.0.0.1/", "http://127.0.0.1"):
            with self.subTest(target=target):
                passed, errors = cnp.check(location(target), HEAD)
                self.assertEqual(passed, [])
                self.assertEqual(errors, ["proxy_pass %s: %s" % (target, NOT_A_FORM)])

    def test_targets_that_pass(self):
        for target, service in (("http://127.0.0.1:9091/", "pushgateway"), ("http://127.0.0.1:9091", "pushgateway"),
                                ("http://127.0.0.1:9090/api/", "prometheus"),
                                ("http://127.0.0.1:9106/metrics", "cloudwatch-exporter")):
            with self.subTest(target=target):
                self.assertEqual(cnp.check(location(target), HEAD),
                                 (["proxy_pass %s: %s" % (target, service)], []))

    def test_no_proxy_pass_fails(self):
        passed, errors = cnp.check("server {\n  listen 443 ssl;\n  root /usr/share/nginx/html;\n}\n", HEAD)
        self.assertEqual(passed, [])
        self.assertEqual(errors, ["no proxy_pass in the nginx configuration, so the check would prove nothing"])


class ScanTest(unittest.TestCase):

    def test_parsing(self):
        bad = "http://127.0.0.1:8080/"
        for label, text, expected in (
                ("double-quoted", 'proxy_pass "%s";' % bad, [bad]),
                ("single-quoted", "proxy_pass '%s';" % bad, [bad]),
                ("split over lines", "location / {\n  proxy_pass\n      %s\n  ;\n}" % bad, [bad]),
                ("commented out", "# proxy_pass %s;\n  #proxy_pass %s;\nproxy_pass http://127.0.0.1:3000/;"
                 % (bad, bad), ["http://127.0.0.1:3000/"]),
                ("comment after a semicolon", "proxy_pass http://127.0.0.1:3000/;# proxy_pass %s;" % bad,
                 ["http://127.0.0.1:3000/"]),
                ("# in a quoted string", 'add_header X-Note "not # a comment";\nproxy_pass %s;' % bad, [bad]),
                ("# in a quoted string with an escaped quote",
                 'add_header X-Note "a \\" # b";\nproxy_pass %s;' % bad, [bad]),
                ("# inside a word", "add_header X-Note a#b;\nproxy_pass %s;" % bad, [bad]),
                ("another directive", "proxy_pass_header Server;\nproxy_pass_request_body on;", []),
                ("nginx -T's file headers",
                 "# configuration file /etc/nginx/nginx.conf:\nhttp {\n}\n\n"
                 "# configuration file /etc/nginx/conf.d/nginx.conf:\nproxy_pass %s;\n" % bad, [bad])):
            with self.subTest(case=label):
                self.assertEqual(cnp.proxy_targets(text), expected)


class ListenersTest(unittest.TestCase):

    def test_head(self):
        self.assertEqual(cnp.listeners(HEAD), HEAD_LISTENERS)

    def test_listen_settings_count_only_on_the_host_network(self):
        # Elsewhere they are addresses in the container's own network. The
        # socket is a file of the host, whatever the network.
        compose = copy.deepcopy(HEAD)
        for name in ("prometheus", "pushgateway", "grafana"):
            del compose["services"][name]["network_mode"]
        compose["services"]["grafana"]["network_mode"] = "bridge"
        self.assertEqual(cnp.listeners(compose), {"unix:" + SOCKET: "grafana",
                                                  "127.0.0.1:9106": "cloudwatch-exporter"})

    def test_grafana_http_port(self):
        compose = copy.deepcopy(HEAD)
        env = compose["services"]["grafana"]["environment"]
        env.update(GF_SERVER_PROTOCOL="http", GF_SERVER_HTTP_ADDR="127.0.0.1", GF_SERVER_HTTP_PORT="3001")
        found = cnp.listeners(compose)
        self.assertEqual(found.get("127.0.0.1:3001"), "grafana")
        self.assertNotIn("127.0.0.1:3000", found)
        self.assertNotIn("unix:" + SOCKET, found)
        # A socket-mode Grafana with a leftover address listens on no TCP port.
        env["GF_SERVER_PROTOCOL"] = "socket"
        found = cnp.listeners(compose)
        self.assertEqual({a: s for a, s in found.items() if s == "grafana"}, {"unix:" + SOCKET: "grafana"})

    def test_a_published_port_needs_a_host_address(self):
        compose = copy.deepcopy(HEAD)
        del compose["services"]["cloudwatch-exporter"]["ports"][0]["host_ip"]
        self.assertNotIn("cloudwatch-exporter", cnp.listeners(compose).values())

    def test_a_target_fails_when_its_service_is_missing_or_listens_elsewhere(self):
        missing = copy.deepcopy(HEAD)
        del missing["services"]["prometheus"]
        elsewhere = copy.deepcopy(HEAD)
        elsewhere["services"]["prometheus"]["command"][-1] = "--web.listen-address=127.0.0.1:9095"
        for label, compose in (("missing", missing), ("listens elsewhere", elsewhere)):
            with self.subTest(prometheus=label):
                self.assertEqual(cnp.check(location("http://127.0.0.1:9090/"), compose),
                                 ([], ["proxy_pass http://127.0.0.1:9090/: no service of compose/head.yml "
                                       "listens on 127.0.0.1:9090"]))


class SocketTargetTest(unittest.TestCase):
    """A proxy_pass to a Unix socket passes only when a service creates the
    socket in a directory that no other service can write, and nginx mounts
    that directory read-only."""

    NGINX = "proxy_pass %s: the nginx service doesn't mount %s read-only at the same path" % (
        SOCKET_TARGET, SOCKET_DIR)

    @staticmethod
    def writer(name):
        return ("proxy_pass %s: %s mounts %s, or a directory above it, read-write, so it could replace the "
                "socket of grafana" % (SOCKET_TARGET, name, SOCKET_DIR))

    def check(self, compose, target=SOCKET_TARGET):
        return cnp.check(location(target), compose)

    def test_the_repository_socket_passes(self):
        # node-exporter mounts / read-only, which stays allowed.
        self.assertEqual(self.check(HEAD), (["proxy_pass %s: grafana" % SOCKET_TARGET], []))

    def test_a_socket_that_no_service_declares(self):
        other = SOCKET_DIR + "/other.sock"
        self.assertEqual(self.check(HEAD, "http://unix:%s:/" % other),
                         ([], ["proxy_pass http://unix:%s:/: no service of compose/head.yml listens on unix:%s"
                               % (other, other)]))

    def test_grafana_must_serve_on_the_socket(self):
        # Without its socket mount at the same path, read-write, Grafana's
        # socket isn't the one that nginx sees.
        no_service = ([], ["proxy_pass %s: no service of compose/head.yml listens on unix:%s"
                           % (SOCKET_TARGET, SOCKET)])
        volumes = HEAD["services"]["grafana"]["volumes"]
        for label, env, mounts in (
                ("protocol http", {"GF_SERVER_PROTOCOL": "http"}, volumes),
                ("no protocol", {"GF_SERVER_PROTOCOL": None}, volumes),
                ("no socket mount", {}, volumes[:-1]),
                ("a read-only socket mount", {}, volumes[:-1] + [bind(SOCKET_DIR, read_only=True)]),
                ("a socket mount from another directory", {}, volumes[:-1] + [bind("/run/other", SOCKET_DIR)])):
            with self.subTest(grafana=label):
                compose = copy.deepcopy(HEAD)
                grafana = compose["services"]["grafana"]
                grafana["environment"].update(env)
                grafana["environment"] = {k: v for k, v in grafana["environment"].items() if v is not None}
                grafana["volumes"] = copy.deepcopy(mounts)
                self.assertEqual(self.check(compose), no_service)

    def test_nginx_must_mount_the_directory_read_only(self):
        conf_d = bind("/opt/aws-parallelcluster-monitoring/nginx/conf.d", "/etc/nginx/conf.d/")
        for label, mounts, errors in (
                ("no mount", [conf_d], [self.NGINX]),
                ("a read-write mount", [conf_d, bind(SOCKET_DIR)], [self.NGINX, self.writer("nginx")])):
            with self.subTest(nginx=label):
                compose = copy.deepcopy(HEAD)
                compose["services"]["nginx"]["volumes"] = mounts
                self.assertEqual(self.check(compose), ([], errors))

    def test_no_other_service_may_write_in_the_directory(self):
        for name, mount in (("prometheus", bind(SOCKET_DIR)),
                            ("pushgateway", bind("/run")),
                            ("cloudwatch-exporter", bind("/run/aws-parallelcluster-monitoring/", "/x")),
                            ("prometheus-node-exporter", bind("/", "/host"))):
            with self.subTest(service=name, source=mount["source"]):
                compose = copy.deepcopy(HEAD)
                svc = compose["services"][name]
                svc["volumes"] = [m for m in svc.get("volumes", []) if m["target"] != mount["target"]] + [mount]
                self.assertEqual(self.check(compose), ([], [self.writer(name)]))


def service_block(text, name):
    """The lines of a service of compose/head.yml, as written."""
    m = re.search(r"^  %s:\n((?:(?: {4}.*)?\n)*)" % re.escape(name), text, re.M)
    if m is None:
        raise AssertionError("no service %s in compose/head.yml" % name)
    return m.group(1)


class SocketDirectoryTest(unittest.TestCase):
    """The directory of Grafana's socket, which check-nginx-proxy.py can't
    see: the tmpfiles.d entry that creates it at boot and at every install,
    and the installer's order."""

    def entries(self):
        return [line.split() for line in q.read(TMPFILES).split("\n") if line.strip() and not line.startswith("#")]

    def test_tmpfiles_entry(self):
        self.assertEqual(self.entries(), [["d", "/run/aws-parallelcluster-monitoring", "0755", "root", "root", "-"],
                                          ["d", SOCKET_DIR, "0755", "472", "472", "-"]])

    def test_it_is_the_directory_of_grafanas_socket(self):
        socket = re.findall(r"'GF_SERVER_SOCKET=([^']+)'", q.read(HEAD_YML))
        self.assertEqual([os.path.dirname(path) for path in socket], [self.entries()[1][1]])

    def test_owner_is_grafanas_user(self):
        uid = re.search(r"^GRAFANA_UID=(\d+)$", q.read(COGNITO_SH), re.M).group(1)
        self.assertEqual(self.entries()[1][3:5], [uid, uid])

    def test_install_order(self):
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        composes = [i for i, line in enumerate(lines) if line.startswith("docker compose")]
        self.assertLess(lines.index("install_grafana_socket_dir"), composes[0])
        # nginx first, so that it proxies to the socket before an upgrade
        # stops a Grafana that listens on 127.0.0.1:3000.
        nginx = lines.index('docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d nginx')
        self.assertEqual(nginx, composes[0])
        self.assertLess(nginx, lines.index("-p monitoring-head up -d"))

    def test_grafana_keeps_its_secrets_and_its_image_entrypoint(self):
        # Cognito: the env file, the client secret's mount, and /run.sh,
        # which reads GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET__FILE.
        block = service_block(q.read(HEAD_YML), "grafana")
        self.assertIn("\n    env_file:\n", "\n" + block)
        self.assertIn("      - '/run/grafana-secrets/cognito.env'\n", block)
        self.assertIn("      - '/run/grafana-secrets:/run/grafana-secrets:ro'\n", block)
        entrypoint = re.findall(r"^    entrypoint: (.*)$", block, re.M)
        self.assertEqual(len(entrypoint), 1)
        self.assertTrue(entrypoint[0].endswith(" && exec /run.sh \"$$@\"', 'grafana-entrypoint']"), entrypoint)


# A stub command: logs its name and arguments to $STUB/log, then exits with
# the status that the test set for this call in $STUB/NAME.rc: the n-th
# word for the n-th call, the last word after that, 0 without the file.
STUB_COMMAND = r'''#!/bin/sh
name="${0##*/}"
printf '%s %s\n' "$name" "$*" >> "$STUB/log"
[ -e "$STUB/$name.rc" ] || exit 0
n="$(grep -c "^$name " "$STUB/log")"
set -- $(cat "$STUB/$name.rc")
[ "$n" -le "$#" ] || n="$#"
eval "exit \${$n}"
'''
# getent passwd ID and getent group ID find an entry when the test created
# $STUB/passwd-ID or $STUB/group-ID.
STUB_GETENT = r'''#!/bin/sh
printf 'getent %s\n' "$*" >> "$STUB/log"
[ -e "$STUB/$1-$2" ] || exit 2
echo "someone:x:$2:"
'''
# stat prints what the test put in $STUB/stat.out.
STUB_STAT = r'''#!/bin/sh
printf 'stat %s\n' "$*" >> "$STUB/log"
cat "$STUB/stat.out"
'''
TMPFILES_CONF = "/etc/tmpfiles.d/aws-parallelcluster-monitoring.conf"
INSTALL_ENTRY = "install -m 0644 %s/systemd/aws-parallelcluster-monitoring-tmpfiles.conf %s" % (q.REPO, TMPFILES_CONF)
CREATE = "systemd-tmpfiles --create " + TMPFILES_CONF
PASSWD = "getent passwd 472"
GROUP = "getent group 472"
GROUPADD = "groupadd --system --gid 472 monitoring-grafana"
USERADD = ("useradd --system --uid 472 --gid 472 --no-create-home --home-dir / --shell /sbin/nologin "
           "--comment Grafana container user, aws-parallelcluster-monitoring monitoring-grafana")
STAT = "stat -c %u:%g %a " + SOCKET_DIR
ACCOUNT_CREATED = ("[monitoring-install] Created the local account monitoring-grafana (uid 472, gid 472, no login): "
                   "this systemd needs an account for the owner of Grafana's socket directory\n")
READY = "[monitoring-install] Grafana's socket directory %s is ready (uid 472, mode 0755)\n" % SOCKET_DIR
NOT_CREATED = ("[monitoring-install][ERROR] systemd-tmpfiles could not create %s, the directory of Grafana's "
               "socket\n" % SOCKET_DIR)


# openssl req, as OpenSSL 1.0.2 writes its files: the key and the
# certificate with the process umask, and over an existing file in place,
# which keeps that file's mode.
STUB_OPENSSL = r'''#!/bin/sh
[ "$1" = req ] || exit 1
while [ "$#" -gt 0 ]; do
    case "$1" in
        -keyout|-out) : > "$2" || exit 1 ;;
    esac
    shift
done
'''
# How v3.4.3 created the key and the certificate.
V343_TLS_KEY = """openssl req -new -x509 -nodes -newkey rsa:4096 -days 3650 \\
    -keyout "${nginx_ssl_dir}/nginx.key" \\
    -out "${nginx_ssl_dir}/nginx.crt" \\
    -config "${nginx_dir}/openssl.cnf" >/dev/null 2>&1
"""


def tls_key_block():
    """The lines of install.sh that create nginx's key and certificate."""
    lines = q.read(INSTALL_SH).split("\n")
    start = lines.index('        rm -f "${nginx_ssl_dir}/nginx.key"')
    end = lines.index('        chmod 0644 "${nginx_ssl_dir}/nginx.crt"')
    return "\n".join(lines[start:end + 1]) + "\n"


def images(text):
    """The image of every service of a compose file. For a reference
    written ${VARIABLE:-default}, the default."""
    found = []
    for value in re.findall(r"^\s*image:\s*(\S+)\s*$", q.without_comments(text), re.M):
        m = re.fullmatch(r"\$\{[A-Z_]+:-(.+)\}", value)
        found.append(m.group(1) if m else value.strip("'\""))
    return found


class SocketDirectoryInstallTest(unittest.TestCase):
    """installer/common.sh's install_grafana_socket_dir, with stubs of
    install, systemd-tmpfiles, getent, groupadd, useradd and stat first on
    PATH. systemd 219, on Amazon Linux 2, rejects the entry's numeric owner
    while uid 472 has no account: v3.4.2 and v3.4.3 stopped there. The
    installer then creates the account and runs systemd-tmpfiles again.
    Where systemd-tmpfiles accepts the entry, it creates no account."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        for name, script in (("install", STUB_COMMAND), ("systemd-tmpfiles", STUB_COMMAND),
                             ("groupadd", STUB_COMMAND), ("useradd", STUB_COMMAND), ("getent", STUB_GETENT),
                             ("stat", STUB_STAT)):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(script)
            os.chmod(path, 0o755)
        self.put("stat.out", "472:472 755\n")

    def put(self, name, text=""):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def install_socket_dir(self):
        """Run the function. Returns (the result, the stubs' log lines)."""
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir)
        result = subprocess.run(
            ["bash", "-c", '. "$1/installer/common.sh" && MONITORING_HOME="$1" && install_grafana_socket_dir', "_",
             q.REPO],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)
        return result, q.read(os.path.join(self.dir, "log")).split("\n")[:-1]

    def test_no_account_where_systemd_tmpfiles_accepts_the_entry(self):
        result, log = self.install_socket_dir()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, READY, ""))
        self.assertEqual(log, [INSTALL_ENTRY, CREATE, STAT])

    def test_the_account_is_created_where_systemd_tmpfiles_refuses_the_entry(self):
        self.put("systemd-tmpfiles.rc", "1 0")
        result, log = self.install_socket_dir()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, ACCOUNT_CREATED + READY, ""))
        self.assertEqual(log, [INSTALL_ENTRY, CREATE, PASSWD, GROUP, GROUPADD, USERADD, CREATE, STAT])

    def test_a_group_with_the_gid_is_used(self):
        self.put("systemd-tmpfiles.rc", "1 0")
        self.put("group-472")
        result, log = self.install_socket_dir()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, ACCOUNT_CREATED + READY, ""))
        self.assertEqual(log, [INSTALL_ENTRY, CREATE, PASSWD, GROUP, USERADD, CREATE, STAT])

    def test_a_refusal_with_a_user_472_is_fatal(self):
        # The entry failed for another reason: no account command runs.
        self.put("systemd-tmpfiles.rc", "1")
        self.put("passwd-472")
        result, log = self.install_socket_dir()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", NOT_CREATED))
        self.assertEqual(log, [INSTALL_ENTRY, CREATE, PASSWD])

    def test_an_account_that_cannot_be_created_is_fatal(self):
        for command, expected in (("groupadd", [GROUPADD]), ("useradd", [GROUPADD, USERADD])):
            with self.subTest(fails=command):
                for name in ("log", "groupadd.rc", "useradd.rc"):
                    if os.path.exists(os.path.join(self.dir, name)):
                        os.remove(os.path.join(self.dir, name))
                self.put("systemd-tmpfiles.rc", "1 0")
                self.put(command + ".rc", "9")
                result, log = self.install_socket_dir()
                self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", NOT_CREATED))
                self.assertEqual(log, [INSTALL_ENTRY, CREATE, PASSWD, GROUP] + expected)

    def test_a_second_refusal_is_fatal(self):
        self.put("systemd-tmpfiles.rc", "1 1")
        result, log = self.install_socket_dir()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, ACCOUNT_CREATED, NOT_CREATED))
        self.assertEqual(log, [INSTALL_ENTRY, CREATE, PASSWD, GROUP, GROUPADD, USERADD, CREATE])

    def test_another_owner_or_mode_is_fatal(self):
        # Docker creates a missing bind-mount source as root:root.
        self.put("stat.out", "0:0 755\n")
        result, log = self.install_socket_dir()
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(result.stderr, "[monitoring-install][ERROR] %s is not owned by uid 472 with mode 0755, so "
                         "Grafana can't create its socket there: 0:0 755\n" % SOCKET_DIR)
        self.assertEqual(log, [INSTALL_ENTRY, CREATE, STAT, STAT])

    def test_the_account_has_grafanas_uid(self):
        # The uid of Grafana's user in its container, and the owner that the
        # tmpfiles.d entry names.
        uid = re.search(r"^GRAFANA_UID=(\d+)$", q.read(COGNITO_SH), re.M).group(1)
        entry = [line.split() for line in q.read(TMPFILES).split("\n") if line.startswith("d %s " % SOCKET_DIR)]
        self.assertEqual([fields[3:5] for fields in entry], [[uid, uid]])
        account = shell_function(q.read(COMMON_SH), "add_grafana_socket_owner")
        self.assertIn("    local id=%s name=monitoring-grafana\n" % uid, account)
        self.assertEqual(PASSWD.split()[-1], uid)


class TlsKeyTest(unittest.TestCase):
    """nginx's TLS key is created with mode 0600 on every OpenSSL. OpenSSL
    1.0.2, on Amazon Linux 2, creates it with the process umask, 0644 under
    the usual 022, and writes over an existing key in place. The lines of
    install.sh run here with a stub openssl that writes its files that way."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        self.ssl = os.path.join(self.dir, "nginx", "ssl")
        os.makedirs(self.bin)
        os.makedirs(self.ssl)
        with open(os.path.join(self.bin, "openssl"), "w") as f:
            f.write(STUB_OPENSSL)
        os.chmod(os.path.join(self.bin, "openssl"), 0o755)

    def create(self, block):
        """Run block as install.sh does, under umask 022. Returns the result
        and the modes of the key and the certificate."""
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"])
        result = subprocess.run(
            ["bash", "-c", 'set -euo pipefail\numask 022\nnginx_dir="$1/nginx"\nnginx_ssl_dir="$1/nginx/ssl"\n'
             + block + 'umask\n', "_", self.dir],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)
        return result, tuple(stat.S_IMODE(os.stat(os.path.join(self.ssl, name)).st_mode)
                             for name in ("nginx.key", "nginx.crt"))

    def leave_files(self, mode):
        """A key and a certificate of an earlier run. Returns the key's inode."""
        for name in ("nginx.key", "nginx.crt"):
            path = os.path.join(self.ssl, name)
            with open(path, "w") as f:
                f.write("earlier\n")
            os.chmod(path, mode)
        return os.stat(os.path.join(self.ssl, "nginx.key")).st_ino

    def test_a_new_key(self):
        result, modes = self.create(tls_key_block())
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(modes, (0o600, 0o644))
        # The installer's own umask is unchanged.
        self.assertEqual(result.stdout, "0022\n")

    def test_a_world_readable_key_of_an_earlier_run_is_replaced(self):
        inode = self.leave_files(0o644)
        key = os.path.join(self.ssl, "nginx.key")
        # The earlier key stays open during the run. Its inode is then still
        # in use, so the new key can't get the same number: ext4 gives a
        # freed inode number to the next file created.
        with open(key) as earlier:
            result, modes = self.create(tls_key_block())
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertEqual(modes, (0o600, 0o644))
            self.assertEqual(os.fstat(earlier.fileno()).st_ino, inode)
            self.assertNotEqual(os.stat(key).st_ino, inode)
            # The earlier file was removed, not written over.
            self.assertEqual(earlier.read(), "earlier\n")
        self.assertEqual(q.read(key), "")

    def test_v343_left_the_key_world_readable(self):
        # The negative control: the stub shows the defect with v3.4.3's lines.
        result, modes = self.create(V343_TLS_KEY)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(modes, (0o644, 0o644))

    def test_the_lines_of_install_sh(self):
        lines = [line.strip() for line in tls_key_block().split("\n")[:-1]]
        self.assertEqual(lines[:3], ['rm -f "${nginx_ssl_dir}/nginx.key"', "(", "umask 077"])
        self.assertTrue(lines[3].startswith("openssl req "), lines[3])
        self.assertEqual(lines[-2:], [")", 'chmod 0644 "${nginx_ssl_dir}/nginx.crt"'])
        self.assertIn('-keyout "${nginx_ssl_dir}/nginx.key" \\', lines)
        # No other command creates a key, and the directory's owner is set
        # after the key exists, as before.
        code = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        self.assertEqual(len([line for line in code if line.startswith("openssl req ")]), 1)
        end = code.index('chmod 0644 "${nginx_ssl_dir}/nginx.crt"')
        self.assertEqual(code[end + 1], 'chown -R "${PLATFORM_USER}:${PLATFORM_USER}" "${nginx_ssl_dir}"')


class ImagePinTest(unittest.TestCase):
    """Compose pulls an image only when the node doesn't have it, so a tag
    that moves leaves a node at the image of its first install through
    every upgrade: nginx:1.30-alpine stayed at 1.30.8 on nodes installed
    before 1.30.9. And a registry lets a tag be pushed again with other
    content. Every image names an exact version and its digest, so an
    upgrade ends with the images that the release names."""

    def test_nginx_is_pinned_by_patch_release_and_digest(self):
        nginx = re.findall(r"^    image: (\S+)$", service_block(q.read(HEAD_YML), "nginx"), re.M)
        self.assertEqual(len(nginx), 1)
        self.assertIsNotNone(NGINX_PIN_RE.fullmatch(nginx[0]), nginx[0])

    def test_every_image_names_an_exact_version_and_its_digest(self):
        found = []
        for path in sorted(glob.glob(COMPOSE_FILES)):
            for image in images(q.read(path)):
                found.append(image)
                with self.subTest(file=os.path.basename(path), image=image):
                    self.assertIsNotNone(EXACT_IMAGE_RE.fullmatch(image))
        # Six on the head node, one on a compute node and two on a GPU node.
        self.assertEqual(len(found), 9)

    def test_a_moving_tag_fails(self):
        for image in ("nginx:1.30-alpine", "nginx:latest", "nginx", "nginx:1", "nginx:stable-alpine",
                      "grafana/grafana:13.3", "localhost:5000/nginx", "prom/prometheus:v3"):
            with self.subTest(image=image):
                self.assertIsNone(EXACT_IMAGE_RE.fullmatch(image))
        # nginx needs the digest as well as the patch release.
        for image in ("nginx:1.30.9-alpine", "nginx:1.30-alpine@sha256:" + "0" * 64, "nginx@sha256:" + "0" * 64):
            with self.subTest(image=image):
                self.assertIsNone(NGINX_PIN_RE.fullmatch(image))

    def test_a_version_without_a_digest_and_a_digest_without_a_version_fail(self):
        # How every image but nginx and dcgm-exporter was pinned up to v3.4.4.
        for image in ("prom/prometheus:v3.16.0", "grafana/grafana:13.3.2", "prom/pushgateway:v1.11.4",
                      "quay.io/prometheus/node-exporter:v1.13.1", "prom/cloudwatch-exporter:v0.19.0",
                      "nginx:1.30.9-alpine", "nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0",
                      "nginx@sha256:" + "0" * 64, "prom/prometheus:v3.16.0@sha256:" + "0" * 63,
                      "prom/prometheus:v3.16.0@sha512:" + "0" * 64):
            with self.subTest(image=image):
                self.assertIsNone(EXACT_IMAGE_RE.fullmatch(image))
        for image in ("prom/prometheus:v3.16.0@sha256:" + "0" * 64,
                      "nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0@sha256:" + "a" * 64,
                      "nginx:1.30.9-alpine@sha256:" + "f" * 64):
            with self.subTest(image=image):
                self.assertIsNotNone(EXACT_IMAGE_RE.fullmatch(image))


# The apps that Grafana downloads at its first start, next to Metrics
# Drilldown, unless they are disabled.
OTHER_APPS = ["grafana-advisor-app", "grafana-exploretraces-app", "grafana-lokiexplore-app", "grafana-pyroscope-app"]
PREINSTALL_RE = re.compile(r"grafana-metricsdrilldown-app@\d+\.\d+\.\d+")


def grafana_environment():
    """{name: value} of the grafana service's environment in compose/head.yml."""
    return dict(re.findall(r"^      - '([A-Z0-9_]+)=([^']*)'$", service_block(q.read(HEAD_YML), "grafana"), re.M))


class GrafanaSettingsTest(unittest.TestCase):
    """What Grafana does on its own unless compose/head.yml says otherwise:
    it reports its usage to stats.grafana.org, asks grafana.com for newer
    versions every 10 minutes, downloads five app plugins at whatever
    version is current, sends its session cookie without the Secure
    attribute, and logs two errors at every start because two provisioning
    directories are missing."""

    def setUp(self):
        self.env = grafana_environment()

    def test_no_usage_report_and_no_update_check(self):
        for name in ("GF_ANALYTICS_REPORTING_ENABLED", "GF_ANALYTICS_CHECK_FOR_UPDATES",
                     "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES", "GF_PLUGINS_PREINSTALL_AUTO_UPDATE"):
            with self.subTest(setting=name):
                self.assertEqual(self.env.get(name), "false")

    def test_one_app_is_preinstalled_at_a_fixed_version(self):
        self.assertIsNotNone(PREINSTALL_RE.fullmatch(self.env.get("GF_PLUGINS_PREINSTALL", "")),
                             self.env.get("GF_PLUGINS_PREINSTALL"))
        for value in ("", "grafana-metricsdrilldown-app", "grafana-metricsdrilldown-app@latest",
                      "grafana-metricsdrilldown-app@3.4", "grafana-metricsdrilldown-app@3.4.0,grafana-pyroscope-app",
                      "grafana-pyroscope-app@3.2.2"):
            with self.subTest(value=value):
                self.assertIsNone(PREINSTALL_RE.fullmatch(value))

    def test_the_four_other_apps_are_not_loaded(self):
        self.assertEqual(self.env.get("GF_PLUGINS_DISABLE_PLUGINS", "").split(","), OTHER_APPS)
        self.assertNotIn(self.env["GF_PLUGINS_PREINSTALL"].split("@")[0], OTHER_APPS)

    def test_the_session_cookie_is_secure(self):
        self.assertEqual(self.env.get("GF_SECURITY_COOKIE_SECURE"), "true")
        # Which holds only while nginx serves Grafana over HTTPS alone: the
        # port 80 server redirects, and proxies nothing.
        servers = re.findall(r"^server \{\n(.*?)^\}", q.read(NGINX_CONF), re.M | re.S)
        self.assertEqual(len(servers), 2)
        self.assertIn("listen 80 default_server;", servers[0])
        self.assertIn("return 301 https://$host$request_uri;", servers[0])
        self.assertNotIn("proxy_pass", servers[0])
        self.assertIn("listen 443 ssl;", servers[1])
        self.assertIn("location /grafana/ {", servers[1])

    def test_the_two_provisioning_directories_exist(self):
        # Grafana's provisioning directory is the tree's grafana directory.
        self.assertIn("      - '__MONITORING_HOME__/grafana:/etc/grafana/provisioning'\n",
                      service_block(q.read(HEAD_YML), "grafana"))
        for name in ("plugins", "alerting"):
            with self.subTest(directory=name):
                # Only a file that Grafana doesn't read as provisioning.
                self.assertEqual(os.listdir(os.path.join(q.REPO, "grafana", name)), ["README.md"])


class ReloadNginxTest(unittest.TestCase):
    """installer/common.sh's reload_nginx, with a stub docker first on PATH
    that records its arguments and exits with the status that a test sets."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        stub = os.path.join(self.dir, "docker")
        with open(stub, "w") as f:
            f.write('#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$STUB_LOG"\nexit "$STUB_RC"\n')
        os.chmod(stub, 0o755)
        self.log = os.path.join(self.dir, "docker.log")

    def reload_nginx(self, status):
        env = dict(os.environ, PATH=self.dir + os.pathsep + os.environ["PATH"],
                   STUB_LOG=self.log, STUB_RC=str(status))
        return subprocess.run(
            ["bash", "-c", '. "$1/installer/common.sh" && reload_nginx', "_", q.REPO],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)

    def test_reload(self):
        result = self.reload_nginx(0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(q.read(self.log), "exec nginx nginx -s reload\n")
        self.assertEqual(result.stdout, "[monitoring-install] nginx reloaded its configuration and certificate\n")

    def test_a_failed_reload_is_fatal(self):
        result = self.reload_nginx(1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(q.read(self.log), "exec nginx nginx -s reload\n")
        self.assertEqual(result.stdout, "")
        self.assertIn("[monitoring-install][ERROR] nginx did not reload: it still runs the configuration and "
                      "the certificate it started with", result.stderr)

    def test_install_sh_reloads_once_nginx_serves(self):
        # After wait_for_nginx, so that nginx runs, and before
        # wait_for_prometheus, so that a Prometheus failure can't skip it.
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        self.assertEqual(lines.count("reload_nginx"), 1)
        i = lines.index("wait_for_nginx")
        self.assertEqual(lines[i:i + 3], ["wait_for_nginx", "reload_nginx", "wait_for_prometheus"])


if __name__ == "__main__":
    unittest.main()
