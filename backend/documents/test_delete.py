import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from documents.models import Document
from documents.services.chunker import DocumentChunk
from documents.services.vector_store import (
    VectorStoreError,
    get_collection,
    upsert_document_chunks,
)

User = get_user_model()


def _make_vector(primary: float = 1.0) -> list[float]:
    vec = [0.0] * 768
    vec[0] = primary
    return vec


class DocumentDeleteAPITests(APITestCase):
    def setUp(self):
        self.alice = User.objects.create_user(
            username='del_alice',
            email='del_alice@example.com',
            password='strong-password-123',
        )
        self.bob = User.objects.create_user(
            username='del_bob',
            email='del_bob@example.com',
            password='strong-password-123',
        )

    def _create_doc_with_vectors(self, user, tmp_media: str, tmp_chroma: str, title: str = 'Sample'):
        with override_settings(MEDIA_ROOT=tmp_media):
            doc = Document.objects.create(
                user=user,
                title=title,
                file=SimpleUploadedFile(
                    f'{title}.pdf',
                    b'%PDF-1.4\n%%EOF\n',
                    content_type='application/pdf',
                ),
                file_size=16,
                status=Document.Status.COMPLETED,
                extracted_pages=[{'page_number': 1, 'text': 'Sample text'}],
            )
            file_path = Path(doc.file.path)

        upsert_document_chunks(
            [
                DocumentChunk(
                    document_id=doc.id,
                    page_number=1,
                    chunk_index=0,
                    text='Sample text',
                    token_count=2,
                )
            ],
            [_make_vector(1.0)],
            persist_directory=tmp_chroma,
        )
        return doc, file_path

    def test_delete_requires_authentication(self):
        url = reverse('documents:delete', kwargs={'document_id': 1})
        response = self.client.delete(url)
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_delete_missing_document_returns_404(self):
        self.client.force_authenticate(user=self.alice)
        url = reverse('documents:delete', kwargs={'document_id': 99999})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_cross_user_deletion_returns_404_and_preserves_data(self):
        self.client.force_authenticate(user=self.bob)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            doc, file_path = self._create_doc_with_vectors(self.alice, tmp_media, tmp_chroma)
            url = reverse('documents:delete', kwargs={'document_id': doc.id})

            with override_settings(MEDIA_ROOT=tmp_media), patch.dict(
                'os.environ', {'CHROMA_PERSIST_DIRECTORY': tmp_chroma}
            ):
                response = self.client.delete(url)

            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
            self.assertTrue(Document.objects.filter(id=doc.id).exists())
            self.assertTrue(file_path.exists())
            self.assertEqual(get_collection(tmp_chroma).count(), 1)

    def test_successful_deletion_removes_db_record_vectors_and_file(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            doc, file_path = self._create_doc_with_vectors(self.alice, tmp_media, tmp_chroma)
            other_doc, other_path = self._create_doc_with_vectors(
                self.bob, tmp_media, tmp_chroma, title='BobDoc'
            )
            url = reverse('documents:delete', kwargs={'document_id': doc.id})

            with override_settings(MEDIA_ROOT=tmp_media), patch.dict(
                'os.environ', {'CHROMA_PERSIST_DIRECTORY': tmp_chroma}
            ):
                response = self.client.delete(url)

            self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
            self.assertFalse(Document.objects.filter(id=doc.id).exists())
            self.assertFalse(file_path.exists())
            # Bob's document and vector remain untouched
            self.assertTrue(Document.objects.filter(id=other_doc.id).exists())
            self.assertTrue(other_path.exists())
            self.assertEqual(get_collection(tmp_chroma).count(), 1)

    def test_deletion_handles_missing_physical_file_gracefully(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            doc, file_path = self._create_doc_with_vectors(self.alice, tmp_media, tmp_chroma)
            file_path.unlink()
            url = reverse('documents:delete', kwargs={'document_id': doc.id})

            with override_settings(MEDIA_ROOT=tmp_media), patch.dict(
                'os.environ', {'CHROMA_PERSIST_DIRECTORY': tmp_chroma}
            ):
                response = self.client.delete(url)

            self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
            self.assertFalse(Document.objects.filter(id=doc.id).exists())
            self.assertEqual(get_collection(tmp_chroma).count(), 0)

    def test_vector_cleanup_failure_preserves_record_and_file(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            doc, file_path = self._create_doc_with_vectors(self.alice, tmp_media, tmp_chroma)
            url = reverse('documents:delete', kwargs={'document_id': doc.id})

            with override_settings(MEDIA_ROOT=tmp_media), patch(
                'documents.views.delete_document_chunks',
                side_effect=VectorStoreError('ChromaDB unavailable'),
            ):
                response = self.client.delete(url)

            self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertTrue(Document.objects.filter(id=doc.id).exists())
            self.assertTrue(file_path.exists())
