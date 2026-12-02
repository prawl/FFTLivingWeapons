"""The doc check, run on small throwaway git repos built in each test.

Run from the repo root: python -m unittest discover -s Tests/Python
"""
import json
import os
import unittest

from git_fixture import Case, doc_check, rules_list


class ScopeTests(Case):
    def test_scope_reads_listed_folders_and_files_with_the_suffixes_and_drops_skipped_ones(self):
        for path in ("docs/a.md", "docs/b.txt", "docs/old/c.md", "docs/research/x_plan_2026-11-18.txt",
                     "README.md", "tools/d.md"):
            self.repo.write(path, "stale word\n")
        self.repo.commit()
        data = rules_list({"id": "w", "kind": "term", "pattern": "stale", "why": "retired"},
                          suffixes=[".md", ".txt"], skip=["docs/old/", "docs/research/*_plan_????-??-??.txt"])
        self.assertEqual(sorted(self.lines(data)),
                         ["README.md:1 w", "docs/a.md:1 w", "docs/b.txt:1 w"])

    def test_a_revision_is_read_from_git_not_from_the_working_tree(self):
        self.repo.write("docs/a.md", "clean\n")
        first = self.repo.commit()
        self.repo.write("docs/a.md", "stale\n")
        self.repo.commit()
        self.repo.write("docs/a.md", "clean again\n")
        data = rules_list({"id": "w", "kind": "term", "pattern": "stale", "why": "retired"})
        self.assertEqual(self.lines(data, first), [])
        self.assertEqual(self.lines(data, "HEAD"), ["docs/a.md:1 w"])
        self.assertEqual(self.lines(data), [])


class TermTests(Case):
    def test_a_term_names_file_line_rule_and_why_and_honours_files_and_skip(self):
        self.repo.write("docs/TODO.md", "row\n  owner: tooling session\n")
        self.repo.write("docs/OTHER.md", "  owner: Patrick\n")
        self.repo.commit()
        rule = {"id": "owner-word", "kind": "term", "pattern": r"^\s+owner:", "files": ["docs/TODO.md"],
                "why": "owner means Patrick alone"}
        hits = self.hits(rules_list(rule))
        self.assertEqual([(h.path, h.line, h.rule) for h in hits], [("docs/TODO.md", 2, "owner-word")])
        self.assertIn("owner means Patrick alone", hits[0].why)
        rule["skip"] = ["docs/TODO.md"]
        self.assertEqual(self.hits(rules_list(rule)), [])


class PointerTests(Case):
    def test_a_path_that_is_gone_is_flagged_and_one_that_exists_is_not(self):
        self.repo.write("tools/real.py", "x = 1\n")
        self.repo.write("docs/a.md", "See tools/real.py and tools\\gone.py and tools/ and tools/pre_*.txt.\n")
        self.repo.commit()
        hits = self.hits(rules_list({"id": "dead-path", "kind": "path"}))
        self.assertEqual([(h.line, h.rule) for h in hits], [(1, "dead-path")])
        self.assertIn("tools/gone.py", hits[0].why)

    def test_an_id_missing_from_both_ledger_files_is_flagged(self):
        self.repo.write("docs/TODO.md", "- [XX-1] 2026-12-01: open row\n")
        self.repo.write("docs/CHANGELOG.md", "- [XX-2] SHIPPED abc1234 2026-12-01: done\n")
        self.repo.write("docs/a.md", "XX-1 and XX-2 are real, XX-9 is not, YY-9 is another repo's.\n")
        self.repo.commit()
        hits = self.hits(rules_list({"id": "dead-id", "kind": "id"}))
        self.assertEqual([(h.path, h.line) for h in hits], [("docs/a.md", 1)])
        self.assertIn("XX-9", hits[0].why)

    def test_a_commit_hash_that_does_not_resolve_is_flagged(self):
        self.repo.write("docs/a.md", "first\n")
        sha = self.repo.commit()
        self.repo.write("docs/a.md", "Made in %s, not in 0badc0de1, fingerprints 1234abcd5678ef90 and 1234abcd5678,"
                        " day 2026111.\n" % sha[:8])
        self.repo.commit()
        hits = self.hits(rules_list({"id": "dead-hash", "kind": "hash"}))
        self.assertEqual(len(hits), 1)
        self.assertIn("0badc0de1", hits[0].why)

    def test_a_line_cite_past_the_end_or_on_a_blank_line_is_flagged(self):
        self.repo.write("tools/t.py", "a = 1\n\nb = 2\n")
        self.repo.write("docs/a.md", "tools/t.py:1 holds.\ntools/t.py:2 is blank.\ntools/t.py:3-9 runs off.\n"
                        "tools/t.py:7 is past the end.\n")
        self.repo.commit()
        hits = self.hits(rules_list({"id": "dead-cite", "kind": "cite"}))
        self.assertEqual([h.line for h in hits], [2, 3, 4])


class CapTests(Case):
    def test_a_capped_page_counts_two_characters_per_line_end_and_keeps_its_headroom(self):
        self.repo.write("docs/RULES.md", "a\nb\n")
        self.repo.commit()
        rule = {"id": "room", "kind": "cap", "file": "docs/RULES.md", "max": 6, "headroom": 0}
        self.assertEqual(self.hits(rules_list(rule)), [])
        rule["max"] = 5
        self.assertIn("over", self.hits(rules_list(rule))[0].why)
        rule.update(max=8, headroom=3)
        hit = self.hits(rules_list(rule))[0]
        self.assertEqual((hit.path, hit.line, hit.rule), ("docs/RULES.md", 1, "room"))
        self.assertIn("2 left", hit.why)
        rule["headroom"] = 2
        self.assertEqual(self.hits(rules_list(rule)), [])


class ClaimTests(Case):
    CLAIM = {"id": "stale-location", "kind": "claim"}

    def test_a_commit_called_unpublished_that_the_tip_holds_is_flagged(self):
        self.repo.write("docs/a.md", "x\n")
        sha = self.repo.commit()
        self.repo.write("docs/CHANGELOG.md", "- row\n  The row was logged in %s, a commit on the main\n"
                        "  checkout only and never on origin.\n" % sha[:8])
        self.repo.commit()
        hits = self.hits(rules_list(self.CLAIM))
        self.assertEqual([(h.path, h.line) for h in hits], [("docs/CHANGELOG.md", 2)])
        self.assertIn(sha[:8], hits[0].why)

    def test_a_commit_the_tip_does_not_hold_may_be_called_unpublished(self):
        self.repo.write("docs/a.md", "x\n")
        self.repo.commit()
        side = self.repo.branch("side", "docs/b.md", "y\n")
        self.repo.write("docs/a.md", "Commit %s is not on main yet.\n" % side[:8])
        self.repo.commit()
        self.assertEqual(self.hits(rules_list(self.CLAIM)), [])

    def test_a_branch_the_tip_has_merged_is_flagged_when_a_doc_places_work_on_it(self):
        self.repo.write("docs/a.md", "x\n")
        self.repo.commit()
        self.repo.branch("done-run", "docs/research/plan.txt", "plan\n")
        self.repo.branch("open-run", "docs/research/other.txt", "other\n")
        self.repo.git("merge", "-q", "--no-edit", "done-run")
        self.repo.write("docs/MAP.md", "The newest plan sits on branch done-run and not on this one.\n\n"
                        "The other plan sits on branch open-run.\n")
        self.repo.commit()
        hits = self.hits(rules_list(self.CLAIM))
        self.assertEqual([(h.path, h.line) for h in hits], [("docs/MAP.md", 1)])
        self.assertIn("done-run", hits[0].why)

    def test_a_claim_wrapped_over_two_lines_is_flagged_on_the_line_where_it_starts(self):
        self.repo.write("docs/research/plan.txt", "plan\n")
        sha = self.repo.commit()
        self.repo.write("docs/FINDINGS.md", "- 2026-11-18 | PROVEN | numbers |\n  docs\\research\\plan.txt, Results, on\n"
                        "  branch araguay at %s.\n" % sha[:8])
        self.repo.commit()
        hits = self.hits(rules_list(self.CLAIM))
        self.assertEqual([(h.path, h.line) for h in hits], [("docs/FINDINGS.md", 2)])

    def test_a_claim_with_no_subject_of_its_own_takes_the_entry_it_sits_in(self):
        self.repo.write("docs/a.md", "x\n")
        sha = self.repo.commit()
        self.repo.write("docs/CHANGELOG.md", "- [XX-3] SHIPPED %s 2026-11-09: A unit moves.\n  It stays on this branch"
                        " until the run is scored.\n\n- [XX-4] 2026-11-09: Plan in docs/a.md. It stays on this branch.\n"
                        % sha[:7])
        self.repo.commit()
        hits = self.hits(rules_list(self.CLAIM))
        self.assertEqual([(h.path, h.line) for h in hits], [("docs/CHANGELOG.md", 2)])

    def test_a_file_the_tip_holds_cannot_be_called_off_main(self):
        self.repo.write("docs/FINDINGS.md", "Findings.\n")
        self.repo.write("docs/plan.md", "Note: docs/FINDINGS.md is not on main.\nAnd docs/GONE.md is not on main.\n")
        self.repo.commit()
        self.assertEqual(self.lines(rules_list(self.CLAIM)), ["docs/plan.md:1 stale-location"])

    def test_a_skipped_file_may_keep_its_own_day(self):
        self.repo.write("docs/FINDINGS.md", "Findings.\n")
        self.repo.write("docs/research/run_plan_2026-11-21.txt", "docs/FINDINGS.md is not on main.\n")
        self.repo.commit()
        rule = dict(self.CLAIM, skip=["docs/research/*_plan_????-??-??.txt"])
        self.assertEqual(self.hits(rules_list(rule, suffixes=[".md", ".txt"])), [])


class AllowTests(Case):
    def test_an_allow_entry_quiets_its_line_and_an_entry_that_quiets_nothing_is_itself_a_hit(self):
        self.repo.write("tools/real.py", "x = 1\n")
        self.repo.write("docs/a.md", "tools/maps/MAPnnn.json is a name pattern.\ntools/gone.py was removed.\n")
        self.repo.commit()
        allow = [{"rule": "dead-path", "file": "docs/a.md", "text": "MAPnnn", "why": "a pattern, not a file"},
                 {"rule": "dead-path", "file": "docs/a.md", "text": "nothing here", "why": "stale"}]
        data = rules_list({"id": "dead-path", "kind": "path"}, allow=allow)
        self.assertEqual(self.lines(data), ["docs/a.md:2 dead-path", "docs/doc_check.json:1 allow-unused"])


class CliTests(Case):
    def test_a_hit_prints_path_line_rule_and_why_and_exits_one(self):
        self.repo.write("docs/a.md", "ok\nstale\n")
        self.repo.commit()
        code, out = self.run_cli(rules_list({"id": "w", "kind": "term", "pattern": "stale", "why": "retired"}))
        self.assertEqual(code, 1)
        self.assertRegex(out, r"(?m)^docs/a\.md:2: w: .*retired")
        self.assertIn("1 hit", out)

    def test_a_clean_tree_exits_zero(self):
        self.repo.write("docs/a.md", "ok\n")
        self.repo.commit()
        code, out = self.run_cli(rules_list({"id": "w", "kind": "term", "pattern": "stale", "why": "retired"}))
        self.assertEqual((code, "0 hits" in out), (0, True))

    def test_warn_mode_prints_every_hit_and_exits_zero(self):
        self.repo.write("docs/a.md", "stale\n")
        self.repo.commit()
        data = rules_list({"id": "w", "kind": "term", "pattern": "stale", "why": "retired"}, mode="warn")
        code, out = self.run_cli(data)
        self.assertEqual(code, 0)
        self.assertRegex(out, r"(?m)^docs/a\.md:1: w: ")
        self.assertIn("warn", out)
        self.assertEqual(self.run_cli(data, "--mode", "block")[0], 1)

    def test_a_broken_list_exits_two_and_says_why(self):
        self.repo.write("docs/a.md", "ok\n")
        self.repo.commit()
        broken = [rules_list({"id": "w", "kind": "nope"}),
                  rules_list({"id": "w", "kind": "term", "why": "no pattern"}),
                  rules_list({"id": "w", "kind": "term", "pattern": "(", "why": "bad regex"}),
                  rules_list({"id": "w", "kind": "path", "colour": "red"}),
                  rules_list({"id": "w", "kind": "path"}, {"id": "w", "kind": "id"}),
                  rules_list({"id": "w", "kind": "path"}, mode="loud")]
        for data in broken:
            code, out = self.run_cli(data)
            self.assertEqual(code, 2, out)
            self.assertIn("doc check list", out)

    def test_rules_json_doc_check_key_moves_the_default_list_and_a_missing_list_exits_two(self):
        self.repo.write("rules.json", json.dumps({"ticketPrefix": "XX", "docCheck": "cfg/list.json"}))
        self.repo.write("docs/a.md", "stale\n")
        self.repo.commit()
        self.assertEqual(self.run_cli(None)[0], 2)
        code, out = self.run_cli(rules_list({"id": "w", "kind": "term", "pattern": "stale", "why": "x"}),
                                 list_at="cfg/list.json")
        self.assertEqual(code, 1)
        self.assertIn("list cfg/list.json", out)

    def test_a_list_outside_the_repo_is_named_by_its_full_path(self):
        self.repo.write("docs/a.md", "ok\n")
        self.repo.commit()
        outside = os.path.join(os.path.dirname(self.repo.root), os.path.basename(self.repo.root) + "_list.json")
        with open(outside, "w", encoding="utf-8") as handle:
            json.dump(rules_list({"id": "dead-path", "kind": "path"}), handle)
        self.addCleanup(os.remove, outside)
        code, out = self.run_cli(None, "--list", outside)
        self.assertEqual(code, 0)
        self.assertIn("list " + outside, out)

    def test_rev_reads_that_commit_and_a_rev_that_is_not_one_exits_two(self):
        self.repo.write("docs/a.md", "stale\nstale again\n")
        old = self.repo.commit()
        self.repo.write("docs/a.md", "clean\n")
        self.repo.commit()
        data = rules_list({"id": "w", "kind": "term", "pattern": "stale", "why": "x"})
        code, out = self.run_cli(data, "--rev", old)
        self.assertEqual(code, 1)
        self.assertIn("2 hits in 1 file,", out)
        self.assertEqual(self.run_cli(data, "--rev", "no-such-ref")[0], 2)

    def test_a_line_that_is_not_ascii_prints_whole(self):
        self.repo.write("docs/a.md", "café stale → here\n")
        self.repo.commit()
        code, out = self.run_cli(rules_list({"id": "w", "kind": "term", "pattern": "caf. stale →", "why": "x"}))
        self.assertEqual(code, 1)
        self.assertIn("café stale →", out)


class EdgeTests(Case):
    def test_a_term_reports_a_line_once_however_often_it_matches_and_takes_inline_flags(self):
        self.repo.write("docs/a.md", "Stale and stale and STALE.\nfine\n")
        self.repo.commit()
        rule = {"id": "w", "kind": "term", "pattern": "(?i)stale", "why": "x"}
        self.assertEqual(self.lines(rules_list(rule)), ["docs/a.md:1 w"])

    def test_an_id_rule_may_carry_its_own_prefix_and_needs_one_from_somewhere(self):
        self.repo.write("docs/TODO.md", "- [ZZ-1] 2026-12-01: row\n")
        self.repo.write("docs/a.md", "ZZ-1 and ZZ-2.\n")
        self.repo.commit()
        hits = self.hits(rules_list({"id": "dead-id", "kind": "id", "prefix": "ZZ"}))
        self.assertEqual([h.why.split()[0] for h in hits], ["ZZ-2"])
        self.repo.write("rules.json", "{}")
        self.repo.commit()
        self.assertEqual(self.run_cli(rules_list({"id": "dead-id", "kind": "id"}))[0], 2)

    def test_a_dead_hash_named_twice_on_a_line_is_one_hit_and_a_list_with_a_byte_order_mark_loads(self):
        self.repo.write("docs/a.md", "See 0badc0de1, then 0badc0de1 again.\n")
        self.repo.commit()
        with open(f"{self.repo.root}/docs/doc_check.json", "w", encoding="utf-8-sig") as handle:
            json.dump(rules_list({"id": "dead-hash", "kind": "hash"}), handle)
        code, out = self.run_cli(None)
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("0badc0de1 names no commit"), 1)

    def test_a_full_hash_is_read_like_a_short_one(self):
        sha = self.repo.commit()
        gone = "0123456789abcdef0123456789abcdef01234567"
        self.repo.write("docs/a.md", "Made in %s.\nAnd in %s.\n" % (sha, gone))
        self.repo.commit()
        self.assertEqual(self.lines(rules_list({"id": "dead-hash", "kind": "hash"})), ["docs/a.md:2 dead-hash"])

    def test_hex_after_a_word_the_rule_names_as_not_a_commit_is_left_alone_even_in_a_chain(self):
        self.repo.write("docs/a.md", "Build dll 75cfc7a9 and Session 5c344840.\nOn dlls 9ca14e8e and 485112ea, 2 reads.\n"
                        "Exe sha256 937233f7... read.\nLogged in 0badc0de1.\n")
        self.repo.commit()
        rule = {"id": "dead-hash", "kind": "hash"}
        self.assertEqual(len(self.hits(rules_list(rule))), 6)
        rule["notAfter"] = ["dll", "dlls", "Session", "sha256"]
        self.assertEqual(self.lines(rules_list(rule)), ["docs/a.md:4 dead-hash"])

    def test_a_cite_inside_the_file_passes_and_a_cite_into_a_missing_or_binary_file_is_left_alone(self):
        self.repo.write("tools/t.py", "a = 1\nb = 2\n")
        self.repo.write("tools/blob.bin", "x\0y\n")
        self.repo.write("docs/a.md", "tools/t.py:1-2 and tools/t.py:2.\ntools/gone.py:4 and tools/blob.bin:9.\n")
        self.repo.commit()
        self.assertEqual(self.hits(rules_list({"id": "dead-cite", "kind": "cite"})), [])

    def test_a_folder_path_or_one_that_ends_the_line_is_read_like_any_other(self):
        self.repo.write("tools/sub/t.py", "a = 1\n")
        self.repo.write("docs/a.md", "The folder tools/sub holds it.\nIt was tools/sub/old.py\n")
        self.repo.commit()
        self.assertEqual(self.lines(rules_list({"id": "dead-path", "kind": "path"})), ["docs/a.md:2 dead-path"])

    def test_a_name_pattern_is_left_alone_when_a_slash_comes_before_its_wildcard(self):
        self.repo.write("tools/t.py", "a = 1\n")
        self.repo.write("docs/a.md", "Pattern writing docs/measurements/<version>.json, tools/maps/*.json and"
                        " tools\\old\\{name}.py.\n")
        self.repo.commit()
        self.assertEqual(self.hits(rules_list({"id": "dead-path", "kind": "path"})), [])

    def test_a_cap_on_a_page_that_is_gone_is_a_hit_and_the_why_rides_along(self):
        self.repo.commit()
        rule = {"id": "room", "kind": "cap", "file": "docs/RULES.md", "max": 10, "why": "A hook hands it over."}
        hit, = self.hits(rules_list(rule))
        self.assertIn("gone", hit.why)
        self.assertIn("A hook hands it over.", hit.why)


class ListTests(unittest.TestCase):
    def check(self, data):
        return doc_check.check_list(data, "list.json")

    def test_a_good_list_takes_the_block_mode_unless_it_names_one_and_keeps_its_notes(self):
        good = {"scope": ["docs/"], "rules": [{"id": "w", "kind": "path", "seen": ["review 1"], "note": "n"}],
                "candidates": [{"kind": "k", "seen": ["review 1"]}], "judgment": [], "note": "why this list"}
        self.assertEqual(self.check(good)["mode"], "block")
        self.assertEqual(self.check(dict(good, mode="warn"))["mode"], "warn")
        self.assertEqual(self.check(good)["source"], "list.json")

    def test_each_fault_in_a_list_is_refused_for_its_own_reason_with_the_list_named(self):
        scope, rule = {"scope": ["docs/"]}, {"id": "w", "kind": "path"}
        faults = [([], "unknown top level keys"), (dict(scope, rules=[rule], extra=1), "unknown top level keys"),
                  (dict(scope, rules=[{"kind": "path"}]), "needs an id and a kind"),
                  (dict(scope, rules=[{"id": "c", "kind": "cap", "file": "docs/R.md"}]), "a cap rule takes"),
                  (dict(scope, rules=[rule], allow=[{"rule": "nope", "file": "f", "text": "t", "why": "y"}]), "an allow entry"),
                  (dict(scope, rules=[rule], allow=[{"rule": "w", "file": "f", "text": "t"}]), "an allow entry"),
                  (dict(scope, rules=[rule], allow=[3]), "an allow entry")]
        for data, reason in faults:
            with self.assertRaises(doc_check.ListError, msg=json.dumps(data)) as caught:
                self.check(data)
            self.assertIn("doc check list list.json", str(caught.exception))
            self.assertIn(reason, str(caught.exception))

    def test_a_value_of_the_wrong_type_or_a_missing_scope_is_refused_not_crashed_on(self):
        scope = {"scope": ["docs/"]}
        faults = [{"rules": [{"id": "w", "kind": "path"}]}, dict(scope, scope=[]), {"scope": "docs/"},
                  dict(scope, rules=["x"]), dict(scope, rules={"id": "w"}),
                  dict(scope, rules=[{"id": "c", "kind": "cap", "file": "docs/R.md", "max": "9900"}]),
                  dict(scope, rules=[{"id": "c", "kind": "cap", "file": "docs/R.md", "max": True}]),
                  dict(scope, rules=[{"id": "w", "kind": "path", "files": "docs/a.md"}]),
                  dict(scope, rules=[{"id": "w", "kind": "term", "pattern": 3, "why": "x"}]),
                  dict(scope, rules=[{"id": "w", "kind": "path"}], allow=[{"rule": "w", "file": "f", "text": 1, "why": "y"}]),
                  dict(scope, rules=[{"id": "w", "kind": "path"}], allow=[{"rule": ["w"], "file": "f", "text": "t", "why": "y"}]),
                  dict(scope, rules=[{"id": "w", "kind": "path"}], allow=[{"rule": {"w": 1}, "file": "f", "text": "t", "why": "y"}]),
                  dict(scope, suffixes=".md"), dict(scope, allow={})]
        for data in faults:
            with self.assertRaises(doc_check.ListError, msg=json.dumps(data)) as caught:
                self.check(data)
            self.assertIn("doc check list list.json", str(caught.exception))

    def test_scope_reads_only_markdown_when_the_list_names_no_suffixes(self):
        lst = {"scope": ["docs/"], "skip": []}
        tree = type("T", (), {"paths": ["docs/a.md", "docs/b.txt", "docs/c.json"]})()
        self.assertEqual(doc_check.scope_files(tree, lst), ["docs/a.md"])

    @unittest.skipUnless(os.name == "nt", "only Windows paths carry a drive")
    def test_a_list_on_another_drive_than_the_repo_is_named_as_given(self):
        repo = os.path.abspath(".")
        other = ("Y:" if repo[:1].upper() == "Z" else "Z:") + r"\lists\doc_check.json"
        self.assertEqual(doc_check.shown(repo, other), other)
        self.assertEqual(doc_check.shown(repo, os.path.join(repo, "docs", "x.json")), "docs/x.json")


class MoreClaimTests(Case):
    CLAIM = {"id": "stale-location", "kind": "claim"}

    def test_a_branch_tag_in_brackets_and_a_never_pushed_line_are_both_claims(self):
        sha = self.repo.commit()
        self.repo.write("docs/FINDINGS.md", "- The loader's start (branch bb479-fix1 at %s) takes the map.\n\n"
                        "Commit %s was never pushed to origin.\n" % (sha[:8], sha[:8]))
        self.repo.commit()
        self.assertEqual(self.lines(rules_list(self.CLAIM)),
                         ["docs/FINDINGS.md:1 stale-location", "docs/FINDINGS.md:3 stale-location"])

    def test_a_branch_counts_as_merged_only_when_every_ref_of_its_name_is(self):
        self.repo.commit()
        side = self.repo.branch("run-a", "docs/r.md", "r\n")
        self.repo.git("update-ref", "refs/remotes/origin/run-a", self.repo.git("rev-parse", "main"))
        self.repo.write("docs/MAP.md", "The plan sits on branch run-a.\n")
        self.repo.commit()
        self.assertEqual(self.hits(rules_list(self.CLAIM)), [])
        self.repo.git("merge", "-q", "--no-edit", side)
        self.assertEqual(self.lines(rules_list(self.CLAIM)), ["docs/MAP.md:1 stale-location"])

    def test_every_wording_of_off_main_is_a_claim_and_the_true_ones_are_not(self):
        sha = self.repo.commit()[:8]
        stale = ["%s is not yet on main.", "%s is not in this branch.", "%s is not pushed.", "%s is unpublished.",
                 "%s is unmerged.", "%s is local only.", "%s lives off main.", "%s sits on a side branch.",
                 "%s was never merged into main.", "%s stays on its branch."]
        true = ["%s is on this line since today.", "%s was published with the join.", "%s is merged into main.",
                "%s is on main.", "%s lives on main.", "%s stays on main.", "%s sits on main now."]
        self.repo.write("docs/a.md", "\n\n".join(s % sha for s in stale + true) + "\n")
        self.repo.commit()
        self.assertEqual([h.line for h in self.hits(rules_list(self.CLAIM))], list(range(1, 2 * len(stale), 2)))

    def test_a_named_commit_or_branch_is_the_work_and_a_file_beside_it_does_not_count(self):
        self.repo.write("tools/x.py", "x = 1\n")
        self.repo.commit()
        side = self.repo.branch("side-run", "docs/s.md", "s\n")
        self.repo.write("docs/a.md", "Commit %s edits tools/x.py and is not on main.\n\n"
                        "The plan for tools/x.py sits on branch side-run.\n\ntools/x.py is not on main.\n" % side[:8])
        self.repo.commit()
        self.assertEqual(self.lines(rules_list(self.CLAIM)), ["docs/a.md:5 stale-location"])

    def test_a_named_branch_no_ref_has_keeps_the_claim_to_its_own_sentence(self):
        sha = self.repo.commit()
        self.repo.write("docs/CHANGELOG.md", "- [XX-3] SHIPPED %s 2026-11-09: A unit moves. It stays on branch gone-run.\n"
                        % sha[:8])
        self.repo.commit()
        self.assertEqual(self.hits(rules_list(self.CLAIM)), [])

    def test_each_claim_in_an_entry_is_flagged_on_its_own_line(self):
        sha = self.repo.commit()
        self.repo.write("docs/CHANGELOG.md", "- [XX-3] SHIPPED %s 2026-11-09: A unit moves.\n  It stays on this branch.\n"
                        "  More words here.\n  Held off main until the run.\n" % sha[:8])
        self.repo.commit()
        self.assertEqual([h.line for h in self.hits(rules_list(self.CLAIM))], [2, 4])

    def test_an_allow_entry_can_match_a_subject_named_on_another_line(self):
        sha = self.repo.commit()
        self.repo.write("docs/RULE_BREAKS.md", "- What happened: the session committed\n  %s on the side branch.\n" % sha[:8])
        self.repo.commit()
        allow = [{"rule": "stale-location", "file": "docs/RULE_BREAKS.md", "text": sha[:8], "why": "a record of the day"}]
        self.assertEqual(self.hits(rules_list(self.CLAIM, allow=allow)), [])
        allow[0]["rule"] = "other"
        data = rules_list(self.CLAIM, {"id": "other", "kind": "path"}, allow=allow)
        self.assertEqual(self.lines(data), ["docs/RULE_BREAKS.md:2 stale-location", "docs/doc_check.json:1 allow-unused"])


if __name__ == "__main__":
    unittest.main()
