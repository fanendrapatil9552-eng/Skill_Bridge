import os
import re
import runpy
import sqlite3
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pdfplumber
from reportlab.pdfgen import canvas
from werkzeug.security import check_password_hash

import database.db as database_db
from app import create_app
from config import Config


CSRF_TOKEN_PATTERN = re.compile(r'name="csrf_token" value="([^"]+)"')


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        self.database_path = self.temp_path / "test-skillbridge.db"
        self.upload_path = self.temp_path / "uploads"

        self.database_path_patch = patch.object(
            database_db,
            "DATABASE_PATH",
            self.database_path,
        )
        self.database_path_patch.start()
        self.addCleanup(self.database_path_patch.stop)

        database_db.initialize_database()

        test_config = type(
            "TestConfig",
            (Config,),
            {
                "TESTING": True,
                "WTF_CSRF_ENABLED": True,
                "SECRET_KEY": "test-auth-session-secret",
                "SESSION_COOKIE_SECURE": False,
                "UPLOAD_FOLDER": str(self.upload_path),
            },
        )
        self.app = create_app(test_config)
        self.client = self.app.test_client()
        self.addCleanup(self.temp_dir.cleanup)

    def csrf_token(self, client, path):
        response = client.get(path)
        self.assertEqual(response.status_code, 200)
        match = CSRF_TOKEN_PATTERN.search(response.get_data(as_text=True))
        self.assertIsNotNone(match, f"No CSRF token found on {path}")
        return match.group(1)

    def register(self, client, name, email, password="StrongPassword123"):
        token = self.csrf_token(client, "/register")
        return client.post(
            "/register",
            data={
                "csrf_token": token,
                "name": name,
                "email": email,
                "password": password,
                "confirm_password": password,
            },
        )

    def logout(self, client):
        token = self.csrf_token(client, "/dashboard")
        return client.post("/logout", data={"csrf_token": token})

    def make_resume_pdf(self, text):
        buffer = BytesIO()
        document = canvas.Canvas(buffer)
        document.drawString(72, 720, text)
        document.save()
        return buffer.getvalue()

    def upload_resume(self, client, filename, text, role):
        return self.upload_resume_bytes(
            client,
            filename,
            self.make_resume_pdf(text),
            role,
        )

    def upload_resume_bytes(self, client, filename, contents, role):
        token = self.csrf_token(client, "/upload")
        return client.post(
            "/upload",
            data={
                "csrf_token": token,
                "career_role": role,
                "resume": (BytesIO(contents), filename),
            },
            content_type="multipart/form-data",
        )

    def pdf_text(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        with pdfplumber.open(BytesIO(response.data)) as document:
            return "\n".join(page.extract_text() or "" for page in document.pages)

    def test_registration_hashes_password_and_normalizes_email(self):
        response = self.register(
            self.client,
            "Alice Example",
            " Alice.Example@Example.test ",
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/dashboard"))

        with closing(sqlite3.connect(self.database_path)) as connection:
            row = connection.execute(
                "SELECT email, password_hash FROM users WHERE email = ?",
                ("alice.example@example.test",),
            ).fetchone()

        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice.example@example.test")
        self.assertNotEqual(row[1], "StrongPassword123")
        self.assertTrue(check_password_hash(row[1], "StrongPassword123"))
        set_cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)
        with self.client.session_transaction() as session:
            self.assertIsInstance(session.get("user_id"), int)

    def test_duplicate_email_is_case_insensitive_and_password_confirmation_is_checked(self):
        response = self.register(
            self.client,
            "Alice Example",
            "Alice@Example.test",
        )
        self.assertEqual(response.status_code, 302)
        self.logout(self.client)

        duplicate_client = self.app.test_client()
        token = self.csrf_token(duplicate_client, "/register")
        mismatch_response = duplicate_client.post(
            "/register",
            data={
                "csrf_token": token,
                "name": "Second Alice",
                "email": "new@example.test",
                "password": "StrongPassword123",
                "confirm_password": "DifferentPassword123",
            },
        )
        self.assertEqual(mismatch_response.status_code, 200)
        self.assertIn(
            b"The passwords do not match.",
            mismatch_response.data,
        )

        token = self.csrf_token(duplicate_client, "/register")
        duplicate_response = duplicate_client.post(
            "/register",
            data={
                "csrf_token": token,
                "name": "Second Alice",
                "email": "alice@EXAMPLE.test",
                "password": "StrongPassword123",
                "confirm_password": "StrongPassword123",
            },
        )
        self.assertEqual(duplicate_response.status_code, 200)
        self.assertIn(
            b"already exists",
            duplicate_response.data,
        )
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                1,
            )

    def test_invalid_login_and_post_only_logout(self):
        self.assertEqual(
            self.register(self.client, "Alice Example", "alice@example.test").status_code,
            302,
        )
        self.logout(self.client)

        token = self.csrf_token(self.client, "/login")
        invalid_response = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": "ALICE@example.test",
                "password": "IncorrectPassword123",
            },
        )
        self.assertEqual(invalid_response.status_code, 200)
        self.assertIn(b"Invalid email or password.", invalid_response.data)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

        token = self.csrf_token(self.client, "/login")
        with self.client.session_transaction() as session:
            session["pre_login_marker"] = "must be cleared"
        valid_response = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": "ALICE@example.test",
                "password": "StrongPassword123",
            },
        )
        self.assertEqual(valid_response.status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        with self.client.session_transaction() as session:
            self.assertNotIn("pre_login_marker", session)
        self.assertEqual(self.client.get("/logout").status_code, 405)

        logout_response = self.logout(self.client)
        self.assertEqual(logout_response.status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

    def test_passwordless_legacy_account_cannot_log_in(self):
        with closing(sqlite3.connect(self.database_path)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash)
                    VALUES (?, ?, NULL)
                    """,
                    ("SkillBridge Guest", "guest@skillbridge.local"),
                )

        token = self.csrf_token(self.client, "/login")
        response = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": "GUEST@SKILLBRIDGE.LOCAL",
                "password": "SomePassword123",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Invalid email or password.", response.data)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

    def test_new_user_upload_does_not_change_legacy_guest_records(self):
        with closing(sqlite3.connect(self.database_path)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash)
                    VALUES (?, ?, NULL)
                    """,
                    ("SkillBridge Guest", "guest@skillbridge.local"),
                )
                guest_id = cursor.lastrowid
                role_id = connection.execute(
                    "SELECT id FROM career_roles WHERE role_name = ?",
                    ("Python Developer",),
                ).fetchone()[0]
                for index in range(4):
                    connection.execute(
                        """
                        INSERT INTO resumes (user_id, filename, extracted_text)
                        VALUES (?, ?, ?)
                        """,
                        (guest_id, f"guest_resume_{index}.pdf", f"legacy {index}"),
                    )
                    connection.execute(
                        """
                        INSERT INTO analysis_results
                            (user_id, career_role_id, match_percentage,
                             matched_skills, missing_skills)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (guest_id, role_id, 50.0 + index, '["Python"]', '["SQL"]'),
                    )

        def legacy_records():
            with closing(sqlite3.connect(self.database_path)) as connection:
                guest = connection.execute(
                    """
                    SELECT id, name, email, password_hash
                    FROM users
                    WHERE email = ?
                    """,
                    ("guest@skillbridge.local",),
                ).fetchone()
                resumes = connection.execute(
                    """
                    SELECT id, user_id, filename, extracted_text
                    FROM resumes
                    WHERE user_id = ?
                    ORDER BY id
                    """,
                    (guest_id,),
                ).fetchall()
                analyses = connection.execute(
                    """
                    SELECT id, user_id, career_role_id, match_percentage,
                           matched_skills, missing_skills
                    FROM analysis_results
                    WHERE user_id = ?
                    ORDER BY id
                    """,
                    (guest_id,),
                ).fetchall()
                return guest, resumes, analyses

        before = legacy_records()
        client = self.app.test_client()
        registration = self.register(
            client,
            "New User",
            "new-user@example.test",
        )
        self.assertEqual(registration.status_code, 302)
        upload = self.upload_resume(
            client,
            "new_user_resume.pdf",
            "Python Flask SQL Git",
            "Python Developer",
        )
        self.assertEqual(upload.status_code, 302)
        self.assertEqual(legacy_records(), before)

    def test_unauthenticated_routes_are_protected_and_public_landing_remains_available(self):
        home_response = self.client.get("/")
        self.assertEqual(home_response.status_code, 200)
        self.assertIn(b"Python Developer", home_response.data)
        self.assertIn(b"Skills in the analysis catalog", home_response.data)
        self.assertNotIn(b'id="resume"', home_response.data)

        csrf_failure = self.client.post(
            "/login",
            data={"email": "alice@example.test", "password": "anything"},
        )
        self.assertEqual(csrf_failure.status_code, 400)

        for path in ("/dashboard", "/upload", "/analysis", "/analysis/download"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.headers["Location"].endswith("/login"))

        token = self.csrf_token(self.client, "/login")
        post_response = self.client.post(
            "/upload",
            data={"csrf_token": token},
        )
        self.assertEqual(post_response.status_code, 302)
        self.assertTrue(post_response.headers["Location"].endswith("/login"))

    def test_two_users_have_isolated_uploads_analyses_and_pdf_reports(self):
        alice_client = self.app.test_client()
        alice_registration = self.register(
            alice_client,
            "Alice Example",
            "alice@example.test",
        )
        self.assertEqual(alice_registration.status_code, 302)
        alice_upload = self.upload_resume(
            alice_client,
            "alice_resume.pdf",
            "Python Flask SQL Git",
            "Python Developer",
        )
        self.assertEqual(alice_upload.status_code, 302)

        alice_analysis = alice_client.get("/analysis")
        self.assertEqual(alice_analysis.status_code, 200)
        self.assertIn(b"Python Developer", alice_analysis.data)
        self.assertIn(b"alice_resume.pdf", alice_analysis.data)
        self.assertIn(b"data-chart-width", alice_analysis.data)
        self.assertIn(b"Top matching career roles", alice_analysis.data)
        self.assertIn(b"Personalized stages", alice_analysis.data)
        alice_pdf = alice_client.get("/analysis/download")
        alice_pdf_text = self.pdf_text(alice_pdf)
        self.assertIn("alice_resume.pdf", alice_pdf_text)
        self.assertIn("Python Developer", alice_pdf_text)
        self.assertIn("Career Recommendations", alice_pdf_text)
        self.assertIn("Personalized Learning Roadmap", alice_pdf_text)

        with closing(sqlite3.connect(self.database_path)) as connection:
            alice_id = connection.execute(
                "SELECT id FROM users WHERE email = ?",
                ("alice@example.test",),
            ).fetchone()[0]

        self.assertEqual(self.logout(alice_client).status_code, 302)
        bob_client = self.app.test_client()
        bob_registration = self.register(
            bob_client,
            "Bob Example",
            "bob@example.test",
        )
        self.assertEqual(bob_registration.status_code, 302)
        bob_upload = self.upload_resume(
            bob_client,
            "bob_resume.pdf",
            "Python SQL Excel statistics Tableau",
            "Data Analyst",
        )
        self.assertEqual(bob_upload.status_code, 302)

        bob_dashboard = bob_client.get("/dashboard")
        self.assertEqual(bob_dashboard.status_code, 200)
        self.assertIn(b"bob_resume.pdf", bob_dashboard.data)
        self.assertNotIn(b"alice_resume.pdf", bob_dashboard.data)
        self.assertIn(b"<strong>1</strong>", bob_dashboard.data)

        bob_analysis = bob_client.get("/analysis")
        self.assertEqual(bob_analysis.status_code, 200)
        self.assertIn(b"Data Analyst", bob_analysis.data)
        self.assertIn(b"bob_resume.pdf", bob_analysis.data)
        self.assertNotIn(b"alice_resume.pdf", bob_analysis.data)
        bob_pdf_text = self.pdf_text(bob_client.get("/analysis/download"))
        self.assertIn("bob_resume.pdf", bob_pdf_text)
        self.assertIn("Data Analyst", bob_pdf_text)
        self.assertNotIn("alice_resume.pdf", bob_pdf_text)

        tampered_query_pdf = bob_client.get(
            f"/analysis/download?user_id={alice_id}"
        )
        tampered_query_text = self.pdf_text(tampered_query_pdf)
        self.assertIn("bob_resume.pdf", tampered_query_text)
        self.assertNotIn("alice_resume.pdf", tampered_query_text)

        with closing(sqlite3.connect(self.database_path)) as connection:
            ownership = connection.execute(
                """
                SELECT u.email, COUNT(r.id)
                FROM users AS u
                LEFT JOIN resumes AS r ON r.user_id = u.id
                GROUP BY u.id
                ORDER BY u.email
                """
            ).fetchall()
            self.assertEqual(
                ownership,
                [
                    ("alice@example.test", 1),
                    ("bob@example.test", 1),
                ],
            )

    def test_malformed_pdf_upload_is_rejected_without_persisting_data(self):
        client = self.app.test_client()
        self.assertEqual(
            self.register(client, "Alice Example", "alice@example.test").status_code,
            302,
        )

        response = self.upload_resume_bytes(
            client,
            "malformed.pdf",
            b"%PDF-1.7\nnot a valid PDF document",
            "Python Developer",
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/upload"))
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM resumes").fetchone()[0],
                0,
            )
        self.assertEqual(list(self.upload_path.iterdir()), [])

    def test_non_pdf_upload_is_rejected_without_persisting_data(self):
        client = self.app.test_client()
        self.assertEqual(
            self.register(client, "Alice Example", "alice@example.test").status_code,
            302,
        )

        response = self.upload_resume_bytes(
            client,
            "resume.txt",
            b"This is not a PDF.",
            "Python Developer",
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/upload"))
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM resumes").fetchone()[0],
                0,
            )
        self.assertEqual(list(self.upload_path.iterdir()), [])

    def test_unsafe_filename_is_sanitized_and_stays_in_temporary_folder(self):
        client = self.app.test_client()
        self.assertEqual(
            self.register(client, "Alice Example", "alice@example.test").status_code,
            302,
        )

        response = self.upload_resume(
            client,
            "../../unsafe_resume.pdf",
            "Python Flask SQL Git",
            "Python Developer",
        )

        self.assertEqual(response.status_code, 302)
        with closing(sqlite3.connect(self.database_path)) as connection:
            saved_filename = connection.execute(
                "SELECT filename FROM resumes"
            ).fetchone()[0]
        self.assertEqual(saved_filename, "unsafe_resume.pdf")

        saved_files = list(self.upload_path.iterdir())
        self.assertEqual(len(saved_files), 1)
        self.assertEqual(saved_files[0].resolve().parent, self.upload_path.resolve())
        self.assertTrue(saved_files[0].name.endswith("_unsafe_resume.pdf"))

    def test_oversized_upload_is_rejected_without_persisting_file_or_resume(self):
        client = self.app.test_client()
        self.assertEqual(
            self.register(client, "Alice Example", "alice@example.test").status_code,
            302,
        )
        token = self.csrf_token(client, "/upload")

        response = client.post(
            "/upload",
            data={
                "csrf_token": token,
                "career_role": "Python Developer",
                "resume": (
                    BytesIO(b"%PDF-" + b"x" * (5 * 1024 * 1024 + 1)),
                    "oversized.pdf",
                ),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )

        self.assertIn(
            b"The uploaded resume exceeds the 5 MB size limit.",
            response.data,
        )
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM resumes").fetchone()[0],
                0,
            )
        self.assertEqual(list(self.upload_path.iterdir()), [])

    def test_csrf_is_required_for_registration_login_and_upload_posts(self):
        registration_response = self.client.post(
            "/register",
            data={
                "name": "Alice Example",
                "email": "alice@example.test",
                "password": "StrongPassword123",
                "confirm_password": "StrongPassword123",
            },
        )
        login_response = self.client.post(
            "/login",
            data={
                "email": "alice@example.test",
                "password": "StrongPassword123",
            },
        )
        self.assertEqual(registration_response.status_code, 400)
        self.assertEqual(login_response.status_code, 400)

        client = self.app.test_client()
        self.assertEqual(
            self.register(client, "Alice Example", "alice@example.test").status_code,
            302,
        )
        upload_response = client.post(
            "/upload",
            data={
                "career_role": "Python Developer",
                "resume": (
                    BytesIO(self.make_resume_pdf("Python Flask SQL Git")),
                    "resume.pdf",
                ),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(upload_response.status_code, 400)
        self.assertEqual(list(self.upload_path.iterdir()), [])

    def test_sqlite_connection_enforces_foreign_keys(self):
        with closing(database_db.get_connection()) as connection:
            self.assertEqual(
                connection.execute("PRAGMA foreign_keys").fetchone()[0],
                1,
            )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO resumes (user_id, filename, extracted_text)
                    VALUES (?, ?, ?)
                    """,
                    (-1, "orphan.pdf", "orphaned resume"),
                )

    def test_production_configuration_enables_secure_session_cookie(self):
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "production",
                "SECRET_KEY": "test-production-secret",
            },
        ):
            config_namespace = runpy.run_path(
                str(Path(__file__).resolve().parents[1] / "config.py")
            )

        self.assertIs(
            config_namespace["Config"].SESSION_COOKIE_SECURE,
            True,
        )


if __name__ == "__main__":
    unittest.main()
