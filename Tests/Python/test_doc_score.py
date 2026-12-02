"""Scoring a review against the doc check: which findings the check would have caught, and the metrics log."""
import json
import os
import subprocess
import sys
import unittest

from git_fixture import TOOLS, Case, rules_list
import doc_score  # noqa: E402

VERDICT = """FIX-NEEDED

In plain words: two doc sentences are false.

**Blockers**

1. **`docs/CHANGELOG.md:2-3`, CONTRADICTION, CONFIRMED.** The text reads "never on origin",
   and the push publishes it.
2. **`docs/MAP.md:1`, CONTRADICTION.** The page says the plan is on a branch.

THUMBS DOWN
1. `docs/CHANGELOG.md:2-3` says the commit is never on origin (CONTRADICTION).
2. `docs/MAP.md:1` says the plan sits on branch done-run (CONTRADICTION).
3. [PLAN-DEFECT] The spec is silent on dated plans.

NIT style: TODO.md:2 and :4 use owner: for an assignee, at 03:17 local.
NIT hygiene: RULES.md is 10 characters against its 12 cap.
NIT comment-doc: FINDINGS.md:9's legend matches no line.
NIT process: refs moved before the verdict.
"""


class ParseTests(unittest.TestCase):
    def test_the_verdict_word_blockers_and_nits_are_read_from_the_answer_format(self):
        review = doc_score.parse(VERDICT)
        self.assertEqual(review.verdict, "FIX-NEEDED")
        self.assertEqual(len(review.blockers), 3)
        self.assertTrue(review.blockers[0].startswith("`docs/CHANGELOG.md:2-3` says"))
        self.assertEqual([c for c, _ in review.nits], ["style", "hygiene", "comment-doc", "process"])

    def test_a_wrapped_nit_runs_on_until_a_blank_line_or_the_next_nit(self):
        text = ("SHIP\n\nTHUMBS DOWN\n1. a.md:1 is false.\nNIT comment-doc: CHANGELOG.md:744 and\n:757 are stale, "
                "and so is\n:781.\nNIT spec-silence: false on\n55545220. CHANGELOG.md:744 too.\nNIT style: one line.\n"
                "\nHOLD: later.\n")
        review = doc_score.parse(text)
        self.assertEqual(review.blockers, ["a.md:1 is false."])
        self.assertEqual(review.nits, [("comment-doc", "CHANGELOG.md:744 and :757 are stale, and so is :781."),
                                       ("spec-silence", "false on 55545220. CHANGELOG.md:744 too."),
                                       ("style", "one line.")])

    def test_without_a_thumbs_line_the_blockers_section_is_read_and_none_means_none(self):
        text = "FIX-NEEDED\n\n**Blockers**\n1. `docs/A.md:4` is false,\n   still false here.\n\n**Gate:** green.\n"
        self.assertEqual(doc_score.parse(text).blockers, ["`docs/A.md:4` is false, still false here."])
        self.assertEqual(doc_score.parse("SHIP\n\n**Blockers:** none.\n\nTHUMBS UP\n").blockers, [])
        later = "SHIP\n\n**Blockers:** none.\n\nThe gate held.\n1. a numbered proof step\n"
        self.assertEqual(doc_score.parse(later).blockers, [])
        self.assertEqual(doc_score.parse("no verdict here\n").verdict, "?")

    def test_cites_carry_a_file_and_its_lines_and_a_bare_colon_number_belongs_to_the_last_file(self):
        cites = doc_score.cites("`docs/FINDINGS.md:21` and `:26-28`, TODO.md:3478 and :3524, at 03:17, RULES.md alone")
        self.assertEqual(cites, [("docs/FINDINGS.md", 21, 21), ("docs/FINDINGS.md", 26, 28),
                                 ("TODO.md", 3478, 3478), ("TODO.md", 3524, 3524), ("RULES.md", None, None)])
        self.assertEqual(doc_score.cites("docs\\research\\plan.txt:5"), [("docs/research/plan.txt", 5, 5)])

    def test_a_comma_list_after_one_colon_gives_every_range_but_a_comma_and_space_ends_it(self):
        self.assertEqual(doc_score.cites("docs/FINDINGS.md:21,26-28 and :30,31"),
                         [("docs/FINDINGS.md", 21, 21), ("docs/FINDINGS.md", 26, 28), ("docs/FINDINGS.md", 30, 30),
                          ("docs/FINDINGS.md", 31, 31)])
        self.assertEqual(doc_score.cites("TODO.md:3478, 12 rows"), [("TODO.md", 3478, 3478)])


class MatchTests(unittest.TestCase):
    PATHS = ["docs/CHANGELOG.md", "docs/MAP.md", "docs/TODO.md", "docs/RULES.md", "docs/FINDINGS.md",
             "other/TODO.md"]

    def hit(self, path, line, rule):
        return doc_score.Hit(path, line, rule, "why")

    def test_a_hit_inside_a_cited_range_or_one_line_off_catches_the_finding(self):
        kinds = {"claim": "claim"}
        text = "`docs/CHANGELOG.md:2-3` is false"
        self.assertEqual(doc_score.caught_by(text, [self.hit("docs/CHANGELOG.md", 4, "claim")], kinds, self.PATHS), ["claim"])
        self.assertEqual(doc_score.caught_by(text, [self.hit("docs/CHANGELOG.md", 5, "claim")], kinds, self.PATHS), [])
        self.assertEqual(doc_score.caught_by(text, [self.hit("docs/MAP.md", 2, "claim")], kinds, self.PATHS), [])

    def test_a_bare_name_resolves_by_its_file_name_and_a_cap_hit_needs_no_line(self):
        kinds = {"owner": "term", "room": "cap"}
        hits = [self.hit("docs/TODO.md", 4, "owner"), self.hit("other/TODO.md", 2, "owner"), self.hit("docs/RULES.md", 1, "room")]
        self.assertEqual(doc_score.caught_by("TODO.md:2 and :4 say owner:", hits, kinds, self.PATHS), ["owner"])
        self.assertEqual(doc_score.caught_by("RULES.md is 10 characters of its 12", hits, kinds, self.PATHS), ["room"])
        self.assertEqual(doc_score.caught_by("RULES.md:9 names a tool it should not", hits, kinds, self.PATHS), [])
        self.assertEqual(doc_score.caught_by("TODO.md says owner", hits, kinds, self.PATHS), [])

    def test_a_cite_written_as_a_full_path_resolves_to_the_tree_path_it_ends_with(self):
        kinds = {"owner": "term"}
        hits = [self.hit("docs/TODO.md", 4, "owner"), self.hit("other/TODO.md", 2, "owner")]
        def caught(text):
            return doc_score.caught_by(text, hits, kinds, self.PATHS, ["Repo"])
        self.assertEqual(caught(r"`C:\Dev\Repo\docs\TODO.md:4` says owner"), ["owner"])
        self.assertEqual(caught("/home/me/repo/other/TODO.md:2 says owner"), ["owner"])
        self.assertEqual(caught(r"C:\Dev\Repo\docs\TODO.md:2 says owner"), [])
        self.assertEqual(caught(r"C:\Dev\Repo\mydocs\TODO.md:4 says owner"), [])

    def test_a_copy_of_a_file_or_another_repos_full_path_never_takes_this_repos_hit(self):
        kinds = {"dead-path": "path", "stale-location": "claim"}
        paths = ["README.md", "gates/README.md", "docs/CHANGELOG.md", "gates/docs/CHANGELOG.md"]
        hits = [self.hit("README.md", 17, "dead-path"), self.hit("docs/CHANGELOG.md", 23, "stale-location")]
        def caught(text, folders=("FFTBattleBrain",)):
            return doc_score.caught_by(text, hits, kinds, paths, folders)
        self.assertEqual(caught("gates/README.md:17 is stale"), [])
        self.assertEqual(caught(r"C:\Dev\FFTModGates\README.md:17 is stale"), [])
        self.assertEqual(caught(r"C:\Dev\FFTModGates\docs\CHANGELOG.md:23 is stale"), [])
        self.assertEqual(caught(r"C:\Dev\FFTBattleBrain\gates\docs\CHANGELOG.md:23 is stale"), [])
        self.assertEqual(caught(r"C:\Dev\FFTBattleBrain\README.md:17 is stale"), ["dead-path"])
        self.assertEqual(caught(r"C:\Dev\FFTBattleBrain\docs\CHANGELOG.md:23 is stale"), ["stale-location"])
        self.assertEqual(caught(r"C:\Dev\FFTBattleBrain\README.md:17 is stale", folders=()), [])
        self.assertEqual(caught("CHANGELOG.md:23 is stale"), ["stale-location"])
        self.assertEqual(caught("docs/CHANGELOG.md:23 is stale"), ["stale-location"])
        self.assertEqual(caught(r"C:\Dev\OldFFTBattleBrain\README.md:17 is stale"), [])
        self.assertEqual(caught("./README.md:17 is stale"), ["dead-path"])
        self.assertEqual(caught(r".\docs\CHANGELOG.md:23 is stale"), ["stale-location"])
        nested = paths + ["vendor/FFTBattleBrain/README.md"]
        self.assertEqual(doc_score.caught_by("FFTBattleBrain/README.md:17", hits, kinds, nested, ["FFTBattleBrain"]), [])

    def test_a_full_path_through_a_named_checkout_counts_as_this_repo_and_an_unnamed_one_still_misses(self):
        kinds = {"stale-location": "claim"}
        paths = ["docs/CHANGELOG.md", "gates/docs/CHANGELOG.md"]
        hits = [self.hit("docs/CHANGELOG.md", 23, "stale-location")]
        def caught(text, folders=("FFTBattleBrain", "bb_push956", "bb_wt_attacks")):
            return doc_score.caught_by(text, hits, kinds, paths, folders)
        temp = r"C:\Users\me\AppData\Local\Temp"
        self.assertEqual(caught(temp + r"\bb_push956\docs\CHANGELOG.md:23 is stale"), ["stale-location"])
        self.assertEqual(caught(temp + r"\BB_WT_ATTACKS\docs\CHANGELOG.md:23 is stale"), ["stale-location"])
        self.assertEqual(caught(r"C:\Dev\FFTBattleBrain\docs\CHANGELOG.md:23 is stale"), ["stale-location"])
        self.assertEqual(caught(temp + r"\bb_wt_winlog\docs\CHANGELOG.md:23 is stale"), [])
        self.assertEqual(caught(temp + r"\bb_push956\gates\docs\CHANGELOG.md:23 is stale"), [])
        self.assertEqual(caught(temp + r"\bb_push956\docs\CHANGELOG.md:23 is stale", ("FFTBattleBrain",)), [])
        self.assertEqual(caught(temp + r"\old_bb_push956\docs\CHANGELOG.md:23 is stale"), [])


class LogTests(unittest.TestCase):
    def test_a_round_becomes_one_log_line_with_every_count_named(self):
        review = doc_score.parse(VERDICT)
        caught = {"b": [["claim"], ["claim"], []], "n": [["owner"], ["room"], [], []]}
        line = doc_score.log_line("2026-12-02 03:36:18", "Mod", "stage-1", 1, review, "abc1234", caught, "list.json")
        self.assertEqual(line, "2026-12-02 03:36:18 | Mod | stage-1 | round 1 | FIX-NEEDED | abc1234 | "
                               "blockers 3, caught 2 | nits 4, caught 2 | nit classes: comment-doc 1, hygiene 1, "
                               "process 1, style 1 | caught by: claim 2, owner 1, room 1 | list list.json")

    def test_the_summary_gives_rounds_to_pass_and_the_shares_caught(self):
        log = ["2026-12-02 03:36:18 | Mod | s1 | round 1 | FIX-NEEDED | a | blockers 2, caught 2 | nits 4, caught 0 | "
               "nit classes: process 2, style 2 | caught by: claim 2 | list l",
               "2026-12-02 04:02:41 | Mod | s1 | round 2 | FIX-NEEDED | b | blockers 2, caught 1 | nits 6, caught 3 | "
               "nit classes: comment-doc 6 | caught by: claim 3, owner 1 | list l",
               "2026-12-02 04:27:06 | Mod | s1 | round 3 | SHIP | c | blockers 0, caught 0 | nits 7, caught 3 | "
               "nit classes: comment-doc 4, style 3 | caught by: claim 2, room 1 | list l",
               "2026-12-03 01:00:00 | Mod | s2 | round 1 | FIX-NEEDED | d | blockers 1, caught 0 | nits 0, caught 0 | "
               "nit classes: none | caught by: none | list l",
               "2026-12-04 01:00:00 | Mod | s3 | round 1 | SHIP | e | blockers 0, caught 0 | nits 0, caught 0 | "
               "nit classes: none | caught by: none | list l",
               "2026-12-04 02:00:00 | Mod | s3 | round 2 | SHIP | f | blockers 0, caught 0 | nits 0, caught 0 | "
               "nit classes: none | caught by: none | list l",
               "no stamp | Mod | s1 | round 9 | SHIP | g | blockers 0, caught 0 | nits 0, caught 0 | "
               "nit classes: none | caught by: none | list l",
               "a piece of a line"]
        out = doc_score.summary(log)
        self.assertIn("Mod s1: passed on round 3; blockers 4, caught 3; nits 17, caught 6", out)
        self.assertIn("Mod s2: not passed after round 1; blockers 1, caught 0; nits 0, caught 0", out)
        self.assertIn("Mod nits by class: comment-doc 10, style 5, process 2", out)
        self.assertIn("Mod s3: passed on round 1;", out)
        self.assertIn("2 lines skipped, not in the log's shape", out)


class CornerTests(unittest.TestCase):
    def test_a_stopped_run_and_a_lower_case_thumbs_line_and_an_indented_nit_still_read(self):
        review = doc_score.parse("STOPPED early\n\nThumbs down\n1. `a.md:1` is false.\n\n  NIT style: a nit.\n")
        self.assertEqual(review, doc_score.Review("STOPPED", ["`a.md:1` is false."], [("style", "a nit.")]))

    def test_cites_read_every_kind_of_file_the_reviews_name(self):
        text = "Check.ps1:12, Tests/T.cs:3-4, rules.json:7, .github/workflows/ci.yml:2 and tools/x.py"
        self.assertEqual(doc_score.cites(text), [("Check.ps1", 12, 12), ("Tests/T.cs", 3, 4), ("rules.json", 7, 7),
                                                 (".github/workflows/ci.yml", 2, 2), ("tools/x.py", None, None)])
        self.assertEqual(doc_score.cites(":5 with no file before it, note 1039: done"), [])

    def test_a_hit_from_a_rule_the_list_no_longer_has_needs_a_line_like_any_other(self):
        hit = doc_score.Hit("docs/a.md", 3, "allow-unused", "why")
        self.assertEqual(doc_score.caught_by("docs/a.md says", [hit], {}, ["docs/a.md"]), [])
        self.assertEqual(doc_score.caught_by("docs/a.md:3 says", [hit], {}, ["docs/a.md"]), ["allow-unused"])

    def test_a_round_with_no_nits_and_no_catches_says_none_and_the_counts_read_back(self):
        review = doc_score.Review("SHIP", [], [])
        line = doc_score.log_line("2026-12-02 04:27:06", "Mod", "s", 3, review, "c", {"b": [], "n": []}, "l")
        self.assertIn("| blockers 0, caught 0 | nits 0, caught 0 | nit classes: none | caught by: none |", line)
        self.assertEqual(doc_score.counts("caught by: claim 2, owner 1"), {"claim": 2, "owner": 1})
        self.assertEqual(doc_score.counts("nit classes: none"), {})
        self.assertEqual(doc_score.summary([]), "")


class RoundTripTests(unittest.TestCase):
    def test_the_summary_reads_back_every_count_the_log_line_writes(self):
        review = doc_score.parse(VERDICT)
        caught = {"b": [["claim"], [], []], "n": [["owner"], [], [], []]}
        line = doc_score.log_line("2026-12-02 03:36:18", "Mod", "s", 1, review, "abc1234", caught, "l")
        self.assertEqual(doc_score.summary([line + "\n"]).splitlines(),
                         ["Mod s: not passed after round 1; blockers 3, caught 1; nits 4, caught 1",
                          "Mod nits by class: comment-doc 1, hygiene 1, process 1, style 1",
                          "Mod caught by rule: claim 1, owner 1"])

    def test_a_verdict_word_inside_a_sentence_is_not_the_verdict(self):
        self.assertEqual(doc_score.parse("The run would SHIP later.\nFIX-NEEDED\n").verdict, "FIX-NEEDED")


class HeadingTests(unittest.TestCase):
    def test_a_markdown_blockers_heading_reads_and_one_finding_can_be_caught_by_two_rules(self):
        review = doc_score.parse("FIX-NEEDED\n\n## Blockers\n\n1. `docs/a.md:2-5` is stale twice.\n")
        self.assertEqual(review.blockers, ["`docs/a.md:2-5` is stale twice."])
        hits = [doc_score.Hit("docs/a.md", 2, "term-b", "w"), doc_score.Hit("docs/a.md", 5, "term-a", "w"),
                doc_score.Hit("docs/a.md", 2, "term-b", "w")]
        self.assertEqual(doc_score.caught_by(review.blockers[0], hits, {}, ["docs/a.md"]), ["term-a", "term-b"])


class ScoreOptionsTests(Case):
    def test_summary_of_a_log_with_no_review_lines_names_only_what_it_skipped(self):
        log = os.path.join(self.repo.root, "m.log")
        with open(log, "w", encoding="utf-8") as handle:
            handle.write("junk\n\nmore junk\n")
        done = subprocess.run([sys.executable, os.path.join(TOOLS, "doc_check.py"), "summary", "--log", log],
                              capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "2 lines skipped, not in the log's shape"))

    def score(self, *extra):
        cmd = [sys.executable, os.path.join(TOOLS, "doc_check.py"), "score", "--repo", self.repo.root,
               "--rev", "HEAD", "--verdict", os.path.join(self.repo.root, "verdict.txt"), "--stage", "s", "--round", "2",
               *extra]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_without_a_log_nothing_is_written_and_name_and_time_default_sensibly(self):
        self.repo.write("docs/a.md", "ok\n")
        self.repo.commit()
        self.repo.write("docs/doc_check.json", json.dumps(rules_list({"id": "dead-path", "kind": "path"})))
        with open(os.path.join(self.repo.root, "verdict.txt"), "w", encoding="utf-8-sig") as handle:
            handle.write("SHIP\n\n**Blockers:** none.\n\nNIT style: docs/a.md:1 reads oddly.\n")
        done = self.score()
        self.assertEqual(done.returncode, 0, done.stderr)
        last = done.stdout.strip().splitlines()[-1].split(" | ")
        self.assertRegex(last[0], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertEqual(last[1:5], [os.path.basename(self.repo.root), "s", "round 2", "SHIP"])
        self.assertIn("nit 1 style: missed | docs/a.md:1 reads oddly.", done.stdout)
        self.assertEqual(sorted(os.listdir(self.repo.root)), [".git", "docs", "rules.json", "verdict.txt"])
        done = self.score("--name", "Other", "--when", "2026-12-02 01:02:03")
        self.assertIn("2026-12-02 01:02:03 | Other | s | round 2 | SHIP", done.stdout)

    def test_a_broken_list_stops_the_score_with_exit_two(self):
        self.repo.commit()
        self.repo.write("docs/doc_check.json", json.dumps({"rules": [{"id": "x", "kind": "nope"}]}))
        self.repo.write("verdict.txt", "SHIP\n")
        done = self.score()
        self.assertEqual(done.returncode, 2)
        self.assertIn("doc check list", done.stdout)

    def test_each_checkout_names_a_folder_whose_full_path_cites_count_as_this_repo(self):
        self.repo.write("docs/TODO.md", "- row\n  owner: someone\n")
        self.repo.commit()
        self.repo.write("docs/doc_check.json", json.dumps(rules_list(
            {"id": "owner", "kind": "term", "pattern": "owner:", "why": "names an assignee"})))
        def cite(folder):
            return "`%s:2` names an assignee." % os.path.join(folder, "docs", "TODO.md")
        temp = r"C:\Temp"
        self.repo.write("verdict.txt", "FIX-NEEDED\n\nTHUMBS DOWN\n" + "".join(
            "%d. %s\n" % (i, cite(folder)) for i, folder in enumerate(
                [temp + r"\bb_push956", temp + r"\bb_wt_attacks", temp + r"\bb_wt_winlog", self.repo.root], 1))
            + "\nNIT style: %s\n" % cite(temp + r"\bb_push956"))
        done = self.score("--checkout", "bb_push956", "--checkout", "bb_wt_attacks")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        for line in ("blocker 1: caught by owner", "blocker 2: caught by owner", "blocker 3: missed",
                     "blocker 4: caught by owner", "nit 1 style: caught by owner"):
            self.assertIn(line, done.stdout)
        self.assertIn("| blockers 4, caught 3 | nits 1, caught 1 |", done.stdout)
        done = self.score()
        for line in ("blocker 1: missed", "blocker 2: missed", "blocker 3: missed", "blocker 4: caught by owner",
                     "nit 1 style: missed"):
            self.assertIn(line, done.stdout)
        for bad in (temp + r"\bb_push956", "bb wt", ""):
            done = self.score("--checkout", bad)
            self.assertEqual(done.returncode, 2, bad)
            self.assertIn("a folder's name, not a path", done.stderr)


class ScoreCliTests(Case):
    def test_score_checks_the_reviewed_commit_prints_each_finding_and_appends_the_log_line(self):
        self.repo.write("docs/a.md", "x\n")
        sha = self.repo.commit()
        self.repo.write("docs/CHANGELOG.md", "- row\n  logged in %s and never on origin.\n" % sha[:8])
        reviewed = self.repo.commit()
        self.repo.write("docs/CHANGELOG.md", "- row\n  fixed.\n")
        self.repo.commit()
        self.repo.write("docs/doc_check.json", json.dumps(rules_list({"id": "stale-location", "kind": "claim"})))
        inside = os.path.join(self.repo.root, "docs", "CHANGELOG.md")
        beside = os.path.join(os.path.dirname(self.repo.root), "Other", "docs", "CHANGELOG.md")
        self.repo.write("verdict.txt", "FIX-NEEDED\n\nTHUMBS DOWN\n1. `docs/CHANGELOG.md:2` is false.\n"
                        "2. `%s:2` is false.\n3. `%s:2` is false.\n\nNIT process: late refs.\n"
                        "NIT comment-doc: `%s:2` is false.\n" % (inside, beside, inside))
        log = os.path.join(self.repo.root, "metrics.log")
        cmd = [sys.executable, os.path.join(TOOLS, "doc_check.py"), "score", "--repo", self.repo.root,
               "--rev", reviewed, "--verdict", os.path.join(self.repo.root, "verdict.txt"), "--stage", "s1",
               "--round", "1", "--when", "2026-12-02 03:36:18", "--log", log]
        done = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("blocker 1: caught by stale-location", done.stdout)
        self.assertIn("blocker 2: caught by stale-location", done.stdout)
        self.assertIn("blocker 3: missed", done.stdout)
        self.assertIn("nit 1 process: missed", done.stdout)
        self.assertIn("nit 2 comment-doc: caught by stale-location", done.stdout)
        with open(log, encoding="utf-8") as handle:
            written = handle.read()
        self.assertTrue(written.startswith("2026-12-02 03:36:18 | %s | s1 | round 1 | FIX-NEEDED | %s | blockers 3, caught 2"
                                           " | nits 2, caught 1" % (os.path.basename(self.repo.root), reviewed[:8])))
        done = subprocess.run([sys.executable, os.path.join(TOOLS, "doc_check.py"), "summary", "--log", log],
                              capture_output=True, text=True)
        self.assertIn("s1: not passed after round 1", done.stdout)


if __name__ == "__main__":
    unittest.main()
