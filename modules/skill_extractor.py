"""Technical skill detection for extracted resume text."""

import re
from typing import List, Optional


# Canonical skill names map to verified spelling variants.
TECHNICAL_SKILLS = {
    "Python": [r"\bpython\b"],
    "Java": [r"\bjava\b"],
    "C": [r"\bc\s+programming\b"],
    "C++": [r"(?<![A-Za-z0-9+])c\+\+(?![A-Za-z0-9+])"],
    "JavaScript": [r"\bjavascript\b", r"\bjava[\s_-]*script\b"],
    "HTML": [r"\bhtml5?\b"],
    "CSS": [r"\bcss3?\b"],
    "React": [r"\breact(?:\.?js)?\b"],
    "Flask": [r"\bflask\b"],
    "Django": [r"\bdjango\b"],
    "SQL": [r"\bsql\b", r"\bstructured query language\b"],
    "MySQL": [r"\bmy[\s_-]*sql\b"],
    "MongoDB": [r"\bmongo[\s_-]*db\b"],
    "NumPy": [r"\bnumpy\b", r"\bnum[\s_-]*py\b"],
    "Pandas": [r"\bpandas\b"],
    "Machine Learning": [r"\bmachine[\s_-]+learning\b"],
    "Deep Learning": [r"\bdeep[\s_-]+learning\b"],
    "AI": [r"\bartificial[\s_-]+intelligence\b"],
    "Data Science": [r"\bdata[\s_-]+science\b"],
    "Git": [r"\bgit\b"],
    "AWS": [r"\baws\b", r"\bamazon[\s_-]+web[\s_-]+services\b"],
    "Accessibility": [r"\baccessibility\b"],
    "Data Visualization": [r"\bdata[\s_-]+visuali[sz]ation\b"],
    "Docker": [r"\bdocker\b(?![-\s]+compose\b)"],
    "Docker Compose": [r"\bdocker[-\s]+compose\b"],
    "Excel": [r"\bexcel\b"],
    "JUnit": [r"\bjunit(?:\s*[45])?\b"],
    "LLM APIs": [
        r"\bllm\s+apis?\b",
        r"\blarge language models?\s+apis?\b",
    ],
    "Natural Language Processing": [
        r"\bnatural[\s_-]+language[\s_-]+processing\b",
    ],
    "Node.js": [r"\bnode(?:\.?js)\b"],
    "Power BI": [r"\bpower[\s_-]*bi\b"],
    "PyTorch": [r"\bpytorch\b", r"\bpy[\s_-]*torch\b"],
    "Responsive Design": [r"\bresponsive[\s_-]+design\b"],
    "REST APIs": [r"\brest(?:ful)?\s+apis?\b"],
    "Spring": [r"\bspring\s+framework\b"],
    "Spring Boot": [r"\bspring\s+boot\b"],
    "Spring MVC": [r"\bspring\s+mvc\b"],
    "Spring Security": [r"\bspring\s+security\b"],
    "Spring Data": [r"\bspring\s+data\b"],
    "Statistics": [r"\bstatistics\b"],
    "Tableau": [r"\btableau\b"],
    "TensorFlow": [r"\btensorflow\b", r"\btensor[\s_-]*flow\b"],
    "System Design": [r"\bsystem[\s_-]+design\b"],
    "GitHub": [r"\bgithub\b"],
    "GitLab": [r"\bgitlab\b"],
}


# These short aliases are accepted only after skill or technical context.
CONTEXTUAL_ALIASES = {
    "C": [r"(?<![A-Za-z0-9+#])c(?![A-Za-z0-9+#])"],
    "Machine Learning": [r"\bml\b"],
    "Deep Learning": [r"\bdl\b"],
    "AI": [r"\bai\b"],
    "Natural Language Processing": [r"\bnlp\b"],
    "Spring": [r"\bspring\b(?!\s+(?:boot|mvc|security|data)\b)"],
}

SKILL_IMPLICATIONS = {
    "spring boot": ("spring",),
    "spring mvc": ("spring",),
    "spring security": ("spring",),
    "spring data": ("spring",),
}


def expand_skill_implications(skill_names: set[str]) -> set[str]:
    """Add implied parent skills to a casefolded skill set."""
    return skill_names | {
        implied_skill
        for skill_name in skill_names
        for implied_skill in SKILL_IMPLICATIONS.get(skill_name, ())
    }


_SKILL_CONTEXT = re.compile(
    r"\b(?:skills?|technologies|technical stack|tech stack|"
    r"proficien(?:t|cy)|expertise|programming languages?|"
    r"frameworks?|tools|experience with|proficient in|"
    r"programming)\b",
    re.IGNORECASE,
)
_CONTEXT_BOUNDARY = re.compile(r"[;!?]|\.(?=\s)|\n")


def _has_contextual_alias(patterns, text):
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            context = text[:match.start()]
            boundaries = list(_CONTEXT_BOUNDARY.finditer(context))
            if boundaries:
                context = context[boundaries[-1].end():]
            if _SKILL_CONTEXT.search(context):
                return True
    return False


def extract_skills(resume_text: Optional[str]) -> List[str]:
    """Return unique canonical technical skills found in resume text."""
    if not isinstance(resume_text, str) or not resume_text.strip():
        return []

    text = resume_text.strip()
    detected_skills = []

    for skill_name, patterns in TECHNICAL_SKILLS.items():
        has_direct_match = any(
            re.search(pattern, text, re.IGNORECASE)
            for pattern in patterns
        )
        has_contextual_match = _has_contextual_alias(
            CONTEXTUAL_ALIASES.get(skill_name, []),
            text,
        )
        if has_direct_match or has_contextual_match:
            detected_skills.append(skill_name)

    return detected_skills
