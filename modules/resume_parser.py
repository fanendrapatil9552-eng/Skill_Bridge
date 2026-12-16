"""Utilities for extracting text from uploaded PDF resumes."""

import importlib
import logging
import math
import os
from pathlib import Path
import re
import time
from typing import Optional

import pdfplumber
from flask import current_app, has_app_context


logger = logging.getLogger(__name__)

MAX_PDF_PAGES = 20
MAX_OCR_PAGES = 10
DEFAULT_OCR_DPI = 200
MAX_OCR_DPI = 300
MAX_RENDERED_PIXELS = 10_000_000
MAX_RENDERED_AXIS_PIXELS = int(math.sqrt(MAX_RENDERED_PIXELS)) - 1
OCR_PAGE_TIMEOUT_SECONDS = 4
OCR_TOTAL_TIMEOUT_SECONDS = 30
DEFAULT_TESSERACT_CMD = r"D:\program file git hub\tesseract.exe"
DEFAULT_OCR_LANGUAGE = "eng"
MIN_NATIVE_TEXT_WITH_IMAGE_CHARACTERS = 80
SUBSTANTIAL_IMAGE_AREA_RATIO = 0.25
OCR_LANGUAGE_PATTERN = re.compile(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*")


def _configured_value(config_key: str, environment_key: str, default):
    if has_app_context():
        return current_app.config.get(
            config_key,
            os.getenv(environment_key, default),
        )
    return os.getenv(environment_key, default)


def _ocr_is_enabled() -> bool:
    value = _configured_value("OCR_ENABLED", "OCR_ENABLED", True)
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() in {"1", "true", "yes", "on"}


def _ocr_resolution() -> int:
    value = _configured_value("OCR_DPI", "OCR_DPI", DEFAULT_OCR_DPI)
    try:
        resolution = int(value)
    except (TypeError, ValueError):
        logger.warning("Invalid OCR resolution; using the default.")
        return DEFAULT_OCR_DPI
    return min(MAX_OCR_DPI, max(1, resolution))


def _ocr_language() -> Optional[str]:
    value = _configured_value(
        "OCR_LANGUAGE",
        "OCR_LANGUAGE",
        DEFAULT_OCR_LANGUAGE,
    )
    language = str(value).strip()
    if not OCR_LANGUAGE_PATTERN.fullmatch(language):
        logger.warning("Invalid OCR language configuration; OCR is disabled.")
        return None
    return language


def _tesseract_command() -> str:
    value = _configured_value(
        "OCR_TESSERACT_CMD",
        "OCR_TESSERACT_CMD",
        DEFAULT_TESSERACT_CMD,
    )
    command = str(value).strip()
    return command or DEFAULT_TESSERACT_CMD


def _load_ocr_engine():
    try:
        engine = importlib.import_module("pytesseract")
        engine.pytesseract.tesseract_cmd = _tesseract_command()
        return engine
    except Exception as error:
        logger.warning(
            "OCR is unavailable; native PDF text will still be used (%s).",
            type(error).__name__,
        )
        return None


def _get_pdf_page_count(path: Path) -> int:
    import pypdfium2

    with pypdfium2.PdfDocument(path) as pdf:
        return len(pdf)


def _has_substantial_image_content(page) -> Optional[bool]:
    try:
        width = float(page.width)
        height = float(page.height)
        page_area = width * height
        if not math.isfinite(page_area) or page_area <= 0:
            return None

        image_area = 0.0
        for image in page.images:
            image_width = max(0.0, float(image["x1"]) - float(image["x0"]))
            image_height = max(0.0, float(image["y1"]) - float(image["y0"]))
            image_area += image_width * image_height
    except Exception as error:
        logger.warning(
            "PDF page image analysis failed (%s).",
            type(error).__name__,
        )
        return None

    return min(page_area, image_area) / page_area >= SUBSTANTIAL_IMAGE_AREA_RATIO


def _has_sufficient_native_text(page, text: str) -> bool:
    readable_characters = sum(character.isalnum() for character in text)
    if readable_characters == 0:
        return False
    if readable_characters >= MIN_NATIVE_TEXT_WITH_IMAGE_CHARACTERS:
        return True
    return _has_substantial_image_content(page) is False


def _page_render_dimensions(page):
    width = float(page.width)
    height = float(page.height)
    for box_name in ("mediabox", "cropbox"):
        try:
            x0, y0, x1, y1 = map(float, getattr(page, box_name))
        except AttributeError:
            continue
        except (TypeError, ValueError):
            continue
        width = max(width, abs(x1 - x0))
        height = max(height, abs(y1 - y0))
    return width, height


def _page_ocr_resolution(page, configured_resolution: int) -> Optional[float]:
    try:
        width, height = _page_render_dimensions(page)
    except Exception as error:
        logger.warning(
            "OCR page geometry is unavailable (%s).",
            type(error).__name__,
        )
        return None

    if (
        not math.isfinite(width)
        or not math.isfinite(height)
        or width <= 0
        or height <= 0
    ):
        return None

    try:
        area_limited_resolution = math.sqrt(
            MAX_RENDERED_PIXELS * 72 * 72 / (width * height)
        )
    except (ArithmeticError, OverflowError):
        return None
    width_limited_resolution = MAX_RENDERED_AXIS_PIXELS * 72 / width
    height_limited_resolution = MAX_RENDERED_AXIS_PIXELS * 72 / height
    resolution = min(
        configured_resolution,
        area_limited_resolution,
        width_limited_resolution,
        height_limited_resolution,
    )
    if resolution < 1:
        return None
    if resolution < configured_resolution:
        resolution *= 0.999
    return resolution


def _combined_page_text(native_text: str, ocr_text: str) -> str:
    native_text = native_text.strip()
    ocr_text = ocr_text.strip()
    if not native_text:
        return ocr_text
    if not ocr_text:
        return native_text

    normalized_native = " ".join(native_text.split()).casefold()
    normalized_ocr = " ".join(ocr_text.split()).casefold()
    if normalized_native in normalized_ocr:
        return ocr_text
    if normalized_ocr in normalized_native:
        return native_text
    return f"{native_text}\n{ocr_text}"


def extract_resume_text(pdf_path: str) -> Optional[str]:
    """Extract native PDF text and OCR pages without sufficient native text.

    Returns the extracted text, or None when the PDF is missing, invalid,
    unreadable, or contains no text.
    """
    try:
        path = Path(pdf_path)
        if not path.is_file():
            return None

        page_count = _get_pdf_page_count(path)
        if page_count > MAX_PDF_PAGES:
            logger.warning("Resume PDF exceeds the %d-page limit.", MAX_PDF_PAGES)
            return None

        extracted_pages = []
        with pdfplumber.open(path) as pdf:
            pages = pdf.pages
            if not pages:
                return None
            if len(pages) > MAX_PDF_PAGES:
                logger.warning("Resume PDF exceeds the %d-page limit.", MAX_PDF_PAGES)
                return None

            ocr_enabled = _ocr_is_enabled()
            ocr_language = _ocr_language() if ocr_enabled else None
            ocr_engine = None
            ocr_unavailable = not ocr_enabled or ocr_language is None
            ocr_attempts = 0
            ocr_deadline = None

            for page_number, page in enumerate(pages, start=1):
                try:
                    native_text = page.extract_text() or ""
                except Exception as error:
                    logger.warning(
                        "Native text extraction failed on PDF page %d (%s).",
                        page_number,
                        type(error).__name__,
                    )
                    native_text = ""

                if _has_sufficient_native_text(page, native_text):
                    extracted_pages.append(native_text)
                    continue

                page_text = native_text
                if not ocr_unavailable and ocr_attempts < MAX_OCR_PAGES:
                    if ocr_engine is None:
                        ocr_engine = _load_ocr_engine()
                        ocr_unavailable = ocr_engine is None

                    if not ocr_unavailable:
                        if ocr_deadline is None:
                            # Render time consumes this soft deadline, but a
                            # synchronous renderer cannot be interrupted.
                            ocr_deadline = (
                                time.monotonic() + OCR_TOTAL_TIMEOUT_SECONDS
                            )

                        remaining_seconds = ocr_deadline - time.monotonic()
                        if remaining_seconds > 0:
                            ocr_attempts += 1
                            try:
                                resolution = _page_ocr_resolution(
                                    page,
                                    _ocr_resolution(),
                                )
                            except Exception as error:
                                logger.warning(
                                    "OCR preparation failed on PDF page %d (%s).",
                                    page_number,
                                    type(error).__name__,
                                )
                                resolution = None
                            if resolution is not None:
                                page_image = None
                                try:
                                    page_image = page.to_image(
                                        resolution=resolution,
                                    ).original
                                except Exception as error:
                                    logger.warning(
                                        "PDF page %d could not be rendered for OCR (%s).",
                                        page_number,
                                        type(error).__name__,
                                    )
                                else:
                                    try:
                                        image_width, image_height = page_image.size
                                        if (
                                            image_width * image_height
                                            > MAX_RENDERED_PIXELS
                                        ):
                                            logger.warning(
                                                "PDF page %d exceeds the OCR image-size limit.",
                                                page_number,
                                            )
                                        else:
                                            remaining_seconds = (
                                                ocr_deadline - time.monotonic()
                                            )
                                            if remaining_seconds > 0:
                                                try:
                                                    ocr_text = (
                                                        ocr_engine.image_to_string(
                                                            page_image,
                                                            lang=ocr_language,
                                                            timeout=min(
                                                                OCR_PAGE_TIMEOUT_SECONDS,
                                                                remaining_seconds,
                                                            ),
                                                        )
                                                    )
                                                except Exception as error:
                                                    logger.warning(
                                                        "OCR failed on PDF page %d (%s).",
                                                        page_number,
                                                        type(error).__name__,
                                                    )
                                                    is_timeout = (
                                                        isinstance(error, TimeoutError)
                                                        or "timeout"
                                                        in str(error).casefold()
                                                    )
                                                    if not is_timeout:
                                                        ocr_unavailable = True
                                                else:
                                                    if isinstance(ocr_text, str):
                                                        page_text = _combined_page_text(
                                                            native_text,
                                                            ocr_text,
                                                        )
                                            else:
                                                logger.warning(
                                                    "The total OCR time budget was exhausted."
                                                )
                                    except Exception as error:
                                        logger.warning(
                                            "OCR preparation failed on PDF page %d (%s).",
                                            page_number,
                                            type(error).__name__,
                                        )
                                        ocr_unavailable = True
                                    finally:
                                        try:
                                            page_image.close()
                                        except Exception as error:
                                            logger.warning(
                                                "OCR image cleanup failed (%s).",
                                                type(error).__name__,
                                            )

                        elif ocr_deadline is not None:
                            logger.warning(
                                "The total OCR time budget was exhausted."
                            )

                if page_text:
                    extracted_pages.append(page_text)

        resume_text = "\n".join(extracted_pages).strip()
        return resume_text if resume_text else None

    except Exception as error:
        logger.warning(
            "Resume PDF could not be read (%s).",
            type(error).__name__,
        )
        return None
