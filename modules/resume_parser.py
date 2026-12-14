"""Utilities for extracting text from uploaded PDF resumes."""

from pathlib import Path
from typing import Optional

import pdfplumber


def extract_resume_text(pdf_path: str) -> Optional[str]:
    """Extract text from every page of a PDF resume.

    Returns the extracted text, or None when the PDF is missing, invalid,
    unreadable, or contains no text.
    """
    try:
        path = Path(pdf_path)

        if not path.is_file():
            return None

        extracted_pages = []

        with pdfplumber.open(path) as pdf:
            if not pdf.pages:
                return None

            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    extracted_pages.append(page_text)

        resume_text = "\n".join(extracted_pages).strip()
        return resume_text if resume_text else None

    except Exception:
        # Covers PDF parsing and library-specific exceptions without exposing
        # internal details to the caller.
        return None