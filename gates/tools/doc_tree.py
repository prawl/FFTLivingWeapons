"""A repo's files, read from its working tree or from one commit, and the git questions the doc check asks.

Tree(root) reads the working tree and takes HEAD as the tip; Tree(root, rev) reads every file
from that commit, so a commit can be checked with no checkout. blocks() cuts a doc into its
paragraphs and list entries, joined across wrapped lines, so a sentence split over two lines
still reads as one.
"""
import bisect
import fnmatch
import os
import re
import subprocess

CLAUSE_END = re.compile(r"(?<=[.!?;])\s+")
BLOCK_START = re.compile(r"^\s{0,3}(?:[-*+]\s|\d+[.)]\s|#|\|)")


def git(root, *args, data=None):
    done = subprocess.run(["git", "-C", root, *args], input=data, capture_output=True)
    return done.returncode, done.stdout.decode("utf-8-sig", "replace")


def matches(path, patterns):
    """A pattern ending in a slash is a folder, one holding a wildcard is a glob, any other is a file."""
    for pattern in patterns:
        if pattern.endswith("/"):
            hit = path.startswith(pattern)
        elif any(c in pattern for c in "*?["):
            hit = fnmatch.fnmatchcase(path, pattern)
        else:
            hit = path == pattern
        if hit:
            return True
    return False


class Tree:
    def __init__(self, root, rev=None):
        self.root, self.rev = os.path.abspath(root), rev
        code, out = git(self.root, "rev-parse", "--verify", "--quiet", (rev or "HEAD") + "^{commit}")
        if code != 0:
            raise ValueError("no commit %s in %s" % (rev or "HEAD", self.root))
        self.tip = out.strip()
        if rev:
            _, out = git(self.root, "ls-tree", "-r", "--name-only", "-z", self.tip)
        else:
            _, out = git(self.root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        names = [p for p in out.split("\0") if p]
        if not rev:
            names = [p for p in names if os.path.isfile(os.path.join(self.root, p))]
        self.paths = sorted(set(names))
        self.files = set(self.paths)
        self.folders = {p.rsplit("/", k)[0] for p in self.paths for k in range(1, p.count("/") + 1)}
        self._texts, self._held, self._branches = {}, {}, None

    def has(self, path):
        return path in self.files or path in self.folders

    def text(self, path):
        """The file's text with every line end a plain newline, or None for a file the tree lacks."""
        if path not in self._texts:
            self._texts[path] = self._read(path) if path in self.files else None
        return self._texts[path]

    def _read(self, path):
        if self.rev:
            _, out = git(self.root, "show", "%s:%s" % (self.tip, path))
        else:
            with open(os.path.join(self.root, path), "rb") as handle:
                out = handle.read().decode("utf-8-sig", "replace")
        return out.replace("\r\n", "\n")

    def size(self, path):
        """Characters in a fresh Windows checkout, where every line end takes two."""
        text = self.text(path)
        return len(text) + text.count("\n")

    def commits(self, tokens):
        """Each token that names a commit, mapped to the commit's full hash."""
        tokens = sorted(set(tokens))
        if not tokens:
            return {}
        _, out = git(self.root, "cat-file", "--batch-check", data="".join(t + "^{commit}\n" for t in tokens).encode())
        found = {}
        for token, line in zip(tokens, out.splitlines()):
            parts = line.split()
            if len(parts) == 3 and parts[1] == "commit":
                found[token] = parts[0]
        return found

    def holds(self, sha):
        """True when the tip's history holds the commit."""
        if sha not in self._held:
            self._held[sha] = git(self.root, "merge-base", "--is-ancestor", sha, self.tip)[0] == 0
        return self._held[sha]

    def branches(self):
        """Every branch name, local or remote, with the commits its refs point at."""
        if self._branches is None:
            self._branches = {}
            _, out = git(self.root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes")
            for line in out.splitlines():
                ref, sha = line.split()
                name = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref.split("/", 3)[-1]
                if name != "HEAD":
                    self._branches.setdefault(name, []).append(sha)
        return self._branches


class Block:
    """One paragraph or list entry, its lines joined by single spaces."""

    def __init__(self):
        self.starts, self.numbers, self.text = [], [], ""

    def add(self, number, line):
        if self.text:
            self.text += " "
        self.starts.append(len(self.text))
        self.numbers.append(number)
        self.text += line.strip()

    def line_at(self, offset):
        return self.numbers[bisect.bisect_right(self.starts, offset) - 1]

    def clauses(self):
        """Each sentence or semicolon clause, with the offset it starts at."""
        start = 0
        for end in CLAUSE_END.finditer(self.text):
            yield start, self.text[start:end.start()]
            start = end.end()
        yield start, self.text[start:]


def blocks(text):
    found, current = [], None
    for number, raw in enumerate(text.split("\n"), 1):
        if not raw.strip():
            current = None
            continue
        if current is None or BLOCK_START.match(raw):
            current = Block()
            found.append(current)
        current.add(number, raw)
    return found
