import hashlib
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import server  # noqa: E402
import relay_chat  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NOTE = "Skills tagged REVIEW REQUIRED are unreviewed reference text, not owner-approved procedures; PE and Code Aid still govern."


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class SkillsFixture(unittest.TestCase):
    """A small skills root laid out like C:\\Brainworks\\Skills, with an INDEX.md in the real line format."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Skills"
        self.root.mkdir()
        self.outside = Path(tmp.name) / "outside"
        self.outside.mkdir()
        write(self.outside / "secret.md", "SECRET")
        self.alpha = self.root / "alpha" / "SKILL.md"
        write(self.alpha, "---\nname: tdd\n---\nTest driven development.\n")
        write(self.root / "alpha" / "references" / "notes.md", "reference notes")
        write(self.root / "alpha" / "data.exe", "binary")
        write(self.root / "gamma" / "SKILL.md", "gamma")
        self.gamma = self.root / "gamma" / "SKILL.md"
        write(self.root / "docs" / "ja-JP" / "x" / "SKILL.md", "translation")
        write(self.root / "copies" / "tdd" / "nested" / "SKILL.md", "copy")
        write(self.root / "legacy" / "SKILL.md", "legacy")
        write(self.root / "notes" / "SKILL.md", "notes")
        write(self.root / "big" / "SKILL.md", "big")
        big = self.root / "big" / "huge.md"
        big.write_bytes(b"a" * (262144 + 1))
        self.index_lines = [
            "tdd [IMPORT: REVIEW REQUIRED] | Test driven development flow for features. | %s" % self.alpha,
            "tdd [DUPLICATE] [IMPORT: REVIEW REQUIRED] | Test driven development copy. | %s" % (self.root / "copies" / "tdd" / "nested" / "SKILL.md"),
            "tdd [DUPLICATE] | Translated copy. | %s" % (self.root / "docs" / "ja-JP" / "x" / "SKILL.md"),
            "only-dup [DUPLICATE] | Lonely duplicate skill. | %s" % self.gamma,
            "<Skill Title> [LEGACY HEADER] | [DESCRIPTION UNREADABLE] | %s" % (self.root / "legacy" / "SKILL.md"),
            "notes-helper | Keeps tdd checklists in a note. | %s" % (self.root / "notes" / "SKILL.md"),
            "gone-skill | Deleted after indexing. | %s" % (self.root / "gone" / "SKILL.md"),
            "outside-skill | Lives outside the root. | %s" % (self.outside / "SKILL.md"),
            "big-skill | Oversize reference holder. | %s" % (self.root / "big" / "SKILL.md"),
        ]
        self.write_index()
        patches = [mock.patch.object(server, "skills_root", lambda: self.root)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def write_index(self, lines=None):
        write(self.root / "INDEX.md", "\n".join(lines or self.index_lines) + "\n")


class ParseAndSearch(SkillsFixture):
    def test_real_format_lines_parse_with_tags_and_legacy_entries(self):
        entries = {e["skill_id"]: e for e in server.load_index()}
        e = entries["alpha/SKILL.md"]
        self.assertEqual(e["name"], "tdd")
        self.assertEqual(e["tags"], ["IMPORT: REVIEW REQUIRED"])
        self.assertEqual(e["description"], "Test driven development flow for features.")
        legacy = entries["legacy/SKILL.md"]
        self.assertEqual(legacy["name"], "<Skill Title>")
        self.assertEqual(legacy["tags"], ["LEGACY HEADER"])
        self.assertEqual(legacy["description"], "[DESCRIPTION UNREADABLE]")

    def test_entries_outside_root_are_dropped(self):
        ids = [e["skill_id"] for e in server.load_index()]
        self.assertFalse(any("outside" in i for i in ids))

    def test_name_hits_rank_above_description_hits_then_shorter_path(self):
        ids = [r["skill_id"] for r in server.search_skills("tdd", include_duplicates=True)["results"]]
        self.assertEqual(ids[0], "alpha/SKILL.md")          # name hit
        self.assertEqual(ids[1], "copies/tdd/nested/SKILL.md")  # same name, longer path
        self.assertEqual(ids[-1], "notes/SKILL.md")         # description-only hit last

    def test_every_query_word_must_match_name_or_description(self):
        ids = [r["skill_id"] for r in server.search_skills("tdd flow")["results"]]
        self.assertEqual(ids, ["alpha/SKILL.md"])

    def test_duplicates_and_translations_are_hidden_by_default(self):
        ids = [r["skill_id"] for r in server.search_skills("tdd")["results"]]
        self.assertNotIn("docs/ja-JP/x/SKILL.md", ids)
        self.assertIn("alpha/SKILL.md", ids)

    def test_translations_stay_hidden_even_with_include_duplicates(self):
        ids = [r["skill_id"] for r in server.search_skills("tdd", include_duplicates=True)["results"]]
        self.assertFalse(any("/ja-JP/" in i for i in ids))

    def test_duplicate_shown_when_it_is_the_only_match_for_its_name(self):
        ids = [r["skill_id"] for r in server.search_skills("lonely")["results"]]
        self.assertEqual(ids, ["gamma/SKILL.md"])

    def test_limit_is_clamped(self):
        self.assertLessEqual(len(server.search_skills("tdd", limit=0)["results"]), 1)
        self.assertGreaterEqual(len(server.search_skills("tdd", limit=0)["results"]), 1)
        self.assertLessEqual(len(server.search_skills("e", limit=9999, include_duplicates=True)["results"]), 50)

    def test_results_carry_tags_and_the_fixed_note(self):
        res = server.search_skills("tdd")
        self.assertEqual(res["note"], NOTE)
        self.assertIn("IMPORT: REVIEW REQUIRED", res["results"][0]["tags"])
        self.assertLessEqual(len(res["results"][0]["description"]), 300)

    def test_missing_path_is_marked_missing(self):
        res = server.search_skills("gone", include_duplicates=True)["results"]
        self.assertEqual(res[0]["skill_id"], "gone/SKILL.md")
        self.assertTrue(res[0]["missing"])

    def test_missing_root_and_index_are_clear_errors(self):
        with mock.patch.object(server, "skills_root", lambda: self.root / "nope"):
            with self.assertRaisesRegex(ValueError, "SKILLS_ROOT_MISSING"):
                server.search_skills("tdd")
        (self.root / "INDEX.md").unlink()
        with self.assertRaisesRegex(ValueError, "SKILLS_INDEX_MISSING"):
            server.search_skills("tdd")

    def test_cache_reparses_when_index_changes(self):
        self.assertEqual(server.search_skills("brandnew")["results"], [])
        new = self.root / "fresh" / "SKILL.md"
        write(new, "fresh")
        self.index_lines.append("brandnew | Added after first search. | %s" % new)
        self.write_index()
        ids = [r["skill_id"] for r in server.search_skills("brandnew")["results"]]
        self.assertEqual(ids, ["fresh/SKILL.md"])


class ReadSkill(SkillsFixture):
    def test_reads_skill_with_sha_and_tags(self):
        r = server.read_skill("alpha/SKILL.md")
        self.assertEqual(r["sha256"], hashlib.sha256(self.alpha.read_bytes()).hexdigest())
        self.assertIn("Test driven development.", r["text"])
        self.assertEqual(r["tags"], ["IMPORT: REVIEW REQUIRED"])
        self.assertIn("Follow PE and Code Aid from pe_rules.", r["reminder"])

    def test_reads_reference_file_in_the_same_folder(self):
        r = server.read_skill("alpha/SKILL.md", "references/notes.md")
        self.assertEqual(r["text"], "reference notes")

    def test_empty_file_lists_the_folder(self):
        r = server.read_skill("alpha/SKILL.md", "")
        self.assertIn("SKILL.md", r["files"])
        self.assertIn("references/notes.md", r["files"])

    def test_unknown_skill_is_not_found(self):
        with self.assertRaisesRegex(ValueError, "SKILL_NOT_FOUND"):
            server.read_skill("no/such/SKILL.md")

    def test_dotdot_absolute_and_drive_paths_are_refused(self):
        for bad in ["../outside/secret.md", "..\\outside\\secret.md", "C:/Windows/win.ini", "/etc/passwd",
                    "C:secret.md", "references/..\\..\\..\\x.md", "bad\x00name.md"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "SKILL_PATH_REFUSED"):
                server.read_skill("alpha/SKILL.md", bad)

    def test_wrong_extension_is_refused(self):
        with self.assertRaisesRegex(ValueError, "SKILL_PATH_REFUSED"):
            server.read_skill("alpha/SKILL.md", "data.exe")

    def test_oversize_file_is_refused(self):
        with self.assertRaisesRegex(ValueError, "SKILL_FILE_TOO_LARGE"):
            server.read_skill("big/SKILL.md", "huge.md")

    def test_junction_escape_is_refused(self):
        link = self.root / "alpha" / "escape"
        proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.outside)],
                              capture_output=True, text=True, creationflags=NO_WINDOW)
        if proc.returncode != 0:
            self.skipTest("cannot create a junction here: %s" % proc.stderr.strip())
        self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True,
                                               creationflags=NO_WINDOW))
        with self.assertRaisesRegex(ValueError, "SKILL_PATH_REFUSED"):
            server.read_skill("alpha/SKILL.md", "escape/secret.md")
        self.assertFalse(any(f.startswith("escape/") for f in server.read_skill("alpha/SKILL.md", "")["files"]))


class RelayChatSkills(unittest.TestCase):
    def test_table_lists_id_name_tags_and_one_line_description(self):
        rows = [{"skill_id": "a/SKILL.md", "name": "tdd", "tags": ["IMPORT: REVIEW REQUIRED"],
                 "description": "Test driven\ndevelopment flow.", "missing": False}]
        lines = relay_chat.skills_table(rows)
        self.assertIn("a/SKILL.md", lines[1])
        self.assertIn("IMPORT: REVIEW REQUIRED", lines[1])
        self.assertNotIn("\n", lines[1])
        self.assertIn("Test driven development flow.", lines[1])

    def test_usage_mentions_skill_commands(self):
        self.assertIn("skills <words", relay_chat.HOWTO + relay_chat.USAGE)
        self.assertIn("skill <skill_id>", relay_chat.HOWTO + relay_chat.USAGE)
