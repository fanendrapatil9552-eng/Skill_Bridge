import unittest
from contextlib import closing
from pathlib import Path
import tempfile
from unittest.mock import patch

import database.db as database_db
from modules.skill_extractor import TECHNICAL_SKILLS, extract_skills


NEGATIVE_SAMPLES = {
    "Accessibility": "accessible design",
    "CSS": "success",
    "Data Visualization": "visual data",
    "Deep Learning": "driver's DL",
    "Django": "djangos",
    "Docker": "dockers",
    "Excel": "excellent",
    "Flask": "flasker",
    "Git": "GitHub and GitLab",
    "HTML": "XHTML",
    "Java": "JavaScript",
    "JavaScript": "Java",
    "JUnit": "unit testing",
    "LLM APIs": "large language models",
    "Machine Learning": "500 ml",
    "Natural Language Processing": "natural language",
    "Node.js": "Node runtime",
    "NumPy": "numbered arrays",
    "Pandas": "panda bears",
    "Power BI": "power supply",
    "Python": "pythonette",
    "PyTorch": "torch",
    "React": "reactions",
    "Responsive Design": "responsive interface",
    "REST APIs": "REST service",
    "Spring": "spring season",
    "SQL": "MySQL, PostgreSQL, and NoSQL",
    "Statistics": "statistical analysis",
    "System Design": "system requirements",
    "Tableau": "table",
    "TensorFlow": "tensor calculation",
}


class SkillExtractorTests(unittest.TestCase):
    def seeded_database_skills(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "seeded-skills.db"
            with patch.object(database_db, "DATABASE_PATH", database_path):
                database_db.initialize_database()
                with closing(database_db.get_connection()) as connection:
                    rows = connection.execute(
                        "SELECT skill_name FROM skills ORDER BY skill_name"
                    ).fetchall()
            return [row["skill_name"] for row in rows]

    def test_every_seeded_database_skill_has_a_detection_rule(self):
        seeded_skills = self.seeded_database_skills()

        self.assertEqual(len(seeded_skills), 31)
        self.assertLessEqual(set(seeded_skills), set(TECHNICAL_SKILLS))

    def test_every_seeded_database_skill_is_detectable_by_its_canonical_name(self):
        for skill_name in self.seeded_database_skills():
            with self.subTest(skill=skill_name):
                self.assertIn(
                    skill_name,
                    extract_skills(f"Technical Skills: {skill_name}"),
                )

    def test_database_skills_do_not_match_near_miss_terms(self):
        self.assertEqual(set(NEGATIVE_SAMPLES), set(self.seeded_database_skills()))

        for skill_name, sample in NEGATIVE_SAMPLES.items():
            with self.subTest(skill=skill_name, sample=sample):
                self.assertNotIn(skill_name, extract_skills(sample))

    def test_verified_spelling_variants_map_to_canonical_names(self):
        aliases = {
            "Accessibility": "web accessibility",
            "CSS": "CSS3",
            "Data Visualization": "data visualisation",
            "Deep Learning": "deep-learning",
            "HTML": "HTML5",
            "JavaScript": "Java Script",
            "LLM APIs": "Large Language Model APIs",
            "Machine Learning": "machine_learning",
            "MongoDB": "Mongo DB",
            "MySQL": "My SQL",
            "Node.js": "NodeJS",
            "NumPy": "Num Py",
            "Power BI": "Power-BI",
            "PyTorch": "Py Torch",
            "React": "React.js",
            "Responsive Design": "responsive-design",
            "REST APIs": "RESTful API",
            "SQL": "Structured Query Language",
            "Spring": "Spring Framework",
            "TensorFlow": "Tensor Flow",
        }

        for canonical_name, alias in aliases.items():
            with self.subTest(canonical=canonical_name, alias=alias):
                self.assertIn(canonical_name, extract_skills(alias))

    def test_related_frameworks_do_not_imply_spring_or_docker(self):
        for phrase, distinct_skill in (
            ("Spring Boot", "Spring Boot"),
            ("Spring MVC", "Spring MVC"),
            ("Spring Security", "Spring Security"),
            ("Spring Data", "Spring Data"),
            ("Docker Compose", "Docker Compose"),
            ("docker-compose", "Docker Compose"),
        ):
            with self.subTest(phrase=phrase):
                detected = set(extract_skills(phrase))
                self.assertIn(distinct_skill, detected)
                self.assertNotIn("Spring", detected)
                self.assertNotIn("Docker", detected)

        self.assertIn("Spring", extract_skills("Skills: Spring"))
        self.assertIn("Spring", extract_skills("Spring Framework"))
        self.assertIn("Docker", extract_skills("Skills: Docker"))

    def test_llm_and_nlp_patterns_require_their_specific_concepts(self):
        self.assertIn("LLM APIs", extract_skills("LLM API integration"))
        self.assertIn(
            "LLM APIs",
            extract_skills("Large Language Model APIs"),
        )
        self.assertNotIn(
            "LLM APIs",
            extract_skills("Large language models and their capabilities"),
        )

        self.assertIn(
            "Natural Language Processing",
            extract_skills("Natural Language Processing projects"),
        )
        self.assertIn(
            "Natural Language Processing",
            extract_skills("Skills: NLP"),
        )
        self.assertNotIn(
            "Natural Language Processing",
            extract_skills("Natural language support"),
        )
        self.assertNotIn(
            "Natural Language Processing",
            extract_skills("NLP"),
        )

    def test_short_aliases_require_technical_or_skill_context(self):
        contextual_resume = "Technical Skills: C, ML, DL, AI, NLP"
        detected = set(extract_skills(contextual_resume))
        self.assertTrue(
            {
                "C",
                "Machine Learning",
                "Deep Learning",
                "AI",
                "Natural Language Processing",
            }.issubset(detected)
        )

        ambiguous_text = (
            "Grade C; filled a 500 ml bottle; "
            "driver's DL; Adobe Illustrator (AI)."
        )
        ambiguous_detected = set(extract_skills(ambiguous_text))
        self.assertTrue(
            {
                "C",
                "Machine Learning",
                "Deep Learning",
                "AI",
            }.isdisjoint(ambiguous_detected)
        )

    def test_long_skill_lists_recognize_contextual_aliases(self):
        skill_list = (
            "Skills: Python, JavaScript, Django, Flask, React, SQL, Docker, AWS, "
        )
        self.assertIn("Machine Learning", extract_skills(skill_list + "ML"))

        for alias, skill_name in (
            ("AI", "AI"),
            ("DL", "Deep Learning"),
            ("NLP", "Natural Language Processing"),
        ):
            with self.subTest(alias=alias):
                self.assertIn(
                    skill_name,
                    extract_skills(skill_list + alias),
                )

    def test_contextual_aliases_do_not_borrow_context_from_prior_paragraph(self):
        resume_text = (
            "Skills: Python, JavaScript, Django, Flask, React, SQL, Docker, AWS\n"
            "Interests: ML, AI, DL, NLP"
        )
        detected = set(extract_skills(resume_text))
        self.assertTrue(
            {
                "Machine Learning",
                "AI",
                "Deep Learning",
                "Natural Language Processing",
            }.isdisjoint(detected)
        )

    def test_ambiguous_abbreviations_do_not_borrow_later_skill_context(self):
        ambiguous_cases = (
            ("500 ml water bottle", "Machine Learning"),
            ("Driving Licence (DL)", "Deep Learning"),
            ("Grade C", "C"),
            ("Adobe Illustrator (AI)", "AI"),
        )
        for phrase, skill_name in ambiguous_cases:
            for resume_text in (phrase, f"{phrase}. Skills: Python"):
                with self.subTest(resume_text=resume_text, skill=skill_name):
                    self.assertNotIn(skill_name, extract_skills(resume_text))

    def test_unrelated_technical_context_does_not_disambiguate_short_terms(self):
        ambiguous_cases = (
            ("500 ml water bottle near deep learning materials", "Machine Learning"),
            ("Driving Licence (DL) alongside machine learning", "Deep Learning"),
            ("Grade C before algorithm discussions", "C"),
            ("Adobe Illustrator (AI) model training", "AI"),
        )
        for resume_text, skill_name in ambiguous_cases:
            with self.subTest(resume_text=resume_text, skill=skill_name):
                self.assertNotIn(skill_name, extract_skills(resume_text))

    def test_explicit_full_skill_names_remain_detectable(self):
        resume_text = (
            "Machine Learning; Deep Learning; Artificial Intelligence; "
            "Natural Language Processing; programming language C"
        )
        detected = set(extract_skills(resume_text))

        self.assertTrue(
            {
                "Machine Learning",
                "Deep Learning",
                "AI",
                "Natural Language Processing",
                "C",
            }.issubset(detected)
        )
        self.assertIn("C", extract_skills("C programming"))

    def test_related_technologies_remain_distinct(self):
        detected = set(
            extract_skills("JavaScript, MySQL, GitHub, GitLab, and C++")
        )

        self.assertIn("JavaScript", detected)
        self.assertIn("MySQL", detected)
        self.assertIn("GitHub", detected)
        self.assertIn("GitLab", detected)
        self.assertIn("C++", detected)
        self.assertNotIn("Java", detected)
        self.assertNotIn("SQL", detected)
        self.assertNotIn("Git", detected)
        self.assertNotIn("C", detected)

    def test_existing_extractor_skills_remain_available_and_duplicates_are_removed(self):
        resume_text = """\
Skills: Python, Java, C, C++, JavaScript, HTML5, CSS3, React.js, Flask,
Django, SQL, MySQL, MongoDB, Num Py, Pandas, Machine Learning, Deep Learning,
Artificial Intelligence, Data Science, Git, GitHub, GitLab, AWS. Python Python.
"""
        detected = set(extract_skills(resume_text))

        self.assertTrue(
            {
                "Python",
                "Java",
                "C",
                "C++",
                "JavaScript",
                "HTML",
                "CSS",
                "React",
                "Flask",
                "Django",
                "SQL",
                "MySQL",
                "MongoDB",
                "NumPy",
                "Pandas",
                "Machine Learning",
                "Deep Learning",
                "AI",
                "Data Science",
                "Git",
                "GitHub",
                "GitLab",
                "AWS",
            }.issubset(detected)
        )
        self.assertEqual(extract_skills("Python Python"), ["Python"])

    def test_empty_and_non_string_input_returns_no_skills(self):
        for resume_text in (None, "", "  \n ", 123):
            with self.subTest(resume_text=resume_text):
                self.assertEqual(extract_skills(resume_text), [])


if __name__ == "__main__":
    unittest.main()
