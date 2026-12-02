"""Score a review against the doc check: which of its findings the check would have caught, one log line a round.

  python gates/tools/doc_check.py score --verdict FILE --rev SHA --stage NAME --round N [--repo DIR]
      [--list FILE] [--log FILE] [--when "YYYY-MM-DD HH:MM:SS"] [--name REPO] [--checkout NAME]...
      runs the check on the commit the review read, with today's list, and matches each blocker
      and NIT of the verdict against its hits. A finding counts as caught when a hit sits inside a
      line range it cites, give or take one line, or when it names a capped page that has a hit
      and speaks of the page's size. A cite names a tree path, a tail of one, or a full path through
      the repo's own folder or a folder named by --checkout, the name alone, such as the reviewer's
      temporary checkout. Prints each finding and the round's log line, and appends the line to --log.
  python gates/tools/doc_check.py summary --log FILE
      rounds to pass per stage, the blockers and nits caught, and nits by class per repo.

The verdict is read in the verify phase's answer format: SHIP or FIX-NEEDED first, the numbered
list after THUMBS DOWN (or under a Blockers heading), and a "NIT <class>: <text>" line a nit, its
text running on over the lines it wraps onto until a blank line, a numbered item or the next part.
"""
import argparse
import collections
import datetime
import os
import re

from doc_kinds import Hit
from doc_tree import Tree

VERDICT = re.compile(r"^(SHIP|FIX-NEEDED|STOPPED)\b")
NIT = re.compile(r"^NIT ([\w-]+): (.*)$")
ITEM = re.compile(r"^\s*\d{1,3}\.\s+(.*)$")
NEW_PART = re.compile(r"^(?:NIT [\w-]+:|\*\*|#|thumbs (?:up|down)|not checked)", re.I)
SIZE = re.compile(r"\b(?:caps?|characters?|size|room|headroom|bytes)\b", re.I)
LINES = r"\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*"
CITE = re.compile(r"(?P<file>(?:[\w.-]+[\\/])*[\w.-]+\.(?:md|txt|py|cs|ps1|json|yml))(?::(?P<lines>%s))?"
                  r"|(?<![\w:]):(?P<more>%s)" % (LINES, LINES))
STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
Review = collections.namedtuple("Review", "verdict blockers nits")


def numbered(lines, start):
    """The numbered items after the first line start accepts, each joined with the lines it wraps onto."""
    at = next((i for i, line in enumerate(lines) if start(line)), None)
    items = []
    for line in lines[at + 1:] if at is not None else []:
        item = ITEM.match(line)
        if item:
            items.append(item.group(1).strip())
        elif items and line.strip() and not NEW_PART.match(line.strip()):
            items[-1] += " " + line.strip()
        elif items or line.strip():
            break
    return items


def nit_lines(lines):
    """Each NIT's class and text, the text running on until a blank line, a numbered item or a new part."""
    nits, running = [], False
    for line in lines:
        m = NIT.match(line.strip())
        if m:
            nits.append((m.group(1), m.group(2)))
            running = True
        elif running and line.strip() and not NEW_PART.match(line.strip()) and not ITEM.match(line):
            nits[-1] = (nits[-1][0], nits[-1][1] + " " + line.strip())
        else:
            running = False
    return nits


def parse(text):
    lines = text.splitlines()
    verdict = next((m.group(1) for line in lines for m in [VERDICT.match(line.strip())] if m), "?")
    blockers = numbered(lines, lambda line: line.strip().upper().startswith("THUMBS DOWN"))
    if not blockers:
        blockers = numbered(lines, lambda line: line.lstrip().startswith(("**", "#")) and "blockers" in line.lower())
    return Review(verdict, blockers, nit_lines(lines))


def cites(text):
    """Each file a finding names, less a leading ./, with the line range it cites or None, a bare :N taking the last file named."""
    found, last = [], None
    for m in CITE.finditer(text):
        if m.group("file"):
            last = re.sub(r"^(?:\./)+", "", m.group("file").replace("\\", "/"))
        spec = m.group("lines") or m.group("more")
        if m.group("file") and not spec:
            found.append((last, None, None))
        elif last and spec:
            for part in spec.split(","):
                a, _, b = part.partition("-")
                found.append((last, int(a), int(b or a)))
    return found


def resolve(name, paths, folders):
    """The tree files a cite names. A longer path counts only through a folder named as this repo, as copies and other repos share names."""
    if name in paths:
        return {name}
    tails = {p for p in paths if p.endswith("/" + name)}
    names = {f.lower() for f in folders}
    return tails or {p for p in paths if name.endswith("/" + p)
                     and name[:-len(p) - 1].rsplit("/", 1)[-1].lower() in names}


def caught_by(text, hits, kinds, paths, folders=()):
    """The rules whose hits fall on the lines a finding cites, or on a capped page whose size it speaks of."""
    rules = set()
    for name, first, last in cites(text):
        files = resolve(name, paths, folders)
        for hit in hits:
            if hit.path not in files:
                continue
            if kinds.get(hit.rule) == "cap":
                if SIZE.search(text):
                    rules.add(hit.rule)
            elif first is not None and first - 1 <= hit.line <= last + 1:
                rules.add(hit.rule)
    return sorted(rules)


def tally(counter):
    pairs = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join("%s %d" % kv for kv in pairs) or "none"


def log_line(when, repo, stage, number, review, sha, caught, source):
    classes = collections.Counter(c for c, _ in review.nits)
    rules = collections.Counter(r for group in caught["b"] + caught["n"] for r in group)
    return " | ".join([when, repo, stage, "round %d" % number, review.verdict, sha,
                       "blockers %d, caught %d" % (len(review.blockers), sum(1 for g in caught["b"] if g)),
                       "nits %d, caught %d" % (len(review.nits), sum(1 for g in caught["n"] if g)),
                       "nit classes: " + tally(classes), "caught by: " + tally(rules), "list " + source])


def counts(cell):
    return collections.Counter({k: int(v) for k, v in re.findall(r"([\w-]+) (\d+)", cell.split(": ", 1)[1])})


def summary(lines):
    stages, classes, rules, skipped = {}, collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter), 0
    for line in (line for line in lines if line.strip()):
        cells = line.rstrip("\n").split(" | ")
        if len(cells) != 11 or not STAMP.match(cells[0]):
            skipped += 1
            continue
        repo, stage, number = cells[1], cells[2], int(cells[3].split()[1])
        row = stages.setdefault((repo, stage), {"last": 0, "passed": None, "b": [0, 0], "n": [0, 0]})
        row["last"] = max(row["last"], number)
        if cells[4] == "SHIP" and row["passed"] is None:
            row["passed"] = number
        for key, cell in (("b", cells[6]), ("n", cells[7])):
            got = [int(x) for x in re.findall(r"\d+", cell)]
            row[key] = [row[key][0] + got[0], row[key][1] + got[1]]
        classes[repo] += counts(cells[8])
        rules[repo] += counts(cells[9])
    out = ["%s %s: %s; blockers %d, caught %d; nits %d, caught %d" % (
        repo, stage, ("passed on round %d" % row["passed"]) if row["passed"] else "not passed after round %d" % row["last"],
        row["b"][0], row["b"][1], row["n"][0], row["n"][1]) for (repo, stage), row in stages.items()]
    for repo in classes:
        out += ["%s nits by class: %s" % (repo, tally(classes[repo])), "%s caught by rule: %s" % (repo, tally(rules[repo]))]
    if skipped:
        out.append("%d line%s skipped, not in the log's shape" % (skipped, "" if skipped == 1 else "s"))
    return "\n".join(out)


def score(args, load, run):
    lst = load(args.repo, args.list)
    tree = Tree(args.repo, args.rev)
    hits = run(tree, lst)
    kinds = {r["id"]: r["kind"] for r in lst.get("rules", [])}
    with open(args.verdict, encoding="utf-8-sig") as handle:
        review = parse(handle.read())
    folder = os.path.basename(os.path.abspath(args.repo))
    folders = [folder] + args.checkout
    caught = {"b": [caught_by(t, hits, kinds, tree.paths, folders) for t in review.blockers],
              "n": [caught_by(t, hits, kinds, tree.paths, folders) for _, t in review.nits]}
    for i, (text, got) in enumerate(zip(review.blockers, caught["b"]), 1):
        print("blocker %d: %s | %s" % (i, "caught by " + ", ".join(got) if got else "missed", text[:100]))
    for i, ((cls, text), got) in enumerate(zip(review.nits, caught["n"]), 1):
        print("nit %d %s: %s | %s" % (i, cls, "caught by " + ", ".join(got) if got else "missed", text[:100]))
    when = args.when or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    name = args.name or folder
    line = log_line(when, name, args.stage, args.round, review, tree.tip[:8], caught, lst["source"])
    print(line)
    if args.log:
        with open(args.log, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return 0


def show_summary(args):
    with open(args.log, encoding="utf-8") as handle:
        print(summary(handle.readlines()))
    return 0


def folder_name(value):
    """A checkout's folder name, refused when no cite could spell it, so it never quietly matches nothing."""
    if not re.fullmatch(r"[\w.-]+", value):
        raise argparse.ArgumentTypeError("a folder's name, not a path, in letters, digits, dots, dashes and underscores: %s" % value)
    return value


def add_parsers(verbs, load, run):
    one = verbs.add_parser("score")
    for flag in ("--verdict", "--rev", "--stage"):
        one.add_argument(flag, required=True)
    one.add_argument("--round", type=int, required=True)
    for flag in ("--list", "--log", "--when", "--name"):
        one.add_argument(flag)
    one.add_argument("--repo", default=".")
    one.add_argument("--checkout", action="append", default=[], type=folder_name)
    one.set_defaults(go=lambda args: score(args, load, run))
    two = verbs.add_parser("summary")
    two.add_argument("--log", required=True)
    two.set_defaults(go=show_summary)
