import tempfile
from unittest.mock import patch

import fitz
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from documents.models import Document
from documents.services.embeddings import EmbeddingError
from documents.services.ingestion import process_document
from documents.services.vector_store import get_collection, search_similar_chunks

User = get_user_model()


def _build_pdf(page_texts: list[str]) -> bytes:
    doc = fitz.open()
    for text in page_texts:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _fake_embeddings(texts, **kwargs):
    return [[1.0] + [0.0] * 767 for _ in texts]


class DocumentIngestionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='ingester',
            email='ingester@example.com',
            password='strong-password-123',
        )

    def test_process_document_succeeds_and_indexes_chunks(self):
        pdf_bytes = _build_pdf(['Page one content.', 'Page two content.'])

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                document = Document.objects.create(
                    user=self.user,
                    title='Multi Page',
                    file=SimpleUploadedFile('multi.pdf', pdf_bytes, content_type='application/pdf'),
                    file_size=len(pdf_bytes),
                )

                with patch(
                    'documents.services.ingestion.generate_embeddings',
                    side_effect=_fake_embeddings,
                ) as mock_embed:
                    process_document(document, persist_directory=tmp_chroma)

        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.COMPLETED)
        self.assertEqual(
            document.extracted_pages,
            [
                {'page_number': 1, 'text': 'Page one content.'},
                {'page_number': 2, 'text': 'Page two content.'},
            ],
        )
        mock_embed.assert_called_once()

        results = search_similar_chunks(
            [1.0] + [0.0] * 767,
            top_k=10,
            document_id=document.id,
            persist_directory=tmp_chroma,
        )
        self.assertEqual(len(results), 2)
        self.assertEqual({r.metadata['page_number'] for r in results}, {1, 2})
        self.assertTrue(all(r.metadata['document_id'] == document.id for r in results))

    def test_reprocessing_document_does_not_create_duplicate_vectors(self):
        pdf_bytes = _build_pdf(['Page one.', 'Page two.'])

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                document = Document.objects.create(
                    user=self.user,
                    title='Reprocess Doc',
                    file=SimpleUploadedFile('reprocess.pdf', pdf_bytes, content_type='application/pdf'),
                    file_size=len(pdf_bytes),
                )

                with patch(
                    'documents.services.ingestion.generate_embeddings',
                    side_effect=_fake_embeddings,
                ):
                    process_document(document, persist_directory=tmp_chroma)
                    process_document(document, persist_directory=tmp_chroma)

            collection = get_collection(tmp_chroma)
            self.assertEqual(collection.count(), 2)

    def test_document_with_no_extractable_text_completes_gracefully(self):
        blank_pdf = _build_pdf(['', '   '])

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                document = Document.objects.create(
                    user=self.user,
                    title='Blank PDF',
                    file=SimpleUploadedFile('blank.pdf', blank_pdf, content_type='application/pdf'),
                    file_size=len(blank_pdf),
                )

                with patch('documents.services.ingestion.generate_embeddings') as mock_embed:
                    process_document(document, persist_directory=tmp_chroma)

            mock_embed.assert_not_called()
            collection = get_collection(tmp_chroma)
            self.assertEqual(collection.count(), 0)

        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.COMPLETED)
        self.assertEqual(document.extracted_pages, [])

    def test_embedding_failure_marks_document_failed_and_cleans_vectors(self):
        pdf_bytes = _build_pdf(['Initial text.'])

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                document = Document.objects.create(
                    user=self.user,
                    title='Fail Doc',
                    file=SimpleUploadedFile('fail.pdf', pdf_bytes, content_type='application/pdf'),
                    file_size=len(pdf_bytes),
                )

                # First succeed so vectors exist, then fail on reprocess to verify cleanup.
                with patch(
                    'documents.services.ingestion.generate_embeddings',
                    side_effect=_fake_embeddings,
                ):
                    process_document(document, persist_directory=tmp_chroma)

                with patch(
                    'documents.services.ingestion.generate_embeddings',
                    side_effect=EmbeddingError('API quota exceeded'),
                ):
                    process_document(document, persist_directory=tmp_chroma)

            collection = get_collection(tmp_chroma)
            self.assertEqual(collection.count(), 0)

        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.FAILED)
