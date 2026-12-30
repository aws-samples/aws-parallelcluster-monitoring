"""The commands that the docs give to reload Prometheus by hand, and to check
the reload (README.md, "Reloading Prometheus by hand").

v3.4.2's Upgrade notes reload Prometheus with V342 below. For a stopped
container, docker inspect prints the PID 0, and kill -s HUP 0 signals the
process group of the command: run from a script, it can end the script.
RELOAD signals only the process that Docker reports for the prometheus
container, and only when that process is named prometheus. Otherwise it
signals nothing, says so, and exits 1. It doesn't use docker kill, which
makes Docker record the container as stopped by hand.

RELOAD sends the signal from inside the container, with docker exec. V343,
the command that v3.4.3's notes and the README up to v3.6.1 print, sends it
from the shell itself, and the kernel can refuse that: on an Ubuntu head or
login node, AppArmor refuses a signal to a container's process from a shell
that Systems Manager started.

These tests check that every fenced block of the docs that reloads
Prometheus by hand is RELOAD, byte for byte, but the published one of
v3.4.3's notes, and that every block that reads runtimeinfo is CHECK. They
run RELOAD from a script, as the docs print it, with stubs of sudo and
docker, stand-in processes named prometheus and other, and a sentinel
process in the script's process group. V342, run the same way with the PID
0, ends the script and signals the sentinel, which shows that the harness
catches that defect. V343, run the same way, signals Prometheus without a
docker exec, which shows that the harness tells the two senders apart.
"""
import glob
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

from . import test_queries as q
from .test_installer_restarts import PROMETHEUS, default_sighup, ignore_sighup, runtimeinfo, write

README = os.path.join(q.REPO, "README.md")
CHANGELOG = os.path.join(q.REPO, "CHANGELOG.md")

RELOAD = """sudo sh -c 'if pid="$(docker inspect -f "{{.State.Pid}}" prometheus)" &&
        [ "$(cat "/proc/${pid}/comm" 2>/dev/null)" = prometheus ]; then
    docker exec prometheus kill -s HUP "${pid}" && echo "Sent SIGHUP to Prometheus (pid ${pid})"
else
    echo "The prometheus container is not running: nothing was signaled" >&2
    exit 1
fi'"""
# The command of v3.4.3's notes, which the README printed up to v3.6.1.
V343 = RELOAD.replace('docker exec prometheus kill -s HUP "${pid}"', 'kill -s HUP "${pid}"')
CHECK = r"""curl -s http://127.0.0.1:9090/api/v1/status/runtimeinfo | grep -o -e '"reloadConfigSuccess":[a-z]*' -e '"lastConfigTime":"[^"]*"'"""
NOT_RUNNING = "The prometheus container is not running: nothing was signaled\n"
# The command of v3.4.2's Upgrade notes.
V342 = "sudo kill -s HUP \"$(sudo docker inspect -f '{{.State.Pid}}' prometheus)\""

OPEN_FENCE = re.compile(r"^( *)(`{3,}|~{3,})")

# docker inspect -f {{.State.Pid}} prometheus prints $STUB/pid, or fails as
# Docker does when there is no such container. exec prometheus kill -s HUP
# <pid> sends the signal from this process, as a process of the container
# does, and adds the call to $STUB/docker-exec.log. Anything else fails.
DOCKER = r'''#!/bin/sh
if [ "$*" = "inspect -f {{.State.Pid}} prometheus" ]; then
    if [ -e "$STUB/pid" ]; then
        cat "$STUB/pid"
        exit 0
    fi
    echo "Error: No such object: prometheus" >&2
elif [ "$#" = 6 ] && [ "$1 $2 $3 $4 $5" = "exec prometheus kill -s HUP" ]; then
    printf '%s\n' "$*" >> "$STUB/docker-exec.log"
    kill -s HUP "$6"
    exit
fi
exit 1
'''
# Runs the command without exec, so that kill is the shell's builtin, in the
# process group of the caller, as sudo without use_pty does.
SUDO = '#!/bin/sh\n"$@"\n'
# A process of the script's process group. SIGHUP creates $STUB/sentinel-hup.
SENTINEL = r'''#!/bin/sh
trap 'touch "$STUB/sentinel-hup"; exit 0' HUP
trap 'exit 0' TERM
: > "$STUB/sentinel-ready"
while :; do sleep 0.05; done
'''
CURL = r'''#!/bin/sh
[ "$*" = "-s http://127.0.0.1:9090/api/v1/status/runtimeinfo" ] || exit 7
cat "$STUB/runtimeinfo"
'''
# The marker file that SIGHUP creates, per process.
MARKERS = {"prometheus": "hup", "other": "other-hup", "sentinel": "sentinel-hup"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def changelog_parts():
    """CHANGELOG.md above the v3.4.2 section, and from it on."""
    lines = read(CHANGELOG).split("\n")
    starts = [i for i, line in enumerate(lines) if re.match(r"## v3\.4\.2 ", line)]
    if not starts:
        raise AssertionError("CHANGELOG.md has no v3.4.2 section")
    return "\n".join(lines[:starts[0]]), "\n".join(lines[starts[0]:])


def docs_in_scope():
    """(name, text) of the Markdown files that may tell users how to reload
    Prometheus by hand: README.md, the other *.md files at the top, docs/*.md
    and */README.md, and CHANGELOG.md above the v3.4.2 section, which keeps
    the text that v3.4.2 published."""
    paths = [README]
    for pattern in ("*.md", os.path.join("docs", "*.md"), os.path.join("*", "README.md")):
        for path in sorted(glob.glob(os.path.join(q.REPO, pattern))):
            if path not in paths and path != CHANGELOG:
                paths.append(path)
    docs = [(os.path.relpath(path, q.REPO), read(path)) for path in paths]
    docs.append(("CHANGELOG.md above v3.4.2", changelog_parts()[0]))
    return docs


def fenced_blocks(text):
    """The fenced code blocks of a Markdown text. Each line loses the
    indentation of the block's opening fence, as GitHub renders a block in a
    list item."""
    blocks = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        m = OPEN_FENCE.match(lines[i])
        i += 1
        if not m:
            continue
        indent, fence = len(m.group(1)), m.group(2)
        close = re.compile(r"^ *" + re.escape(fence[0]) + "{%d,} *$" % len(fence))
        body = []
        while i < len(lines) and not close.match(lines[i]):
            line = lines[i]
            body.append(line[min(indent, len(line) - len(line.lstrip(" "))):])
            i += 1
        i += 1
        blocks.append("\n".join(body))
    return blocks


def wrapper(command):
    """A script: the sentinel in the background, then the command as the docs
    print it, then its exit status."""
    return ('"$STUB/sentinel" &\n'
            'echo "$!" > "$STUB/sentinel.pid"\n'
            'while [ ! -e "$STUB/sentinel-ready" ]; do sleep 0.01; done\n'
            + command + '\n'
            'echo "after: rc=$?"\n'
            'kill "$(cat "$STUB/sentinel.pid")"\n')


class DocsTest(unittest.TestCase):

    def blocks(self):
        return [(name, block) for name, text in docs_in_scope() for block in fenced_blocks(text)]

    def test_every_reload_by_hand_is_the_command(self):
        # But the block of v3.4.3's notes: published notes stay as they are.
        reloads = [(name, block) for name, block in self.blocks() if ".State.Pid" in block]
        self.assertNotEqual(reloads, [])
        published = []
        for name, block in reloads:
            with self.subTest(doc=name):
                if name == "CHANGELOG.md above v3.4.2" and block == V343:
                    published.append(block)
                else:
                    self.assertEqual(block, RELOAD)
        self.assertEqual(published, [V343])

    def test_the_notes_of_v343_keep_their_command_and_later_notes_give_this_one(self):
        lines = changelog_parts()[0].split("\n")
        start = [i for i, line in enumerate(lines) if re.match(r"## v3\.4\.3 ", line)]
        self.assertEqual(len(start), 1)
        self.assertEqual([block for block in fenced_blocks("\n".join(lines[start[0]:])) if ".State.Pid" in block], [V343])
        self.assertIn(RELOAD, fenced_blocks("\n".join(lines[:start[0]])))

    def test_the_command_signals_from_inside_the_container(self):
        # Every kill of the command is the one that docker exec runs in the
        # prometheus container: none is the shell's own.
        kills = re.findall(r"[^\n]*\bkill\b[^\n]*", RELOAD)
        self.assertEqual(kills, ['    docker exec prometheus kill -s HUP "${pid}" && echo "Sent SIGHUP to Prometheus '
                                 '(pid ${pid})"'])

    def test_every_check_is_the_check_command(self):
        for name, block in self.blocks():
            if "runtimeinfo" in block:
                with self.subTest(doc=name):
                    self.assertEqual(block, CHECK)

    def test_readme_gives_each_command_once(self):
        blocks = fenced_blocks(read(README))
        self.assertEqual([block for block in blocks if ".State.Pid" in block], [RELOAD])
        self.assertEqual([block for block in blocks if "runtimeinfo" in block], [CHECK])

    def test_the_changelog_gives_the_command_above_v342(self):
        self.assertIn(RELOAD, fenced_blocks(changelog_parts()[0]))

    def test_no_docker_kill(self):
        # docker kill, with any signal, makes Docker treat the container as
        # stopped by hand: restart: unless-stopped then no longer starts it.
        self.assertEqual([(name, block) for name, block in self.blocks()
                          if re.search(r"docker\s+(compose\s+)?kill\b", block)], [])


class ReloadByHandTest(unittest.TestCase):
    """RELOAD, and V342 as the negative control, run from a script in a
    session of its own, with stub sudo and docker first on PATH."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        self.script(os.path.join(self.bin, "docker"), DOCKER)
        self.script(os.path.join(self.bin, "sudo"), SUDO)
        self.script(os.path.join(self.dir, "sentinel"), SENTINEL)
        self.prometheus = self.start_process("prometheus", PROMETHEUS)
        self.other = self.start_process("other", PROMETHEUS.replace("prometheus-ready", "other-ready")
                                        .replace('"$STUB/hup"', '"$STUB/other-hup"'))

    def script(self, path, text):
        write(path, text)
        os.chmod(path, 0o755)

    def start_process(self, name, text):
        path = os.path.join(self.dir, name)
        self.script(path, text)
        proc = subprocess.Popen([path], env=dict(os.environ, STUB=self.dir), preexec_fn=default_sighup)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        ready = os.path.join(self.dir, name + "-ready")
        for _ in range(200):
            if os.path.exists(ready):
                break
            time.sleep(0.01)
        self.assertTrue(os.path.exists(ready), name + " did not start")
        return proc

    def stop_sentinel(self):
        path = os.path.join(self.dir, "sentinel.pid")
        if os.path.exists(path):
            try:
                os.kill(int(read(path)), signal.SIGKILL)
            except (ProcessLookupError, ValueError):
                pass

    def run_script(self, command, pid, expected):
        """Run command from a script, with docker inspect printing pid (None:
        no such container). Returns the result and the processes that got
        SIGHUP, polled for up to 2 s until each one of expected did."""
        for name in ("pid", "sentinel-ready", "sentinel.pid", "docker-exec.log") + tuple(MARKERS.values()):
            if os.path.exists(os.path.join(self.dir, name)):
                os.remove(os.path.join(self.dir, name))
        if pid is not None:
            write(os.path.join(self.dir, "pid"), "%d\n" % pid)
        path = os.path.join(self.dir, "wrapper.sh")
        write(path, wrapper(command))
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir)
        self.addCleanup(self.stop_sentinel)
        result = subprocess.run(["bash", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True, env=env, start_new_session=True, timeout=30,
                                preexec_fn=default_sighup)
        deadline = time.time() + 2
        while time.time() < deadline and not all(
                os.path.exists(os.path.join(self.dir, MARKERS[name])) for name in expected):
            time.sleep(0.02)
        time.sleep(0.3)
        return result, {name for name, marker in MARKERS.items() if os.path.exists(os.path.join(self.dir, marker))}

    def test_running(self):
        result, signaled = self.run_script(RELOAD, self.prometheus.pid, {"prometheus"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Sent SIGHUP to Prometheus (pid %d)\nafter: rc=0\n" % self.prometheus.pid)
        self.assertEqual(result.stderr, "")
        self.assertEqual(signaled, {"prometheus"})
        self.assertIsNone(self.prometheus.poll())
        self.assertEqual(self.docker_execs(), ["exec prometheus kill -s HUP %d" % self.prometheus.pid])

    def test_v343_command_signals_from_the_shell(self):
        # The negative control: the command that the README printed up to
        # v3.6.1 reaches Prometheus here too, but with the shell's own kill,
        # which the kernel can refuse. No docker exec is involved.
        self.assertIn(V343, fenced_blocks(changelog_parts()[0]))
        result, signaled = self.run_script(V343, self.prometheus.pid, {"prometheus"})
        self.assertEqual(result.stdout, "Sent SIGHUP to Prometheus (pid %d)\nafter: rc=0\n" % self.prometheus.pid)
        self.assertEqual(signaled, {"prometheus"})
        self.assertEqual(self.docker_execs(), [])

    def docker_execs(self):
        path = os.path.join(self.dir, "docker-exec.log")
        return read(path).split("\n")[:-1] if os.path.exists(path) else []

    def test_nothing_is_signaled_when_prometheus_is_not_running(self):
        for label, pid in (("stopped container: PID 0", 0), ("no container", None),
                           ("the PID of another process", self.other.pid)):
            with self.subTest(case=label):
                result, signaled = self.run_script(RELOAD, pid, set())
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "after: rc=1\n")
                self.assertTrue(result.stderr.endswith(NOT_RUNNING), result.stderr)
                self.assertEqual(signaled, set())
                self.assertEqual(self.docker_execs(), [])
                self.assertIsNone(self.other.poll())

    def test_v342_command_with_pid_0_ends_the_script(self):
        # The negative control: v3.4.2's command, as its Upgrade notes print
        # it, signals the script's process group.
        self.assertIn("`%s`" % V342, changelog_parts()[1])
        result, signaled = self.run_script(V342, 0, {"sentinel"})
        self.assertEqual(result.returncode, -signal.SIGHUP)
        self.assertNotIn("after:", result.stdout)
        self.assertEqual(signaled, {"sentinel"})


class ReloadByHandWithSighupIgnoredTest(ReloadByHandTest):
    """The same tests, started as under nohup."""

    def setUp(self):
        ignore_sighup(self)
        super().setUp()


class CheckTest(unittest.TestCase):
    """CHECK, with a stub curl that answers with a body in the form of
    Prometheus v3.16.0's."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        write(os.path.join(self.bin, "curl"), CURL)
        os.chmod(os.path.join(self.bin, "curl"), 0o755)

    def test_check(self):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir)
        for success in (True, False):
            with self.subTest(reloadConfigSuccess=success):
                write(os.path.join(self.dir, "runtimeinfo"), runtimeinfo("2026-12-16T10:05:01Z", success))
                result = subprocess.run(["bash", "-c", CHECK], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        universal_newlines=True, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, '"reloadConfigSuccess":%s\n"lastConfigTime":"2026-12-16T10:05:01Z"\n'
                                 % ("true" if success else "false"))


if __name__ == "__main__":
    unittest.main()
