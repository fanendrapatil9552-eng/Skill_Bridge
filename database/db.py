"""SQLite database setup and connection helpers for SkillBridge AI."""

from contextlib import closing
import sqlite3
from pathlib import Path


# Store the SQLite file inside this database package.
DATABASE_PATH = Path(__file__).resolve().parent / "skillbridge.db"


def get_connection() -> sqlite3.Connection:
    """Create and return a reusable SQLite connection."""
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database() -> None:
    """Create tables and seed career role data when needed."""
    schema = """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS resumes (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL,
        filename TEXT NOT NULL,
        extracted_text TEXT,
        uploaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS skills (
        id INTEGER PRIMARY KEY,
        skill_name TEXT NOT NULL UNIQUE,
        category TEXT
    );

    CREATE TABLE IF NOT EXISTS career_roles (
        id INTEGER PRIMARY KEY,
        role_name TEXT NOT NULL UNIQUE,
        description TEXT
    );

    CREATE TABLE IF NOT EXISTS career_skills (
        id INTEGER PRIMARY KEY,
        career_role_id INTEGER NOT NULL,
        skill_id INTEGER NOT NULL,
        importance TEXT NOT NULL DEFAULT 'required',
        FOREIGN KEY (career_role_id) REFERENCES career_roles(id) ON DELETE CASCADE,
        FOREIGN KEY (skill_id) REFERENCES skills(id) ON DELETE CASCADE,
        UNIQUE (career_role_id, skill_id)
    );

    CREATE TABLE IF NOT EXISTS analysis_results (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL,
        career_role_id INTEGER NOT NULL,
        match_percentage REAL NOT NULL,
        matched_skills TEXT NOT NULL,
        missing_skills TEXT NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (career_role_id) REFERENCES career_roles(id) ON DELETE CASCADE
    );
    """

    career_roles = [
        ("Python Developer", "Develops scalable Python applications and backend services."),
        ("Java Developer", "Builds Java applications and enterprise software systems."),
        ("Full Stack Developer", "Develops complete web applications across frontend and backend."),
        ("Data Analyst", "Analyzes data to discover trends and support decisions."),
        ("Data Scientist", "Builds statistical models and extracts insights from data."),
        ("Machine Learning Engineer", "Creates, trains, and deploys machine learning systems."),
        ("AI Engineer", "Develops AI applications using machine learning and intelligent systems."),
        ("Frontend Developer", "Creates responsive, accessible user interfaces."),
        ("Backend Developer", "Develops server-side application logic and APIs."),
        ("Web Developer", "Builds and maintains websites and web applications."),
    ]

    role_skills = {
        "Python Developer": {
            "Python": "language",
            "SQL": "database",
            "Django": "framework",
            "Flask": "framework",
            "REST APIs": "backend",
            "Git": "tool",
        },
        "Java Developer": {
            "Java": "language",
            "Spring": "framework",
            "SQL": "database",
            "REST APIs": "backend",
            "Git": "tool",
            "JUnit": "testing",
        },
        "Full Stack Developer": {
            "HTML": "frontend",
            "CSS": "frontend",
            "JavaScript": "language",
            "React": "framework",
            "Node.js": "backend",
            "SQL": "database",
            "Git": "tool",
            "REST APIs": "backend",
        },
        "Data Analyst": {
            "SQL": "database",
            "Excel": "tool",
            "Python": "language",
            "Statistics": "analytics",
            "Power BI": "visualization",
            "Tableau": "visualization",
            "Data Visualization": "analytics",
        },
        "Data Scientist": {
            "Python": "language",
            "SQL": "database",
            "Statistics": "analytics",
            "Machine Learning": "ai",
            "Pandas": "library",
            "NumPy": "library",
            "Data Visualization": "analytics",
        },
        "Machine Learning Engineer": {
            "Python": "language",
            "Machine Learning": "ai",
            "Deep Learning": "ai",
            "TensorFlow": "library",
            "PyTorch": "library",
            "SQL": "database",
            "Docker": "tool",
            "Git": "tool",
        },
        "AI Engineer": {
            "Python": "language",
            "Machine Learning": "ai",
            "Deep Learning": "ai",
            "Natural Language Processing": "ai",
            "TensorFlow": "library",
            "PyTorch": "library",
            "LLM APIs": "ai",
            "Docker": "tool",
        },
        "Frontend Developer": {
            "HTML": "frontend",
            "CSS": "frontend",
            "JavaScript": "language",
            "React": "framework",
            "Responsive Design": "frontend",
            "Git": "tool",
            "Accessibility": "frontend",
        },
        "Backend Developer": {
            "Python": "language",
            "Java": "language",
            "SQL": "database",
            "REST APIs": "backend",
            "Docker": "tool",
            "Git": "tool",
            "System Design": "architecture",
        },
        "Web Developer": {
            "HTML": "frontend",
            "CSS": "frontend",
            "JavaScript": "language",
            "React": "framework",
            "Node.js": "backend",
            "SQL": "database",
            "Git": "tool",
        },
    }

    try:
        with closing(get_connection()) as connection:
            with connection:
                connection.executescript(schema)

                connection.executemany(
                    "INSERT OR IGNORE INTO career_roles (role_name, description) VALUES (?, ?)",
                    career_roles,
                )

                for role_name, skills in role_skills.items():
                    connection.execute(
                        "INSERT OR IGNORE INTO career_roles (role_name) VALUES (?)",
                        (role_name,),
                    )

                    role_row = connection.execute(
                        "SELECT id FROM career_roles WHERE role_name = ?",
                        (role_name,),
                    ).fetchone()

                    if role_row is None:
                        continue

                    for skill_name, category in skills.items():
                        connection.execute(
                            "INSERT OR IGNORE INTO skills (skill_name, category) VALUES (?, ?)",
                            (skill_name, category),
                        )

                        skill_row = connection.execute(
                            "SELECT id FROM skills WHERE skill_name = ?",
                            (skill_name,),
                        ).fetchone()

                        if skill_row is not None:
                            connection.execute(
                                """
                                INSERT OR IGNORE INTO career_skills
                                    (career_role_id, skill_id, importance)
                                VALUES (?, ?, ?)
                                """,
                                (role_row["id"], skill_row["id"], "required"),
                            )
    except sqlite3.Error as error:
        raise RuntimeError(
            f"Unable to initialize the SkillBridge database: {error}"
        ) from error