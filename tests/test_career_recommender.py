import unittest
from unittest.mock import Mock, patch

import modules.career_recommender as career_recommender
import modules.skill_gap_analyzer as skill_gap_analyzer


JAVA_DEVELOPER_SKILLS = (
    "Git",
    "Java",
    "JUnit",
    "REST APIs",
    "SQL",
    "Spring",
)


def _recommendation_connection(role_skills):
    connection = Mock()
    query_cursor = Mock()
    rows = []
    for role_id, (role_name, required_skills) in enumerate(
        role_skills.items(),
        start=1,
    ):
        if required_skills:
            rows.extend(
                {
                    "id": role_id,
                    "role_name": role_name,
                    "skill_name": skill_name,
                }
                for skill_name in required_skills
            )
        else:
            rows.append(
                {
                    "id": role_id,
                    "role_name": role_name,
                    "skill_name": None,
                }
            )
    query_cursor.fetchall.return_value = rows
    connection.execute.return_value = query_cursor
    return connection


def _skill_gap_connection(required_skills):
    connection = Mock()
    role_cursor = Mock()
    role_cursor.fetchone.return_value = {"id": 1}
    skills_cursor = Mock()
    skills_cursor.fetchall.return_value = [
        {"skill_name": skill_name}
        for skill_name in required_skills
    ]
    connection.execute.side_effect = [role_cursor, skills_cursor]
    return connection


class CareerRecommendationTests(unittest.TestCase):
    def test_percentage_rounding_preserves_python_round_behavior(self):
        required_skills = ["Python"] + [
            f"Other Skill {index}" for index in range(31)
        ]
        connection = _recommendation_connection(
            {"Python Developer": required_skills}
        )
        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            recommendations = career_recommender.recommend_careers(["Python"])

        self.assertEqual(recommendations[0]["match_percentage"], 3.12)

    def test_raw_percentage_ranking_precedes_displayed_percentage_tie(self):
        larger_score_catalog = ["Python"] + [
            f"Larger Skill {index}" for index in range(2998)
        ]
        smaller_score_catalog = ["Python"] + [
            f"Smaller Skill {index}" for index in range(2999)
        ]
        connection = _recommendation_connection(
            {
                "Zulu Larger": larger_score_catalog,
                "Alpha Smaller": smaller_score_catalog,
            }
        )
        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            recommendations = career_recommender.recommend_careers(["Python"])

        self.assertEqual(
            [recommendation["career_role"] for recommendation in recommendations],
            ["Zulu Larger", "Alpha Smaller"],
        )
        self.assertEqual(
            [recommendation["match_percentage"] for recommendation in recommendations],
            [0.03, 0.03],
        )

    def test_exact_equal_scores_use_case_insensitive_role_name_tie_break(self):
        connection = _recommendation_connection(
            {
                "Zulu Role": ("Python", "SQL"),
                "alpha role": ("Python", "SQL"),
                "Middle Role": ("Python", "SQL"),
            }
        )
        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            recommendations = career_recommender.recommend_careers(["Python"])

        self.assertEqual(
            [recommendation["career_role"] for recommendation in recommendations],
            ["alpha role", "Middle Role", "Zulu Role"],
        )

    def test_duplicate_and_mixed_case_resume_and_required_skills_are_deduplicated(self):
        connection = _recommendation_connection(
            {"Python Developer": ("Python", "python", "SQL")}
        )
        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            recommendations = career_recommender.recommend_careers(
                ["Python", "python", " PYTHON "]
            )

        self.assertEqual(len(recommendations), 1)
        self.assertEqual(recommendations[0]["matched_skills"], ["Python"])
        self.assertEqual(recommendations[0]["missing_skills"], ["SQL"])
        self.assertEqual(recommendations[0]["match_percentage"], 50.0)

    def test_skill_gap_percentage_rounding_preserves_python_round_behavior(self):
        required_skills = ["Python"] + [
            f"Other Skill {index}" for index in range(31)
        ]
        connection = _skill_gap_connection(required_skills)
        with patch.object(
            skill_gap_analyzer,
            "get_connection",
            return_value=connection,
        ):
            gap = skill_gap_analyzer.analyze_skill_gap(
                ["Python"],
                "Python Developer",
            )

        self.assertEqual(gap["match_percentage"], 3.12)

    def test_skill_gap_deduplicates_mixed_case_resume_and_required_skills(self):
        connection = _skill_gap_connection(
            ("Python", "python", "SQL")
        )
        with patch.object(
            skill_gap_analyzer,
            "get_connection",
            return_value=connection,
        ):
            gap = skill_gap_analyzer.analyze_skill_gap(
                ["Python", "python", " PYTHON "],
                "Python Developer",
            )

        self.assertEqual(gap["total_required_skills"], 2)
        self.assertEqual(gap["matched_skills"], ["Python"])
        self.assertEqual(gap["missing_skills"], ["SQL"])
        self.assertEqual(gap["match_percentage"], 50.0)

    def test_none_and_empty_skill_inputs_return_no_recommendations(self):
        with patch.object(career_recommender, "get_connection") as get_connection:
            self.assertEqual(career_recommender.recommend_careers(None), [])
            self.assertEqual(career_recommender.recommend_careers([]), [])

        get_connection.assert_not_called()

    def test_unmapped_cpp_skill_returns_no_recommendations(self):
        connection = _recommendation_connection(
            {
                "Java Developer": JAVA_DEVELOPER_SKILLS,
                "Python Developer": ("Django", "Flask", "Git", "Python", "SQL"),
                "Unmapped Role": (),
            }
        )
        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            recommendations = career_recommender.recommend_careers(["C++"])

        self.assertEqual(recommendations, [])

    def test_mixed_matches_keep_positive_scores_order_and_top_three(self):
        connection = _recommendation_connection(
            {
                "Alpha Specialist": ("Python",),
                "Beta Engineer": ("Python", "SQL"),
                "Gamma Engineer": ("Python", "Git"),
                "Delta Analyst": ("SQL",),
                "Omega Engineer": ("Python", "SQL", "Git", "React"),
                "Unmapped Role": (),
            }
        )
        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            recommendations = career_recommender.recommend_careers(["Python"])

        self.assertEqual(
            [recommendation["career_role"] for recommendation in recommendations],
            ["Alpha Specialist", "Beta Engineer", "Gamma Engineer"],
        )
        self.assertEqual(
            [recommendation["match_percentage"] for recommendation in recommendations],
            [100.0, 50.0, 50.0],
        )
        self.assertTrue(
            all(recommendation["matched_skills"] for recommendation in recommendations)
        )
        self.assertEqual(connection.execute.call_count, 1)

    def test_positive_match_is_retained_even_if_rounded_percentage_is_zero(self):
        required_skills = ["Python"] + [
            f"Other Skill {index}"
            for index in range(20_000)
        ]
        connection = _recommendation_connection(
            {"Large Catalog Role": required_skills}
        )
        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            recommendations = career_recommender.recommend_careers(["Python"])

        self.assertEqual(len(recommendations), 1)
        self.assertEqual(recommendations[0]["matched_skills"], ["Python"])
        self.assertEqual(recommendations[0]["match_percentage"], 0.0)

    def test_unmapped_cpp_keeps_selected_role_gap_at_zero_with_missing_skills(self):
        connection = _skill_gap_connection(JAVA_DEVELOPER_SKILLS)
        with patch.object(
            skill_gap_analyzer,
            "get_connection",
            return_value=connection,
        ):
            gap = skill_gap_analyzer.analyze_skill_gap(
                ["C++"],
                "Java Developer",
            )

        self.assertEqual(gap["matched_skills"], [])
        self.assertEqual(set(gap["missing_skills"]), set(JAVA_DEVELOPER_SKILLS))
        self.assertEqual(gap["total_required_skills"], len(JAVA_DEVELOPER_SKILLS))
        self.assertEqual(gap["match_percentage"], 0.0)


if __name__ == "__main__":
    unittest.main()
