"""Career recommendations based on resume skills and database career mappings."""

from contextlib import closing
from typing import Iterable, Optional

from database.db import get_connection
from modules.skill_extractor import expand_skill_implications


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
    """Return the top three career roles matching the resume skills.

    Database errors propagate so callers can distinguish failures from a
    valid result with no recommendations.
    """
    resume_skill_names = expand_skill_implications(
        _normalize_skills(resume_skills)
    )
    if not resume_skill_names:
        return []

    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT cr.id, cr.role_name, s.skill_name
            FROM career_roles AS cr
            LEFT JOIN career_skills AS cs
                ON cs.career_role_id = cr.id
            LEFT JOIN skills AS s
                ON s.id = cs.skill_id
            WHERE cr.role_name IS NOT NULL
            ORDER BY cr.role_name, s.skill_name
            """,
        ).fetchall()

        if not rows:
            return []

        roles_by_id = {}
        for row in rows:
            role_id = row["id"]
            role = roles_by_id.get(role_id)
            if role is None:
                role = {
                    "career_role": row["role_name"],
                    "required_skills": {},
                }
                roles_by_id[role_id] = role

            skill_name = row["skill_name"]
            if skill_name is not None:
                skill_name = skill_name.strip()
                if skill_name:
                    role["required_skills"].setdefault(
                        skill_name.casefold(),
                        skill_name,
                    )

        recommendations = []

        for role in roles_by_id.values():
            required_skills = role["required_skills"]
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

            if not matched_skills:
                continue

            total_required = len(required_skills)
            raw_match_percentage = (len(matched_skills) / total_required) * 100
            recommendations.append(
                (
                    raw_match_percentage,
                    {
                        "career_role": role["career_role"],
                        "matched_skills": matched_skills,
                        "missing_skills": missing_skills,
                        "match_percentage": round(raw_match_percentage, 2),
                    },
                )
            )

    recommendations.sort(
        key=lambda ranked_recommendation: (
            -ranked_recommendation[0],
            ranked_recommendation[1]["career_role"].casefold(),
        )
    )
    return [recommendation for _, recommendation in recommendations[:3]]