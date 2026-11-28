from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import fitz


class PDFExtractionError(Exception):
    """Raised when a PDF file cannot be opened or parsed."""


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    """Extracted text content for a single 1-based PDF page."""

    page_number: int
    text: str


def extract_text_from_pdf(source: str | Path | bytes | BinaryIO) -> list[ExtractedPage]:
    """
    Extract text per page from a PDF using PyMuPDF.

    Args:
        source: File path (str or Path), raw PDF bytes, or a binary file-like object.

    Returns:
        A list of ExtractedPage instances with 1-based page numbers for pages
        containing extractable text. Returns an empty list for valid PDFs with
        no extractable text.

    Raises:
        PDFExtractionError: If the source is missing, empty, or corrupted.
    """
    pdf_bytes = _read_pdf_bytes(source)
    if not pdf_bytes:
        raise PDFExtractionError('The PDF file is empty.')

    try:
        doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    except Exception as exc:
        raise PDFExtractionError('Unable to open or parse the PDF file.') from exc

    pages: list[ExtractedPage] = []
    try:
        for index, page in enumerate(doc, start=1):
            text = (page.get_text('text') or '').strip()
            if text:
                pages.append(ExtractedPage(page_number=index, text=text))
    except Exception as exc:
        raise PDFExtractionError('Error occurred while extracting text from PDF.') from exc
    finally:
        doc.close()

    return pages


def _read_pdf_bytes(source: str | Path | bytes | BinaryIO) -> bytes:
    """Normalize supported PDF input sources into raw bytes."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.is_file():
            raise PDFExtractionError(f'PDF file not found: {path}')
        try:
            return path.read_bytes()
        except OSError as exc:
            raise PDFExtractionError(f'Unable to read PDF file: {path}') from exc

    if isinstance(source, (bytes, bytearray)):
        return bytes(source)

    if hasattr(source, 'read'):
        try:
            if hasattr(source, 'seek'):
                source.seek(0)
            data = source.read()
        except Exception as exc:
            raise PDFExtractionError('Unable to read PDF stream.') from exc
        if not isinstance(data, (bytes, bytearray)):
            raise PDFExtractionError('PDF stream must be opened in binary mode.')
        return bytes(data)

    raise PDFExtractionError('Unsupported PDF source type.')