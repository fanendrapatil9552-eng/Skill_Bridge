"""Career recommendations based on resume skills and database career mappings."""

from contextlib import closing
import sqlite3
from typing import Iterable, Optional

from database.db import get_connection


def _normalize_skills(skills: Optional[Iterable[str]]) -> set[str]:
    """Normalize resume skills into a set of unique lowercase values."""
    if not skills:
        return set()

    # Accept a single string as well as a list or tuple of skill names.
    if isinstance(skills, str):
        skills = [skills]

    normalized = set()
    for skill in skills:
        if isinstance(skill, str) and skill.strip():
            normalized.add(skill.strip().casefold())
    return normalized


def recommend_careers(resume_skills: Optional[Iterable[str]]) -> list[dict]:
    """Return the top three career roles matching the resume skills."""
    resume_skill_names = _normalize_skills(resume_skills)
    if not resume_skill_names:
        return []

    try:
        with closing(get_connection()) as connection:
            role_rows = connection.execute(
                """
                SELECT id, role_name
                FROM career_roles
                WHERE role_name IS NOT NULL
                ORDER BY role_name
                """,
            ).fetchall()

            if not role_rows:
                return []

            recommendations = []

            for role_row in role_rows:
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

                # Preserve database skill names and remove duplicate names.
                required_skills = {}
                for row in required_rows:
                    skill_name = row["skill_name"].strip()
                    if skill_name:
                        required_skills[skill_name.casefold()] = skill_name

                if not required_skills:
                    continue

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
                match_percentage = round(
                    (len(matched_skills) / total_required) * 100,
                    2,
                )

                recommendations.append(
                    {
                        "career_role": role_row["role_name"],
                        "matched_skills": matched_skills,
                        "missing_skills": missing_skills,
                        "match_percentage": match_percentage,
                    }
                )

    except sqlite3.Error:
        # Database failures should return no recommendations instead of partial
        # or misleading career results.
        return []

    recommendations.sort(
        key=lambda recommendation: (
            -recommendation["match_percentage"],
            recommendation["career_role"].casefold(),
        )
    )
    return recommendations[:3]