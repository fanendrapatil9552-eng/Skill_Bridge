import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from flask import Flask

import modules.resume_parser as resume_parser


TESSERACT_CMD = r"D:\program file git hub\tesseract.exe"


class FakeImage:
    def __init__(self, size=(100, 100)):
        self.size = size
        self.closed = False

    def close(self):
        self.closed = True


class BrokenSizeImage(FakeImage):
    @property
    def size(self):
        raise RuntimeError("image dimensions unavailable")

    @size.setter
    def size(self, value):
        self._size = value


class FakePage:
    def __init__(
        self,
        text=None,
        image=None,
        width=612,
        height=792,
        render_error=None,
        images=None,
    ):
        self.text = text
        self.image = image or FakeImage()
        self.width = width
        self.height = height
        self.render_error = render_error
        self.images = images or []
        self.extract_text = Mock(return_value=text)
        self.to_image = Mock(side_effect=self._render)

    def _render(self, resolution):
        if self.render_error:
            raise self.render_error
        return SimpleNamespace(original=self.image)


class FakePdfiumDocument:
    def __init__(self, page_count, count_error=None):
        self.page_count = page_count
        self.count_error = count_error
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def __len__(self):
        if self.count_error:
            raise self.count_error
        return self.page_count


class ResumeParserTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.pdf_path = Path(self.temporary_directory.name) / "resume.pdf"
        self.pdf_path.write_bytes(b"%PDF-test")

        self.environment_patch = patch.dict(
            os.environ,
            {
                "OCR_ENABLED": "true",
                "OCR_TESSERACT_CMD": TESSERACT_CMD,
                "OCR_LANGUAGE": "eng",
                "OCR_DPI": "200",
            },
        )
        self.environment_patch.start()
        self.addCleanup(self.environment_patch.stop)

    def mock_pdf(self, pages):
        pdf = SimpleNamespace(pages=pages)
        pdf_context = MagicMock()
        pdf_context.__enter__.return_value = pdf
        page_count_patcher = patch.object(
            resume_parser,
            "_get_pdf_page_count",
            return_value=len(pages),
        )
        self.page_count = page_count_patcher.start()
        self.addCleanup(page_count_patcher.stop)
        patcher = patch.object(
            resume_parser.pdfplumber,
            "open",
            return_value=pdf_context,
        )
        self.pdf_open = patcher.start()
        self.addCleanup(patcher.stop)
        self.pdf_context = pdf_context
        return pdf

    def mock_engine(self, result="Recognized scanned text"):
        engine = SimpleNamespace(
            pytesseract=SimpleNamespace(tesseract_cmd=None),
            image_to_string=Mock(return_value=result),
        )
        return engine

    def test_pdfium_page_count_closes_resources_on_success_and_failure(self):
        for error in (None, RuntimeError("count failed")):
            with self.subTest(error=error):
                document = FakePdfiumDocument(3, count_error=error)
                pdfium = SimpleNamespace(
                    PdfDocument=Mock(return_value=document)
                )
                with patch.dict(sys.modules, {"pypdfium2": pdfium}):
                    if error is None:
                        self.assertEqual(
                            resume_parser._get_pdf_page_count(self.pdf_path),
                            3,
                        )
                    else:
                        with self.assertRaises(RuntimeError):
                            resume_parser._get_pdf_page_count(self.pdf_path)
                self.assertTrue(document.closed)

    def test_native_text_does_not_invoke_ocr(self):
        page = FakePage(
            "Experienced Python developer with Flask, SQL, and cloud projects."
        )
        self.mock_pdf([page])

        with patch.object(
            resume_parser.importlib,
            "import_module",
            side_effect=AssertionError("OCR should not be loaded"),
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertIn("Experienced Python developer", result)
        page.to_image.assert_not_called()
        self.pdf_context.__exit__.assert_called_once()

    def test_native_page_whitespace_is_preserved(self):
        first_page = FakePage("  First native text  ")
        second_page = FakePage("  Second native text  ")
        self.mock_pdf([first_page, second_page])

        result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(
            result,
            "First native text  \n  Second native text",
        )

    def test_short_native_text_without_scan_image_does_not_invoke_ocr(self):
        page = FakePage("John Doe")
        self.mock_pdf([page])

        with patch.object(
            resume_parser.importlib,
            "import_module",
            side_effect=AssertionError("OCR should not be loaded"),
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, "John Doe")
        page.to_image.assert_not_called()

    def test_partial_native_text_with_large_scanned_image_uses_ocr(self):
        page = FakePage(
            "John Doe",
            image=FakeImage(),
            images=[
                {
                    "x0": 0,
                    "y0": 0,
                    "x1": 612,
                    "y1": 792,
                }
            ],
        )
        self.mock_pdf([page])
        engine = self.mock_engine("John Doe Python and Flask experience")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, "John Doe Python and Flask experience")
        engine.image_to_string.assert_called_once()

    def test_normal_text_page_with_small_image_does_not_invoke_ocr(self):
        page = FakePage(
            "Experienced Python developer with Flask, SQL, and cloud projects.",
            images=[
                {
                    "x0": 10,
                    "y0": 10,
                    "x1": 80,
                    "y1": 80,
                }
            ],
        )
        self.mock_pdf([page])

        with patch.object(
            resume_parser.importlib,
            "import_module",
            side_effect=AssertionError("OCR should not be loaded"),
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertIn("Experienced Python developer", result)
        page.to_image.assert_not_called()

    def test_scanned_pdf_uses_ocr_and_configured_executable(self):
        image = FakeImage()
        page = FakePage(image=image)
        self.mock_pdf([page])
        engine = self.mock_engine("Python Flask resume")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ) as import_module:
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, "Python Flask resume")
        import_module.assert_called_once_with("pytesseract")
        self.assertEqual(engine.pytesseract.tesseract_cmd, TESSERACT_CMD)
        engine.image_to_string.assert_called_once_with(
            image,
            lang="eng",
            timeout=4,
        )
        self.assertEqual(page.to_image.call_args.kwargs["resolution"], 200)
        self.assertTrue(image.closed)

    def test_multilingual_language_configuration_is_passed_to_ocr(self):
        os.environ["OCR_LANGUAGE"] = "eng+hin+mar"
        page = FakePage(image=FakeImage())
        self.mock_pdf([page])
        engine = self.mock_engine()

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(
            engine.image_to_string.call_args.kwargs["lang"],
            "eng+hin+mar",
        )

    def test_flask_configuration_overrides_environment_settings(self):
        page = FakePage(image=FakeImage())
        self.mock_pdf([page])
        engine = self.mock_engine()
        app = Flask(__name__)
        app.config.update(
            OCR_ENABLED=True,
            OCR_TESSERACT_CMD=r"C:\test-tools\tesseract.exe",
            OCR_LANGUAGE="hin",
            OCR_DPI=150,
        )

        with (
            app.app_context(),
            patch.object(
                resume_parser.importlib,
                "import_module",
                return_value=engine,
            ),
        ):
            resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(
            engine.pytesseract.tesseract_cmd,
            r"C:\test-tools\tesseract.exe",
        )
        self.assertEqual(engine.image_to_string.call_args.kwargs["lang"], "hin")
        self.assertEqual(page.to_image.call_args.kwargs["resolution"], 150)

    def test_ocr_resolution_is_capped_at_three_hundred_dpi(self):
        os.environ["OCR_DPI"] = "900"
        page = FakePage(image=FakeImage(), width=612, height=720)
        self.mock_pdf([page])
        engine = self.mock_engine()

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(page.to_image.call_args.kwargs["resolution"], 300)

    def test_large_page_uses_reduced_resolution_within_pixel_limit(self):
        image = FakeImage(size=(3158, 3158))
        page = FakePage(
            image=image,
            width=14_400,
            height=14_400,
        )
        self.mock_pdf([page])
        engine = self.mock_engine("large scanned page")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertLess(page.to_image.call_args.kwargs["resolution"], 200)
        self.assertLessEqual(image.size[0] * image.size[1], 10_000_000)
        self.assertEqual(result, "large scanned page")

    def test_extremely_wide_and_tall_pages_are_rejected_before_rendering(self):
        for width, height in ((1_000_000_000, 0.1), (0.1, 1_000_000_000)):
            with self.subTest(width=width, height=height):
                page = FakePage(width=width, height=height)
                self.mock_pdf([page])
                engine = self.mock_engine()

                with patch.object(
                    resume_parser.importlib,
                    "import_module",
                    return_value=engine,
                ):
                    result = resume_parser.extract_resume_text(
                        str(self.pdf_path)
                    )

                self.assertIsNone(result)
                page.to_image.assert_not_called()
                engine.image_to_string.assert_not_called()

    def test_rendered_image_over_ten_megapixels_is_not_sent_to_ocr(self):
        image = FakeImage(size=(4000, 3000))
        page = FakePage(image=image)
        self.mock_pdf([page])
        engine = self.mock_engine()

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertIsNone(result)
        engine.image_to_string.assert_not_called()
        self.assertTrue(image.closed)

    def test_mixed_pdf_preserves_native_and_ocr_page_order(self):
        first_page = FakePage("Native page one contains readable resume text.")
        scanned_page = FakePage(image=FakeImage())
        last_page = FakePage("Native page three contains more readable text.")
        self.mock_pdf([first_page, scanned_page, last_page])
        engine = self.mock_engine("OCR page two")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(
            result,
            "Native page one contains readable resume text.\n"
            "OCR page two\n"
            "Native page three contains more readable text.",
        )

    def test_blank_scanned_page_adds_no_text_and_is_closed(self):
        native_page = FakePage("This readable native text remains in the result.")
        blank_image = FakeImage()
        blank_page = FakePage(image=blank_image)
        self.mock_pdf([native_page, blank_page])
        engine = self.mock_engine("")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, native_page.text)
        self.assertTrue(blank_image.closed)

    def test_blank_pdf_returns_none(self):
        page = FakePage(image=FakeImage())
        self.mock_pdf([page])
        engine = self.mock_engine("")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertIsNone(result)

    def test_missing_ocr_dependency_keeps_native_text(self):
        native_page = FakePage("Readable native resume text is preserved.")
        scanned_page = FakePage(image=FakeImage())
        self.mock_pdf([native_page, scanned_page])

        with patch.object(
            resume_parser.importlib,
            "import_module",
            side_effect=ModuleNotFoundError("pytesseract"),
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, native_page.text)
        scanned_page.to_image.assert_not_called()

    def test_ocr_disabled_keeps_normal_pdf_extraction_working(self):
        native_page = FakePage("Readable native resume text is preserved.")
        scanned_page = FakePage(image=FakeImage())
        self.mock_pdf([native_page, scanned_page])
        os.environ["OCR_ENABLED"] = "false"

        with patch.object(
            resume_parser.importlib,
            "import_module",
            side_effect=AssertionError("Disabled OCR must not be loaded"),
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, native_page.text)
        scanned_page.to_image.assert_not_called()

    def test_ocr_timeout_preserves_other_pages_and_closes_image(self):
        first_page = FakePage("Native page one remains available.")
        image = FakeImage()
        scanned_page = FakePage(image=image)
        last_page = FakePage("Native page three remains available.")
        self.mock_pdf([first_page, scanned_page, last_page])
        engine = self.mock_engine()
        engine.image_to_string.side_effect = TimeoutError("OCR timeout")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(
            result,
            "Native page one remains available.\n"
            "Native page three remains available.",
        )
        self.assertTrue(image.closed)

    def test_tesseract_failure_preserves_native_text_and_stops_ocr(self):
        native_page = FakePage("Native text survives an OCR engine error.")
        first_image = FakeImage()
        first_scanned_page = FakePage(image=first_image)
        later_scanned_page = FakePage(image=FakeImage())
        self.mock_pdf([native_page, first_scanned_page, later_scanned_page])
        engine = self.mock_engine()
        engine.image_to_string.side_effect = RuntimeError(
            "Tesseract language data is unavailable"
        )

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, native_page.text)
        self.assertTrue(first_image.closed)
        later_scanned_page.to_image.assert_not_called()
        self.pdf_context.__exit__.assert_called_once()

    def test_pdf_page_count_limit_rejects_more_than_twenty_pages(self):
        from reportlab.pdfgen import canvas

        with tempfile.TemporaryDirectory() as temporary_directory:
            oversized_path = Path(temporary_directory) / "oversized.pdf"
            document = canvas.Canvas(str(oversized_path))
            for _ in range(resume_parser.MAX_PDF_PAGES + 1):
                document.showPage()
            document.save()

            with patch.object(resume_parser.pdfplumber, "open") as pdf_open:
                result = resume_parser.extract_resume_text(str(oversized_path))

        self.assertIsNone(result)
        pdf_open.assert_not_called()

    def test_at_most_ten_pages_are_rendered_for_ocr(self):
        pages = [FakePage(image=FakeImage()) for _ in range(12)]
        self.mock_pdf(pages)
        engine = self.mock_engine("scanned")

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(engine.image_to_string.call_count, 10)
        self.assertEqual(
            sum(page.to_image.call_count for page in pages),
            10,
        )
        self.assertEqual(result, "\n".join(["scanned"] * 10))
        self.assertTrue(all(page.image.closed for page in pages[:10]))
        self.assertTrue(all(not page.image.closed for page in pages[10:]))

    def test_total_ocr_time_budget_stops_additional_pages(self):
        pages = [FakePage(image=FakeImage()) for _ in range(2)]
        self.mock_pdf(pages)
        engine = self.mock_engine("scanned")

        with (
            patch.object(
                resume_parser.importlib,
                "import_module",
                return_value=engine,
            ),
            patch.object(
                resume_parser.time,
                "monotonic",
                side_effect=[0, 0, 0, 31],
            ),
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        engine.image_to_string.assert_called_once()
        self.assertEqual(result, "scanned")
        self.assertTrue(pages[0].image.closed)
        self.assertTrue(not pages[1].image.closed)

    def test_render_time_consumes_total_ocr_deadline(self):
        image = FakeImage()
        page = FakePage(image=image)
        self.mock_pdf([page])
        engine = self.mock_engine()

        with (
            patch.object(
                resume_parser.importlib,
                "import_module",
                return_value=engine,
            ),
            patch.object(
                resume_parser.time,
                "monotonic",
                side_effect=[0, 0, 31],
            ),
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        page.to_image.assert_called_once()
        engine.image_to_string.assert_not_called()
        self.assertIsNone(result)
        self.assertTrue(image.closed)

    def test_rendering_failure_does_not_discard_native_text(self):
        failed_page = FakePage(render_error=OSError("render failure"))
        native_page = FakePage("Readable native text on a later page.")
        self.mock_pdf([failed_page, native_page])
        engine = self.mock_engine()

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(result, native_page.text)
        engine.image_to_string.assert_not_called()

    def test_unexpected_ocr_preparation_error_preserves_native_text(self):
        first_page = FakePage("Native page one is preserved.")
        image = BrokenSizeImage()
        scanned_page = FakePage(image=image)
        last_page = FakePage("Native page three is preserved.")
        self.mock_pdf([first_page, scanned_page, last_page])
        engine = self.mock_engine()

        with patch.object(
            resume_parser.importlib,
            "import_module",
            return_value=engine,
        ):
            result = resume_parser.extract_resume_text(str(self.pdf_path))

        self.assertEqual(
            result,
            "Native page one is preserved.\nNative page three is preserved.",
        )
        self.assertTrue(image.closed)
        self.pdf_context.__exit__.assert_called_once()

    def test_missing_corrupt_and_unsupported_pdfs_fail_safely(self):
        self.assertIsNone(
            resume_parser.extract_resume_text(
                str(Path(self.temporary_directory.name) / "missing.pdf")
            )
        )

        for contents in (
            b"%PDF-1.7\nnot a valid PDF document",
            b"This file is not a PDF document",
        ):
            with self.subTest(contents=contents[:8]):
                self.pdf_path.write_bytes(contents)
                self.assertIsNone(
                    resume_parser.extract_resume_text(str(self.pdf_path))
                )

    def test_encrypted_pdf_fails_safely(self):
        from reportlab.pdfgen import canvas

        with tempfile.TemporaryDirectory() as temporary_directory:
            encrypted_path = Path(temporary_directory) / "encrypted.pdf"
            document = canvas.Canvas(
                str(encrypted_path),
                encrypt="resume-password",
            )
            document.drawString(72, 720, "Confidential resume text")
            document.save()

            self.assertIsNone(
                resume_parser.extract_resume_text(str(encrypted_path))
            )

    def test_real_blank_pdf_page_returns_none(self):
        from reportlab.pdfgen import canvas

        with tempfile.TemporaryDirectory() as temporary_directory:
            blank_path = Path(temporary_directory) / "blank.pdf"
            document = canvas.Canvas(str(blank_path))
            document.showPage()
            document.save()

            with patch.dict(os.environ, {"OCR_ENABLED": "false"}):
                result = resume_parser.extract_resume_text(str(blank_path))

        self.assertIsNone(result)

    def test_real_ocr_smoke_when_optional_dependencies_are_available(self):
        if importlib.util.find_spec("pytesseract") is None:
            self.skipTest("pytesseract is not installed")
        if importlib.util.find_spec("PIL") is None:
            self.skipTest("Pillow is not installed")

        tesseract_cmd = os.getenv("OCR_TESSERACT_CMD", TESSERACT_CMD)
        if not Path(tesseract_cmd).is_file():
            self.skipTest("Configured Tesseract executable is unavailable")

        import pytesseract
        from PIL import Image, ImageDraw, ImageFont
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        try:
            if "eng" not in pytesseract.get_languages(config=""):
                self.skipTest("English Tesseract language data is unavailable")
        except Exception as error:
            self.skipTest(
                f"Tesseract OCR is unavailable ({type(error).__name__})"
            )

        try:
            font = ImageFont.truetype("arial.ttf", 64)
        except OSError:
            self.skipTest("No suitable English test font is available")

        with tempfile.TemporaryDirectory() as temporary_directory:
            pdf_path = Path(temporary_directory) / "ocr-smoke.pdf"
            image = Image.new("RGB", (1200, 220), "white")
            try:
                ImageDraw.Draw(image).text(
                    (30, 45),
                    "SKILLBRIDGE OCR",
                    font=font,
                    fill="black",
                )
                document = canvas.Canvas(
                    str(pdf_path),
                    pagesize=(612, 792),
                )
                document.drawImage(
                    ImageReader(image),
                    56,
                    350,
                    width=500,
                    height=100,
                )
                document.save()
            finally:
                image.close()

            with patch.dict(
                os.environ,
                {
                    "OCR_ENABLED": "true",
                    "OCR_TESSERACT_CMD": tesseract_cmd,
                    "OCR_LANGUAGE": "eng",
                    "OCR_DPI": "200",
                },
            ):
                extracted_text = resume_parser.extract_resume_text(
                    str(pdf_path)
                )

        self.assertIsNotNone(extracted_text)
        self.assertIn("SKILLBRIDGE OCR", extracted_text.upper())


if __name__ == "__main__":
    unittest.main()
