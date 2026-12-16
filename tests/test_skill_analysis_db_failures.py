import sqlite3
import unittest
from unittest.mock import Mock, patch

import modules.career_recommender as career_recommender
import modules.skill_gap_analyzer as skill_gap_analyzer


class SkillAnalysisDatabaseFailureTests(unittest.TestCase):
    def test_skill_gap_propagates_get_connection_failure(self):
        with patch.object(
            skill_gap_analyzer,
            "get_connection",
            side_effect=sqlite3.OperationalError(
                "injected connection failure"
            ),
        ):
            with self.assertRaisesRegex(
                sqlite3.OperationalError,
                "injected connection failure",
            ):
                skill_gap_analyzer.analyze_skill_gap(
                    ["Python"],
                    "Python Developer",
                )

    def test_recommender_propagates_get_connection_failure(self):
        with patch.object(
            career_recommender,
            "get_connection",
            side_effect=sqlite3.OperationalError(
                "injected connection failure"
            ),
        ):
            with self.assertRaisesRegex(
                sqlite3.OperationalError,
                "injected connection failure",
            ):
                career_recommender.recommend_careers(["Python"])

    def test_skill_gap_propagates_required_skill_read_failure(self):
        connection = Mock()
        role_cursor = Mock()
        role_cursor.fetchone.return_value = {"id": 1}
        connection.execute.side_effect = [
            role_cursor,
            sqlite3.OperationalError("injected database read failure"),
        ]

        with patch.object(
            skill_gap_analyzer,
            "get_connection",
            return_value=connection,
        ):
            with self.assertRaisesRegex(
                sqlite3.OperationalError,
                "injected database read failure",
            ):
                skill_gap_analyzer.analyze_skill_gap(
                    ["Python"],
                    "Python Developer",
                )

        connection.close.assert_called_once_with()

    def test_recommender_propagates_role_skill_read_failure(self):
        connection = Mock()
        connection.execute.side_effect = sqlite3.OperationalError(
            "injected database read failure"
        )

        with patch.object(
            career_recommender,
            "get_connection",
            return_value=connection,
        ):
            with self.assertRaisesRegex(
                sqlite3.OperationalError,
                "injected database read failure",
            ):
                career_recommender.recommend_careers(["Python"])

        connection.close.assert_called_once_with()
        connection.execute.assert_called_once()

    def test_unknown_role_remains_a_valid_empty_gap_result(self):
        connection = Mock()
        role_cursor = Mock()
        role_cursor.fetchone.return_value = None
        connection.execute.return_value = role_cursor

        with patch.object(
            skill_gap_analyzer,
            "get_connection",
            return_value=connection,
        ):
            result = skill_gap_analyzer.analyze_skill_gap(
                ["Python"],
                "Unknown Role",
            )

        self.assertEqual(
            result,
            {
                "matched_skills": [],
                "missing_skills": [],
                "total_required_skills": 0,
                "match_percentage": 0.0,
            },
        )
        connection.execute.assert_called_once()
        connection.close.assert_called_once_with()

    def test_valid_role_without_mapped_skills_remains_a_zero_result(self):
        connection = Mock()
        role_cursor = Mock()
        role_cursor.fetchone.return_value = {"id": 1}
        required_cursor = Mock()
        required_cursor.fetchall.return_value = []
        connection.execute.side_effect = [role_cursor, required_cursor]

        with patch.object(
            skill_gap_analyzer,
            "get_connection",
            return_value=connection,
        ):
            result = skill_gap_analyzer.analyze_skill_gap(
                ["Python"],
                "Python Developer",
            )

        self.assertEqual(
            result,
            {
                "matched_skills": [],
                "missing_skills": [],
                "total_required_skills": 0,
                "match_percentage": 0.0,
            },
        )
        connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
