"""The kinds of rule a doc check list may hold, each a function from its rule and the check's context to hits.

term   a pattern the repo has retired, matched line by line
path   a repo path a doc names that the tree lacks
id     a ledger id a doc names that neither docs/TODO.md nor docs/CHANGELOG.md holds
hash   a commit hash a doc names that the repo cannot resolve
cite   a path:line cite past the file's end or on one of its blank lines
cap    a capped page over its cap, or with less room left than its headroom
claim  a sentence calling work unpublished, off main or on a branch, when the tip already holds it
"""
import collections
import re

from doc_tree import blocks, matches

Hit = collections.namedtuple("Hit", "path line rule why")

HEX = re.compile(r"(?<![\w./\\-])([0-9a-f]{7,40})(?![\w-])")
LISTED = re.compile(r"(?:\b[0-9a-f]{7,40}\b[\s,]*(?:and\s+|or\s+)?)+$")
CITE_TAIL = re.compile(r":(\d+)(?:-(\d+))?")
BRANCH = re.compile(r"\bbranch(?:es)?\s+[`'\"]?(\w[\w./-]*\w)", re.I)
LEDGERS = ("docs/TODO.md", "docs/CHANGELOG.md")
PATTERN_NEXT = "*<{"
CLAIM = re.compile(
    r"never\s+(?:been\s+)?(?:on|pushed\s+to|published\s+to|merged\s+(?:in)?to)\s+(?:origin|main)"
    r"|\bnot\s+(?:yet\s+)?(?:on|in)\s+(?:main|origin|this\s+(?:line|branch)|the\s+main\s+line)\b"
    r"|\bnot\s+(?:yet\s+)?(?:pushed|published|merged)\b"
    r"|\b(?:unpublished|unpushed|unmerged)\b"
    r"|\blocal(?:ly)?\s+only\b|\bonly\s+locally\b|\bmain\s+checkout\s+only\b"
    r"|\b(?:stays?|kept|held|lives|sits)\s+on\s+(?:(?:this|its|the|a)\s+)?(?:side\s+)?branch\b"
    r"|\boff\s+main\b|\bon\s+(?:a\s+|the\s+)?(?:side\s+)?branch\b|\(branch\s", re.I)


class Context:
    def __init__(self, tree, docs, prefix):
        self.tree, self.docs, self.prefix = tree, docs, prefix
        tops = sorted({p.split("/")[0] for p in tree.paths if "/" in p}, key=len, reverse=True)
        names = "|".join(re.escape(t) for t in tops) or "(?!)"
        self.path_re = re.compile(r"(?<![\w./\\-])((?:%s)[\\/][\w./\\-]*\w)" % names)

    def docs_for(self, rule):
        files, skip = rule.get("files"), rule.get("skip", [])
        return [d for d in self.docs if (not files or matches(d, files)) and not matches(d, skip)]

    def lines(self, rule):
        for path in self.docs_for(rule):
            for number, line in enumerate(self.tree.text(path).split("\n"), 1):
                yield path, number, line

    def paths_in(self, line):
        """Each repo path the line names, slashes made forward, and where it ends; a name pattern is left out."""
        for m in self.path_re.finditer(line):
            after = line[m.end():m.end() + 2]
            after = after[1:] if after[:1] in "/\\" else after[:1]
            if not after or after not in PATTERN_NEXT:
                yield m.group(1).replace("\\", "/"), m.end()


def is_hash(token):
    """A short or full commit hash with a digit and a letter; eleven to thirty-nine hex digits are fingerprints."""
    return (7 <= len(token) <= 10 or len(token) == 40) and re.search(r"\d", token) and re.search(r"[a-f]", token)


def term(rule, ctx):
    pattern = re.compile(rule["pattern"])
    for path, number, line in ctx.lines(rule):
        m = pattern.search(line)
        if m:
            yield Hit(path, number, rule["id"], '"%s" %s' % (m.group(0).strip(), rule["why"]))


def path(rule, ctx):
    for doc, number, line in ctx.lines(rule):
        for target, _ in ctx.paths_in(line):
            if not ctx.tree.has(target):
                yield Hit(doc, number, rule["id"], "%s is not in the repo" % target)


def ledger_id(rule, ctx):
    prefix = rule.get("prefix") or ctx.prefix
    known = set()
    for name in LEDGERS:
        known |= set(re.findall(r"\[%s-(\d+)\]" % re.escape(prefix), ctx.tree.text(name) or ""))
    cited = re.compile(r"(?<![\w-])%s-(\d+)(?![\w-])" % re.escape(prefix))
    for doc, number, line in ctx.lines(rule):
        for n in cited.findall(line):
            if n not in known:
                yield Hit(doc, number, rule["id"], "%s-%s is in neither %s" % (prefix, n, " nor ".join(LEDGERS)))


def word_before(line, start):
    """The word before a hex token, read past any hex tokens listed with it, lower cased."""
    head = LISTED.sub("", line[:start])
    m = re.search(r"([A-Za-z0-9]+)\W*$", head)
    return m.group(1).lower() if m else ""


def commit_hash(rule, ctx):
    skip = {w.lower() for w in rule.get("notAfter", [])}
    seen = [(doc, number, m.group(1)) for doc, number, line in ctx.lines(rule) for m in HEX.finditer(line)
            if is_hash(m.group(1)) and word_before(line, m.start()) not in skip]
    found = ctx.tree.commits(t for _, _, t in seen)
    for doc, number, token in seen:
        if token not in found:
            yield Hit(doc, number, rule["id"], "%s names no commit in the repo" % token)


def cite(rule, ctx):
    for doc, number, line in ctx.lines(rule):
        for target, end in ctx.paths_in(line):
            m = CITE_TAIL.match(line, end)
            text = ctx.tree.text(target) if m else None
            if text is None or "\0" in text:
                continue
            rows = text.split("\n")[:-1] if text.endswith("\n") else text.split("\n")
            first, last = int(m.group(1)), int(m.group(2) or m.group(1))
            if not 1 <= first <= last <= len(rows):
                yield Hit(doc, number, rule["id"], "%s cites line %d, the file has %d" % (target, last, len(rows)))
            elif first == last and not rows[first - 1].strip():
                yield Hit(doc, number, rule["id"], "%s cites line %d, which is blank" % (target, first))


def cap(rule, ctx):
    name, limit, room = rule["file"], rule["max"], rule.get("headroom", 0)
    why = (" " + rule["why"]) if rule.get("why") else ""
    if name not in ctx.tree.files:
        yield Hit(name, 1, rule["id"], "the capped page is gone." + why)
        return
    size = ctx.tree.size(name)
    if size > limit:
        yield Hit(name, 1, rule["id"], "is %d characters, over its cap of %d.%s" % (size, limit, why))
    elif limit - size < room:
        yield Hit(name, 1, rule["id"], "is %d of %d characters, %d left; keep %d free.%s"
                  % (size, limit, limit - size, room, why))


def held(ctx, text, commits_only=False):
    """The subjects a sentence names that the tip already holds, or None when it names none.

    A commit or branch the sentence names is the work it speaks of, so a file counts only when the
    sentence names neither.
    """
    hashes = [t for t in HEX.findall(text) if is_hash(t)]
    known = ctx.tree.branches()
    names = [] if commits_only else [b for b in BRANCH.findall(text) if b in known or re.search(r"[-/_\d]", b)]
    files = [] if commits_only or hashes or names else [p for p, _ in ctx.paths_in(text)]
    if not (hashes or names or files):
        return None
    found = ctx.tree.commits(hashes)
    out = [t for t in hashes if t in found and ctx.tree.holds(found[t])]
    out += ["branch " + b for b in names if b in known and all(ctx.tree.holds(s) for s in known[b])]
    return out + [p for p in files if ctx.tree.has(p)]


def claim(rule, ctx):
    for doc in ctx.docs_for(rule):
        for block in blocks(ctx.tree.text(doc)):
            whole = None
            for offset, clause in block.clauses():
                m = CLAIM.search(clause)
                if not m:
                    continue
                subjects = held(ctx, clause)
                if subjects is None:
                    if whole is None:
                        whole = held(ctx, block.text, commits_only=True) or []
                    subjects = whole
                if subjects:
                    yield Hit(doc, block.line_at(offset + m.start()), rule["id"],
                              'says "%s" of %s, but the tip holds it' % (" ".join(m.group(0).split()), ", ".join(subjects)))


KINDS = {"term": term, "path": path, "id": ledger_id, "hash": commit_hash, "cite": cite, "cap": cap, "claim": claim}
