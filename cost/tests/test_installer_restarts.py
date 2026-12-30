"""The restarts that an installer run makes on head and login nodes
(installer/common.sh).

A restart leaves the service's port free for a moment, and any local user
can listen on a free unprivileged port. So the installer reloads Prometheus
with SIGHUP instead of restarting it, and restarts the Slurm exporter only
when its binary or unit changed, or when it isn't running. It sends the
SIGHUP to Prometheus's process, not with `docker kill`: Docker records a
container that `docker kill` signals as stopped by hand, and then doesn't
start it again at the next boot. And it sends it from inside the container,
with `docker exec prometheus kill`, not from its own shell: the kernel can
refuse a signal from the shell to a process of a container, as AppArmor
did on Ubuntu to an installer that Run Command had started, and from v3.4.2
to v3.6.1 such a run ended there. These tests run
reload_prometheus_load_rules with bash, stubs of docker and curl, and a
stand-in process named prometheus, and install_changed on temp files.
"""
import glob
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import unittest

from . import test_queries as q
from .test_nginx import service_block
from .test_units import shell_function

COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
POST_INSTALL_SH = os.path.join(q.REPO, "post-install.sh")

# Logs its arguments. inspect prints the state and the restart count in
# $STUB/status and $STUB/restarts, and the PID in $STUB/pid. $STUB/restarts
# can have two lines, for a container that Docker starts again while the
# installer works: the first call for the restart count alone prints the
# first line, and every later call, and the state, the last one.
# $STUB/memory is the container's memory limit in bytes: without that file
# inspect fails for it, as when Docker gives no answer.
# exec prometheus kill -s HUP <pid> sends the signal from this process, as a
# process of the container does: a kill of the shell under test is not
# involved. With $STUB/no-exec, Docker can't run the command, and says why,
# as for a container that has stopped. Any other command, docker kill
# included, fails.
DOCKER = r'''#!/bin/sh
printf '%s\n' "$*" >> "$STUB/docker.log"
case "$1" in
    exec)
        if [ -e "$STUB/no-exec" ]; then
            echo "Error response from daemon: container prometheus is not running (stub)" >&2
            exit 1
        fi
        [ "$#" = 6 ] && [ "$2 $3 $4 $5" = "prometheus kill -s HUP" ] || exit 1
        kill -s HUP "$6" ;;
    inspect)
        case "$3" in
            *State.Pid*) cat "$STUB/pid" ;;
            *State.Status*) printf '%s/%s\n' "$(cat "$STUB/status")" "$(tail -n 1 "$STUB/restarts")" ;;
            *RestartCount*)
                if [ "$(grep -c -x -F -- "$*" "$STUB/docker.log")" = 1 ]; then
                    head -n 1 "$STUB/restarts"
                else
                    tail -n 1 "$STUB/restarts"
                fi ;;
            *HostConfig.Memory*) cat "$STUB/memory" ;;
            *) exit 1 ;;
        esac ;;
    logs) echo "stub prometheus log" ;;
    *) exit 1 ;;
esac
'''

# The container's main process: a script named prometheus, so that
# /proc/<pid>/comm says prometheus. SIGHUP creates $STUB/hup.
PROMETHEUS = r'''#!/bin/sh
trap 'touch "$STUB/hup"' HUP
: > "$STUB/prometheus-ready"
while :; do sleep 0.05; done
'''
# Prometheus's API: ready while $STUB/ready exists; runtimeinfo-before until
# the SIGHUP, runtimeinfo-after from then on.
CURL = r'''#!/bin/sh
url=""
for arg; do
    case "$arg" in http://*) url="$arg" ;; esac
done
case "$url" in
    */-/ready) [ -e "$STUB/ready" ] || exit 7; echo 'Prometheus Server is Ready.' ;;
    */api/v1/status/runtimeinfo)
        if [ -e "$STUB/hup" ]; then cat "$STUB/runtimeinfo-after"; else cat "$STUB/runtimeinfo-before"; fi ;;
    */api/v1/rules) echo '{"status":"success","data":{"groups":[{"name":"cluster_cost","file":"/etc/prometheus/rules/cost.yml","rules":[]}]}}' ;;
    *) exit 7 ;;
esac
'''


def runtimeinfo(last_config_time, success):
    """A /api/v1/status/runtimeinfo body, in the form of Prometheus v3.16.0's."""
    return ('{"status":"success","data":{"startTime":"2026-12-16T10:00:00.123456789Z","CWD":"/prometheus",'
            '"hostname":"ip-10-0-0-10","serverTime":"2026-12-16T10:05:00.5Z","reloadConfigSuccess":%s,'
            '"lastConfigTime":"%s","corruptionCount":0,"goroutineCount":90,"GOMAXPROCS":2,'
            '"GOMEMLIMIT":3700000000,"GOGC":"75","GODEBUG":"","storageRetention":"15d or 12800MiB"}}\n'
            % ("true" if success else "false", last_config_time))


def default_sighup():
    """For preexec_fn: give the child the default action for SIGHUP. A runner
    can start the tests with SIGHUP ignored, as nohup does. A child inherits
    that, and a shell can't trap a signal that was ignored when it started,
    so the stand-ins would never see the SIGHUP that these tests send."""
    signal.signal(signal.SIGHUP, signal.SIG_DFL)


def ignore_sighup(test):
    """Ignore SIGHUP in the test process until the test ends, as under nohup."""
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    # None: the handler was not set from Python, and signal() doesn't take it.
    test.addCleanup(signal.signal, signal.SIGHUP, signal.SIG_DFL if previous is None else previous)


def write(path, text):
    with open(path, "w") as f:
        f.write(text)
# What a message ends with when the prometheus container has a memory limit
# and doesn't run, or when Docker started it again: the limit in MiB and the
# README section. At that limit the kernel stops Prometheus, which logs
# nothing.
AT_THE_LIMIT = ("; the kernel may have stopped Prometheus at the memory limit of its container, %d MiB: see "
                "'Prometheus memory use' in README.md")
# The four messages of reload_prometheus_load_rules that can follow such a
# stop once Prometheus has answered that it is ready, each with what leads
# to it: a file of the stub, or a shell function that stands in for a
# command. %(pid)d is the PID that Docker reports.
#   no fields      Prometheus doesn't answer the question that follows
#   no process     the process is gone before the signal
#   no signal      the signal can't be sent: Docker can't run the command
#   no reload      the configuration isn't loaded again within 60 s
AFTER_READY = (
    ("no fields", {"runtimeinfo-before": ""}, "",
     "Prometheus is ready but its /api/v1/status/runtimeinfo has no lastConfigTime or reloadConfigSuccess; "
     "see 'docker logs prometheus'"),
    ("no process", {"pid": "0"}, "",
     "Could not find the process of the prometheus container (pid '0'); see 'docker ps -a'"),
    ("no signal", {"no-exec": "1"}, "",
     "Could not send SIGHUP to Prometheus (pid %(pid)d): 'docker exec prometheus kill -s HUP %(pid)d' failed, with "
     "the message above"),
    ("no reload", {}, "",
     "Prometheus did not reload its configuration within 60 s of SIGHUP (reloadConfigSuccess: true); "
     "see 'docker logs prometheus'"),
)
# In place of sleep: the shell's clock moves on, and nothing waits.
NO_WAIT = "sleep() { SECONDS=$((SECONDS + 31)); }; "
# In place of the shell's kill: the kernel refuses the signal, with bash's
# message, as it does under the AppArmor label of the SSM agent's snap.
KILL_REFUSED = 'kill() { echo "bash: kill: (${*: -1}) - Permission denied" >&2; return 1; }; '


class ReloadPrometheusTest(unittest.TestCase):
    """reload_prometheus_load_rules with stub docker and curl first on PATH."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        for name, text in (("docker", DOCKER), ("curl", CURL)):
            write(os.path.join(self.bin, name), text)
            os.chmod(os.path.join(self.bin, name), 0o755)
        self.stub("status", "running")
        self.stub("restarts", "0")
        self.stub("ready", "")
        self.stub("runtimeinfo-before", runtimeinfo("2026-12-16T10:00:00Z", True))
        self.prometheus = self.start_process("prometheus", PROMETHEUS)
        self.stub("pid", str(self.prometheus.pid))

    def start_process(self, name, text):
        path = os.path.join(self.dir, name)
        write(path, text)
        os.chmod(path, 0o755)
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

    def stub(self, name, text):
        write(os.path.join(self.dir, name), text + ("" if text.endswith("\n") or not text else "\n"))

    def reload(self, functions=""):
        """Run it, after the shell functions that stand in for a command."""
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir)
        return subprocess.run(
            ["bash", "-c", '. "$1/installer/common.sh" && eval "$2" && reload_prometheus_load_rules', "_", q.REPO,
             functions],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)
    def forget(self, *names):
        for name in names:
            if os.path.exists(os.path.join(self.dir, name)):
                os.remove(os.path.join(self.dir, name))
    def limit(self, memory):
        """The container's memory limit in bytes. None: Docker gives none."""
        self.forget("memory")
        if memory is not None:
            self.stub("memory", str(memory))
    def last_line(self, result):
        self.assertEqual(result.returncode, 1, result.stderr)
        return result.stderr.split("\n")[-2]
    def after_ready(self, files, functions, restarts, memory):
        """The last line of a run that fails after Prometheus answered that
        it is ready. Prometheus keeps the configuration that it had."""
        self.forget("docker.log", "hup", "no-exec")
        self.stub("runtimeinfo-before", runtimeinfo("2026-12-16T10:00:00Z", True))
        self.stub("runtimeinfo-after", runtimeinfo("2026-12-16T10:00:00Z", True))
        self.stub("pid", str(self.prometheus.pid))
        for name, content in files.items():
            self.stub(name, content)
        self.stub("restarts", restarts)
        self.limit(memory)
        line = self.last_line(self.reload(NO_WAIT + functions))
        if "SIGHUP" in line and "no-exec" not in files:
            # The stand-in got the signal: let it write its file before the
            # next run removes it, or the test its directory.
            for _ in range(200):
                if os.path.exists(os.path.join(self.dir, "hup")):
                    break
                time.sleep(0.01)
            self.assertTrue(os.path.exists(os.path.join(self.dir, "hup")), "Prometheus's process got no SIGHUP")
        return line

    def docker_calls(self, verb):
        path = os.path.join(self.dir, "docker.log")
        calls = q.read(path).split("\n")[:-1] if os.path.exists(path) else []
        return [call for call in calls if call.split(" ", 1)[0] == verb]

    def test_reload(self):
        self.stub("runtimeinfo-after", runtimeinfo("2026-12-16T10:05:01Z", True))
        result = self.reload()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "hup")), "Prometheus's process got no SIGHUP")
        self.assertEqual(self.docker_calls("exec"), ["exec prometheus kill -s HUP %d" % self.prometheus.pid])
        self.assertEqual(self.docker_calls("kill"), [])
        self.assertEqual(self.docker_calls("restart"), [])
        self.assertIsNone(self.prometheus.poll())
        self.assertEqual(result.stdout, "[monitoring-install] Prometheus reloaded its configuration (SIGHUP), "
                                        "without a restart\n"
                                        "[monitoring-install] Prometheus loaded the cluster_cost recording rules\n")

    def test_a_shell_whose_own_signal_is_refused_reloads_all_the_same(self):
        # On Ubuntu, the commands that Systems Manager starts carry the
        # AppArmor label of the SSM agent's snap, also under sudo, and
        # Docker's profile for containers refuses a signal from it: from
        # v3.4.2 to v3.6.1 the installer sent the SIGHUP from its own shell,
        # and ended there with exit status 1. The signal goes through
        # docker exec, so the shell's kill isn't called.
        self.stub("runtimeinfo-after", runtimeinfo("2026-12-16T10:05:01Z", True))
        result = self.reload(KILL_REFUSED)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertTrue(os.path.exists(os.path.join(self.dir, "hup")), "Prometheus's process got no SIGHUP")
        self.assertEqual(self.docker_calls("exec"), ["exec prometheus kill -s HUP %d" % self.prometheus.pid])
        self.assertEqual(result.stdout, "[monitoring-install] Prometheus reloaded its configuration (SIGHUP), "
                                        "without a restart\n"
                                        "[monitoring-install] Prometheus loaded the cluster_cost recording rules\n")

    def test_a_signal_that_docker_cannot_send_says_why(self):
        # The operator reads Docker's own message, and then the installer's.
        self.stub("no-exec", "1")
        result = self.reload()
        self.assertEqual(result.returncode, 1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "hup")))
        self.assertEqual(result.stderr.split("\n")[-3:-1], [
            "Error response from daemon: container prometheus is not running (stub)",
            "[monitoring-install][ERROR] Could not send SIGHUP to Prometheus (pid %d): 'docker exec prometheus kill "
            "-s HUP %d' failed, with the message above" % (self.prometheus.pid, self.prometheus.pid)])

    def test_a_rejected_configuration_is_fatal(self):
        # Prometheus keeps the previous configuration and its load time.
        self.stub("runtimeinfo-after", runtimeinfo("2026-12-16T10:00:00Z", False))
        result = self.reload()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "hup")))
        self.assertEqual(self.docker_calls("kill"), [])
        self.assertEqual(self.docker_calls("restart"), [])
        self.assertIn("[monitoring-install][ERROR] Prometheus rejected the new configuration and keeps running the "
                      "previous one; see 'docker logs prometheus'", result.stderr)

    def test_a_restarting_container_is_fatal(self):
        os.remove(os.path.join(self.dir, "ready"))
        self.stub("status", "restarting")
        self.stub("restarts", "3")
        result = self.reload()
        self.assertEqual(result.returncode, 1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "hup")))
        self.assertEqual(self.docker_calls("kill"), [])
        self.assertEqual(self.docker_calls("restart"), [])
        self.assertIn("[monitoring-install][ERROR] Prometheus is not up (restarting/3; RestartCount was 3)",
                      result.stderr)

    def test_a_container_under_a_memory_limit_that_does_not_stay_up_names_the_limit(self):
        # The kernel stops Prometheus at the limit of its container, for
        # example while it replays its write-ahead log, and Prometheus logs
        # nothing. Docker starts the container again: it is restarting, or
        # runs with a higher restart count.
        os.remove(os.path.join(self.dir, "ready"))
        for status, restarts, state, was in (("restarting", "3", "restarting/3", 3),
                                             ("running", "0\n1", "running/1", 0), ("exited", "2", "exited/2", 2)):
            for memory, mib in ((4099932160, 3910), (67108864, 64)):
                with self.subTest(status=status, restarts=restarts, memory=memory):
                    self.forget("docker.log")
                    self.stub("status", status)
                    self.stub("restarts", restarts)
                    self.limit(memory)
                    result = self.reload()
                    self.assertEqual(self.last_line(result),
                                     "[monitoring-install][ERROR] Prometheus is not up (%s; RestartCount was %d); see "
                                     "'docker logs prometheus'" % (state, was) + AT_THE_LIMIT % mib)
                    self.assertFalse(os.path.exists(os.path.join(self.dir, "hup")))
    def test_a_container_without_a_memory_limit_keeps_the_message(self):
        # As a container that an earlier release started, for which Docker
        # gives 0, and when Docker gives no answer.
        os.remove(os.path.join(self.dir, "ready"))
        self.stub("status", "restarting")
        self.stub("restarts", "0\n2")
        for memory in (0, None):
            with self.subTest(memory=memory):
                self.forget("docker.log")
                self.limit(memory)
                self.assertEqual(self.last_line(self.reload()),
                                 "[monitoring-install][ERROR] Prometheus is not up (restarting/2; RestartCount was 0); "
                                 "see 'docker logs prometheus'")
    def test_a_prometheus_that_docker_started_again_during_the_reload_names_the_limit(self):
        # Once Prometheus has answered that it is ready, a stop at the limit
        # ends the run with one of four other messages. Docker's restart
        # count has grown then, and each names the limit.
        for label, files, functions, message in AFTER_READY:
            with self.subTest(message=label):
                line = self.after_ready(files, functions, "0\n1", 67108864)
                self.assertEqual(line, "[monitoring-install][ERROR] " + message % {"pid": self.prometheus.pid}
                                 + AT_THE_LIMIT % 64)
                self.assertEqual(self.docker_calls("kill"), [])
                self.assertEqual(self.docker_calls("restart"), [])
    def test_these_messages_stay_as_they_are_without_a_restart_and_without_a_limit(self):
        # The same container that ran on has another trouble than its
        # memory limit, and one without a limit can't have been stopped at it.
        for label, files, functions, message in AFTER_READY:
            for restarts, memory in (("0", 67108864), ("4\n4", 67108864), ("0\n1", 0), ("0\n1", None)):
                with self.subTest(message=label, restarts=restarts, memory=memory):
                    line = self.after_ready(files, functions, restarts, memory)
                    self.assertEqual(line, "[monitoring-install][ERROR] " + message % {"pid": self.prometheus.pid})

    def test_a_configuration_that_prometheus_loaded_at_a_new_start_is_not_called_a_reload(self):
        # The kernel stops Prometheus after the SIGHUP, Docker starts it
        # again, and Prometheus loads its configuration at that start: its
        # load time is a new one, as after a reload. The install goes on,
        # and the line about the reload is a warning that says so. It names
        # the limit when the container has one.
        self.stub("runtimeinfo-after", runtimeinfo("2026-12-16T10:05:01Z", True))
        for memory, hint in ((67108864, AT_THE_LIMIT % 64), (4099932160, AT_THE_LIMIT % 3910), (0, ""), (None, "")):
            with self.subTest(memory=memory):
                self.forget("docker.log", "hup")
                self.stub("restarts", "0\n1")
                self.limit(memory)
                result = self.reload()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr,
                                 "[monitoring-install][WARN] Docker started Prometheus again during the reload: "
                                 "Prometheus loaded its configuration at that start, not with SIGHUP; see 'docker "
                                 "logs prometheus'" + hint + "\n")
                self.assertEqual(result.stdout,
                                 "[monitoring-install] Prometheus loaded the cluster_cost recording rules\n")
                self.assertEqual(self.docker_calls("kill"), [])
                self.assertEqual(self.docker_calls("restart"), [])

    def test_the_same_container_that_ran_on_reloaded_whatever_its_restart_count(self):
        # A count that an earlier stop left, and a count that Docker
        # doesn't give: the line stays the one of a reload.
        self.stub("runtimeinfo-after", runtimeinfo("2026-12-16T10:05:01Z", True))
        self.limit(67108864)
        for restarts in ("4\n4", "\n"):
            with self.subTest(restarts=restarts):
                self.forget("docker.log", "hup")
                write(os.path.join(self.dir, "restarts"), restarts)
                result = self.reload()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.stdout, "[monitoring-install] Prometheus reloaded its configuration (SIGHUP), "
                                                "without a restart\n"
                                                "[monitoring-install] Prometheus loaded the cluster_cost recording "
                                                "rules\n")

    def test_a_pid_of_another_process_gets_no_signal(self):
        # A PID that Docker reports but that isn't Prometheus's, for example
        # a stale one: no signal, and the install fails.
        other = self.start_process("other", PROMETHEUS.replace("prometheus-ready", "other-ready")
                                   .replace('"$STUB/hup"', '"$STUB/other-hup"'))
        self.stub("pid", str(other.pid))
        self.stub("runtimeinfo-after", runtimeinfo("2026-12-16T10:05:01Z", True))
        result = self.reload()
        self.assertEqual(result.returncode, 1)
        self.assertIn("[monitoring-install][ERROR] Could not find the process of the prometheus container "
                      "(pid '%d')" % other.pid, result.stderr)
        time.sleep(0.2)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "other-hup")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "hup")))
        self.assertEqual(self.docker_calls("exec"), [])
        self.assertIsNone(other.poll())


class ReloadPrometheusWithSighupIgnoredTest(ReloadPrometheusTest):
    """The same tests, started as under nohup."""

    def setUp(self):
        ignore_sighup(self)
        super().setUp()


class InstallChangedTest(unittest.TestCase):
    """install_changed <mode> <src> <dst> on temp files."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.src = os.path.join(self.dir, "src")
        self.dst = os.path.join(self.dir, "dst")
        write(self.src, "new\n")

    def install_changed(self, mode):
        return subprocess.run(
            ["bash", "-c", '. "$1/installer/common.sh" && install_changed "$2" "$3" "$4"', "_", q.REPO,
             mode, self.src, self.dst],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_installs_a_missing_or_different_file(self):
        for label, content, mode in (("missing", None, None), ("other content", "old\n", 0o755),
                                     ("other mode", "new\n", 0o644)):
            with self.subTest(dst=label):
                if os.path.exists(self.dst):
                    os.remove(self.dst)
                if content is not None:
                    write(self.dst, content)
                    os.chmod(self.dst, mode)
                result = self.install_changed("0755")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(q.read(self.dst), "new\n")
                self.assertEqual(stat.S_IMODE(os.stat(self.dst).st_mode), 0o755)

    def test_keeps_an_identical_file(self):
        write(self.dst, "new\n")
        os.chmod(self.dst, 0o755)
        os.utime(self.dst, (1000000000, 1000000000))
        before = os.stat(self.dst)
        result = self.install_changed("0755")
        self.assertEqual(result.returncode, 1, result.stderr)
        after = os.stat(self.dst)
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))


class StaticTest(unittest.TestCase):

    def test_no_docker_restart(self):
        for path in (COMMON_SH, INSTALL_SH):
            with self.subTest(path=os.path.relpath(path, q.REPO)):
                self.assertEqual([line for line in q.read(path).split("\n") if "docker restart" in line], [])

    def test_no_docker_kill(self):
        # docker kill, with any signal, makes Docker treat the container as
        # stopped by hand: restart: unless-stopped then no longer starts it.
        for path in (COMMON_SH, INSTALL_SH):
            with self.subTest(path=os.path.relpath(path, q.REPO)):
                self.assertEqual([line for line in q.read(path).split("\n")
                                  if re.search(r"docker\s+kill\b", line) and not line.lstrip().startswith("#")], [])

    def test_the_signal_is_sent_from_inside_the_container(self):
        # The only kill of the installer is the one that docker exec runs
        # in the prometheus container: no step signals a container's
        # process from the installer's own shell, whose confinement the
        # kernel can hold against it.
        signals = []
        files = sorted(glob.glob(os.path.join(q.REPO, "installer", "**", "*.sh"), recursive=True)) + [POST_INSTALL_SH]
        self.assertGreaterEqual(len(files), 11)
        for path in files:
            for line in q.read(path).split("\n"):
                if line.lstrip().startswith("#"):
                    continue
                # Without what is in double quotes: a message can name the
                # command.
                if re.search(r"(^|[\s;&|(])kill\s", re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)):
                    signals.append((os.path.relpath(path, q.REPO), line.strip()))
        self.assertEqual(signals, [(os.path.join("installer", "common.sh"),
                                    'docker exec "${c}" kill -s HUP "${PROMETHEUS_PID}" || return 1')])
        lines = [line.strip() for line in shell_function(q.read(COMMON_SH), "reload_prometheus_load_rules").split("\n")]
        self.assertEqual([line for line in lines if line.startswith("prometheus_sighup")], ["prometheus_sighup || rc=$?"])

    def test_the_pid_that_docker_reports_is_the_one_that_the_container_sees(self):
        # .State.Pid is the process's PID on the host. The kill that runs
        # in the container gets it, so the container must share the host's
        # PID namespace. Without pid: host, that number would name another
        # process there, or none.
        self.assertIn("    pid: host\n", service_block(q.read(os.path.join(q.REPO, "compose", "head.yml")), "prometheus"))

    def test_install_sh_reloads_prometheus_once(self):
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        self.assertEqual(lines.count("reload_prometheus_load_rules"), 1)
        self.assertNotIn("restart_prometheus_load_rules", q.read(INSTALL_SH) + q.read(COMMON_SH))

    def test_slurm_exporter_restarts_only_when_changed_or_inactive(self):
        lines = [line.strip() for line in shell_function(q.read(COMMON_SH), "install_slurm_exporter").split("\n")]
        installs = [i for i, line in enumerate(lines) if line.startswith("if install_changed ")]
        self.assertEqual(len(installs), 2)
        for i in installs:
            self.assertIn("changed=1", lines[i:i + 3])
        restarts = [i for i, line in enumerate(lines) if re.search(r"systemctl\s+restart\s+slurm_exporter", line)]
        self.assertEqual(len(restarts), 1)
        self.assertEqual(lines[restarts[0] - 1:restarts[0] + 1], [
            'if [[ "${changed}" == 1 ]] || ! systemctl is-active --quiet slurm_exporter; then',
            "systemctl restart slurm_exporter"])


if __name__ == "__main__":
    unittest.main()
