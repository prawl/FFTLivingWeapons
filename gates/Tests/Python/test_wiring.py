"""The rulebook around the doc check: the pipeline gate that runs it, and health.py counting Python tests."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import unittest
from unittest import mock

from git_fixture import TOOLS, Case, rules_list
import health  # noqa: E402
import manifest  # noqa: E402

GATES = os.path.join(os.path.dirname(TOOLS), "pipeline", "gates.ps1")
RULES = {"prod": "Prod/", "tests": "Tests/", "ticketPrefix": "XX", "projects": [], "testProjects": [],
         "pythonProd": ["tools/"]}


@unittest.skipUnless(shutil.which("powershell"), "the gate runs under Windows PowerShell")
class GateTests(Case):
    def gate(self):
        """Loads the gate functions against this repo, as a mod's pipeline does, and runs the doc check gate."""
        script = ("$GatesRepoRoot = '%s'; . '%s'; try { Invoke-DocCheckGate -FailVerb CHECK; 'GATE PASSED' }"
                  " catch { 'GATE REFUSED ' + $_.Exception.Message }" % (self.repo.root, GATES))
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True)
        return done.stdout + done.stderr

    def setUp(self):
        super().setUp()
        self.repo.write("rules.json", json.dumps(RULES))
        self.repo.write("docs/a.md", "ok\nstale\n")
        self.repo.commit()
        self.rule = {"id": "w", "kind": "term", "pattern": "stale", "why": "retired"}

    def test_warn_mode_prints_the_hits_and_the_gate_passes(self):
        self.repo.write("docs/doc_check.json", json.dumps(rules_list(self.rule, mode="warn")))
        out = self.gate()
        self.assertIn("docs/a.md:2: w:", out)
        self.assertIn("GATE PASSED", out)

    def test_block_mode_refuses_on_a_hit_and_names_the_next_ledger_row(self):
        self.repo.write("docs/doc_check.json", json.dumps(rules_list(self.rule)))
        out = self.gate()
        self.assertIn("docs/a.md:2: w:", out)
        self.assertIn("GATE REFUSED REFUSING TO CHECK: the doc check found", out)
        self.assertIn("[XX-1]", out)

    def test_a_repo_with_no_list_is_skipped_and_the_gate_passes(self):
        out = self.gate()
        self.assertIn("Doc check: no list at", out)
        self.assertIn("GATE PASSED", out)


class HealthTests(Case):
    def test_python_under_the_tests_folder_counts_as_tests_in_both_readers_and_other_files_do_not(self):
        self.repo.write("rules.json", json.dumps(RULES))
        for path in ("Prod/A.cs", "Tests/test_a.py", "Tests/T.cs", "Tests/notes.txt", "tools/a.py", "other/b.py"):
            self.repo.write(path, "x = 1\n")
        self.repo.commit()
        health.configure(self.repo.root)
        for files in (health.worktree_files(), health.read_tree("HEAD")):
            self.assertEqual(sorted(files), ["Prod/A.cs", "Tests/T.cs", "Tests/test_a.py", "tools/a.py"])
            self.assertEqual(health.snapshot(files)["test_files"], 2)

    @unittest.skipUnless(os.name == "nt", "only Windows paths carry a drive")
    def test_the_tool_on_another_drive_than_the_repo_names_itself_by_its_full_path(self):
        self.repo.write("rules.json", json.dumps(RULES))
        elsewhere = ("Y:" if self.repo.root[:1].upper() == "Z" else "Z:") + r"\gates\tools\health.py"
        with mock.patch.object(health, "__file__", elsewhere):
            health.configure(self.repo.root)
        self.assertEqual(health.SCRIPT, elsewhere)
        health.configure(self.repo.root)
        self.assertEqual(health.SCRIPT, os.path.abspath(health.__file__))


class ManifestTests(Case):
    def test_a_python_cache_in_a_checkout_is_not_drift_even_with_no_ignore_rule(self):
        self.repo.write("tools/a.py", "x = 1\n")
        self.repo.commit()
        empty = os.path.join(self.repo.root, ".git", "no_ignore")
        open(empty, "w").close()
        no_ignore = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile", "GIT_CONFIG_VALUE_0": empty}
        out = io.StringIO()
        with mock.patch.dict(os.environ, no_ignore), contextlib.redirect_stdout(out):
            manifest.write(self.repo.root)
            self.repo.write("tools/__pycache__/a.cpython-315.pyc", "cache")
            self.assertEqual(manifest.verify(self.repo.root), 0, out.getvalue())
            self.repo.write("tools/b.py", "y = 2\n")
            self.assertEqual(manifest.verify(self.repo.root), 1)
        self.assertIn("unlisted: tools/b.py", out.getvalue())
        self.assertNotIn("__pycache__", out.getvalue())


if __name__ == "__main__":
    unittest.main()
