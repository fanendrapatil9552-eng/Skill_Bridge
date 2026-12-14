"""Generate a personalized, staged learning roadmap for missing career skills."""

from typing import Iterable, Optional


BEGINNER = "Beginner"
INTERMEDIATE = "Intermediate"
ADVANCED = "Advanced"
PRACTICAL_PROJECT = "Practical Project"


FOUNDATIONAL_SKILLS = {
    "python", "java", "c", "c++", "javascript", "html", "css", "sql",
    "mysql", "mongodb", "git", "excel", "statistics", "responsive design",
    "data visualization",
}

INTERMEDIATE_SKILLS = {
    "react", "flask", "django", "node.js", "spring", "pandas", "numpy",
    "power bi", "tableau", "rest apis", "junit", "machine learning",
    "natural language processing", "accessibility",
}

ADVANCED_SKILLS = {
    "deep learning", "tensorflow", "pytorch", "docker", "aws",
    "system design", "llm apis", "ai",
}


SKILL_DETAILS = {
    "python": ("Learn Python syntax, functions, modules, and file handling.", "2 weeks"),
    "java": ("Study Java syntax, object-oriented programming, and collections.", "3 weeks"),
    "c": ("Learn C fundamentals, pointers, memory management, and data structures.", "3 weeks"),
    "c++": ("Study C++ syntax, classes, templates, STL, and memory management.", "3 weeks"),
    "javascript": ("Learn JavaScript syntax, DOM manipulation, events, and asynchronous code.", "3 weeks"),
    "html": ("Learn semantic HTML, forms, tables, and accessibility basics.", "1 week"),
    "css": ("Study selectors, box model, flexbox, grid, and responsive layouts.", "2 weeks"),
    "react": ("Build component-based interfaces using props, state, hooks, and routing.", "3 weeks"),
    "flask": ("Create Flask routes, templates, forms, and RESTful applications.", "2 weeks"),
    "django": ("Learn Django models, views, templates, authentication, and ORM usage.", "3 weeks"),
    "sql": ("Learn database queries, joins, grouping, indexes, and transactions.", "2 weeks"),
    "mysql": ("Practice MySQL schema design, queries, and database administration basics.", "2 weeks"),
    "mongodb": ("Learn MongoDB documents, collections, CRUD operations, and indexing.", "2 weeks"),
    "numpy": ("Study NumPy arrays, broadcasting, aggregation, and numerical operations.", "1 week"),
    "pandas": ("Learn DataFrames, data cleaning, filtering, grouping, and transformations.", "2 weeks"),
    "machine learning": ("Study supervised learning, model evaluation, and scikit-learn workflows.", "4 weeks"),
    "deep learning": ("Learn neural networks, training, optimization, and model validation.", "5 weeks"),
    "ai": ("Study AI concepts, automation, model selection, and responsible AI.", "3 weeks"),
    "data science": ("Learn the data science workflow, analysis, visualization, and reporting.", "4 weeks"),
    "git": ("Practice branching, merging, commits, pull requests, and collaboration.", "1 week"),
    "aws": ("Study AWS core services, IAM, hosting, storage, and cloud deployment.", "3 weeks"),
    "spring": ("Learn Spring Boot APIs, dependency injection, and database integration.", "3 weeks"),
    "node.js": ("Build server applications using modules, Express, APIs, and middleware.", "3 weeks"),
    "rest apis": ("Learn HTTP methods, API design, authentication, and JSON integration.", "2 weeks"),
    "docker": ("Study containers, images, Dockerfiles, volumes, and compose workflows.", "2 weeks"),
    "system design": ("Learn scalability, caching, load balancing, databases, and trade-offs.", "4 weeks"),
}


def _normalize_skills(missing_skills: Optional[Iterable[str]]) -> list[str]:
    """Clean and deduplicate missing skills while preserving their names."""
    if not missing_skills:
        return []
    if isinstance(missing_skills, str):
        missing_skills = [missing_skills]

    unique_skills = {}
    for skill in missing_skills:
        if isinstance(skill, str) and skill.strip():
            cleaned_name = skill.strip()
            unique_skills.setdefault(cleaned_name.casefold(), cleaned_name)
    return list(unique_skills.values())


def generate_learning_roadmap(
    missing_skills: Optional[Iterable[str]],
    career_role: str,
) -> dict:
    """Generate an ordered Beginner-to-Project learning roadmap."""
    stages = {
        BEGINNER: [],
        INTERMEDIATE: [],
        ADVANCED: [],
        PRACTICAL_PROJECT: [],
    }

    if not isinstance(career_role, str) or not career_role.strip():
        return {"career_role": "", "roadmap": stages}

    role_name = career_role.strip()
    skills = _normalize_skills(missing_skills)

    if not skills:
        return {"career_role": role_name, "roadmap": stages}

    for skill in skills:
        normalized_name = skill.casefold()

        if normalized_name in FOUNDATIONAL_SKILLS:
            stage = BEGINNER
        elif normalized_name in ADVANCED_SKILLS:
            stage = ADVANCED
        else:
            stage = INTERMEDIATE

        description, duration = SKILL_DETAILS.get(
            normalized_name,
            (f"Learn the core concepts and practical applications of {skill}.", "2 weeks"),
        )

        stages[stage].append(
            {
                "topic": skill,
                "description": description,
                "estimated_duration": duration,
                "learning_stage": stage,
            }
        )

    # A final role-specific project reinforces all skills from the roadmap.
    stages[PRACTICAL_PROJECT].append(
        {
            "topic": f"{role_name} Portfolio Project",
            "description": (
                f"Build and document a complete portfolio project that uses the "
                f"roadmap skills and demonstrates job-ready work for a {role_name}."
            ),
            "estimated_duration": "4 weeks",
            "learning_stage": PRACTICAL_PROJECT,
        }
    )

    return {
        "career_role": role_name,
        "roadmap": stages,
    }