"""nginx on head and login nodes (nginx/conf.d/nginx.conf, and
nginx/pushgateway.location when the Pushgateway is on).

.github/ci/check-nginx-proxy.py, which CI runs on the output of nginx -T,
fails when a proxy_pass target isn't the listen address or the Unix socket
of a service in compose/head.yml, and when nginx listens on anything but
ports 80 and 443 of the node's IPv4 and IPv6 addresses. These tests run its
scans and its table of listen addresses on strings and dicts, without
Docker. They also run the installer's reload_nginx with bash and a stub
docker, and check the directory of Grafana's socket, which the check can't
see, how the installer creates it, nginx's TLS key and certificate (the
key's mode and owner, and that the pair of an earlier run is kept), the
image pins of compose/*.yml (an exact version and a digest for every
image), and the settings that keep Grafana from contacting grafana.com on
its own.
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
from .shell_sandbox import Sandbox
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
PASSWORD_SH = os.path.join(q.REPO, "custom-metrics", "refresh-grafana-password.sh")
# The uid of Grafana's user in its image, which owns the socket's
# directory, and the gid that the stack gives Grafana's files and, through
# group_add, its container.
GRAFANA_ID = "472"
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


class ListenTest(unittest.TestCase):
    """What nginx listens on. It runs on the host network, so each listen
    directive opens a port of the node: check-nginx-proxy.py passes the two
    servers of the web entry, port 80 and port 443, each on the node's IPv4
    and IPv6 addresses, and fails every other listener."""

    WEB_ENTRY = ["listen 80 default_server", "listen [::]:80 default_server", "listen 443 ssl", "listen [::]:443 ssl"]
    HAS = (": the web entry has one server with listen 80 default_server and listen [::]:80 default_server, and "
           "one with listen 443 ssl and listen [::]:443 ssl")
    NO_HTTPS = "0 servers with listen 443 ssl and listen [::]:443 ssl in the nginx configuration, not 1"

    def test_the_repository_configuration_has_the_two_servers_of_the_web_entry(self):
        # One server per port, for both address families: an IPv6 client
        # gets the locations, and their local-only rules, that an IPv4
        # client gets.
        for label, text in (("default", q.read(NGINX_CONF)), ("with the Pushgateway on", with_pushgateway_location())):
            with self.subTest(configuration=label):
                self.assertEqual(cnp.listens(text),
                                 [["80 default_server", "[::]:80 default_server"], ["443 ssl", "[::]:443 ssl"]])
                self.assertEqual(cnp.check_listens(text), (self.WEB_ENTRY, []))

    def test_the_configuration_of_v3_5_fails(self):
        # Up to v3.5, port 443 listened on IPv4 only, while port 80 sent
        # IPv6 clients there.
        text = q.read(NGINX_CONF)
        self.assertEqual(text.count("  listen [::]:443 ssl;\n"), 1)
        passed, errors = cnp.check_listens(text.replace("  listen [::]:443 ssl;\n", ""))
        self.assertEqual(passed, self.WEB_ENTRY[:2])
        self.assertEqual(errors, ["a server with listen 443 ssl" + self.HAS, self.NO_HTTPS])

    def test_any_other_listener_fails(self):
        for directive in ("8443 ssl",                   # another port
                          "[::]:443",                   # port 443 without TLS
                          "443",
                          "0.0.0.0:9090",               # an address and a port of a service
                          "[::]:8080 default_server",
                          "443 ssl default_server",     # other arguments
                          "unix:/run/nginx.sock"):
            with self.subTest(directive=directive):
                text = q.read(NGINX_CONF).replace("  listen [::]:443 ssl;\n",
                                                  "  listen [::]:443 ssl;\n  listen %s;\n" % directive)
                self.assertEqual(cnp.check_listens(text), (
                    self.WEB_ENTRY[:2],
                    ["a server with listen 443 ssl and listen [::]:443 ssl and listen %s" % directive + self.HAS,
                     self.NO_HTTPS]))

    def test_a_server_of_its_own_for_an_address_family_fails(self):
        # IPv6 clients of port 443 would get that server's locations, with
        # whatever rules it has.
        text = q.read(NGINX_CONF).replace("  listen [::]:443 ssl;\n", "")
        text += "\nserver {\n  listen [::]:443 ssl;\n  root /usr/share/nginx/html;\n}\n"
        passed, errors = cnp.check_listens(text)
        self.assertEqual(passed, self.WEB_ENTRY[:2])
        self.assertEqual(errors, ["a server with listen 443 ssl" + self.HAS,
                                  "a server with listen [::]:443 ssl" + self.HAS, self.NO_HTTPS])

    def test_one_more_server_fails(self):
        text = q.read(NGINX_CONF) + "\nserver {\n  listen 8443 ssl;\n  root /usr/share/nginx/html;\n}\n"
        self.assertEqual(cnp.check_listens(text), (self.WEB_ENTRY, ["a server with listen 8443 ssl" + self.HAS]))

    def test_parsing(self):
        for label, text, expected in (
                ("a server on one line", "server { listen 80; listen [::]:80; }", [["80", "[::]:80"]]),
                ("two servers, and one without a listen directive",
                 "http {\n  server {\n    listen 80;\n    location / {\n      return 404;\n    }\n"
                 "    listen [::]:80;\n  }\n  server {\n    root /x;\n  }\n  server {\n    listen 443 ssl;\n  }\n}",
                 [["80", "[::]:80"], ["443 ssl"]]),
                ("outside a server", "listen 80;\nserver {\n  listen 443 ssl;\n}\nlisten 81;",
                 [["80"], ["443 ssl"], ["81"]]),
                ("split over lines", "server {\n  listen\n    [::]:443\n    ssl\n  ;\n}", [["[::]:443 ssl"]]),
                ("commented out", "server {\n  # listen 8080;\n  #listen 8081;\n  listen 443 ssl;# listen 8082;\n}",
                 [["443 ssl"]]),
                ("quoted", 'server { listen "443" ssl; }', [["443 ssl"]]),
                ("the word as an argument", "server {\n  server_name listen;\n  add_header X-Note listen;\n}", []),
                ("other directives", "upstream backend {\n  server 127.0.0.1:8080;\n}\nlisten_backlog 5;", []),
                ("nginx -T's file headers",
                 "# configuration file /etc/nginx/nginx.conf:\nhttp {\n}\n\n"
                 "# configuration file /etc/nginx/conf.d/nginx.conf:\nserver {\n  listen 443 ssl;\n}\n",
                 [["443 ssl"]])):
            with self.subTest(case=label):
                self.assertEqual(cnp.listens(text), expected)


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
        self.assertEqual(self.entries()[1][3:5], [GRAFANA_ID, GRAFANA_ID])

    def test_grafanas_secrets_are_roots_and_its_group_may_read_them(self):
        # /run/grafana-secrets: root owns the directory and the files, and
        # the group that both scripts name is one of the container's.
        for path in (COGNITO_SH, PASSWORD_SH):
            with self.subTest(script=os.path.basename(path)):
                text = q.read(path)
                self.assertEqual(re.findall(r"^GRAFANA_GID=(\d+)$", text, re.M), [GRAFANA_ID])
                owners = re.findall(r"^\s*chown (\S+) ", text, re.M)
                self.assertGreaterEqual(len(owners), 2)
                self.assertEqual(set(owners), {'"0:${GRAFANA_GID}"'})
        block = service_block(q.read(HEAD_YML), "grafana")
        groups = re.search(r"^    group_add:\n((?:      .*\n)+)", block, re.M).group(1)
        self.assertEqual(re.findall(r"^      - '([^']+)'$", groups, re.M), ["__CREDS_GID__", GRAFANA_ID])
        # No other service gets that group.
        self.assertEqual(q.read(HEAD_YML).count("      - '%s'\n" % GRAFANA_ID), 1)

    def test_install_order(self):
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        composes = [i for i, line in enumerate(lines) if line.startswith("docker compose")]
        self.assertLess(lines.index("install_grafana_socket_dir"), composes[0])
        # nginx first, so that it proxies to the socket before an upgrade
        # stops a Grafana that listens on 127.0.0.1:3000: the two forms of
        # its 'up -d' (ReloadNginxTest), one of which runs.
        nginx = lines.index('docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d nginx')
        recreate = lines.index('docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head '
                               'up -d --force-recreate nginx')
        self.assertEqual(sorted([recreate, nginx]), composes[:2])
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
        uid = GRAFANA_ID
        entry = [line.split() for line in q.read(TMPFILES).split("\n") if line.startswith("d %s " % SOCKET_DIR)]
        self.assertEqual([fields[3:5] for fields in entry], [[uid, uid]])
        account = shell_function(q.read(COMMON_SH), "add_grafana_socket_owner")
        self.assertIn("    local id=%s name=monitoring-grafana\n" % uid, account)
        self.assertEqual(PASSWD.split()[-1], uid)


# hostname -f prints $STUB/host-name and hostname -I $STUB/addresses; each
# fails without its file, as on a node without a name or an address.
STUB_HOSTNAME = r"""#!/bin/sh
case "$1" in
    -f) [ -e "$STUB/host-name" ] || exit 1; cat "$STUB/host-name" ;;
    -I) [ -e "$STUB/addresses" ] || exit 1; cat "$STUB/addresses" ;;
    *) exit 1 ;;
esac
"""
# Logs its arguments to $STUB/chown.log and changes nothing: the tests don't
# run as root.
STUB_CHOWN = '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$STUB/chown.log"\n'
# The real openssl, with a 2048-bit key in place of the installer's 4096-bit
# one, so that a new pair takes a fraction of a second.
OPENSSL_2048 = r"""#!/bin/bash
args=()
for arg in "$@"; do
    if [[ "${arg}" == rsa:4096 ]]; then arg=rsa:2048; fi
    args+=("${arg}")
done
exec "${REAL_OPENSSL}" "${args[@]}"
"""
TLS_KEPT = "[monitoring-install] Kept nginx's TLS key and certificate: the node's names and addresses are unchanged\n"
TLS_CREATED = "[monitoring-install] Created a new TLS key and certificate for nginx (SANs: localhost, %s, 127.0.0.1, %s)\n"
OPENSSL_CNF = os.path.join(q.REPO, "nginx", "openssl.cnf")


class TlsCase(unittest.TestCase):
    """install_nginx_tls of installer/common.sh, on a temp nginx directory
    with the repository's openssl.cnf, with stubs of hostname and chown."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        self.nginx = os.path.join(self.dir, "nginx")
        self.ssl = os.path.join(self.nginx, "ssl")
        self.key = os.path.join(self.ssl, "nginx.key")
        self.crt = os.path.join(self.ssl, "nginx.crt")
        self.tmp = os.path.join(self.dir, "tmp")
        for d in (self.bin, self.nginx, self.tmp):
            os.makedirs(d)
        shutil.copy(OPENSSL_CNF, os.path.join(self.nginx, "openssl.cnf"))
        self.stub("hostname", STUB_HOSTNAME)
        self.stub("chown", STUB_CHOWN)
        self.put("host-name", "node1.example.internal\n")
        self.put("addresses", "10.0.0.11 10.0.0.12 \n")

    def stub(self, name, text):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def put(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def install(self, options=(), **extra):
        """Run the function under umask 022, then print the umask."""
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir, TMPDIR=self.tmp,
                   **extra)
        return subprocess.run(
            ["bash"] + list(options) + ["-c", '. "$1/installer/common.sh"\numask 022\ninstall_nginx_tls "$2"\numask\n',
                                        "_", q.REPO, self.nginx],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)

    def modes(self):
        return tuple(stat.S_IMODE(os.stat(path).st_mode) for path in (self.key, self.crt))

    def chowns(self):
        path = os.path.join(self.dir, "chown.log")
        return q.read(path).split("\n")[:-1] if os.path.exists(path) else []


class TlsKeyTest(TlsCase):
    """nginx's TLS key is created with mode 0600 on every OpenSSL. OpenSSL
    1.0.2, on Amazon Linux 2, creates it with the process umask, 0644 under
    the usual 022, and writes over an existing key in place. The function
    runs here with a stub openssl that writes its files that way, and knows
    no other command, so every run makes a new pair."""

    def setUp(self):
        super().setUp()
        self.stub("openssl", STUB_OPENSSL)

    def leave_files(self, mode):
        """A key and a certificate of an earlier run. Returns the key's inode."""
        os.makedirs(self.ssl)
        for path in (self.key, self.crt):
            with open(path, "w") as f:
                f.write("earlier\n")
            os.chmod(path, mode)
        return os.stat(self.key).st_ino

    def test_a_new_key(self):
        result = self.install()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.modes(), (0o600, 0o644))
        # The installer's own umask is unchanged.
        self.assertEqual(result.stdout, TLS_CREATED % ("node1.example.internal", "10.0.0.11") + "0022\n")

    def test_a_world_readable_key_of_an_earlier_run_is_replaced(self):
        inode = self.leave_files(0o644)
        # The earlier key stays open during the run. Its inode is then still
        # in use, so the new key can't get the same number: ext4 gives a
        # freed inode number to the next file created.
        with open(self.key) as earlier:
            result = self.install()
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertEqual(self.modes(), (0o600, 0o644))
            self.assertEqual(os.fstat(earlier.fileno()).st_ino, inode)
            self.assertNotEqual(os.stat(self.key).st_ino, inode)
            # The earlier file was removed, not written over.
            self.assertEqual(earlier.read(), "earlier\n")
        self.assertEqual(q.read(self.key), "")

    def test_v343_left_the_key_world_readable(self):
        # The negative control: the stub shows the defect with v3.4.3's lines.
        os.makedirs(self.ssl)
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir)
        result = subprocess.run(
            ["bash", "-c", 'set -euo pipefail\numask 022\nnginx_dir="$1"\nnginx_ssl_dir="$1/ssl"\n' + V343_TLS_KEY,
             "_", self.nginx],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.modes(), (0o644, 0o644))

    def test_the_key_and_the_certificate_go_to_root(self):
        # Up to v3.4.4 the installer gave both to the cluster's default user.
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.chowns(), ["root:root %s %s %s" % (self.ssl, self.key, self.crt)])
        self.assertEqual(stat.S_IMODE(os.stat(self.ssl).st_mode), 0o755)

    def test_a_failed_openssl_stops_the_install(self):
        self.stub("openssl", "#!/bin/sh\nexit 1\n")
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "[monitoring-install][ERROR] Could not create nginx's TLS key and "
                                        "certificate (openssl req failed)\n")
        self.assertEqual(os.listdir(self.tmp), [])

    def test_install_sh_calls_the_function_and_creates_no_key_itself(self):
        code = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        self.assertEqual(code.count('install_nginx_tls "${MONITORING_HOME}/nginx"'), 1)
        composes = [i for i, line in enumerate(code) if line.startswith("docker compose")]
        self.assertLess(code.index('install_nginx_tls "${MONITORING_HOME}/nginx"'), composes[0])
        self.assertEqual([line for line in code if line.startswith("openssl req ") or "openssl.cnf" in line], [])
        # One command creates a key, in a subshell under umask 077, after
        # the earlier pair is removed.
        function = [line.strip() for line in shell_function(q.read(COMMON_SH), "install_nginx_tls").split("\n")]
        self.assertEqual(len([line for line in q.read(COMMON_SH).split("\n")
                              if line.strip().startswith("openssl req ")]), 1)
        i = function.index("umask 077")
        self.assertEqual(function[i - 2:i], ['rm -f "${key}" "${crt}"', "if ! ("])
        self.assertTrue(function[i + 1].startswith("openssl req "), function[i + 1])

    def test_no_script_leaves_the_key_with_the_default_user(self):
        # Both scripts give the tree to the default user, and right after
        # that the key's directory back to root.
        give_back = ['if [[ -d "${MONITORING_HOME}/nginx/ssl" ]]; then',
                     'chown -R root:root "${MONITORING_HOME}/nginx/ssl"', "fi"]
        for path, tree in ((INSTALL_SH, 'chown "${PLATFORM_USER}:${PLATFORM_USER}" -R "${MONITORING_HOME}"'),
                           (os.path.join(q.REPO, "post-install.sh"),
                            'chown -R "${CLUSTER_USER}:${CLUSTER_USER}" "${MONITORING_HOME}"')):
            with self.subTest(script=os.path.basename(path)):
                code = [line.strip() for line in q.read(path).split("\n")
                        if line.strip() and not line.strip().startswith("#")]
                i = code.index(tree)
                self.assertEqual(code[i + 1:i + 4], give_back)
                # And no other command changes the owner of the tree's files.
                self.assertEqual([line for line in code if line.startswith("chown ") and "MONITORING_HOME" in line],
                                 [tree, give_back[1]])


class TlsKeepTest(TlsCase):
    """With the real openssl: the key and certificate of an earlier run stay
    while they are good. Up to v3.4.4 every installer run made a new pair."""

    def setUp(self):
        super().setUp()
        self.stub("openssl", OPENSSL_2048)
        self.real = shutil.which("openssl")
        self.assertIsNotNone(self.real, "these tests need openssl")

    def install(self, options=()):
        return super().install(options, REAL_OPENSSL=self.real)

    def pair(self):
        """The bytes of the key and of the certificate."""
        found = []
        for path in (self.key, self.crt):
            with open(path, "rb") as f:
                found.append(f.read())
        return tuple(found)

    def names(self):
        """The certificate's subject alternative names."""
        text = subprocess.run([self.real, "x509", "-noout", "-text", "-in", self.crt], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, check=True).stdout
        line = text.split("X509v3 Subject Alternative Name:")[1].split("\n")[1]
        return sorted(name.strip() for name in line.split(","))

    def created(self, result, host="node1.example.internal", address="10.0.0.11"):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, TLS_CREATED % (host, address) + "0022\n")

    def kept(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, TLS_KEPT + "0022\n")

    def new_pair(self, days, key=None):
        """Write a pair for this node's names, as the installer does, valid
        for days."""
        conf = os.path.join(self.dir, "test.cnf")
        with open(conf, "w") as f:
            f.write(q.read(OPENSSL_CNF) + "\nDNS.1=localhost\nDNS.2=node1.example.internal\nIP.1=127.0.0.1\n"
                    "IP.2=10.0.0.11\n")
        os.makedirs(self.ssl, exist_ok=True)
        subprocess.run([self.real, "req", "-new", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", str(days),
                        "-keyout", key or self.key, "-out", self.crt, "-config", conf],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        os.chmod(key or self.key, 0o600)

    def test_the_first_run_creates_them_for_the_nodes_names(self):
        self.created(self.install())
        self.assertEqual(self.names(), ["DNS:localhost", "DNS:node1.example.internal", "IP Address:10.0.0.11",
                                        "IP Address:127.0.0.1"])
        self.assertEqual(self.modes(), (0o600, 0o644))

    def test_a_second_run_keeps_them(self):
        self.created(self.install())
        before, inode = self.pair(), os.stat(self.key).st_ino
        for _ in range(2):
            self.kept(self.install())
            self.assertEqual(self.pair(), before)
            self.assertEqual(os.stat(self.key).st_ino, inode)
            self.assertEqual(self.modes(), (0o600, 0o644))
        # Each run gives them to root, whoever had them.
        self.assertEqual(self.chowns(), ["root:root %s %s %s" % (self.ssl, self.key, self.crt)] * 3)

    def test_a_pair_that_an_earlier_release_made_is_kept(self):
        # A valid pair for the same names, however it got there: v3.4.4
        # wrote the same names into the same template.
        self.new_pair(3650)
        before = self.pair()
        self.kept(self.install())
        self.assertEqual(self.pair(), before)

    def test_a_new_name_or_address_replaces_them(self):
        self.created(self.install())
        first = self.pair()
        self.put("host-name", "node2.example.internal\n")
        self.created(self.install(), host="node2.example.internal")
        second = self.pair()
        self.assertNotEqual(second[0], first[0])
        self.assertEqual(self.names(), ["DNS:localhost", "DNS:node2.example.internal", "IP Address:10.0.0.11",
                                        "IP Address:127.0.0.1"])
        self.put("addresses", "10.0.0.15\n")
        self.created(self.install(), host="node2.example.internal", address="10.0.0.15")
        self.assertNotEqual(self.pair()[0], second[0])
        self.assertIn("IP Address:10.0.0.15", self.names())
        self.kept(self.install())

    def test_a_key_that_is_not_the_certificates_is_replaced(self):
        self.created(self.install())
        certificate = self.pair()[1]
        # Another key in its place, and then the first certificate again.
        other = os.path.join(self.dir, "other.key")
        self.new_pair(3650, key=other)
        os.replace(other, self.key)
        with open(self.crt, "wb") as f:
            f.write(certificate)
        self.created(self.install())
        self.assertNotEqual(self.pair()[1], certificate)
        self.kept(self.install())

    def test_a_certificate_near_its_end_is_replaced(self):
        for days, replaced in ((20, True), (29, True), (40, False)):
            with self.subTest(days_left=days):
                self.new_pair(days)
                before = self.pair()
                result = self.install()
                if replaced:
                    self.created(result)
                    self.assertNotEqual(self.pair()[0], before[0])
                else:
                    self.kept(result)
                    self.assertEqual(self.pair(), before)

    def test_a_key_that_others_could_read_is_replaced(self):
        # As releases up to v3.4.1 left it on Amazon Linux 2: such a key is
        # replaced, not only protected.
        for mode in (0o644, 0o640, 0o604):
            with self.subTest(mode=oct(mode)):
                self.new_pair(3650)
                os.chmod(self.key, mode)
                before = self.pair()
                self.created(self.install())
                self.assertNotEqual(self.pair()[0], before[0])
                self.assertEqual(self.modes(), (0o600, 0o644))

    def test_a_broken_or_missing_file_is_replaced(self):
        self.created(self.install())
        for label, damage in (("no certificate", lambda: os.remove(self.crt)),
                              ("no key", lambda: os.remove(self.key)),
                              ("an empty key", lambda: open(self.key, "w").close()),
                              ("a certificate that is not one", lambda: self.put("nginx/ssl/nginx.crt", "x\n"))):
            with self.subTest(damage=label):
                damage()
                self.created(self.install())
                self.kept(self.install())

    def test_a_node_without_a_name_or_an_address(self):
        os.remove(os.path.join(self.dir, "host-name"))
        os.remove(os.path.join(self.dir, "addresses"))
        self.created(self.install(), host="n/a", address="n/a")
        self.assertEqual(self.names(), ["DNS:localhost", "IP Address:127.0.0.1"])
        self.kept(self.install())

    def test_the_template_is_not_changed(self):
        # Up to v3.4.4 the installer appended the names to it at every run.
        template = q.read(OPENSSL_CNF)
        self.created(self.install())
        self.kept(self.install())
        self.assertEqual(q.read(os.path.join(self.nginx, "openssl.cnf")), template)
        self.assertTrue(template.rstrip("\n").endswith("[alt_names]"))
        # The private copy is gone.
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_trace_shows_no_part_of_the_key(self):
        self.created(self.install())
        result = self.install(options=["-x"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(TLS_KEPT, result.stdout)
        self.assertIn("+ nginx_tls_is_current ", result.stderr)
        self.assertNotIn("Modulus=", result.stderr)
        self.assertNotIn("openssl rsa", result.stderr)
        # Tracing is on again afterwards.
        self.assertIn("+ chmod 0600 %s\n" % self.key, result.stderr)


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

    def test_grafana_live_is_off_and_nginx_forwards_no_upgrade(self):
        # Grafana Live: with Grafana's default, every page of Grafana asks
        # for a websocket at /grafana/api/live/ws. The location /grafana/
        # forwards no upgrade, and has never done, so nginx answered each
        # with 400, again every few seconds. 0 connections turn Live off:
        # Grafana's pages then don't ask (liveEnabled is false in their boot
        # data), and nginx forwards nothing new.
        self.assertEqual(self.env.get("GF_LIVE_MAX_CONNECTIONS"), "0")
        location = re.search(r"^  location /grafana/ \{\n(.*?)^  \}", q.read(NGINX_CONF), re.M | re.S).group(1)
        self.assertEqual([line.strip() for line in location.split("\n") if line.strip()], [
            "proxy_pass http://unix:/run/aws-parallelcluster-monitoring/grafana/grafana.sock:/;",
            "proxy_set_header Host $http_host;"])
        for name in [NGINX_CONF] + sorted(glob.glob(os.path.join(q.REPO, "nginx", "*.location"))):
            with self.subTest(file=os.path.relpath(name, q.REPO)):
                text = q.read(name)
                self.assertNotRegex(text, r"(?im)^\s*proxy_set_header\s+(Upgrade|Connection)\b")
                self.assertNotRegex(text, r"(?im)^\s*proxy_http_version\b")

    def test_the_two_provisioning_directories_exist(self):
        # Grafana's provisioning directory is the tree's grafana directory.
        self.assertIn("      - '__MONITORING_HOME__/grafana:/etc/grafana/provisioning'\n",
                      service_block(q.read(HEAD_YML), "grafana"))
        for name in ("plugins", "alerting"):
            with self.subTest(directory=name):
                # Only a file that Grafana doesn't read as provisioning.
                self.assertEqual(os.listdir(os.path.join(q.REPO, "grafana", name)), ["README.md"])


# A stub docker for reload_nginx. It records each call in $STUB/docker.log.
#   top <name> -eo pid,args     the processes of the container, as docker top
#                               prints them: nginx's master, and its workers
#                               as the n-th line of $STUB/workers gives them
#                               at the n-th call, and the last line after
#                               that. A PID with an s after it is a worker
#                               of the earlier configuration that is
#                               shutting down.
#   exec <name> nginx -s reload exits with the status in $STUB/exec.rc, 0
#                               without the file
#   logs --since <time> <name>  what nginx logs when the new configuration
#                               has a listener that another process holds:
#                               the error log on stderr and a request of the
#                               access log on stdout, where nginx's image
#                               sends them
RELOAD_DOCKER = r"""#!/bin/bash
echo "$*" >> "${STUB}/docker.log"
case "$1" in
    top)
        n="$(grep -c '^top ' "${STUB}/docker.log")"
        workers="$(sed -n "${n}p" "${STUB}/workers")"
        [[ -n "${workers}" ]] || workers="$(tail -n 1 "${STUB}/workers")"
        printf '%-20s%s\n' PID COMMAND 1000 'nginx: master process nginx -g daemon off;'
        for pid in ${workers}; do
            if [[ "${pid}" == *s ]]; then
                printf '%-20s%s\n' "${pid%s}" 'nginx: worker process is shutting down'
            else
                printf '%-20s%s\n' "${pid}" 'nginx: worker process'
            fi
        done ;;
    exec)
        exit "$(cat "${STUB}/exec.rc" 2>/dev/null || echo 0)" ;;
    logs)
        echo '127.0.0.1 - - [01/Jan/2026:00:00:00 +0000] "GET / HTTP/1.1" 200 1024 "-" "curl/8.0" "-"'
        echo '2026/01/01 00:00:00 [emerg] 1#1: bind() to [::]:443 failed (98: Address in use)' >&2
        echo '2026/01/01 00:00:02 [emerg] 1#1: still could not bind()' >&2 ;;
esac
"""
# ss, for the listeners that reload_nginx prints: another process on [::]:443.
RELOAD_SS = r"""#!/bin/bash
echo "ss $*" >> "${STUB}/ss.log"
echo 'LISTEN 0      511       [::]:443      [::]:*    users:(("other",pid=2000,fd=6))'
"""
RELOADED = "[monitoring-install] nginx reloaded its configuration and certificate\n"
NOT_APPLIED = ("[monitoring-install][ERROR] nginx did not apply this run's configuration: it still runs the "
               "configuration and the certificate that it had before (no new worker process within 10 s of the "
               "reload). Its log since the reload is above. When another process holds port 80 or 443, stop it "
               "and run the installer again\n")


class ReloadNginxTest(unittest.TestCase):
    """installer/common.sh's reload_nginx, with stubs of docker, ss and sleep
    first on PATH. nginx -s reload exits 0 once it has signaled the running
    nginx, also when nginx then keeps its configuration of before: the reload
    took effect when the container has a new worker process."""

    def setUp(self):
        self.box = Sandbox(self)
        self.box.stub("docker", RELOAD_DOCKER)
        self.box.stub("ss", RELOAD_SS)
        self.box.record("sleep")

    def reload_nginx(self, workers, *args, exec_rc=0):
        self.box.write(os.path.join(self.box.state, "workers"), workers)
        self.box.write(os.path.join(self.box.state, "exec.rc"), "%d\n" % exec_rc)
        return self.box.run(["bash", "-c", '. "$1/installer/common.sh" && reload_nginx "${@:2}"', "_", q.REPO]
                            + list(args))

    def test_reload(self):
        # The workers of before shut down, and new ones serve.
        result = self.reload_nginx("101 102\n101s 102s 201 202\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, RELOADED)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.box.calls("docker"),
                         ["top nginx -eo pid,args", "exec nginx nginx -s reload", "top nginx -eo pid,args"])
        # The first look after the reload found them: no wait.
        self.assertEqual(self.box.calls("sleep"), [])

    def test_new_workers_after_a_while(self):
        result = self.reload_nginx("101 102\n101 102\n101 102\n201 202\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, RELOADED)
        self.assertEqual(self.box.calls("sleep"), ["sleep 0.5", "sleep 0.5"])
        self.assertEqual(self.box.calls("docker")[1:], ["exec nginx nginx -s reload"] + ["top nginx -eo pid,args"] * 3)

    def test_a_reload_that_did_not_take_effect_is_fatal(self):
        # As when another process holds [::]:443 and the new configuration
        # listens there: nginx keeps its workers, and logs why.
        result = self.reload_nginx("101 102\n")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "".join((
            "[monitoring-install][WARN] nginx's log since the reload:\n",
            "2026/01/01 00:00:00 [emerg] 1#1: bind() to [::]:443 failed (98: Address in use)\n",
            "2026/01/01 00:00:02 [emerg] 1#1: still could not bind()\n",
            "[monitoring-install][WARN] listeners on ports 80 and 443:\n",
            'LISTEN 0      511       [::]:443      [::]:*    users:(("other",pid=2000,fd=6))\n',
            NOT_APPLIED)))
        # A look at once, then one every 0.5 s for 10 s, and nginx's log
        # since the time just before the reload.
        calls = self.box.calls("docker")
        self.assertEqual(calls[:2], ["top nginx -eo pid,args", "exec nginx nginx -s reload"])
        self.assertEqual(calls[2:-1], ["top nginx -eo pid,args"] * 21)
        self.assertRegex(calls[-1], r"^logs --since \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{9}Z nginx$")
        self.assertEqual(self.box.calls("sleep"), ["sleep 0.5"] * 20)
        self.assertEqual(self.box.calls("ss"), ["ss -Hltnp ( sport = :80 or sport = :443 )"])

    def test_a_failed_reload_is_fatal(self):
        result = self.reload_nginx("101 102\n201 202\n", exec_rc=1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.box.calls("docker"), ["top nginx -eo pid,args", "exec nginx nginx -s reload"])
        self.assertEqual(result.stdout, "")
        self.assertIn("[monitoring-install][ERROR] nginx did not reload: it still runs the configuration and "
                      "the certificate it started with. See 'docker logs nginx'", result.stderr)

    def test_the_container_is_the_argument(self):
        # The smoke test names its containers after its project.
        result = self.reload_nginx("101 102\n201 202\n", "monitoring-smoke-1-pc-nginx")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.box.calls("docker"), ["top monitoring-smoke-1-pc-nginx -eo pid,args",
                                                    "exec monitoring-smoke-1-pc-nginx nginx -s reload",
                                                    "top monitoring-smoke-1-pc-nginx -eo pid,args"])

    def test_install_sh_reloads_once_nginx_serves(self):
        # After wait_for_nginx, so that nginx runs, and before
        # wait_for_prometheus, so that a Prometheus failure can't skip it.
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        self.assertEqual(lines.count("reload_nginx"), 1)
        i = lines.index("wait_for_nginx")
        self.assertEqual(lines[i:i + 3], ["wait_for_nginx", "reload_nginx", "wait_for_prometheus"])

    def test_install_sh_sets_the_ipv6_listeners_before_nginx_starts(self):
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        calls = [i for i, line in enumerate(lines) if line.startswith("nginx_ipv6_listeners ")]
        self.assertEqual(calls, [lines.index(
            'nginx_ipv6_listeners "${MONITORING_HOME}/nginx/conf.d/nginx.conf" "${nginx_ipv6}"')])
        self.assertEqual(lines[calls[0] - 1],
                         "if kernel_has_ipv6_family; then nginx_ipv6=on; else nginx_ipv6=off; fi")
        self.assertLess(lines.index('set_pushgateway "${pushgateway}"'), calls[0])
        composes = [i for i, line in enumerate(lines) if line.startswith("docker compose")]
        self.assertLess(calls[0], composes[0])

    def test_install_sh_makes_a_restarting_nginx_again(self):
        # Docker waits up to 60 s before it starts a container again whose
        # starts failed, and 'up -d' doesn't start it sooner.
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        recreate = [i for i, line in enumerate(lines) if "--force-recreate" in line]
        self.assertEqual(len(recreate), 1)
        i = recreate[0]
        self.assertEqual(lines[i - 2:i + 4], [
            """if [[ "$(docker inspect -f '{{.State.Status}}' nginx 2>/dev/null)" == restarting ]]; then""",
            """log "The nginx container is restarting, as it does when nginx can't start: it is made again, so """
            """that it starts now with this run's configuration\"""",
            'docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d --force-recreate nginx',
            "else",
            'docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d nginx',
            "fi"])
        self.assertLess(i + 2, lines.index("-p monitoring-head up -d"))


# The two IPv6 listen lines of nginx/conf.d/nginx.conf, and what
# nginx_ipv6_listeners off makes of them.
IPV6_LISTENS = ("  listen [::]:80 default_server;\n", "  listen [::]:443 ssl;\n")
NO_INET6 = ("  #listen [::]:80 default_server; # no IPv6 address family on this node (nginx_ipv6_listeners)\n",
            "  #listen [::]:443 ssl; # no IPv6 address family on this node (nginx_ipv6_listeners)\n")
LISTENS_BOTH = "[monitoring-install] nginx listens on ports 80 and 443 over IPv4 and IPv6\n"
LISTENS_IPV4 = ("[monitoring-install] This node's kernel has no IPv6 address family (booted with ipv6.disable=1, for "
                "example): nginx listens on ports 80 and 443 over IPv4 only\n")
NOT_THIS_RELEASE = ("[monitoring-install][ERROR] %s has no line 'listen [::]:80 default_server;' or 'listen [::]:443 "
                    "ssl;', in either form: it is not the nginx.conf of this release\n")


class NginxIpv6ListenersTest(unittest.TestCase):
    """installer/common.sh's nginx_ipv6_listeners <nginx.conf> on|off, on a
    copy of nginx/conf.d/nginx.conf. On a kernel without the IPv6 address
    family, nginx can't open an IPv6 socket and doesn't start: off leaves the
    two servers of the web entry with their IPv4 listeners, and on brings the
    IPv6 ones back."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.conf = os.path.join(self.dir, "nginx.conf")
        shutil.copyfile(NGINX_CONF, self.conf)
        self.tree = q.read(NGINX_CONF)

    def set_listeners(self, state):
        return subprocess.run(
            ["bash", "-c", '. "$1/installer/common.sh" && nginx_ipv6_listeners "$2" "$3"', "_", q.REPO,
             self.conf, state],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def ipv4_only(self):
        text = self.tree
        for line, commented in zip(IPV6_LISTENS, NO_INET6):
            self.assertEqual(text.count(line), 1)
            text = text.replace(line, commented)
        return text

    def test_off(self):
        for run in (1, 2):
            with self.subTest(run=run):
                result = self.set_listeners("off")
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, LISTENS_IPV4, ""))
                text = q.read(self.conf)
                self.assertEqual(text, self.ipv4_only())
                # The two servers of the web entry, each with its IPv4
                # listener, and the same locations.
                self.assertEqual(cnp.listens(text), [["80 default_server"], ["443 ssl"]])
                self.assertEqual(cnp.proxy_targets(text), cnp.proxy_targets(self.tree))

    def test_on_after_off_gives_back_the_trees_file(self):
        self.assertEqual(self.set_listeners("off").returncode, 0)
        for run in (1, 2):
            with self.subTest(run=run):
                result = self.set_listeners("on")
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, LISTENS_BOTH, ""))
                self.assertEqual(q.read(self.conf), self.tree)
                self.assertEqual(cnp.check_listens(q.read(self.conf)), (ListenTest.WEB_ENTRY, []))

    def test_on_leaves_the_trees_file_alone(self):
        os.utime(self.conf, (1000000000, 1000000000))
        before = os.stat(self.conf)
        result = self.set_listeners("on")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, LISTENS_BOTH, ""))
        self.assertEqual(q.read(self.conf), self.tree)
        self.assertEqual(os.stat(self.conf).st_mtime_ns, before.st_mtime_ns)

    def test_the_file_keeps_its_inode_and_mode(self):
        os.chmod(self.conf, 0o640)
        before = os.stat(self.conf)
        self.assertEqual(self.set_listeners("off").returncode, 0)
        after = os.stat(self.conf)
        self.assertEqual((after.st_ino, stat.S_IMODE(after.st_mode)), (before.st_ino, 0o640))

    def test_a_file_without_the_lines_dies(self):
        # The nginx.conf of v3.5, which has no IPv6 listener on port 443,
        # and a file of the operator's own.
        for label, text in (("v3.5", self.tree.replace(IPV6_LISTENS[1], "")),
                            ("another file", "server {\n  listen 8080;\n}\n")):
            for state in ("on", "off"):
                with self.subTest(file=label, state=state):
                    with open(self.conf, "w") as f:
                        f.write(text)
                    result = self.set_listeners(state)
                    self.assertEqual((result.returncode, result.stdout), (1, ""))
                    self.assertEqual(result.stderr, NOT_THIS_RELEASE % self.conf)
                    self.assertEqual(q.read(self.conf), text)


if __name__ == "__main__":
    unittest.main()
