"""Technical skill detection for extracted resume text."""

import re
from typing import List, Optional


# Canonical skill names and case-insensitive matching patterns.
TECHNICAL_SKILLS = {
    "Python": [r"\bpython\b"],
    "Java": [r"\bjava\b"],
    "C": [r"(?<![A-Za-z0-9+#])c(?![A-Za-z0-9+#])"],
    "C++": [r"(?<![A-Za-z0-9+])c\+\+(?![A-Za-z0-9+])"],
    "JavaScript": [r"\bjavascript\b", r"\bjava[\s_-]*script\b"],
    "HTML": [r"\bhtml\b", r"\bhtml5\b"],
    "CSS": [r"\bcss\b", r"\bcss3\b"],
    "React": [r"\breact(?:\.?js)?\b"],
    "Flask": [r"\bflask\b"],
    "Django": [r"\bdjango\b"],
    "SQL": [r"\bsql\b"],
    "MySQL": [r"\bmysql\b"],
    "MongoDB": [r"\bmongodb\b"],
    "NumPy": [r"\bnumpy\b", r"\bnum[\s_-]*py\b"],
    "Pandas": [r"\bpandas\b"],
    "Machine Learning": [
        r"\bmachine[\s_-]+learning\b",
        r"\bml\b",
    ],
    "Deep Learning": [
        r"\bdeep[\s_-]+learning\b",
        r"\bdl\b",
    ],
    "AI": [r"\bai\b", r"\bartificial[\s_-]+intelligence\b"],
    "Data Science": [
        r"\bdata[\s_-]+science\b",
    ],
    "Git": [r"\bgit\b", r"\bgithub\b", r"\bgitlab\b"],
    "AWS": [r"\baws\b", r"\bamazon[\s_-]+web[\s_-]+services\b"],
}


def extract_skills(resume_text: Optional[str]) -> List[str]:
    """Return unique technical skills found in resume text."""
    if not isinstance(resume_text, str) or not resume_text.strip():
        return []

    text = resume_text.strip()
    detected_skills = []

    for skill_name, patterns in TECHNICAL_SKILLS.items():
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns):
            detected_skills.append(skill_name)

    return detected_skills