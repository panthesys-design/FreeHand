import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "freehand-relay" / "SKILL.md"
ROUTE = ROOT / "skills" / "freehand-relay" / "references" / "select_route.py"
ROUTE_TEST = ROOT / "skills" / "freehand-relay" / "references" / "test_select_route.py"
LEGACY_REFERENCE = ROOT / "compatibility" / "legacy-freehand-relay-entry.md"

class CandidateSkillTests(unittest.TestCase):
    def test_one_canonical_skill_and_automatic_trigger(self):
        skill_files = list((ROOT / "skills").rglob("SKILL.md"))
        self.assertEqual(len(skill_files), 1)
        text = SKILL.read_text(encoding="utf-8-sig")
        frontmatter = re.match(r"---\s*\n(.*?)\n---", text, re.S).group(1)
        self.assertIn("name: freehand-relay", frontmatter)
        description = re.search(r"^description:\s*(.*)$", frontmatter, re.M).group(1).lower()
        self.assertIn("use automatically", description)
        self.assertIn("substantive brainworks workstation execution", description)

    def test_legacy_entry_is_a_pointer_not_a_second_instruction_set(self):
        self.assertTrue(LEGACY_REFERENCE.is_file())
        text = LEGACY_REFERENCE.read_text(encoding="utf-8").lower()
        self.assertIn("brainworks-freehand-relay@baileys-brainworks-local", text)
        self.assertIn("brainworks-freehand-relay@created-by-me-remote", text)
        self.assertIn("skills/freehand-relay/skill.md", text)
        self.assertIn("not a separately registered skill", text)
        self.assertNotRegex(text, r"https?://|\b(?:bearer|token|secret)\b|:\d{4,5}/mcp")
        self.assertEqual(len(list((ROOT / "skills").rglob("SKILL.md"))), 1)

    def test_route_and_recipe_ownership_are_explicit(self):
        text = SKILL.read_text(encoding="utf-8-sig").lower()
        self.assertIn("prefer freehand", text)
        self.assertIn("desktop commander as transport", text)
        self.assertIn("owner-approved recipes", text)
        self.assertIn("trusted receipt", text)
        self.assertIn("do not create arbitrary shell access", text)
        self.assertIn("list_devices", text)
        self.assertIn("device id", text)
        self.assertIn("do not guess a mapping", text)
        self.assertTrue(ROUTE.is_file())
        self.assertTrue(ROUTE_TEST.is_file())

    def test_candidate_does_not_publish_command_services(self):
        text = SKILL.read_text(encoding="utf-8-sig").lower()
        self.assertNotRegex(text, r"https?://|\b(?:bearer|token|secret)\b|:\d{4,5}/mcp")

if __name__ == "__main__":
    unittest.main(verbosity=2)
