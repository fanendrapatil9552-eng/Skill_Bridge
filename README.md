# SkillBridge AI – Intelligent Career & Skill Gap Analyzer

## Project Overview

SkillBridge AI is a Flask web application that analyzes a user's PDF resume against a selected career role. It extracts technical skills, compares them with the role's curated database requirements, recommends related roles, and generates a staged learning roadmap for missing skills. Users can review saved results on a dashboard and download a PDF report.

The current analysis uses a curated skill taxonomy, text-matching rules, and database mappings; it does not run a trained machine-learning model.

## Problem Statement

Job seekers may have difficulty understanding how their experience maps to a target role or which technical skills to develop next. SkillBridge provides a structured comparison between detected resume skills and role requirements, making matched skills, gaps, and potential learning priorities visible.

## Objectives

- Accept a PDF resume and a target career role.
- Extract recognizable technical skills from resume text.
- Compare detected skills with required skills in the career catalog.
- Show a match percentage, matched skills, and missing skills.
- Recommend up to three additional career roles with positive skill matches.
- Organize missing skills into a staged learning roadmap.
- Save user-specific resume and analysis records and provide a downloadable report.

## Implemented Features

- Account registration, login, and logout.
- PDF-only resume upload with filename sanitization, PDF signature validation, and a 5 MB upload limit.
- Native PDF text extraction, with optional OCR for pages that need it.
- Canonical technical skill detection, including selected spelling variants and context-sensitive short aliases.
- Skill-gap percentages rounded to two decimal places.
- Case-insensitive skill matching and duplicate-skill handling.
- Spring ecosystem implications: Spring Boot, Spring MVC, Spring Security, and Spring Data imply the parent Spring skill.
- Up to three positive-match career recommendations, ranked by match score.
- Beginner, Intermediate, Advanced, and Practical Project roadmap stages.
- User dashboard, analysis page, and downloadable PDF report.
- SQLite persistence for users, resumes, career and skill catalog data, and analyses.
- Seeded career roles and skill mappings during database initialization.

## Technology Stack

- Python
- Flask and Flask-WTF
- SQLite
- pdfplumber and pypdfium2 for PDF processing
- Optional pytesseract and Tesseract OCR
- ReportLab for PDF reports
- Redis for shared production login rate limiting
- HTML, CSS, and JavaScript for the web interface
- `unittest` for automated tests

Exact dependency versions are listed in `requirements.txt`; optional OCR Python dependencies are listed in `requirements-ocr.txt`.

## Project Structure

```text
.
├── app.py
├── config.py
├── requirements.txt
├── requirements-ocr.txt
├── .gitignore
├── .vscode/
│   └── settings.json
├── database/
│   ├── __init__.py
│   ├── db.py
│   └── migrate_auth.py
├── modules/
│   ├── __init__.py
│   ├── career_recommender.py
│   ├── login_rate_limiter.py
│   ├── resume_parser.py
│   ├── roadmap_generator.py
│   ├── skill_extractor.py
│   └── skill_gap_analyzer.py
├── static/
│   ├── css/
│   └── js/
├── templates/
│   ├── analysis.html
│   ├── base.html
│   ├── dashboard.html
│   ├── index.html
│   ├── login.html
│   ├── register.html
│   └── roadmap.html
└── tests/
    ├── test_auth.py
    ├── test_career_recommender.py
    ├── test_resume_parser.py
    ├── test_skill_analysis_db_failures.py
    ├── test_skill_extractor.py
    └── test_skill_taxonomy.py
```

Runtime data is kept separately from the source structure: the SQLite database is stored at `database\skillbridge.db`, and uploaded PDFs are stored in `uploads\`. These local data directories and database backups are ignored by Git.

## Installation and Setup (Windows PowerShell)

Open PowerShell and navigate to the project root:

```powershell
Set-Location "D:\SkillBridge"
```

Activate the existing project virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

Verify the Python interpreter:

```powershell
python -c "import sys; print(sys.executable)"
```

Install the project dependencies:

```powershell
python -m pip install -r requirements.txt
```

Initialize the database only if it has not already been initialized:

```powershell
python -c "from database.db import initialize_database; initialize_database()"
```

## Run the Flask Application

From the activated environment and project root:

```powershell
python -m flask --app app run
```

The Flask development server is available at `http://127.0.0.1:5000`. Use a production WSGI server and production configuration when deploying; the Flask development server is for local development.

## Run All Tests

From the activated environment and project root:

```powershell
python -m unittest discover -s tests -p 'test*.py'
```

The test suite includes authentication and application integration tests, skill extraction and taxonomy tests, recommender and skill-gap tests, database failure handling tests, and PDF parser tests.

## Database Overview

The application uses SQLite through the standard-library `sqlite3` module. `database\db.py` creates the schema and seeds career-role and skill mappings when `initialize_database()` is called.

The schema includes:

- `users` for account records and password hashes.
- `resumes` for user-owned uploaded resume metadata and extracted text.
- `career_roles` and `skills` for the curated analysis catalog.
- `career_skills` for role-to-skill mappings.
- `analysis_results` for saved match percentages and matched/missing skills.

The database file is resolved relative to the project package at `database\skillbridge.db`. Keep local database files and backups out of source control; do not place real resume or account data in public repositories.

## Optional OCR Setup

Native PDF text extraction is the primary path. OCR can be used for scanned or image-heavy pages when enabled and when the external Tesseract executable and language data are installed.

Install the optional Python dependencies:

```powershell
python -m pip install -r requirements-ocr.txt
```

The project defaults OCR to enabled. If Tesseract is installed and available on `PATH`, configure its executable for the current PowerShell session:

```powershell
$env:OCR_TESSERACT_CMD = (Get-Command tesseract.exe).Source
$env:OCR_LANGUAGE = 'eng'
```

If Tesseract is not on `PATH`, set `OCR_TESSERACT_CMD` to its local executable path. Tesseract itself and its language data are external system requirements; installing the Python package does not install them.

OCR processing is bounded by page, image-size, and time limits. If OCR is unavailable, the parser can still use native PDF text.

## Security Features

- Passwords are stored as hashes using Werkzeug password-hashing helpers, not as plaintext.
- Registration validates account fields and password length; login uses a generic invalid-credentials response.
- Login attempts are rate-limited by account and client IP. Development and testing use an in-memory limiter; production requires a configured Redis store and does not fall back to in-memory limiting.
- CSRF protection is enabled for form submissions.
- Authenticated routes and database queries are scoped to the logged-in user.
- Uploaded filenames are sanitized, each stored filename is made unique, and uploads are limited to PDF files and 5 MB.
- Session cookies are HttpOnly and SameSite=Lax; Secure cookies are enabled in production.
- Production configuration requires a strong secret key. Keep secrets in environment configuration and never commit them.
- Responses include a restrictive Content Security Policy, `X-Content-Type-Options: nosniff`, and a strict referrer policy.
- PDF page and OCR processing limits help constrain resource consumption.

## Planned Future Enhancements (Not Implemented)

- Expand and maintain the role/skill catalog through an administrative workflow.
- Evaluate skill extraction and match scoring against a labeled resume dataset.
- Add user-configurable resume retention and deletion controls.
- Add multilingual OCR and broader language-specific skill taxonomies.
- Add further role-specific explanations and learning resources to roadmap items.

#   S k i l l _ B r i d g e  
 