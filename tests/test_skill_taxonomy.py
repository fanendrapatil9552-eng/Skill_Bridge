import unittest
from unittest.mock import Mock, patch

import modules.career_recommender as career_recommender
import modules.skill_gap_analyzer as skill_gap_analyzer
from modules.skill_extractor import extract_skills


JAVA_DEVELOPER_SKILLS = (
    "Git",
    "Java",
    "JUnit",
    "REST APIs",
    "SQL",
    "Spring",
)
SPRING_COMPONENTS = (
    "Spring Boot",
    "Spring MVC",
    "Spring Security",
    "Spring Data",
)
UNRELATED_FRAMEWORKS = ("Hibernate", "Django", "Flask", "React", "Express")


def _skill_gap_connection():
    connection = Mock()
    role_cursor = Mock()
    role_cursor.fetchone.return_value = {"id": 1}
    skills_cursor = Mock()
    skills_cursor.fetchall.return_value = [
        {"skill_name": skill_name}
        for skill_name in JAVA_DEVELOPER_SKILLS
    ]
    connection.execute.side_effect = [role_cursor, skills_cursor]
    return connection


def _career_recommendation_connection():
    connection = Mock()
    query_cursor = Mock()
    query_cursor.fetchall.return_value = [
        {
            "id": 1,
            "role_name": "Java Developer",
            "skill_name": skill_name,
        }
        for skill_name in JAVA_DEVELOPER_SKILLS
    ]
    connection.execute.return_value = query_cursor
    return connection


class SpringSkillTaxonomyTests(unittest.TestCase):
    def test_spring_components_remain_distinct_and_season_is_not_a_skill(self):
        for component in SPRING_COMPONENTS:
            with self.subTest(component=component):
                detected = set(extract_skills(f"Skills: {component}"))
                self.assertIn(component, detected)
                self.assertNotIn("Spring", detected)

        self.assertIn("Spring", extract_skills("Skills: Spring"))
        self.assertIn("Spring", extract_skills("Spring Framework"))
        self.assertNotIn("Spring", extract_skills("spring season"))

    def test_spring_components_satisfy_java_developer_gap_and_recommendation(self):
        expected_skills = set(JAVA_DEVELOPER_SKILLS)
        resume_prefix = ["Java", "SQL", "REST APIs", "Git", "JUnit"]

        for component in SPRING_COMPONENTS:
            with self.subTest(component=component):
                resume_skills = resume_prefix + [component]
                gap_connection = _skill_gap_connection()
                with patch.object(
                    skill_gap_analyzer,
                    "get_connection",
                    return_value=gap_connection,
                ):
                    gap = skill_gap_analyzer.analyze_skill_gap(
                        resume_skills,
                        "Java Developer",
                    )

                self.assertEqual(set(gap["matched_skills"]), expected_skills)
                self.assertEqual(gap["missing_skills"], [])
                self.assertEqual(gap["match_percentage"], 100.0)

                recommendation_connection = _career_recommendation_connection()
                with patch.object(
                    career_recommender,
                    "get_connection",
                    return_value=recommendation_connection,
                ):
                    recommendations = career_recommender.recommend_careers(
                        resume_skills
                    )

                self.assertEqual(len(recommendations), 1)
                self.assertEqual(
                    recommendations[0]["career_role"],
                    "Java Developer",
                )
                self.assertEqual(
                    set(recommendations[0]["matched_skills"]),
                    expected_skills,
                )
                self.assertEqual(
                    recommendations[0]["missing_skills"],
                    [],
                )
                self.assertEqual(
                    recommendations[0]["match_percentage"],
                    100.0,
                )

    def test_unrelated_frameworks_do_not_satisfy_spring(self):
        resume_prefix = ["Java", "SQL", "REST APIs", "Git", "JUnit"]

        for framework in UNRELATED_FRAMEWORKS:
            with self.subTest(framework=framework):
                resume_skills = resume_prefix + [framework]
                gap_connection = _skill_gap_connection()
                with patch.object(
                    skill_gap_analyzer,
                    "get_connection",
                    return_value=gap_connection,
                ):
                    gap = skill_gap_analyzer.analyze_skill_gap(
                        resume_skills,
                        "Java Developer",
                    )

                self.assertNotIn("Spring", gap["matched_skills"])
                self.assertIn("Spring", gap["missing_skills"])
                self.assertEqual(gap["match_percentage"], 83.33)

                recommendation_connection = _career_recommendation_connection()
                with patch.object(
                    career_recommender,
                    "get_connection",
                    return_value=recommendation_connection,
                ):
                    recommendations = career_recommender.recommend_careers(
                        resume_skills
                    )

                self.assertNotIn(
                    "Spring",
                    recommendations[0]["matched_skills"],
                )
                self.assertIn(
                    "Spring",
                    recommendations[0]["missing_skills"],
                )
                self.assertEqual(
                    recommendations[0]["match_percentage"],
                    83.33,
                )


if __name__ == "__main__":
    unittest.main()
