#!/usr/bin/env python
"""Flag the doc lines a repo's own list says it does not want, so a review never spends a round on them.

  python gates/tools/doc_check.py check [--repo DIR] [--list FILE] [--rev REV] [--mode block|warn]
      prints path:line: rule: why for every hit, then one summary line. It only reports and never
      edits a file. Exit 1 on a hit in block mode; 0 when clean, and in warn mode even with hits;
      2 when the list is broken or the repo cannot be read. The list names its mode, and --mode
      overrides it. Without --rev the working tree is read and HEAD is the tip; with it, every file
      comes from that commit and no checkout is needed. The list defaults to rules.json's docCheck
      key, else docs/doc_check.json.
  python gates/tools/doc_check.py score ... and summary ...
      score a review against the check and read the metrics log; doc_score.py says how.

The rule kinds live in doc_kinds.py.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doc_score
from doc_kinds import KINDS, Hit, Context
from doc_tree import Tree, matches

TOP = {"mode", "scope", "suffixes", "skip", "rules", "allow", "candidates", "judgment", "note"}
COMMON = {"id", "kind", "why", "files", "skip", "seen", "note"}
EXTRA = {"term": {"pattern"}, "cap": {"file", "max", "headroom"}, "id": {"prefix"}, "hash": {"notAfter"}}
NEEDS = {"term": {"pattern", "why"}, "cap": {"file", "max"}}
ALLOW = {"rule", "file", "text", "why"}
MODES = ("block", "warn")
LISTS = {"scope", "suffixes", "skip", "files", "notAfter", "seen"}
NUMBERS = {"max", "headroom"}


class ListError(Exception):
    pass


def shape_fault(key, value):
    """What one list value should have been, or None when its type is right."""
    if key in LISTS:
        return None if isinstance(value, list) and all(isinstance(v, str) for v in value) else "a list of strings"
    if key in NUMBERS:
        return None if isinstance(value, int) and not isinstance(value, bool) else "a whole number"
    return None if isinstance(value, str) else "a string"


def check_list(data, source):
    """The list with every rule checked, or ListError naming the first fault."""
    def fault(text):
        return ListError("doc check list %s: %s" % (source, text))

    def typed(where, key, value):
        need = shape_fault(key, value)
        if need:
            raise fault("%s %s must be %s, not %r" % (where, key, need, value))
    if not isinstance(data, dict) or set(data) - TOP:
        raise fault("unknown top level keys %s" % sorted(set(data) - TOP if isinstance(data, dict) else ["(not an object)"]))
    for key in ("rules", "allow", "candidates", "judgment"):
        if not isinstance(data.get(key, []), list):
            raise fault("%s must be a list, not %r" % (key, data[key]))
    for key in ("scope", "suffixes", "skip", "note", "mode"):
        if key in data:
            typed("the list's", key, data[key])
    if not data.get("scope"):
        raise fault("scope must name at least one folder or file")
    if data.get("mode", "block") not in MODES:
        raise fault("mode must be block or warn, not %r" % data.get("mode"))
    seen = set()
    for rule in data.get("rules", []):
        if not isinstance(rule, dict):
            raise fault("each rule must be an object, not %r" % rule)
        for key, value in rule.items():
            typed("rule %s" % rule.get("id"), key, value)
        kind, name = rule.get("kind"), rule.get("id")
        if kind not in KINDS or not name:
            raise fault("rule %r needs an id and a kind from %s" % (name, sorted(KINDS)))
        if name in seen:
            raise fault("two rules share the id %s" % name)
        seen.add(name)
        if set(rule) - COMMON - EXTRA.get(kind, set()) or NEEDS.get(kind, set()) - set(rule):
            raise fault("rule %s has keys %s; a %s rule takes %s and needs %s" % (
                name, sorted(rule), kind, sorted(COMMON | EXTRA.get(kind, set())), sorted(NEEDS.get(kind, set()))))
        try:
            re.compile(rule.get("pattern", ""))
        except re.error as exc:
            raise fault("rule %s has a pattern that does not compile, %s" % (name, exc))
    for entry in data.get("allow", []):
        if (not isinstance(entry, dict) or set(entry) != ALLOW
                or not all(isinstance(v, str) for v in entry.values()) or entry["rule"] not in seen):
            raise fault("an allow entry takes %s and names a rule of this list, not %r" % (sorted(ALLOW), entry))
    out = dict(data, source=source)
    out.setdefault("mode", "block")
    return out


def scope_files(tree, lst):
    suffixes = tuple(lst.get("suffixes", [".md"]))
    return [p for p in tree.paths if p.endswith(suffixes) and matches(p, lst.get("scope", []))
            and not matches(p, lst.get("skip", []))]


def prefix_of(tree):
    try:
        return json.loads(tree.text("rules.json") or "{}").get("ticketPrefix")
    except ValueError:
        return None


def run(tree, lst):
    """Every hit the list's rules find, less the ones an allow entry quiets, plus each entry that quiets nothing."""
    ctx = Context(tree, scope_files(tree, lst), prefix_of(tree))
    if any(r["kind"] == "id" for r in lst.get("rules", [])) and not ctx.prefix:
        if not all(r.get("prefix") for r in lst["rules"] if r["kind"] == "id"):
            raise ListError("doc check list %s: an id rule needs rules.json's ticketPrefix or its own prefix" % lst["source"])
    found = [h for r in lst.get("rules", []) for h in KINDS[r["kind"]](r, ctx)]
    allow, used, kept = lst.get("allow", []), set(), []
    for hit in found:
        line = (tree.text(hit.path) or "").split("\n")[hit.line - 1] if hit.path in tree.files else ""
        quiet = [i for i, a in enumerate(allow)
                 if a["rule"] == hit.rule and a["file"] == hit.path and a["text"] in line + " " + hit.why]
        used.update(quiet)
        if not quiet:
            kept.append(hit)
    for i, entry in enumerate(allow):
        if i not in used:
            kept.append(Hit(lst["source"], 1, "allow-unused", 'the allow entry for %s in %s, "%s", quiets nothing; remove it'
                            % (entry["rule"], entry["file"], entry["text"])))
    return sorted(set(kept))


def list_path(repo, given):
    if given:
        return given
    try:
        with open(os.path.join(repo, "rules.json"), encoding="utf-8-sig") as handle:
            key = json.load(handle).get("docCheck")
    except (OSError, ValueError):
        key = None
    return os.path.join(repo, key or "docs/doc_check.json")


def shown(repo, path):
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(repo))
    except ValueError:
        return path
    return path if rel.startswith("..") else rel.replace("\\", "/")


def load(repo, given):
    path = list_path(repo, given)
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ListError("doc check list %s cannot be read: %s" % (path, exc))
    return check_list(data, shown(repo, path))


def check(args):
    lst = load(args.repo, args.list)
    hits = run(Tree(args.repo, args.rev), lst)
    mode = args.mode or lst["mode"]
    for hit in hits:
        print("%s:%d: %s: %s" % hit)
    files = len({h.path for h in hits})
    print("[doc check] %d hit%s in %d file%s, list %s, mode %s%s" % (
        len(hits), "" if len(hits) == 1 else "s", files, "" if files == 1 else "s", lst["source"], mode,
        ", warn only so the exit is 0" if mode == "warn" and hits else ""))
    return 1 if hits and mode == "block" else 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="doc_check.py")
    verbs = parser.add_subparsers(dest="verb", required=True)
    one = verbs.add_parser("check")
    one.add_argument("--repo", default=".")
    one.add_argument("--list")
    one.add_argument("--rev")
    one.add_argument("--mode", choices=MODES)
    doc_score.add_parsers(verbs, load, run)
    args = parser.parse_args(argv)
    try:
        return check(args) if args.verb == "check" else args.go(args)
    except (ListError, ValueError) as exc:
        print(exc)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
