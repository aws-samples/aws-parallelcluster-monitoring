"""nginx on head and login nodes (nginx/conf.d/nginx.conf).

.github/ci/check-nginx-proxy.py, which CI runs on the output of nginx -T,
fails when a proxy_pass target isn't the listen address of a service in
compose/head.yml. These tests run its scan and its table of listen
addresses on strings and dicts, without Docker. They also run the
installer's reload_nginx with bash and a stub docker.
"""
import copy
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest

from . import test_queries as q

NGINX_CONF = os.path.join(q.REPO, "nginx", "conf.d", "nginx.conf")
SCRIPT = os.path.join(q.REPO, ".github", "ci", "check-nginx-proxy.py")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")


def load_script():
    spec = importlib.util.spec_from_file_location("check_nginx_proxy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cnp = load_script()

# compose/head.yml as `docker compose config --format json` prints it, with
# the keys that the check reads.
HEAD = {"services": {
    "pushgateway": {"network_mode": "host", "command": ["--web.listen-address=127.0.0.1:9091"]},
    "prometheus": {"network_mode": "host", "command": [
        "--config.file=/etc/prometheus/prometheus.yml", "--storage.tsdb.path=/prometheus",
        "--web.external-url=/prometheus/", "--web.route-prefix=/", "--web.listen-address=127.0.0.1:9090"]},
    "grafana": {"network_mode": "host", "environment": {
        "GF_SECURITY_ADMIN_PASSWORD__FILE": "/run/grafana-secrets/admin-password",
        "GF_SERVER_HTTP_ADDR": "127.0.0.1"}},
    "prometheus-node-exporter": {"network_mode": "host", "command": [
        "--path.rootfs=/host", "--collector.textfile", "--collector.textfile.directory=/textfile"]},
    "nginx": {"network_mode": "host"},
    "cloudwatch-exporter": {"ports": [
        {"mode": "ingress", "host_ip": "127.0.0.1", "target": 9106, "published": "9106", "protocol": "tcp"}]},
}}
HEAD_LISTENERS = {"127.0.0.1:3000": "grafana", "127.0.0.1:9090": "prometheus",
                  "127.0.0.1:9091": "pushgateway", "127.0.0.1:9106": "cloudwatch-exporter"}

# The last lines of v3.4's nginx.conf before its closing brace.
V34_BLOCK = ("  \n"
             "  location /slurmexporter/ {\n"
             "   proxy_pass http://localhost:8080/;\n"
             "   proxy_set_header Host $http_host;\n"
             "  }\n")


def location(target):
    return "location /x/ {\n  proxy_pass %s;\n}\n" % target


class RepositoryConfigTest(unittest.TestCase):

    def test_the_three_targets_are_services(self):
        passed, errors = cnp.check(q.read(NGINX_CONF), HEAD)
        self.assertEqual(errors, [])
        self.assertEqual(passed, ["proxy_pass http://127.0.0.1:3000/: grafana",
                                  "proxy_pass http://127.0.0.1:9090/: prometheus",
                                  "proxy_pass http://127.0.0.1:9091/: pushgateway"])

    def test_v3_4_route_fails(self):
        text = q.read(NGINX_CONF)
        text = text[:text.rindex("}")] + V34_BLOCK + "}"
        passed, errors = cnp.check(text, HEAD)
        self.assertEqual(len(passed), 3)
        self.assertEqual(errors, ["proxy_pass http://localhost:8080/: not http://IP:PORT, so it can't be "
                                  "matched to a service of compose/head.yml"])


class TargetTest(unittest.TestCase):

    def test_targets_without_a_service(self):
        for target, address in (
                ("http://127.0.0.1:8080/", "127.0.0.1:8080"),   # nothing
                ("http://127.0.0.1:9092/", "127.0.0.1:9092"),   # the Slurm exporter, a systemd unit
                ("http://127.0.0.1:6820/", "127.0.0.1:6820"),   # slurmctld's metrics
                ("http://127.0.0.1:9100/", "127.0.0.1:9100"),   # node-exporter states no address
                ("http://[::1]:3000/", "[::1]:3000")):          # Grafana listens on 127.0.0.1
            with self.subTest(target=target):
                passed, errors = cnp.check(location(target), HEAD)
                self.assertEqual(passed, [])
                self.assertEqual(errors, ["proxy_pass %s: no service of compose/head.yml listens on %s"
                                          % (target, address)])

    def test_targets_that_are_not_http_ip_port(self):
        for target in ("http://localhost:3000/", "https://127.0.0.1:3000/", "http://127.0.0.1:$grafana_port/",
                       "$backend", "http://grafana_upstream", "http://unix:/run/grafana.sock:/",
                       "http://127.0.0.1/", "http://127.0.0.1"):
            with self.subTest(target=target):
                passed, errors = cnp.check(location(target), HEAD)
                self.assertEqual(passed, [])
                self.assertEqual(errors, ["proxy_pass %s: not http://IP:PORT, so it can't be matched to a "
                                          "service of compose/head.yml" % target])

    def test_targets_that_pass(self):
        for target, service in (("http://127.0.0.1:3000/", "grafana"), ("http://127.0.0.1:3000", "grafana"),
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
        # Elsewhere they are addresses in the container's own network.
        compose = copy.deepcopy(HEAD)
        for name in ("prometheus", "pushgateway", "grafana"):
            del compose["services"][name]["network_mode"]
        compose["services"]["grafana"]["network_mode"] = "bridge"
        self.assertEqual(cnp.listeners(compose), {"127.0.0.1:9106": "cloudwatch-exporter"})

    def test_grafana_http_port(self):
        compose = copy.deepcopy(HEAD)
        compose["services"]["grafana"]["environment"]["GF_SERVER_HTTP_PORT"] = "3001"
        found = cnp.listeners(compose)
        self.assertEqual(found.get("127.0.0.1:3001"), "grafana")
        self.assertNotIn("127.0.0.1:3000", found)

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
