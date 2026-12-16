"""Flask application entry point for SkillBridge AI."""

from contextlib import closing
from functools import wraps
from io import BytesIO
from pathlib import Path
import re
import secrets
from uuid import uuid4
import json
import sqlite3
from xml.sax.saxutils import escape

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    send_file,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from redis import Redis
from redis.exceptions import RedisError
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

from config import Config
from database.db import get_connection
from modules.login_rate_limiter import (
    MemoryLoginRateLimiter,
    RedisLoginRateLimiter,
)
from modules.resume_parser import extract_resume_text
from modules.skill_extractor import extract_skills
from modules.skill_gap_analyzer import analyze_skill_gap
from modules.career_recommender import recommend_careers
from modules.roadmap_generator import generate_learning_roadmap
from werkzeug.security import check_password_hash, generate_password_hash


ALLOWED_PDF_EXTENSIONS = {"pdf"}
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


def _create_login_rate_limiter(app):
    """Create the configured limiter without production memory fallbacks."""
    settings = (
        app.config["LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS"],
        app.config["LOGIN_RATE_LIMIT_IP_ATTEMPTS"],
        app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"],
        app.config["SECRET_KEY"],
    )
    app_environment = app.config["APP_ENV"]

    if app_environment == "production":
        redis_url = app.config.get("LOGIN_RATE_LIMIT_REDIS_URL")
        if not redis_url:
            raise RuntimeError(
                "LOGIN_RATE_LIMIT_REDIS_URL must be configured in production."
            )

        try:
            redis_client = Redis.from_url(
                redis_url,
                socket_connect_timeout=3,
                socket_timeout=3,
            )
            redis_client.ping()
        except (RedisError, ValueError) as error:
            raise RuntimeError(
                "Unable to connect to the configured login rate-limit Redis store."
            ) from error

        return RedisLoginRateLimiter(redis_client, *settings)

    if app_environment in {"development", "testing"}:
        return MemoryLoginRateLimiter(*settings)

    raise RuntimeError("APP_ENV must be development, testing, or production.")


def login_required(view):
    """Redirect requests without a registered account session to login."""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if getattr(g, "user", None) is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def _load_latest_analysis_data(user_id):
    """Load the latest saved resume analysis and its supporting report data."""
    latest_resume = None
    latest_analysis = None

    with closing(get_connection()) as connection:
        resume_row = connection.execute(
            """
            SELECT r.id, r.filename, r.extracted_text, r.uploaded_at
            FROM resumes AS r
            INNER JOIN users AS u ON u.id = r.user_id
            WHERE r.user_id = ?
            ORDER BY r.uploaded_at DESC, r.id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()

        analysis_row = connection.execute(
            """
            SELECT ar.id,
                   ar.match_percentage,
                   ar.matched_skills,
                   ar.missing_skills,
                   ar.created_at,
                   cr.role_name
            FROM analysis_results AS ar
            INNER JOIN users AS u ON u.id = ar.user_id
            INNER JOIN career_roles AS cr
                ON cr.id = ar.career_role_id
            WHERE ar.user_id = ?
            ORDER BY ar.created_at DESC, ar.id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()

    if resume_row is not None:
        latest_resume = {
            "filename": resume_row["filename"],
            "uploaded_at": resume_row["uploaded_at"],
            "extracted_text": resume_row["extracted_text"] or "",
        }

    if analysis_row is not None:
        matched_skills = json.loads(analysis_row["matched_skills"] or "[]")
        missing_skills = json.loads(analysis_row["missing_skills"] or "[]")
        resume_skills = (
            extract_skills(latest_resume["extracted_text"])
            if latest_resume is not None
            else []
        )
        latest_analysis = {
            "career_role": analysis_row["role_name"],
            "match_percentage": analysis_row["match_percentage"],
            "matched_skills": matched_skills,
            "missing_skills": missing_skills,
            "resume_skills": resume_skills,
            "created_at": analysis_row["created_at"],
            "recommendations": recommend_careers(resume_skills),
            "roadmap": generate_learning_roadmap(
                missing_skills,
                analysis_row["role_name"],
            ),
        }

    return latest_resume, latest_analysis


def _build_analysis_pdf(latest_resume, latest_analysis):
    """Create an in-memory PDF report using the saved analysis data."""
    navy = colors.HexColor("#080D1B")
    purple = colors.HexColor("#8B72F4")
    blue = colors.HexColor("#5A96EE")
    text = colors.HexColor("#26324A")
    muted = colors.HexColor("#65718A")
    light = colors.HexColor("#F2F5FC")
    border = colors.HexColor("#DCE3F2")

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=20 * mm,
        title="SkillBridge Resume Analysis Report",
        author="SkillBridge AI",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="ReportBrand",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.white,
    ))
    styles.add(ParagraphStyle(
        name="ReportLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#C7D4F5"),
        alignment=2,
    ))
    styles.add(ParagraphStyle(
        name="ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=21,
        leading=26,
        textColor=navy,
        alignment=0,
        spaceAfter=3 * mm,
    ))
    styles.add(ParagraphStyle(
        name="ReportMeta",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=muted,
        spaceAfter=5 * mm,
    ))
    styles.add(ParagraphStyle(
        name="ReportScore",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=25,
        leading=29,
        textColor=colors.white,
    ))
    styles.add(ParagraphStyle(
        name="ReportHeroLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#B7C7EF"),
        spaceAfter=1 * mm,
    ))
    styles.add(ParagraphStyle(
        name="ReportHeroRole",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.white,
    ))
    styles.add(ParagraphStyle(
        name="ReportSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=15,
        textColor=navy,
        spaceBefore=5 * mm,
        spaceAfter=2 * mm,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="ReportBody",
        parent=styles["BodyText"],
        fontSize=9,
        leading=13,
        textColor=text,
    ))
    styles.add(ParagraphStyle(
        name="ReportSmall",
        parent=styles["BodyText"],
        fontSize=8,
        leading=11,
        textColor=muted,
    ))
    styles.add(ParagraphStyle(
        name="ReportTableHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=navy,
    ))

    def safe_paragraph(value, style="ReportBody"):
        safe_text = escape(str(value if value is not None else ""))
        safe_text = safe_text.replace("\r\n", "<br/>").replace("\n", "<br/>")
        return Paragraph(safe_text or " ", styles[style])

    story = []
    header = Table(
        [[
            Paragraph("SKILLBRIDGE", styles["ReportBrand"]),
            Paragraph("RESUME ANALYSIS REPORT", styles["ReportLabel"]),
        ]],
        colWidths=[document.width * 0.58, document.width * 0.42],
    )
    header.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), navy),
        ("LINEBELOW", (0, 0), (-1, -1), 2, blue),
        ("LEFTPADDING", (0, 0), (-1, -1), 5 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 4 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4 * mm),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, 0), "RIGHT"),
    ]))
    story.extend([
        header,
        Spacer(1, 7 * mm),
        Paragraph("Career Readiness Snapshot", styles["ReportTitle"]),
        safe_paragraph(
            "Resume: "
            + (latest_resume["filename"] if latest_resume else "Not available")
            + (
                " | Analysis date: " + str(latest_analysis["created_at"])
                if latest_analysis.get("created_at")
                else ""
            ),
            "ReportMeta",
        ),
    ])

    score = float(latest_analysis["match_percentage"] or 0)
    hero = Table(
        [[
            [
                Paragraph(f"{score:.2f}%", styles["ReportScore"]),
                Paragraph("OVERALL MATCH SCORE", styles["ReportHeroLabel"]),
            ],
            [
                Paragraph("SELECTED CAREER ROLE", styles["ReportHeroLabel"]),
                safe_paragraph(latest_analysis["career_role"], "ReportHeroRole"),
            ],
        ]],
        colWidths=[document.width * 0.34, document.width * 0.66],
    )
    hero.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), navy),
        ("LINEBEFORE", (1, 0), (1, 0), 1, purple),
        ("LEFTPADDING", (0, 0), (-1, -1), 5 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 5 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5 * mm),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.extend([hero, Paragraph("Skills Overview", styles["ReportSection"])])

    def skill_list(skills):
        if not skills:
            return safe_paragraph("None recorded", "ReportSmall")
        return Paragraph(
            "<br/>".join("- " + escape(str(skill)) for skill in skills),
            styles["ReportBody"],
        )

    skills_table = Table(
        [[
            Paragraph("MATCHED SKILLS", styles["ReportTableHeader"]),
            Paragraph("SKILLS TO DEVELOP", styles["ReportTableHeader"]),
        ], [
            skill_list(latest_analysis["matched_skills"]),
            skill_list(latest_analysis["missing_skills"]),
        ]],
        colWidths=[document.width * 0.5, document.width * 0.5],
    )
    skills_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), light),
        ("BOX", (0, 0), (-1, -1), 0.6, border),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, border),
        ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(skills_table)

    story.append(Paragraph("Career Recommendations", styles["ReportSection"]))
    recommendation_rows = [[
        Paragraph("CAREER ROLE", styles["ReportTableHeader"]),
        Paragraph("MATCH", styles["ReportTableHeader"]),
        Paragraph("MATCHED SKILLS", styles["ReportTableHeader"]),
        Paragraph("SKILLS TO DEVELOP", styles["ReportTableHeader"]),
    ]]
    for recommendation in latest_analysis["recommendations"]:
        recommendation_rows.append([
            safe_paragraph(recommendation["career_role"]),
            safe_paragraph(f'{float(recommendation["match_percentage"]):.2f}%'),
            safe_paragraph(", ".join(recommendation["matched_skills"]), "ReportSmall"),
            safe_paragraph(", ".join(recommendation["missing_skills"]), "ReportSmall"),
        ])
    if len(recommendation_rows) == 1:
        recommendation_rows.append([
            safe_paragraph(
                "No suitable career roles match the skills currently detected "
                "in this resume.",
                "ReportSmall",
            ),
            "", "", "",
        ])
    recommendations_table = Table(
        recommendation_rows,
        colWidths=[
            document.width * 0.30,
            document.width * 0.13,
            document.width * 0.285,
            document.width * 0.285,
        ],
        repeatRows=1,
    )
    recommendations_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), light),
        ("BOX", (0, 0), (-1, -1), 0.6, border),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, border),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(recommendations_table)

    story.append(Paragraph("Personalized Learning Roadmap", styles["ReportSection"]))
    roadmap_stages = latest_analysis["roadmap"]["roadmap"]
    roadmap_has_items = False
    for stage_name, stage_items in roadmap_stages.items():
        if not stage_items:
            continue
        roadmap_has_items = True
        story.append(safe_paragraph(stage_name.upper(), "ReportTableHeader"))
        for item in stage_items:
            story.append(safe_paragraph(item["topic"], "ReportBody"))
            story.append(safe_paragraph(
                f'{item["description"]} Estimated duration: {item["estimated_duration"]}.',
                "ReportSmall",
            ))
            story.append(Spacer(1, 1.5 * mm))
    if not roadmap_has_items:
        story.append(safe_paragraph("No additional learning stages are required."))

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(border)
        canvas.setLineWidth(0.6)
        canvas.line(doc.leftMargin, 14 * mm, A4[0] - doc.rightMargin, 14 * mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(muted)
        canvas.drawString(doc.leftMargin, 9 * mm, "SkillBridge AI | Career analysis")
        canvas.drawRightString(A4[0] - doc.rightMargin, 9 * mm, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    buffer.seek(0)
    return buffer


def create_app(config_class=Config) -> Flask:
    """Create and configure the SkillBridge Flask application."""
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.extensions["login_rate_limiter"] = _create_login_rate_limiter(app)

    trusted_proxy_count = app.config["TRUSTED_PROXY_COUNT"]
    if trusted_proxy_count:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=trusted_proxy_count,
        )

    csrf = CSRFProtect()
    csrf.init_app(app)

    upload_folder = Path(app.config["UPLOAD_FOLDER"])
    upload_folder.mkdir(parents=True, exist_ok=True)

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "; ".join(
            (
                "default-src 'self'",
                "base-uri 'self'",
                "object-src 'none'",
                "frame-ancestors 'self'",
                "form-action 'self'",
                "script-src 'self'",
                "style-src 'self'",
                "img-src 'self'",
                "font-src 'self'",
                "connect-src 'self'",
            )
        )
        return response

    @app.before_request
    def load_authenticated_user():
        user_id = session.get("user_id")
        g.user = None

        if type(user_id) is not int or user_id <= 0:
            session.pop("user_id", None)
            return

        with closing(get_connection()) as connection:
            user_row = connection.execute(
                """
                SELECT id, name, email
                FROM users
                WHERE id = ? AND password_hash IS NOT NULL
                """,
                (user_id,),
            ).fetchone()

        if user_row is None:
            session.clear()
            return

        g.user = {
            "id": user_row["id"],
            "name": user_row["name"],
            "email": user_row["email"],
        }

    @app.errorhandler(RequestEntityTooLarge)
    def handle_oversized_upload(error):
        flash("The uploaded resume exceeds the 5 MB size limit.", "error")
        return redirect(url_for("upload_resume"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user is not None:
            return redirect(url_for("dashboard"))

        name = ""
        email = ""
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not name or len(name) > 100:
                flash("Enter a name between 1 and 100 characters.", "error")
            elif (
                len(email) > 254
                or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
            ):
                flash("Enter a valid email address.", "error")
            elif not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
                flash(
                    f"Password must be between {MIN_PASSWORD_LENGTH} and "
                    f"{MAX_PASSWORD_LENGTH} characters.",
                    "error",
                )
            elif password != confirm_password:
                flash("The passwords do not match.", "error")
            else:
                password_hash = generate_password_hash(password)
                try:
                    with closing(get_connection()) as connection:
                        duplicate = connection.execute(
                            "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE",
                            (email,),
                        ).fetchone()
                        if duplicate is not None:
                            flash(
                                "An account with that email address already exists.",
                                "error",
                            )
                            return render_template(
                                "register.html",
                                name=name,
                                email=email,
                            )

                        with connection:
                            cursor = connection.execute(
                                """
                                INSERT INTO users (name, email, password_hash)
                                VALUES (?, ?, ?)
                                """,
                                (name, email, password_hash),
                            )
                            user_id = cursor.lastrowid
                except sqlite3.IntegrityError:
                    flash(
                        "An account with that email address already exists.",
                        "error",
                    )
                    return render_template(
                        "register.html",
                        name=name,
                        email=email,
                    )

                session.clear()
                session["user_id"] = user_id
                session.permanent = True
                flash("Your account has been created.", "success")
                return redirect(url_for("dashboard"))

        return render_template("register.html", name=name, email=email)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None:
            return redirect(url_for("dashboard"))

        email = ""
        if request.method == "POST":
            email = request.form.get("email", "").strip().casefold()
            password = request.form.get("password", "")

            limiter = app.extensions["login_rate_limiter"]
            if not limiter.allow_attempt(request.remote_addr, email):
                flash("Invalid email or password.", "error")
                return render_template("login.html", email=email)

            with closing(get_connection()) as connection:
                user_row = connection.execute(
                    """
                    SELECT id, password_hash
                    FROM users
                    WHERE email = ? COLLATE NOCASE
                    """,
                    (email,),
                ).fetchone()

            stored_hash = (
                user_row["password_hash"]
                if user_row is not None and user_row["password_hash"]
                else DUMMY_PASSWORD_HASH
            )
            candidate_password = (
                password if len(password) <= MAX_PASSWORD_LENGTH else ""
            )
            password_matches = check_password_hash(
                stored_hash,
                candidate_password,
            )
            if (
                user_row is None
                or not user_row["password_hash"]
                or not password
                or len(password) > MAX_PASSWORD_LENGTH
                or not password_matches
            ):
                flash("Invalid email or password.", "error")
                return render_template("login.html", email=email)

            limiter.record_success(email)
            session.clear()
            session["user_id"] = user_row["id"]
            session.permanent = True
            flash("You are now logged in.", "success")
            return redirect(url_for("dashboard"))

        return render_template("login.html", email=email)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("home"))

    @app.route("/")
    def home():
        """Render the project home page."""
        career_roles = []
        skills = []
        try:
            with closing(get_connection()) as connection:
                career_roles = [
                    row["role_name"]
                    for row in connection.execute(
                        """
                        SELECT role_name
                        FROM career_roles
                        WHERE role_name IS NOT NULL
                        ORDER BY role_name
                        """
                    ).fetchall()
                ]
                skills = [
                    row["skill_name"]
                    for row in connection.execute(
                        """
                        SELECT skill_name
                        FROM skills
                        WHERE skill_name IS NOT NULL
                        ORDER BY skill_name
                        """
                    ).fetchall()
                ]
        except sqlite3.Error:
            flash("Career roles could not be loaded.", "error")

        return render_template(
            "index.html",
            career_roles=career_roles,
            skills=skills,
        )

    @app.route("/dashboard")
    @login_required
    def dashboard():
        """Render the dashboard with actual database-backed information."""
        career_roles = []
        recent_resumes = []
        recent_analyses = []
        latest_resume = None
        latest_analysis = None
        statistics = {
            "resume_count": 0,
            "analysis_count": 0,
            "career_role_count": 0,
            "skill_count": 0,
        }

        try:
            with closing(get_connection()) as connection:
                career_roles = [
                    {
                        "role_name": row["role_name"],
                        "description": row["description"] or "",
                        "required_skill_count": row["required_skill_count"],
                    }
                    for row in connection.execute(
                        """
                        SELECT cr.id,
                               cr.role_name,
                               cr.description,
                               COUNT(cs.id) AS required_skill_count
                        FROM career_roles AS cr
                        LEFT JOIN career_skills AS cs
                            ON cs.career_role_id = cr.id
                        WHERE cr.role_name IS NOT NULL
                        GROUP BY cr.id, cr.role_name, cr.description
                        ORDER BY cr.role_name
                        """
                    ).fetchall()
                ]

                statistics["career_role_count"] = connection.execute(
                    "SELECT COUNT(*) FROM career_roles"
                ).fetchone()[0]
                statistics["skill_count"] = connection.execute(
                    "SELECT COUNT(*) FROM skills"
                ).fetchone()[0]
                statistics["resume_count"] = connection.execute(
                    "SELECT COUNT(*) FROM resumes WHERE user_id = ?",
                    (g.user["id"],),
                ).fetchone()[0]
                statistics["analysis_count"] = connection.execute(
                    "SELECT COUNT(*) FROM analysis_results WHERE user_id = ?",
                    (g.user["id"],),
                ).fetchone()[0]

                recent_resumes = [
                    {
                        "filename": row["filename"],
                        "uploaded_at": row["uploaded_at"],
                    }
                    for row in connection.execute(
                        """
                        SELECT filename, uploaded_at
                        FROM resumes
                        WHERE user_id = ?
                        ORDER BY uploaded_at DESC, id DESC
                        LIMIT 5
                        """,
                        (g.user["id"],),
                    ).fetchall()
                ]

                latest_resume_row = connection.execute(
                    """
                    SELECT id, filename, extracted_text, uploaded_at
                    FROM resumes
                    WHERE user_id = ?
                    ORDER BY uploaded_at DESC, id DESC
                    LIMIT 1
                    """,
                    (g.user["id"],),
                ).fetchone()
                if latest_resume_row is not None:
                    latest_resume = {
                        "filename": latest_resume_row["filename"],
                        "uploaded_at": latest_resume_row["uploaded_at"],
                        "has_text": bool(
                            latest_resume_row["extracted_text"]
                            and latest_resume_row["extracted_text"].strip()
                        ),
                    }

                analysis_rows = connection.execute(
                    """
                    SELECT ar.match_percentage,
                           ar.matched_skills,
                           ar.missing_skills,
                           ar.created_at,
                           cr.role_name
                    FROM analysis_results AS ar
                    INNER JOIN career_roles AS cr
                        ON cr.id = ar.career_role_id
                    WHERE ar.user_id = ?
                    ORDER BY ar.created_at DESC, ar.id DESC
                    LIMIT 5
                    """,
                    (g.user["id"],),
                ).fetchall()

                for row in analysis_rows:
                    recent_analyses.append(
                        {
                            "career_role": row["role_name"],
                            "match_percentage": row["match_percentage"],
                            "created_at": row["created_at"],
                        }
                    )

                latest_analysis_row = (
                    analysis_rows[0] if analysis_rows else None
                )
                if latest_analysis_row is not None:
                    latest_analysis = {
                        "career_role": latest_analysis_row["role_name"],
                        "match_percentage": latest_analysis_row["match_percentage"],
                        "matched_skills": json.loads(
                            latest_analysis_row["matched_skills"]
                            or "[]"
                        ),
                        "missing_skills": json.loads(
                            latest_analysis_row["missing_skills"]
                            or "[]"
                        ),
                        "created_at": latest_analysis_row["created_at"],
                    }
        except sqlite3.Error:
            flash("Career data could not be loaded at this time.", "error")
        except json.JSONDecodeError:
            flash("Some saved analysis data is not available.", "error")

        return render_template(
            "dashboard.html",
            career_roles=career_roles,
            recent_resumes=recent_resumes,
            recent_analyses=recent_analyses,
            latest_resume=latest_resume,
            latest_analysis=latest_analysis,
            statistics=statistics,
        )

    @app.route("/upload", methods=["GET", "POST"])
    @login_required
    def upload_resume():
        """Upload a PDF resume and save a complete career analysis."""
        if request.method == "GET":
            career_roles = []
            try:
                with closing(get_connection()) as connection:
                    career_roles = [
                        row["role_name"]
                        for row in connection.execute(
                            """
                            SELECT role_name
                            FROM career_roles
                            WHERE role_name IS NOT NULL
                            ORDER BY role_name
                            """
                        ).fetchall()
                    ]
            except sqlite3.Error:
                flash("Career roles could not be loaded.", "error")
            return render_template(
                "index.html",
                career_roles=career_roles,
                skills=[],
            )

        if "resume" not in request.files:
            flash("Please select a PDF resume to upload.", "error")
            return redirect(url_for("upload_resume"))

        uploaded_file = request.files["resume"]

        if not uploaded_file or not uploaded_file.filename:
            flash("Please select a PDF resume to upload.", "error")
            return redirect(url_for("upload_resume"))

        filename = secure_filename(uploaded_file.filename)
        if "." not in filename:
            flash("Only PDF resume files are allowed.", "error")
            return redirect(url_for("upload_resume"))

        extension = filename.rsplit(".", 1)[1].lower()
        if extension not in ALLOWED_PDF_EXTENSIONS:
            flash("Only PDF resume files are allowed.", "error")
            return redirect(url_for("upload_resume"))

        selected_role = request.form.get("career_role", "").strip()
        if not selected_role:
            flash("Please select a career role.", "error")
            return redirect(url_for("upload_resume"))

        try:
            signature = uploaded_file.stream.read(5)
            uploaded_file.stream.seek(0)
            if signature != b"%PDF-":
                flash("The selected file is not a valid PDF.", "error")
                return redirect(url_for("upload_resume"))

            unique_name = f"{uuid4().hex}_{filename}"
            saved_path = upload_folder / unique_name
            uploaded_file.save(saved_path)

            resume_text = extract_resume_text(str(saved_path))
            if not resume_text:
                saved_path.unlink(missing_ok=True)
                flash(
                    "The PDF could not be parsed or contains no readable text.",
                    "error",
                )
                return redirect(url_for("upload_resume"))

            extracted_skills = extract_skills(resume_text)
            skill_gap = analyze_skill_gap(extracted_skills, selected_role)
            career_recommendations = recommend_careers(extracted_skills)
            roadmap = generate_learning_roadmap(
                skill_gap["missing_skills"],
                selected_role,
            )

            with closing(get_connection()) as connection:
                role_row = connection.execute(
                    """
                    SELECT id
                    FROM career_roles
                    WHERE role_name = ? COLLATE NOCASE
                    """,
                    (selected_role,),
                ).fetchone()
                if role_row is None:
                    saved_path.unlink(missing_ok=True)
                    flash("Please select a valid career role.", "error")
                    return redirect(url_for("upload_resume"))

                with connection:
                    connection.execute(
                        """
                        INSERT INTO resumes
                            (user_id, filename, extracted_text)
                        VALUES (?, ?, ?)
                        """,
                        (
                            g.user["id"],
                            filename,
                            resume_text,
                        ),
                    )

                    connection.execute(
                        """
                        INSERT INTO analysis_results
                            (user_id, career_role_id, match_percentage,
                             matched_skills, missing_skills)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            g.user["id"],
                            role_row["id"],
                            skill_gap["match_percentage"],
                            json.dumps(
                                skill_gap["matched_skills"],
                                ensure_ascii=False,
                            ),
                            json.dumps(
                                skill_gap["missing_skills"],
                                ensure_ascii=False,
                            ),
                        ),
                    )

            flash(
                f"Resume analyzed successfully. "
                f"{len(extracted_skills)} technical skill(s) detected.",
                "success",
            )
            return redirect(url_for("analysis"))

        except (OSError, ValueError):
            flash("The resume could not be uploaded. Please try again.", "error")
            return redirect(url_for("upload_resume"))
        except sqlite3.Error:
            if "saved_path" in locals():
                saved_path.unlink(missing_ok=True)
            flash(
                "The resume analysis could not be completed. Please try again.",
                "error",
            )
            return redirect(url_for("upload_resume"))
        except Exception:
            flash("An unexpected upload error occurred.", "error")
            return redirect(url_for("upload_resume"))

    @app.route("/analysis")
    @login_required
    def analysis():
        """Display the latest saved resume analysis."""
        try:
            latest_resume, latest_analysis = _load_latest_analysis_data(
                g.user["id"]
            )
        except (sqlite3.Error, json.JSONDecodeError):
            flash("The latest analysis could not be loaded.", "error")
            latest_resume = None
            latest_analysis = None

        if latest_analysis is None:
            flash("No completed resume analysis is available yet.", "error")

        return render_template(
            "analysis.html",
            latest_resume=latest_resume,
            latest_analysis=latest_analysis,
        )

    @app.route("/analysis/download")
    @login_required
    def download_analysis_report():
        """Download a PDF report for the latest saved resume analysis."""
        try:
            latest_resume, latest_analysis = _load_latest_analysis_data(
                g.user["id"]
            )
        except (sqlite3.Error, json.JSONDecodeError):
            app.logger.exception("The saved analysis report data could not be loaded.")
            abort(500, description="The saved analysis report could not be loaded.")

        if latest_analysis is None:
            abort(404, description="No completed resume analysis is available.")

        report = _build_analysis_pdf(latest_resume, latest_analysis)
        return send_file(
            report,
            mimetype="application/pdf",
            as_attachment=True,
            download_name="skillbridge-analysis-report.pdf",
            max_age=0,
        )

    return app


app = create_app()