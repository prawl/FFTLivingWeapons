"""Small throwaway git repos for the doc check's tests, each gone again when its test ends."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "tools")
sys.path.insert(0, TOOLS)

import doc_check  # noqa: E402
from doc_tree import Tree  # noqa: E402

GIT = ["git", "-c", "core.autocrlf=false", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
       "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]


def _unlock(func, path, _info):
    os.chmod(path, stat.S_IWRITE)
    func(path)


class Repo:
    """A git repo in the temp folder, gone again at close."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="modgates_doccheck_")
        self.git("init", "-q")
        self.write("rules.json", json.dumps({"ticketPrefix": "XX"}))

    def git(self, *args):
        done = subprocess.run(GIT + ["-C", self.root, *args], capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(done.stderr)
        return done.stdout.strip()

    def write(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def commit(self, message="c"):
        """Commits, amending until the short hash holds a digit and a letter, the only kind the check reads."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        sha = self.git("rev-parse", "HEAD")
        while not (re.search(r"\d", sha[:7]) and re.search(r"[a-f]", sha[:7])):
            message += "."
            self.git("commit", "-q", "--amend", "-m", message)
            sha = self.git("rev-parse", "HEAD")
        return sha

    def branch(self, name, path, text):
        """A commit on a new branch cut from main, then back to main."""
        self.git("checkout", "-q", "-b", name)
        self.write(path, text)
        sha = self.commit()
        self.git("checkout", "-q", "main")
        return sha

    def close(self):
        if sys.version_info >= (3, 12):
            shutil.rmtree(self.root, onexc=_unlock)
        else:
            shutil.rmtree(self.root, onerror=_unlock)


def rules_list(*rules, **extra):
    data = {"scope": ["docs/", "README.md"], "rules": list(rules)}
    data.update(extra)
    return data


class Case(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)

    def hits(self, data, rev=None):
        tree = Tree(self.repo.root, rev)
        return doc_check.run(tree, doc_check.check_list(data, "docs/doc_check.json"))

    def lines(self, data, rev=None):
        return ["%s:%d %s" % (h.path, h.line, h.rule) for h in self.hits(data, rev)]

    def run_cli(self, data, *extra, list_at="docs/doc_check.json"):
        """Runs the check as a gate would, with the list written into the repo unless data is None."""
        if data is not None:
            self.repo.write(list_at, json.dumps(data))
        cmd = [sys.executable, os.path.join(TOOLS, "doc_check.py"), "check", "--repo", self.repo.root, *extra]
        done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, done.stdout + done.stderr
