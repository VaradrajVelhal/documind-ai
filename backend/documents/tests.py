import tempfile
from unittest.mock import patch

import fitz
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Document
from .services.pdf_extractor import PDFExtractionError

User = get_user_model()


def _create_sample_pdf_bytes(text: str = 'Sample PDF content') -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


VALID_PDF_BYTES = _create_sample_pdf_bytes()


class DocumentUploadAPITests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='alice',
            email='alice@example.com',
            password='strong-password-123',
        )
        self.other_user = User.objects.create_user(
            username='bob',
            email='bob@example.com',
            password='strong-password-123',
        )
        self.url = reverse('documents:upload')

    def test_upload_requires_authentication(self):
        pdf = SimpleUploadedFile('sample.pdf', VALID_PDF_BYTES, content_type='application/pdf')
        response = self.client.post(self.url, {'file': pdf}, format='multipart')
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_upload_pdf_generates_title_sets_owner_and_extracts_text(self):
        self.client.force_authenticate(user=self.user)
        pdf = SimpleUploadedFile('quarterly_report.pdf', VALID_PDF_BYTES, content_type='application/pdf')

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media), patch.dict(
                'os.environ', {'CHROMA_PERSIST_DIRECTORY': tmp_chroma}
            ), patch(
                'documents.services.ingestion.generate_embeddings',
                return_value=[[0.1] * 768],
            ):
                response = self.client.post(
                    self.url,
                    {'file': pdf, 'user': self.other_user.id},
                    format='multipart',
                )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            set(response.data.keys()),
            {'id', 'title', 'file_size', 'status', 'uploaded_at'},
        )
        self.assertEqual(response.data['title'], 'quarterly_report')
        self.assertEqual(response.data['file_size'], len(VALID_PDF_BYTES))
        self.assertEqual(response.data['status'], Document.Status.COMPLETED)

        doc = Document.objects.get(id=response.data['id'])
        self.assertEqual(doc.user, self.user)
        self.assertEqual(
            doc.extracted_pages,
            [{'page_number': 1, 'text': 'Sample PDF content'}],
        )

    def test_upload_pdf_with_explicit_title(self):
        self.client.force_authenticate(user=self.user)
        pdf = SimpleUploadedFile('doc.pdf', VALID_PDF_BYTES, content_type='application/pdf')

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media), patch.dict(
                'os.environ', {'CHROMA_PERSIST_DIRECTORY': tmp_chroma}
            ), patch(
                'documents.services.ingestion.generate_embeddings',
                return_value=[[0.1] * 768],
            ):
                response = self.client.post(
                    self.url,
                    {'title': 'Custom Title', 'file': pdf},
                    format='multipart',
                )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['title'], 'Custom Title')
        self.assertEqual(response.data['status'], Document.Status.COMPLETED)

    def test_upload_marks_document_failed_when_extraction_fails(self):
        self.client.force_authenticate(user=self.user)
        pdf = SimpleUploadedFile('broken.pdf', VALID_PDF_BYTES, content_type='application/pdf')

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media), patch.dict(
                'os.environ', {'CHROMA_PERSIST_DIRECTORY': tmp_chroma}
            ), patch(
                'documents.services.ingestion.extract_text_from_pdf',
                side_effect=PDFExtractionError('Corrupted PDF stream'),
            ):
                response = self.client.post(self.url, {'file': pdf}, format='multipart')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['status'], Document.Status.FAILED)

        doc = Document.objects.get(id=response.data['id'])
        self.assertEqual(doc.status, Document.Status.FAILED)
        self.assertEqual(doc.extracted_pages, [])

    def test_reject_non_pdf_file(self):
        self.client.force_authenticate(user=self.user)
        txt = SimpleUploadedFile('notes.txt', b'hello world', content_type='text/plain')
        response = self.client.post(self.url, {'file': txt}, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('file', response.data)

    def test_reject_fake_pdf_extension_with_invalid_header(self):
        self.client.force_authenticate(user=self.user)
        fake_pdf = SimpleUploadedFile('fake.pdf', b'not a pdf', content_type='application/pdf')
        response = self.client.post(self.url, {'file': fake_pdf}, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('file', response.data)

    def test_reject_empty_file(self):
        self.client.force_authenticate(user=self.user)
        empty_pdf = SimpleUploadedFile('empty.pdf', b'', content_type='application/pdf')
        response = self.client.post(self.url, {'file': empty_pdf}, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('file', response.data)

    def test_reject_file_exceeding_10mb(self):
        self.client.force_authenticate(user=self.user)
        oversized = SimpleUploadedFile(
            'large.pdf',
            b'%PDF-' + b'0' * (10 * 1024 * 1024),
            content_type='application/pdf',
        )
        response = self.client.post(self.url, {'file': oversized}, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('file', response.data)
