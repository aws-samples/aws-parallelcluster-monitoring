"""A sandbox for the tests that run the node-side shell scripts as they are
(a helper, not a test file).

post-install.sh, the installer and the scripts in custom-metrics/ run as
root and name absolute paths: /etc, /opt, /var, /run. Sandbox.relocate()
copies a script to a temp directory and moves the paths that a test names
under a root in that directory. It changes nothing else, and checks that:
taking the root out of the copy must give back the original. Stub commands
come first on PATH and record how they were called. So a test runs the code
that a node runs, as an ordinary user, without Docker and without touching
the machine it runs on.
"""
import os
import re
import shutil
import stat
import subprocess
import tempfile

from . import test_queries as q

# What the installer reads from its environment. A test sets what it needs;
# nothing comes from the environment of whoever runs the tests: the proxy
# variables are among them, on a workstation that has a proxy.
INSTALLER_INPUTS = ("PROMETHEUS_RETENTION_SIZE", "PROMETHEUS_MEMORY_LIMIT", "PCS_CLUSTER_ID",
                    "PCS_COMPUTE_NODE_GROUP_ID", "MONITORING_ROLE",
                    "MONITORING_OFFLINE", "MONITORING_NODE_TYPE_FILE", "MONITORING_COMPONENT_FILE",
                    "RES_ENVIRONMENT_NAME", "DCGM_EXPORTER_IMAGE", "MONITORING_GPU_PROFILING", "DCGM_COUNTERS_FILE",
                    "MONITORING_IMDS_ROOT_ONLY", "PUSHGATEWAY", "COMPOSE_PROFILES",
                    "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy",
                    "MONITORING_PROXY_SOURCE")

# Appends "<name> <arguments>" to $STUB/<name>.log, and exits 0.
RECORDER = '#!/bin/bash\necho "${0##*/} $*" >> "${STUB}/${0##*/}.log"\n'

# A path where it stands on its own: not inside a longer path or after an
# expansion, such as "${MONITORING_HOME}/opt", and not the start of a longer
# name, such as /etc/parallelcluster-x for /etc/parallelcluster.
ON_ITS_OWN = r"(?<![\w/.$}-])%s(?![\w-])"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Sandbox:
    """A temp directory, removed when the test ends, with:
      root/   stands for /: path("/etc/x") is root/etc/x
      bin/    stub commands, first on PATH
      state/  what the stubs read and record; the scripts see it as $STUB
      tree/   the relocated copies of repo files, in the repo's layout
    root/tmp is the scripts' TMPDIR."""

    def __init__(self, test):
        self.dir = tempfile.mkdtemp()
        test.addCleanup(self.remove)
        self.root = os.path.join(self.dir, "root")
        self.bin = os.path.join(self.dir, "bin")
        self.state = os.path.join(self.dir, "state")
        self.tree = os.path.join(self.dir, "tree")
        self.tmp = os.path.join(self.root, "tmp")
        for d in (self.bin, self.state, self.tree, self.tmp):
            os.makedirs(d)

    def remove(self):
        # A test may have taken the write permission from a directory.
        for folder, _, _ in os.walk(self.dir):
            os.chmod(folder, 0o700)
        shutil.rmtree(self.dir)

    def path(self, absolute):
        """Where the scripts' absolute path is in the sandbox."""
        if not absolute.startswith("/"):
            raise AssertionError("not an absolute path: %s" % absolute)
        return os.path.join(self.root, absolute.lstrip("/"))

    def write(self, path, text, mode=0o644):
        """Write a file, with its parent directories."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, mode)
        return path

    def stub(self, name, text):
        """An executable in bin/."""
        return self.write(os.path.join(self.bin, name), text, 0o755)

    def record(self, *names):
        """Stubs that record their calls and exit 0."""
        for name in names:
            self.stub(name, RECORDER)

    def calls(self, name):
        """The calls that a stub recorded in state/<name>.log, one per line."""
        path = os.path.join(self.state, name + ".log")
        return read(path).split("\n")[:-1] if os.path.exists(path) else []

    def relocate(self, files, roots):
        """Copy the repo files (paths from the repository root) to tree/, and
        move every absolute path that starts with one of roots under root/,
        in code and in comments alike."""
        moved = dict.fromkeys(roots, 0)
        for rel in files:
            original = read(os.path.join(q.REPO, rel))
            copy = original
            for root in roots:
                copy, n = re.subn(ON_ITS_OWN % re.escape(root), lambda m: self.root + m.group(0), copy)
                moved[root] += n
            if copy.replace(self.root, "") != original:
                raise AssertionError("the relocated copy of %s differs from it in more than the paths" % rel)
            source = os.path.join(q.REPO, rel)
            self.write(os.path.join(self.tree, rel), copy, stat.S_IMODE(os.stat(source).st_mode))
        missing = [root for root in roots if not moved[root]]
        if missing:
            raise AssertionError("no file of %s names %s" % (", ".join(files), ", ".join(missing)))

    def run(self, argv, env=None, input=None, timeout=60):
        """Run a command with the stubs first on PATH. env adds to the
        caller's environment, without the installer's own inputs."""
        environ = {k: v for k, v in os.environ.items() if k not in INSTALLER_INPUTS}
        environ.update(PATH=self.bin + os.pathsep + environ["PATH"], STUB=self.state, TMPDIR=self.tmp)
        environ.update(env or {})
        # Without input, stdin is empty: a script that reads it must not wait
        # for the terminal of whoever runs the tests.
        return subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                              env=environ, input=input, stdin=subprocess.DEVNULL if input is None else None,
                              timeout=timeout)
