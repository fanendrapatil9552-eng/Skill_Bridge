"""Compare resume skills with the skills required for a career role."""

from contextlib import closing
import sqlite3
from typing import Iterable, Optional

from database.db import get_connection


def _normalize_skills(skills: Optional[Iterable[str]]) -> set[str]:
    """Convert a collection of skill names to lowercase unique values."""
    if not skills:
        return set()

    # A single skill string should be handled as one skill, not as characters.
    if isinstance(skills, str):
        skills = [skills]

    normalized = set()
    for skill in skills:
        if isinstance(skill, str) and skill.strip():
            normalized.add(skill.strip().casefold())
    return normalized


def analyze_skill_gap(resume_skills: Optional[Iterable[str]], selected_role: str) -> dict:
    """Return matched skills, missing skills, totals, and match percentage.

    The career role is matched case-insensitively against the existing database.
    Invalid or empty career roles and resume skill lists return a zero-result
    analysis rather than raising an application-level exception.
    """
    empty_result = {
        "matched_skills": [],
        "missing_skills": [],
        "total_required_skills": 0,
        "match_percentage": 0.0,
    }

    if not isinstance(selected_role, str) or not selected_role.strip():
        return empty_result

    resume_skill_names = _normalize_skills(resume_skills)

    try:
        with closing(get_connection()) as connection:
            role_row = connection.execute(
                """
                SELECT id
                FROM career_roles
                WHERE role_name = ? COLLATE NOCASE
                """,
                (selected_role.strip(),),
            ).fetchone()

            if role_row is None:
                return empty_result

            required_rows = connection.execute(
                """
                SELECT s.skill_name
                FROM career_skills AS cs
                INNER JOIN skills AS s ON s.id = cs.skill_id
                WHERE cs.career_role_id = ?
                ORDER BY s.skill_name
                """,
                (role_row["id"],),
            ).fetchall()

    except sqlite3.Error:
        # Database failures are reported as a safe empty analysis for callers.
        return empty_result

    required_skills = {}
    for row in required_rows:
        skill_name = row["skill_name"]
        required_skills[skill_name.strip().casefold()] = skill_name.strip()

    matched_skills = [
        skill_name
        for normalized_name, skill_name in required_skills.items()
        if normalized_name in resume_skill_names
    ]
    missing_skills = [
        skill_name
        for normalized_name, skill_name in required_skills.items()
        if normalized_name not in resume_skill_names
    ]

    total_required = len(required_skills)
    match_percentage = (
        round((len(matched_skills) / total_required) * 100, 2)
        if total_required
        else 0.0
    )

    return {
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "total_required_skills": total_required,
        "match_percentage": match_percentage,
    }