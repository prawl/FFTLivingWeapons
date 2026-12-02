"""How the doc check reads a repo: its file list, its text, its sizes, its commits and its doc blocks."""
import os
import unittest

from git_fixture import Case
from doc_tree import Tree, blocks, matches


class MatchTests(unittest.TestCase):
    def test_a_folder_pattern_takes_everything_under_it_and_nothing_beside_it(self):
        self.assertTrue(matches("docs/old/a.md", ["docs/old/"]))
        self.assertFalse(matches("docs/older.md", ["docs/old/"]))

    def test_a_glob_matches_across_folders_and_a_plain_name_matches_only_itself(self):
        self.assertTrue(matches("docs/research/x_plan_2026-11-18.txt", ["docs/research/*_plan_????-??-??.txt"]))
        self.assertFalse(matches("docs/research/handoff_2026-11-14.txt", ["docs/research/*_plan_????-??-??.txt"]))
        self.assertTrue(matches("docs/TODO.md", ["docs/CHANGELOG.md", "docs/TODO.md"]))
        self.assertFalse(matches("docs/TODO.md.bak", ["docs/TODO.md"]))
        self.assertFalse(matches("docs/TODO.md", []))


class TreeTests(Case):
    def test_the_working_tree_reads_untracked_docs_and_drops_deleted_ones(self):
        self.repo.write("docs/kept.md", "kept\n")
        self.repo.write("docs/gone.md", "gone\n")
        self.repo.commit()
        os.remove(os.path.join(self.repo.root, "docs", "gone.md"))
        self.repo.write("docs/new.md", "new\n")
        tree = Tree(self.repo.root)
        self.assertEqual([p for p in tree.paths if p.startswith("docs/")], ["docs/kept.md", "docs/new.md"])
        self.assertIsNone(tree.text("docs/gone.md"))

    def test_a_commit_holds_only_the_files_it_was_made_with(self):
        self.repo.write("docs/a.md", "a\n")
        first = self.repo.commit()
        self.repo.write("docs/b/c.md", "c\n")
        self.repo.commit()
        old, new = Tree(self.repo.root, first), Tree(self.repo.root, "HEAD")
        self.assertFalse(old.has("docs/b/c.md") or old.has("docs/b"))
        self.assertTrue(new.has("docs/b/c.md") and new.has("docs/b") and new.has("docs"))
        self.assertEqual(new.tip, self.repo.git("rev-parse", "HEAD"))

    def test_a_revision_that_is_not_a_commit_is_refused(self):
        self.repo.commit()
        with self.assertRaises(ValueError):
            Tree(self.repo.root, "no-such-ref")

    def test_text_drops_carriage_returns_and_a_byte_order_mark_and_size_counts_a_checkout(self):
        with open(os.path.join(self.repo.root, "page.md"), "wb") as handle:
            handle.write(b"\xef\xbb\xbfone\r\ntwo\n")
        self.repo.commit()
        for tree in (Tree(self.repo.root), Tree(self.repo.root, "HEAD")):
            self.assertEqual(tree.text("page.md"), "one\ntwo\n")
            self.assertEqual(tree.size("page.md"), len("one\r\ntwo\r\n"))

    def test_commits_maps_each_short_hash_that_resolves_and_leaves_the_rest_out(self):
        sha = self.repo.commit()
        found = Tree(self.repo.root).commits([sha[:8], sha[:8], "0badc0de1"])
        self.assertEqual(found, {sha[:8]: sha})
        self.assertEqual(Tree(self.repo.root).commits([]), {})

    def test_holds_says_whether_the_tip_has_a_commit_in_its_history(self):
        base = self.repo.commit()
        side = self.repo.branch("side", "docs/s.md", "s\n")
        tree = Tree(self.repo.root)
        self.assertTrue(tree.holds(base))
        self.assertFalse(tree.holds(side))
        self.assertTrue(Tree(self.repo.root, side).holds(base))

    def test_branches_names_local_and_remote_refs_alike_and_keeps_each_ref(self):
        self.repo.commit()
        self.repo.branch("feature/x", "docs/x.md", "x\n")
        main = self.repo.git("rev-parse", "main")
        self.repo.git("update-ref", "refs/remotes/origin/feature/x", main)
        self.repo.git("update-ref", "refs/remotes/origin/only-remote", main)
        self.repo.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/only-remote")
        known = Tree(self.repo.root).branches()
        self.assertEqual(len(known["feature/x"]), 2)
        self.assertEqual(known["only-remote"], [main])
        self.assertNotIn("HEAD", known)


class BlockTests(unittest.TestCase):
    def test_a_paragraph_joins_its_wrapped_lines_and_maps_each_offset_back_to_its_line(self):
        block, = blocks("First line of it\n  runs on here.\n")
        self.assertEqual(block.text, "First line of it runs on here.")
        self.assertEqual(block.line_at(0), 1)
        self.assertEqual(block.line_at(block.text.index("runs")), 2)

    def test_blank_lines_list_items_numbers_headings_and_table_rows_each_start_a_block(self):
        text = "# Head\nPara one\ngoes on.\n\nPara two.\n- item one\n  more\n2. second\n| a | b |\n| c | d |\n"
        self.assertEqual([b.numbers[0] for b in blocks(text)], [1, 5, 6, 8, 9, 10])

    def test_clauses_split_at_sentence_ends_and_semicolons_but_not_inside_a_file_name(self):
        block, = blocks("See plan.txt, Results. It stays; the rest holds! Done?\n")
        self.assertEqual([c for _, c in block.clauses()],
                         ["See plan.txt, Results.", "It stays;", "the rest holds!", "Done?"])
        self.assertEqual([o for o, _ in block.clauses()][1], block.text.index("It stays"))


if __name__ == "__main__":
    unittest.main()
