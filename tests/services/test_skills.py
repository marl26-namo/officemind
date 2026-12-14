"""The assistant's skills: a long, useful list, with search and groups."""
import unittest

from app.services import skills


class SkillListTests(unittest.TestCase):
    def test_there_are_many_skills_and_they_are_unique(self):
        self.assertGreaterEqual(len(skills.SKILLS), 20)
        keys = [skill.key for skill in skills.SKILLS]
        self.assertEqual(len(keys), len(set(keys)))
        names = [skill.name for skill in skills.SKILLS]
        self.assertEqual(len(names), len(set(names)))

    def test_every_skill_has_a_group_a_hint_and_a_prompt(self):
        for skill in skills.SKILLS:
            with self.subTest(skill=skill.key):
                self.assertIn(skill.group, skills.GROUPS)
                self.assertGreater(len(skill.hint), 10)
                self.assertGreater(len(skill.prompt), 20)
                self.assertTrue(skill.icon)

    def test_every_group_has_skills(self):
        for group, items in skills.grouped():
            self.assertTrue(items, group)
        self.assertEqual([group for group, _ in skills.grouped()], list(skills.GROUPS))

    def test_search_finds_a_skill_by_its_words(self):
        self.assertEqual([s.key for s in skills.search("invoice")], [])
        found = [s.key for s in skills.search("minutes")]
        self.assertIn("meeting_minutes", found)
        self.assertEqual(len(skills.search("")), len(skills.SKILLS))
        self.assertIn("approval_flow", [s.key for s in skills.search("approve")])

    def test_get_and_prompt_for(self):
        skill = skills.get("report")
        self.assertIsNotNone(skill)
        self.assertEqual(skills.prompt_for("report"), skill.prompt)
        self.assertIsNone(skills.get("not a skill"))
        self.assertEqual(skills.prompt_for("not a skill"), "")


if __name__ == "__main__":
    unittest.main()
