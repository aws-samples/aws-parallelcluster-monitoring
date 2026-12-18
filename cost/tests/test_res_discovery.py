"""Amazon RES discovery through installer re-runs and upgrades (README.md,
"Monitoring Amazon RES desktops").

prometheus.yml holds the res_instances scrape job only when the installer
adds it for a RES environment name. Up to v3.4.3 that name came only from
RES_ENVIRONMENT_NAME. A run that starts from a fresh prometheus.yml, which a
post-install.sh re-run and so every upgrade does, and every run on AWS PCS,
removed the job without a message unless the variable was passed again.

The installer now saves the name in
/etc/aws-parallelcluster-monitoring/res.env and reads it back
(res_environment_name in installer/common.sh). post-install.sh saves the
name of the job that an earlier release left in prometheus.yml, before the
download replaces that file (remember_res_environment), so the first upgrade
keeps the job too. These tests run both functions with bash on temporary
files.
"""
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

from . import test_queries as q
from .test_units import shell_function

COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
POST_INSTALL = os.path.join(q.REPO, "post-install.sh")
CONFIG = os.path.join(q.PROMETHEUS, "prometheus.yml")
PCS_CONFIG = os.path.join(q.PROMETHEUS, "prometheus-pcs.yml")
SAVED = "RES_ENVIRONMENT_NAME=%s\n"
NOT_SAVED = "[monitoring-install][WARN] RES_ENVIRONMENT_NAME has characters other than"
IGNORED = "[monitoring-install][WARN] Ignoring %s: no valid RES_ENVIRONMENT_NAME line\n"

# The start of the res_instances job as v2.10, the first release with RES
# discovery, appended it to prometheus.yml: without the marker lines of
# later releases. The two lines that hold the name have the same form in
# every release since.
V210_JOB = """  - job_name: 'res_instances'
    scrape_interval: 5s
    ec2_sd_configs:
      # node_exporter on every RES VDI.
      - port: 9100
        region: us-east-1
        refresh_interval: 10s
        filters:
          - name: instance-state-name
            values: [running]
          - name: tag:res:EnvironmentName
            values: ['%(name)s']
      - port: 9400
        region: us-east-1
        refresh_interval: 10s
        filters:
          - name: instance-state-name
            values: [running]
          - name: tag:res:EnvironmentName
            values: ['%(name)s']
    relabel_configs:
      - target_label: instance_name
        replacement: RES
"""
VALID_NAMES = ("res-demo", "RES Env 1", "a+b=c.d_e:f/g@h-i", "r" * 256)
# Characters that would break the installer's sed or the YAML string, a
# leading character that isn't a letter or a digit, and a name that is too
# long.
OTHER_NAMES = ("x|y", "x&y", "x\\y", "it's", "-n", " res", "r" * 257)


def run_bash(script, *args, **env):
    """Run a bash script with RES_ENVIRONMENT_NAME unset unless env sets it."""
    environment = {k: v for k, v in os.environ.items() if k != "RES_ENVIRONMENT_NAME"}
    environment.update(env)
    return subprocess.run(["bash", "-c", script, "_"] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, env=environment)


def res_environment_name(etc_dir, **env):
    """installer/common.sh's res_environment_name, with its directory in etc_dir."""
    return run_bash('. "$1/installer/common.sh" && MONITORING_ETC_DIR="$2" && res_environment_name',
                    q.REPO, etc_dir, **env)


def remember_res_environment(config, env_file, **env):
    """post-install.sh's remember_res_environment, under the script's own shell options."""
    body = shell_function(q.read(POST_INSTALL), "remember_res_environment")
    return run_bash('set -euo pipefail\nremember_res_environment() {\n%s}\nremember_res_environment "$1" "$2"\n'
                    % body, config, env_file, **env)


def add_res_scrape_job(config, name):
    """installer/common.sh's add_res_scrape_job on config, as install.sh runs it."""
    return run_bash('. "$1/installer/common.sh" && add_res_scrape_job "$2" "$1/prometheus/prometheus-res.yml" "$3"',
                    q.REPO, config, name)


def environment_names(text):
    """The RES environment names of the res_instances job in a prometheus.yml."""
    job = q.jobs(text).get("res_instances", "")
    return re.findall(r"^ *- name: tag:res:EnvironmentName\n *values: \['(.*)'\]$", job, re.M)


class TempDirTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.etc = os.path.join(self.dir, "etc")
        self.env_file = os.path.join(self.etc, "res.env")
        self.config = os.path.join(self.dir, "prometheus.yml")

    def write(self, path, text):
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write(text)
        return path


class ResEnvironmentNameTest(TempDirTest):
    """res_environment_name: the variable, else the saved name, else nothing."""

    def test_the_variable_is_printed_and_saved(self):
        for name in VALID_NAMES:
            with self.subTest(name=name[:20]):
                result = res_environment_name(self.etc, RES_ENVIRONMENT_NAME=name)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, name + "\n", ""))
                self.assertEqual(q.read(self.env_file), SAVED % name)
                self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
                self.assertEqual(os.listdir(self.etc), ["res.env"])

    def test_later_runs_read_the_saved_name(self):
        for name in VALID_NAMES:
            with self.subTest(name=name[:20]):
                self.write(self.env_file, SAVED % name)
                result = res_environment_name(self.etc)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, name + "\n", ""))
                self.assertEqual(q.read(self.env_file), SAVED % name)

    def test_without_a_name_nothing_is_printed(self):
        result = res_environment_name(self.etc)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse(os.path.exists(self.etc))
        # An empty variable counts as unset.
        result = res_environment_name(self.etc, RES_ENVIRONMENT_NAME="")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_a_run_with_another_name_replaces_the_saved_one(self):
        self.assertEqual(res_environment_name(self.etc, RES_ENVIRONMENT_NAME="res-one").stdout, "res-one\n")
        self.assertEqual(res_environment_name(self.etc, RES_ENVIRONMENT_NAME="res-two").stdout, "res-two\n")
        self.assertEqual(q.read(self.env_file), SAVED % "res-two")
        self.assertEqual(res_environment_name(self.etc).stdout, "res-two\n")

    def test_a_name_outside_the_pattern_is_used_for_this_run_only(self):
        for name in OTHER_NAMES:
            with self.subTest(name=name[:20]):
                self.write(self.env_file, SAVED % "res-earlier")
                result = res_environment_name(self.etc, RES_ENVIRONMENT_NAME=name)
                self.assertEqual((result.returncode, result.stdout), (0, name + "\n"))
                self.assertTrue(result.stderr.startswith(NOT_SAVED), result.stderr)
                self.assertNotIn(name, result.stderr)
                # The earlier name is gone too: it must not come back at
                # the next run.
                self.assertFalse(os.path.exists(self.env_file))
                self.assertEqual(res_environment_name(self.etc).stdout, "")

    def test_a_file_without_a_valid_line_is_ignored(self):
        for text in ("", "RES_ENVIRONMENT_NAME=\n", "OTHER=res-demo\n", " RES_ENVIRONMENT_NAME=res-demo\n",
                     "RES_ENVIRONMENT_NAME=x|y\n", "RES_ENVIRONMENT_NAME=res-demo\nRES_ENVIRONMENT_NAME=x&y\n"):
            with self.subTest(text=text):
                self.write(self.env_file, text)
                result = res_environment_name(self.etc)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, "", IGNORED % self.env_file))
                self.assertEqual(q.read(self.env_file), text)

    def test_a_name_that_cannot_be_saved_is_still_used(self):
        # The directory's path is taken by a file.
        self.write(self.etc, "")
        result = res_environment_name(self.etc, RES_ENVIRONMENT_NAME="res-demo")
        self.assertEqual((result.returncode, result.stdout), (0, "res-demo\n"))
        self.assertIn("[monitoring-install][WARN] Could not save the RES environment name to %s" % self.env_file,
                      result.stderr)


class RememberResEnvironmentTest(TempDirTest):
    """remember_res_environment: the name of the job that an earlier release
    left in prometheus.yml is saved where res_environment_name reads it."""

    def config_with_job(self, form, name):
        """A prometheus.yml with the res_instances job for name."""
        if form == "v2.10":
            return self.write(self.config, q.read(CONFIG) + V210_JOB % {"name": name})
        self.write(self.config, q.read(PCS_CONFIG if form == "AWS PCS" else CONFIG))
        result = add_res_scrape_job(self.config, name)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.config

    def test_the_first_upgrade_keeps_the_job(self):
        for form in ("v2.10", "ParallelCluster", "AWS PCS"):
            for name in VALID_NAMES:
                with self.subTest(form=form, name=name[:20]):
                    if os.path.exists(self.env_file):
                        os.remove(self.env_file)
                    config = self.config_with_job(form, name)
                    self.assertEqual(environment_names(q.read(config)), [name, name])
                    result = remember_res_environment(config, self.env_file)
                    self.assertEqual((result.returncode, result.stderr), (0, ""))
                    self.assertEqual(result.stdout, "RES discovery is on for the environment %s: saved to %s, "
                                     "so this run and later ones keep it\n" % (name, self.env_file))
                    self.assertEqual(q.read(self.env_file), SAVED % name)
                    self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
                    self.assertEqual(os.listdir(self.etc), ["res.env"])
                    # The download replaces prometheus.yml with the template,
                    # and the installer adds the job again from the saved name.
                    self.write(self.config, q.read(CONFIG))
                    self.assertEqual(environment_names(q.read(self.config)), [])
                    saved = res_environment_name(self.etc)
                    self.assertEqual((saved.returncode, saved.stdout, saved.stderr), (0, name + "\n", ""))
                    self.assertEqual(add_res_scrape_job(self.config, saved.stdout[:-1]).returncode, 0)
                    self.assertEqual(environment_names(q.read(self.config)), [name, name])

    def test_it_does_nothing_without_a_job_to_save(self):
        with_job = self.config_with_job("ParallelCluster", "res-demo")
        template = self.write(os.path.join(self.dir, "template.yml"), q.read(CONFIG))
        missing = os.path.join(self.dir, "missing.yml")
        for label, config, env in (("RES_ENVIRONMENT_NAME is set", with_job, {"RES_ENVIRONMENT_NAME": "res-new"}),
                                   ("prometheus.yml has no res_instances job", template, {}),
                                   ("no prometheus.yml", missing, {})):
            with self.subTest(case=label):
                result = remember_res_environment(config, self.env_file, **env)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertFalse(os.path.exists(self.etc))

    def test_a_saved_name_is_kept(self):
        config = self.config_with_job("ParallelCluster", "res-demo")
        for text in (SAVED % "res-other", ""):
            with self.subTest(saved=text):
                self.write(self.env_file, text)
                result = remember_res_environment(config, self.env_file)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertEqual(q.read(self.env_file), text)

    def test_a_name_outside_the_pattern_is_not_carried_over(self):
        for name in OTHER_NAMES:
            with self.subTest(name=name[:20]):
                config = self.write(self.config, q.read(CONFIG) + V210_JOB % {"name": name})
                result = remember_res_environment(config, self.env_file)
                self.assertEqual((result.returncode, result.stdout), (0, ""))
                self.assertEqual(result.stderr, "WARN: %s has a res_instances job, but its environment name can't "
                                 "be carried over. Run the installer again with RES_ENVIRONMENT_NAME=<name> to "
                                 "keep RES discovery\n" % config)
                self.assertFalse(os.path.exists(self.etc))

    def test_it_never_fails_the_install(self):
        # The directory's path is taken by a file, so the name can't be saved.
        config = self.config_with_job("ParallelCluster", "res-demo")
        self.write(self.etc, "")
        result = remember_res_environment(config, self.env_file)
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertIn("WARN: could not save the RES environment name res-demo to %s. Run the installer again "
                      "with RES_ENVIRONMENT_NAME=res-demo to keep RES discovery\n" % self.env_file, result.stderr)


class WiringTest(unittest.TestCase):
    """How install.sh and post-install.sh call the two functions."""

    def test_install_sh_adds_the_job_for_the_name_of_res_environment_name(self):
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        code = [line for line in lines if not line.startswith("#")]
        i = code.index('res_env_name="$(res_environment_name)"')
        self.assertEqual(code[i + 1:i + 6], [
            'if [[ -n "${res_env_name}" && -f "${MONITORING_HOME}/prometheus/prometheus-res.yml" ]]; then',
            'log "RES discovery enabled for environment: ${res_env_name}"',
            'add_res_scrape_job "${MONITORING_HOME}/prometheus/prometheus.yml" \\',
            '"${MONITORING_HOME}/prometheus/prometheus-res.yml" "${res_env_name}"',
            'fi'])
        self.assertEqual([line for line in code if "add_res_scrape_job" in line], [code[i + 3]])
        # The variable is read only through res_environment_name.
        self.assertEqual([line for line in code if "RES_ENVIRONMENT_NAME" in line], [])

    def test_post_install_saves_the_name_before_the_download(self):
        etc_dir = re.search(r"^MONITORING_ETC_DIR=(\S+)$", q.read(COMMON_SH), re.M).group(1)
        lines = [line.strip() for line in q.read(POST_INSTALL).split("\n")]
        call = 'remember_res_environment "${MONITORING_HOME}/prometheus/prometheus.yml" %s/res.env' % etc_dir
        self.assertEqual([line for line in lines if line.startswith("remember_res_environment ")], [call])
        # After MONITORING_HOME is set, and before the download and the
        # tar that replaces prometheus.yml.
        self.assertLess(lines.index('MONITORING_HOME="/opt/${MONITORING_DIR_NAME}"'), lines.index(call))
        self.assertLess(lines.index(call), lines.index("fetch_tarball"))
        self.assertLess(lines.index("fetch_tarball"),
                        lines.index('tar xzf "${TARBALL}" -C "${MONITORING_HOME}" --strip-components 1'))

    def test_both_scripts_accept_the_same_names(self):
        common = re.findall(r"^readonly RES_ENVIRONMENT_NAME_RE='([^']+)'$", q.read(COMMON_SH), re.M)
        post = re.findall(r"^    local re='([^']+)'$",
                          shell_function(q.read(POST_INSTALL), "remember_res_environment"), re.M)
        self.assertEqual(len(common), 1)
        self.assertEqual(post, common)


if __name__ == "__main__":
    unittest.main()
