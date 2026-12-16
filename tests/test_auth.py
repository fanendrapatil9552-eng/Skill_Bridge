import os
import re
import runpy
import secrets
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pdfplumber
from reportlab.pdfgen import canvas
from redis.exceptions import ConnectionError as RedisConnectionError
from werkzeug.security import check_password_hash

import database.db as database_db
from app import create_app
from config import Config


CSRF_TOKEN_PATTERN = re.compile(r'name="csrf_token" value="([^"]+)"')


class SharedFakeRedis:
    """Atomic shared Redis substitute for multi-app limiter tests."""

    def __init__(self):
        self.values = {}
        self.lock = threading.Lock()

    def ping(self):
        return True

    def eval(self, script, number_of_keys, *arguments):
        keys = arguments[:number_of_keys]
        account_limit, ip_limit, window_seconds = map(
            int,
            arguments[number_of_keys:],
        )
        now = time.monotonic()

        with self.lock:
            for key in keys:
                current = self.values.get(key)
                if current is not None and current[1] <= now:
                    del self.values[key]

            account_count = self.values.get(keys[0], (0, 0))[0]
            ip_count = self.values.get(keys[1], (0, 0))[0]
            if account_count >= account_limit or ip_count >= ip_limit:
                return 0

            for key in keys:
                count, expires_at = self.values.get(key, (0, 0))
                if count == 0:
                    expires_at = now + window_seconds
                self.values[key] = (count + 1, expires_at)

        return 1

    def delete(self, key):
        with self.lock:
            return int(self.values.pop(key, None) is not None)


class ConfigurationTests(unittest.TestCase):
    def load_config_with_environment(self, environment):
        config_path = Path(__file__).resolve().parents[1] / "config.py"
        with patch("dotenv.load_dotenv"), patch.dict(
            os.environ,
            environment,
            clear=True,
        ):
            return runpy.run_path(str(config_path))

    def test_production_configuration_rejects_missing_or_empty_secret(self):
        for environment in (
            {"APP_ENV": "production"},
            {"APP_ENV": "production", "SECRET_KEY": ""},
        ):
            with self.subTest(environment=environment):
                with self.assertRaisesRegex(RuntimeError, "SECRET_KEY"):
                    self.load_config_with_environment(environment)

    def test_production_configuration_rejects_weak_secret_without_exposing_it(self):
        weak_secrets = (
            "short-secret",
            "change-me-" + "x" * 40,
            "a" * 64,
        )
        for weak_secret in weak_secrets:
            with self.subTest(secret_length=len(weak_secret)):
                with self.assertRaisesRegex(RuntimeError, "SECRET_KEY") as error:
                    self.load_config_with_environment(
                        {
                            "APP_ENV": "production",
                            "SECRET_KEY": weak_secret,
                        }
                    )
                self.assertNotIn(weak_secret, str(error.exception))

    def test_production_configuration_accepts_strong_secret_and_secures_cookies(self):
        secret_key = secrets.token_urlsafe(32)
        config_namespace = self.load_config_with_environment(
            {
                "APP_ENV": "production",
                "SECRET_KEY": secret_key,
            }
        )
        config = config_namespace["Config"]

        self.assertEqual(config_namespace["SECRET_KEY"], secret_key)
        self.assertIs(config.SESSION_COOKIE_SECURE, True)
        self.assertIs(config.SESSION_COOKIE_HTTPONLY, True)
        self.assertEqual(config.SESSION_COOKIE_SAMESITE, "Lax")

    def test_invalid_application_environment_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "APP_ENV"):
            self.load_config_with_environment(
                {
                    "APP_ENV": "production-preview",
                    "SECRET_KEY": secrets.token_urlsafe(32),
                }
            )

    def test_default_and_explicit_development_configuration_remain_available(self):
        default_config = self.load_config_with_environment({})
        local_secret = "local-development-secret"
        explicit_config = self.load_config_with_environment(
            {
                "APP_ENV": "development",
                "SECRET_KEY": local_secret,
            }
        )

        self.assertEqual(default_config["APP_ENV"], "development")
        self.assertTrue(default_config["SECRET_KEY"])
        self.assertEqual(explicit_config["APP_ENV"], "development")
        self.assertEqual(explicit_config["SECRET_KEY"], local_secret)


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        self.database_path = self.temp_path / "test-skillbridge.db"
        self.upload_path = self.temp_path / "uploads"
        self._app_count = 0

        self.database_path_patch = patch.object(
            database_db,
            "DATABASE_PATH",
            self.database_path,
        )
        self.database_path_patch.start()
        self.addCleanup(self.database_path_patch.stop)

        database_db.initialize_database()

        self.app = self.create_test_app()
        self.client = self.app.test_client()
        self.addCleanup(self.temp_dir.cleanup)

    def create_test_app(self, **overrides):
        self._app_count += 1
        upload_path = (
            self.upload_path
            if self._app_count == 1
            else self.temp_path / f"uploads-{self._app_count}"
        )
        config_values = {
            "APP_ENV": "testing",
            "TESTING": True,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-auth-session-secret",
            "SESSION_COOKIE_SECURE": False,
            "UPLOAD_FOLDER": str(upload_path),
        }
        config_values.update(overrides)
        test_config = type("TestConfig", (Config,), config_values)
        return create_app(test_config)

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

    def login(self, client, email, password):
        token = self.csrf_token(client, "/login")
        return client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": email,
                "password": password,
            },
        )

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

    def assert_security_headers(self, response):
        self.assertEqual(
            response.headers.get("X-Content-Type-Options"),
            "nosniff",
        )
        self.assertEqual(
            response.headers.get("Referrer-Policy"),
            "strict-origin-when-cross-origin",
        )

        policy = {}
        for directive in response.headers["Content-Security-Policy"].split(";"):
            parts = directive.strip().split()
            policy[parts[0]] = parts[1:]

        self.assertEqual(policy["default-src"], ["'self'"])
        self.assertEqual(policy["script-src"], ["'self'"])
        self.assertEqual(policy["style-src"], ["'self'"])
        self.assertEqual(policy["img-src"], ["'self'"])
        self.assertEqual(policy["font-src"], ["'self'"])
        self.assertEqual(policy["connect-src"], ["'self'"])
        self.assertEqual(policy["base-uri"], ["'self'"])
        self.assertEqual(policy["form-action"], ["'self'"])
        self.assertEqual(policy["object-src"], ["'none'"])
        self.assertEqual(policy["frame-ancestors"], ["'self'"])
        self.assertNotIn(
            "'unsafe-inline'",
            response.headers["Content-Security-Policy"],
        )
        self.assertNotIn(
            "'unsafe-eval'",
            response.headers["Content-Security-Policy"],
        )
        self.assertNotIn("Strict-Transport-Security", response.headers)

    def test_security_headers_cover_html_auth_redirect_and_error_responses(self):
        for path in (
            "/",
            "/login",
            "/register",
            "/static/css/style.css",
            "/static/js/script.js",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assert_security_headers(response)
                response.close()

        registration_response = self.register(
            self.client,
            "Header Test",
            "headers@example.test",
        )
        self.assertEqual(registration_response.status_code, 302)
        self.assert_security_headers(registration_response)

        logout_response = self.logout(self.client)
        self.assertEqual(logout_response.status_code, 302)
        self.assert_security_headers(logout_response)

        login_token = self.csrf_token(self.client, "/login")
        login_response = self.client.post(
            "/login",
            data={
                "csrf_token": login_token,
                "email": "headers@example.test",
                "password": "StrongPassword123",
            },
        )
        self.assertEqual(login_response.status_code, 302)
        self.assert_security_headers(login_response)

        not_found_response = self.client.get("/missing-security-header-route")
        self.assertEqual(not_found_response.status_code, 404)
        self.assert_security_headers(not_found_response)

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

    def test_unknown_and_known_account_failures_use_the_same_generic_response(self):
        self.assertEqual(
            self.register(
                self.client,
                "Known User",
                "known@example.test",
            ).status_code,
            302,
        )
        self.logout(self.client)

        known_response = self.login(
            self.client,
            "known@example.test",
            "WrongPassword123",
        )
        unknown_response = self.login(
            self.client,
            "unknown@example.test",
            "WrongPassword123",
        )

        self.assertEqual(known_response.status_code, 200)
        self.assertEqual(unknown_response.status_code, 200)
        for response in (known_response, unknown_response):
            self.assertIn(b"Invalid email or password.", response.data)
            self.assertNotIn(b"No account", response.data)
            self.assertNotIn(b"Unknown account", response.data)

    def test_login_attempts_are_limited_by_normalized_account_and_ip(self):
        app = self.create_test_app(
            LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS=1,
            LOGIN_RATE_LIMIT_IP_ATTEMPTS=10,
            LOGIN_RATE_LIMIT_WINDOW_SECONDS=60,
        )
        client = app.test_client()

        first_response = self.login(
            client,
            "  User@Example.Test ",
            "WrongPassword123",
        )
        normalized_account_response = self.login(
            client,
            "user@example.test",
            "WrongPassword123",
        )
        other_account_response = self.login(
            client,
            "other@example.test",
            "WrongPassword123",
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(normalized_account_response.status_code, 200)
        self.assertIn(b"Invalid email or password.", normalized_account_response.data)
        self.assertIn(b"Invalid email or password.", other_account_response.data)

        ip_limited_app = self.create_test_app(
            LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS=10,
            LOGIN_RATE_LIMIT_IP_ATTEMPTS=1,
            LOGIN_RATE_LIMIT_WINDOW_SECONDS=60,
        )
        ip_limited_client = ip_limited_app.test_client()
        self.login(
            ip_limited_client,
            "first@example.test",
            "WrongPassword123",
        )
        ip_limited_response = self.login(
            ip_limited_client,
            "second@example.test",
            "WrongPassword123",
        )
        self.assertEqual(ip_limited_response.status_code, 200)
        self.assertIn(b"Invalid email or password.", ip_limited_response.data)

    def test_development_rate_limits_are_isolated_per_app_instance(self):
        config = {
            "LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS": 1,
            "LOGIN_RATE_LIMIT_IP_ATTEMPTS": 10,
            "LOGIN_RATE_LIMIT_WINDOW_SECONDS": 60,
        }
        first_app = self.create_test_app(**config)
        second_app = self.create_test_app(**config)
        first_limiter = first_app.extensions["login_rate_limiter"]
        second_limiter = second_app.extensions["login_rate_limiter"]

        self.assertTrue(
            first_limiter.allow_attempt(
                "192.0.2.10",
                "user@example.test",
            )
        )
        self.assertFalse(
            first_limiter.allow_attempt(
                "192.0.2.10",
                "user@example.test",
            )
        )
        self.assertTrue(
            second_limiter.allow_attempt(
                "192.0.2.10",
                "user@example.test",
            )
        )

    def test_ip_rate_limit_normalizes_equivalent_ipv6_addresses(self):
        app = self.create_test_app(
            LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS=10,
            LOGIN_RATE_LIMIT_IP_ATTEMPTS=1,
            LOGIN_RATE_LIMIT_WINDOW_SECONDS=60,
        )
        limiter = app.extensions["login_rate_limiter"]

        self.assertTrue(
            limiter.allow_attempt(
                "2001:db8::1",
                "first@example.test",
            )
        )
        self.assertFalse(
            limiter.allow_attempt(
                "2001:0db8:0:0:0:0:0:1",
                "second@example.test",
            )
        )

    def test_login_cooldown_expires_and_successful_login_clears_account_limit(self):
        app = self.create_test_app(
            LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS=2,
            LOGIN_RATE_LIMIT_IP_ATTEMPTS=20,
            LOGIN_RATE_LIMIT_WINDOW_SECONDS=1,
        )
        client = app.test_client()
        self.assertEqual(
            self.register(
                client,
                "Cooldown User",
                "cooldown@example.test",
            ).status_code,
            302,
        )
        self.logout(client)

        self.login(client, "cooldown@example.test", "WrongPassword123")
        successful_login = self.login(
            client,
            "cooldown@example.test",
            "StrongPassword123",
        )
        self.assertEqual(successful_login.status_code, 302)
        self.logout(client)

        self.login(client, "cooldown@example.test", "WrongPassword123")
        self.login(client, "cooldown@example.test", "WrongPassword123")
        limited_response = self.login(
            client,
            "cooldown@example.test",
            "StrongPassword123",
        )
        self.assertEqual(limited_response.status_code, 200)
        self.assertIn(b"Invalid email or password.", limited_response.data)

        time.sleep(1.05)
        after_cooldown = self.login(
            client,
            "cooldown@example.test",
            "StrongPassword123",
        )
        self.assertEqual(after_cooldown.status_code, 302)

    def test_production_requires_configured_redis_rate_limit_storage(self):
        with self.assertRaisesRegex(
            RuntimeError,
            "LOGIN_RATE_LIMIT_REDIS_URL",
        ):
            self.create_test_app(
                APP_ENV="production",
                LOGIN_RATE_LIMIT_REDIS_URL=None,
            )

    def test_production_does_not_fall_back_when_redis_is_unavailable(self):
        with patch(
            "app.Redis.from_url",
            side_effect=RedisConnectionError("Redis unavailable"),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "configured login rate-limit Redis store",
            ):
                self.create_test_app(
                    APP_ENV="production",
                    LOGIN_RATE_LIMIT_REDIS_URL="redis://localhost:6379/15",
                )

    def test_production_apps_share_redis_login_limits(self):
        redis_store = SharedFakeRedis()
        production_config = {
            "APP_ENV": "production",
            "LOGIN_RATE_LIMIT_REDIS_URL": "redis://localhost:6379/15",
            "LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS": 2,
            "LOGIN_RATE_LIMIT_IP_ATTEMPTS": 20,
            "LOGIN_RATE_LIMIT_WINDOW_SECONDS": 60,
        }
        with patch("app.Redis.from_url", return_value=redis_store):
            first_app = self.create_test_app(**production_config)
            second_app = self.create_test_app(**production_config)

        first_client = first_app.test_client()
        second_client = second_app.test_client()
        self.assertEqual(
            self.register(
                first_client,
                "Shared Limit User",
                "shared@example.test",
            ).status_code,
            302,
        )
        self.logout(first_client)

        self.login(first_client, "shared@example.test", "WrongPassword123")
        self.login(second_client, "shared@example.test", "WrongPassword123")
        shared_limit_response = self.login(
            first_client,
            "shared@example.test",
            "StrongPassword123",
        )
        self.assertEqual(shared_limit_response.status_code, 200)
        self.assertIn(b"Invalid email or password.", shared_limit_response.data)

    def test_forwarded_ip_is_used_only_with_explicit_trusted_proxy_count(self):
        for trusted_proxy_count, expected_ip in (
            (0, "192.0.2.10"),
            (1, "203.0.113.42"),
        ):
            with self.subTest(trusted_proxy_count=trusted_proxy_count):
                app = self.create_test_app(
                    TRUSTED_PROXY_COUNT=trusted_proxy_count,
                )
                client = app.test_client()
                token = self.csrf_token(client, "/login")
                with patch(
                    "app.MemoryLoginRateLimiter.allow_attempt",
                    return_value=True,
                ) as allow_attempt:
                    response = client.post(
                        "/login",
                        data={
                            "csrf_token": token,
                            "email": "proxy@example.test",
                            "password": "WrongPassword123",
                        },
                        headers={"X-Forwarded-For": "203.0.113.42"},
                        environ_base={"REMOTE_ADDR": "192.0.2.10"},
                    )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(allow_attempt.call_args.args[0], expected_ip)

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
        self.assertIn(b"data-score", alice_analysis.data)
        self.assertNotIn(b" style=", alice_analysis.data)
        self.assertIn(b"Top matching career roles", alice_analysis.data)
        self.assertIn(b"Personalized stages", alice_analysis.data)
        alice_pdf = alice_client.get("/analysis/download")
        self.assert_security_headers(alice_pdf)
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

    def test_upload_database_read_failures_do_not_persist_or_leak_details(self):
        for index, function_name in enumerate(
            ("analyze_skill_gap", "recommend_careers"),
            start=1,
        ):
            with self.subTest(function=function_name):
                client = self.app.test_client()
                email = f"db-failure-{index}@example.test"
                registration = self.register(
                    client,
                    "Database Failure User",
                    email,
                )
                self.assertEqual(registration.status_code, 302)

                with patch(
                    f"app.{function_name}",
                    side_effect=sqlite3.OperationalError(
                        "private database diagnostic"
                    ),
                ):
                    response = self.upload_resume(
                        client,
                        f"db_failure_{index}.pdf",
                        "Python Flask SQL Git",
                        "Python Developer",
                    )

                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.headers["Location"].endswith("/upload"))
                upload_page = client.get("/upload")
                self.assertIn(
                    b"The resume analysis could not be completed.",
                    upload_page.data,
                )
                self.assertNotIn(b"private database diagnostic", upload_page.data)

        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM resumes").fetchone()[0],
                0,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM analysis_results"
                ).fetchone()[0],
                0,
            )
        self.assertEqual(list(self.upload_path.iterdir()), [])

    def test_analysis_shows_empty_state_when_no_career_role_matches_resume(self):
        client = self.app.test_client()
        registration = self.register(
            client,
            "C++ Resume User",
            "cpp-resume@example.test",
        )
        self.assertEqual(registration.status_code, 302)

        upload = self.upload_resume(
            client,
            "cpp_resume.pdf",
            "C++",
            "Python Developer",
        )
        self.assertEqual(upload.status_code, 302)

        analysis = client.get("/analysis")
        self.assertEqual(analysis.status_code, 200)
        self.assertIn(
            b"No suitable career roles match the skills currently detected "
            b"in this resume.",
            analysis.data,
        )

        report = client.get("/analysis/download")
        self.assertEqual(report.status_code, 200)
        self.assertIn(
            "No suitable career roles match the skills currently detected in this resume.",
            " ".join(self.pdf_text(report).split()),
        )

if __name__ == "__main__":
    unittest.main()
