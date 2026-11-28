import io
import tempfile
from pathlib import Path

import fitz
from django.test import SimpleTestCase

from documents.services.pdf_extractor import (
    ExtractedPage,
    PDFExtractionError,
    extract_text_from_pdf,
)


def _build_pdf_bytes(page_texts: list[str]) -> bytes:
    """Create an in-memory PDF with the given per-page text strings."""
    doc = fitz.open()
    for text in page_texts:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


class PDFExtractorTests(SimpleTestCase):
    def test_extracts_text_per_page_with_one_based_page_numbers(self):
        pdf_bytes = _build_pdf_bytes(['First page content', 'Second page content'])

        result = extract_text_from_pdf(pdf_bytes)

        self.assertEqual(
            result,
            [
                ExtractedPage(page_number=1, text='First page content'),
                ExtractedPage(page_number=2, text='Second page content'),
            ],
        )

    def test_preserves_page_numbers_when_intermediate_page_is_blank(self):
        pdf_bytes = _build_pdf_bytes(['Page one', '', 'Page three'])

        result = extract_text_from_pdf(pdf_bytes)

        self.assertEqual(
            result,
            [
                ExtractedPage(page_number=1, text='Page one'),
                ExtractedPage(page_number=3, text='Page three'),
            ],
        )

    def test_extracts_from_file_path_and_binary_stream(self):
        pdf_bytes = _build_pdf_bytes(['Hello from disk'])

        with tempfile.TemporaryDirectory() as tmp_dir:
            pdf_path = Path(tmp_dir) / 'sample.pdf'
            pdf_path.write_bytes(pdf_bytes)

            from_path = extract_text_from_pdf(pdf_path)
            from_stream = extract_text_from_pdf(io.BytesIO(pdf_bytes))

        expected = [ExtractedPage(page_number=1, text='Hello from disk')]
        self.assertEqual(from_path, expected)
        self.assertEqual(from_stream, expected)

    def test_pdf_with_no_extractable_text_returns_empty_list(self):
        pdf_bytes = _build_pdf_bytes(['', '   '])

        result = extract_text_from_pdf(pdf_bytes)

        self.assertEqual(result, [])

    def test_empty_bytes_raises_pdf_extraction_error(self):
        with self.assertRaises(PDFExtractionError):
            extract_text_from_pdf(b'')

    def test_corrupted_pdf_raises_pdf_extraction_error(self):
        with self.assertRaises(PDFExtractionError):
            extract_text_from_pdf(b'%PDF-1.4\ncorrupted-binary-data')

    def test_missing_file_raises_pdf_extraction_error(self):
        with self.assertRaises(PDFExtractionError):
            extract_text_from_pdf('/nonexistent/path/missing.pdf')
