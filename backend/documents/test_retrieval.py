import json
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from google.genai import errors
from rest_framework import status
from rest_framework.test import APITestCase

from documents.models import Document
from documents.services.chunker import DocumentChunk
from documents.services.retrieval import NO_RELEVANT_CHUNKS_ANSWER, QUOTA_EXCEEDED_MESSAGE
from documents.services.vector_store import upsert_document_chunks

User = get_user_model()


def _make_vector(primary: float, secondary: float = 0.0) -> list[float]:
    vec = [0.0] * 768
    vec[0] = primary
    vec[1] = secondary
    return vec


class ChatAskAPITests(APITestCase):
    def setUp(self):
        self.alice = User.objects.create_user(
            username='alice',
            email='alice@example.com',
            password='strong-password-123',
        )
        self.bob = User.objects.create_user(
            username='bob',
            email='bob@example.com',
            password='strong-password-123',
        )
        self.url = reverse('chat-ask')

    def _create_document(self, user, title: str, doc_status=Document.Status.COMPLETED) -> Document:
        return Document.objects.create(
            user=user,
            title=title,
            file=SimpleUploadedFile(f'{title}.pdf', b'%PDF-1.4\n%%EOF\n', content_type='application/pdf'),
            file_size=16,
            status=doc_status,
        )

    def test_requires_authentication(self):
        response = self.client.post(self.url, {'question': 'What is the policy?'}, format='json')
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_rejects_blank_question(self):
        self.client.force_authenticate(user=self.alice)
        response = self.client.post(self.url, {'question': '   '}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('question', response.data)

    def test_rejects_access_to_another_users_document(self):
        self.client.force_authenticate(user=self.alice)
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                bob_doc = self._create_document(self.bob, 'Secret Doc')

        response = self.client.post(
            self.url,
            {'question': 'Tell me secrets', 'document_id': bob_doc.id},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_answers_question_with_citations_and_document_filter(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Employee Handbook')
                bob_doc = self._create_document(self.bob, 'Bob Private Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=3,
                        chunk_index=0,
                        text='Employees receive 20 days of paid time off annually.',
                        token_count=10,
                    ),
                    DocumentChunk(
                        document_id=bob_doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Bob confidential salary info.',
                        token_count=6,
                    ),
                ],
                [_make_vector(1.0, 0.0), _make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.return_value = SimpleNamespace(
                text='Employees receive 20 days of paid time off annually (Page 3).'
            )

            with patch.dict(
                'os.environ',
                {'CHROMA_PERSIST_DIRECTORY': tmp_chroma, 'GEMINI_API_KEY': 'test-key'},
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ) as mock_embed, patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'How many PTO days do employees get?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_embed.assert_called_once_with(
            ['How many PTO days do employees get?'],
            task_type='RETRIEVAL_QUERY',
            client=None,
        )
        self.assertEqual(
            response.data['answer'],
            'Employees receive 20 days of paid time off annually (Page 3).',
        )
        self.assertEqual(
            response.data['citations'],
            [
                {
                    'document_id': alice_doc.id,
                    'document_title': 'Employee Handbook',
                    'page_number': 3,
                    'text': 'Employees receive 20 days of paid time off annually.',
                }
            ],
        )

    def test_unfiltered_search_enforces_user_ownership(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Alice Doc')
                bob_doc = self._create_document(self.bob, 'Bob Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=2,
                        chunk_index=0,
                        text='Alice public policy.',
                        token_count=4,
                    ),
                    DocumentChunk(
                        document_id=bob_doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Bob private policy.',
                        token_count=4,
                    ),
                ],
                [_make_vector(0.8, 0.2), _make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.return_value = SimpleNamespace(text='Alice policy answer.')

            with patch.dict(
                'os.environ',
                {'CHROMA_PERSIST_DIRECTORY': tmp_chroma, 'GEMINI_API_KEY': 'test-key'},
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'What is the policy?'},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['citations']), 1)
        self.assertEqual(response.data['citations'][0]['document_id'], alice_doc.id)

    def test_no_relevant_chunks_returns_graceful_response_without_gemini_call(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                self._create_document(self.alice, 'Empty Indexed Doc')

            with patch.dict(
                'os.environ',
                {'CHROMA_PERSIST_DIRECTORY': tmp_chroma, 'GEMINI_API_KEY': 'test-key'},
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._generate_grounded_answer',
            ) as mock_gen:
                response = self.client.post(
                    self.url,
                    {'question': 'Anything here?'},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['answer'], NO_RELEVANT_CHUNKS_ANSWER)
        self.assertEqual(response.data['citations'], [])
        mock_gen.assert_not_called()

    @patch('documents.services.retrieval.time.sleep')
    def test_gemini_api_failure_returns_503(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Policy Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Some content.',
                        token_count=3,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = errors.APIError(
                code=503,
                response_json={'error': {'message': 'Model overloaded'}},
            )

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'What does it say?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertTrue(response.data['retryable'])
        self.assertIn('temporarily unavailable', response.data['detail'].lower())
        # 3 attempts on primary + 3 attempts on fallback = 6 calls
        self.assertEqual(mock_client.models.generate_content.call_count, 6)
        self.assertEqual(mock_sleep.call_count, 4)

    @patch('documents.services.retrieval.time.sleep')
    def test_retries_transient_503_and_succeeds_on_primary_model(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Policy Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Employees get 20 PTO days.',
                        token_count=6,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = [
                errors.APIError(code=503, response_json={'error': {'message': 'Busy'}}),
                SimpleNamespace(text='Employees get 20 PTO days (Page 1).'),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'How many PTO days?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['answer'], 'Employees get 20 PTO days (Page 1).')
        self.assertEqual(mock_client.models.generate_content.call_count, 2)
        self.assertEqual(mock_sleep.call_count, 1)
        for call in mock_client.models.generate_content.call_args_list:
            self.assertEqual(call.kwargs['model'], 'gemini-3.8-flash')

    @patch('documents.services.retrieval.time.sleep')
    def test_falls_back_to_secondary_model_after_primary_retries_exhausted(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Policy Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=2,
                        chunk_index=0,
                        text='Remote work is allowed two days a week.',
                        token_count=8,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = [
                errors.APIError(code=503, response_json={'error': {'message': 'Busy'}}),
                errors.APIError(code=502, response_json={'error': {'message': 'Bad gateway'}}),
                errors.APIError(code=500, response_json={'error': {'message': 'Internal'}}),
                SimpleNamespace(text='Remote work is allowed two days a week (Page 2).'),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'What is the remote work policy?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['answer'], 'Remote work is allowed two days a week (Page 2).')
        calls = mock_client.models.generate_content.call_args_list
        self.assertEqual(len(calls), 4)
        self.assertEqual([c.kwargs['model'] for c in calls[:3]], ['gemini-3.8-flash'] * 3)
        self.assertEqual(calls[3].kwargs['model'], 'gemini-3.5-flash')
        # Fallback receives identical context prompt and system instruction
        self.assertEqual(calls[3].kwargs['contents'], calls[0].kwargs['contents'])
        self.assertEqual(
            calls[3].kwargs['config'].system_instruction,
            calls[0].kwargs['config'].system_instruction,
        )

    @patch('documents.services.retrieval.time.sleep')
    def test_does_not_retry_permanent_404_error(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Policy Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Some content.',
                        token_count=3,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = errors.APIError(
                code=404,
                response_json={'error': {'message': 'Not found'}},
            )

            with patch.dict(
                'os.environ',
                {'CHROMA_PERSIST_DIRECTORY': tmp_chroma, 'GEMINI_API_KEY': 'test-key'},
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'What does it say?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertFalse(response.data['retryable'])
        self.assertEqual(mock_client.models.generate_content.call_count, 1)
        mock_sleep.assert_not_called()

    @patch('documents.services.retrieval.time.sleep')
    def test_handles_504_and_timeout_with_fallback_and_preserves_citations(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Timeout Test Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=i + 1,
                        chunk_index=i,
                        text=f'Chunk {i} content.',
                        token_count=4,
                    )
                    for i in range(5)
                ],
                [_make_vector(1.0, 0.0)] * 5,
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = [
                errors.APIError(code=504, response_json={'error': {'message': 'Deadline exceeded'}}),
                TimeoutError('Read timed out'),
                errors.APIError(code=504, response_json={'error': {'message': 'Deadline exceeded'}}),
                SimpleNamespace(text='Fallback answer after 504 and timeout.'),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash-lite',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'What happened?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['answer'], 'Fallback answer after 504 and timeout.')
        # Default top_k=4 limits citations to 4 even when 5 chunks exist
        self.assertEqual(len(response.data['citations']), 4)
        self.assertTrue(all(c['document_id'] == alice_doc.id for c in response.data['citations']))
        calls = mock_client.models.generate_content.call_args_list
        self.assertEqual(calls[3].kwargs['model'], 'gemini-3.5-flash-lite')
        self.assertEqual(calls[3].kwargs['config'].max_output_tokens, 768)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_reuses_gemini_client_per_key_and_timeout(self):
        from documents.services.retrieval import _CLIENT_CACHE, _build_client

        _CLIENT_CACHE.clear()
        with patch.dict(
            'os.environ',
            {'GEMINI_API_KEY': 'cache-test-key', 'GEMINI_GENERATION_TIMEOUT_MS': '15000'},
        ), patch('documents.services.retrieval.genai.Client') as mock_cls:
            mock_cls.side_effect = [MagicMock(name='c1'), MagicMock(name='c2')]
            c1 = _build_client()
            c2 = _build_client()

        self.assertIs(c1, c2)
        mock_cls.assert_called_once()
        _CLIENT_CACHE.clear()

    @patch('documents.services.retrieval.time.sleep')
    def test_non_streaming_primary_429_falls_back_immediately(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'Quota Fallback Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Fallback works on 429.',
                        token_count=5,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = [
                errors.APIError(code=429, response_json={'error': {'message': 'Quota exceeded'}}),
                SimpleNamespace(text='Answered via fallback.'),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash-lite',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'Does fallback work?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['answer'], 'Answered via fallback.')
        calls = mock_client.models.generate_content.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].kwargs['model'], 'gemini-3.8-flash')
        self.assertEqual(calls[1].kwargs['model'], 'gemini-3.5-flash-lite')
        self.assertEqual(calls[1].kwargs['contents'], calls[0].kwargs['contents'])
        self.assertEqual(
            calls[1].kwargs['config'].system_instruction,
            calls[0].kwargs['config'].system_instruction,
        )
        mock_sleep.assert_not_called()

    @patch('documents.services.retrieval.time.sleep')
    def test_non_streaming_429_without_fallback_returns_quota_error(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                alice_doc = self._create_document(self.alice, 'No Fallback Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=alice_doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Content.',
                        token_count=2,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content.side_effect = errors.APIError(
                code=429,
                response_json={'error': {'message': 'Quota exceeded'}},
            )

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.8-flash',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'Test?', 'document_id': alice_doc.id},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertFalse(response.data['retryable'])
        self.assertEqual(response.data['detail'], QUOTA_EXCEEDED_MESSAGE)
        self.assertEqual(mock_client.models.generate_content.call_count, 1)
        mock_sleep.assert_not_called()


class ChatStreamAPITests(APITestCase):
    def setUp(self):
        self.alice = User.objects.create_user(
            username='stream_alice',
            email='stream_alice@example.com',
            password='strong-password-123',
        )
        self.bob = User.objects.create_user(
            username='stream_bob',
            email='stream_bob@example.com',
            password='strong-password-123',
        )
        self.url = reverse('chat-stream')

    def _create_document(self, user, title: str) -> Document:
        return Document.objects.create(
            user=user,
            title=title,
            file=SimpleUploadedFile(f'{title}.pdf', b'%PDF-1.4\n%%EOF\n', content_type='application/pdf'),
            file_size=16,
            status=Document.Status.COMPLETED,
        )

    def _parse_ndjson(self, response) -> list[dict]:
        raw = b''.join(response.streaming_content).decode('utf-8')
        return [json.loads(line) for line in raw.splitlines() if line.strip()]

    def test_stream_requires_authentication(self):
        response = self.client.post(self.url, {'question': 'Hello?'}, format='json')
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_stream_rejects_access_to_another_users_document(self):
        self.client.force_authenticate(user=self.alice)
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                bob_doc = self._create_document(self.bob, 'Bob Doc')

        response = self.client.post(
            self.url,
            {'question': 'Secret?', 'document_id': bob_doc.id},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_stream_emits_tokens_citations_and_complete(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                doc = self._create_document(self.alice, 'Stream Handbook')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=doc.id,
                        page_number=4,
                        chunk_index=0,
                        text='All PTO requests require manager approval.',
                        token_count=7,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content_stream.return_value = iter(
                [
                    SimpleNamespace(text='All PTO requests '),
                    SimpleNamespace(text='require manager approval (Page 4).'),
                ]
            )

            with patch.dict(
                'os.environ',
                {'CHROMA_PERSIST_DIRECTORY': tmp_chroma, 'GEMINI_API_KEY': 'test-key'},
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'Who approves PTO?', 'document_id': doc.id},
                    format='json',
                )
                events = self._parse_ndjson(response)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([e['type'] for e in events], ['start', 'token', 'token', 'citations', 'complete'])
        self.assertEqual(
            ''.join(e['text'] for e in events if e['type'] == 'token'),
            'All PTO requests require manager approval (Page 4).',
        )
        self.assertEqual(
            events[3]['citations'],
            [
                {
                    'document_id': doc.id,
                    'document_title': 'Stream Handbook',
                    'page_number': 4,
                    'text': 'All PTO requests require manager approval.',
                }
            ],
        )

    @patch('documents.services.retrieval.time.sleep')
    def test_stream_falls_back_on_pre_token_503_and_504(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                doc = self._create_document(self.alice, 'Fallback Stream Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Fallback content.',
                        token_count=3,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content_stream.side_effect = [
                errors.APIError(code=503, response_json={'error': {'message': 'Busy'}}),
                errors.APIError(code=504, response_json={'error': {'message': 'Timeout'}}),
                errors.APIError(code=503, response_json={'error': {'message': 'Busy'}}),
                iter([SimpleNamespace(text='Streamed from fallback.')]),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash-lite',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'Test fallback?', 'document_id': doc.id},
                    format='json',
                )
                events = self._parse_ndjson(response)

        self.assertEqual([e['type'] for e in events], ['start', 'token', 'citations', 'complete'])
        self.assertEqual(events[1]['text'], 'Streamed from fallback.')
        calls = mock_client.models.generate_content_stream.call_args_list
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[3].kwargs['model'], 'gemini-3.5-flash-lite')
        self.assertEqual(mock_sleep.call_count, 2)

    def test_stream_emits_error_event_on_mid_stream_failure(self):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                doc = self._create_document(self.alice, 'Interrupted Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Some content.',
                        token_count=3,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            def broken_stream():
                yield SimpleNamespace(text='Partial ')
                raise errors.APIError(code=503, response_json={'error': {'message': 'Dropped'}})

            mock_client = MagicMock()
            mock_client.models.generate_content_stream.return_value = broken_stream()

            with patch.dict(
                'os.environ',
                {'CHROMA_PERSIST_DIRECTORY': tmp_chroma, 'GEMINI_API_KEY': 'test-key'},
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'Interrupt?', 'document_id': doc.id},
                    format='json',
                )
                events = self._parse_ndjson(response)

        self.assertEqual([e['type'] for e in events], ['start', 'token', 'error'])
        self.assertTrue(events[2]['retryable'])
        self.assertEqual(mock_client.models.generate_content_stream.call_count, 1)

    @patch('documents.services.retrieval.time.sleep')
    def test_stream_primary_429_falls_back_immediately_to_secondary(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                doc = self._create_document(self.alice, 'Stream 429 Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Stream fallback content.',
                        token_count=4,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content_stream.side_effect = [
                errors.APIError(code=429, response_json={'error': {'message': 'Quota exceeded'}}),
                iter([SimpleNamespace(text='Streamed via fallback after 429.')]),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash-lite',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'Stream 429?', 'document_id': doc.id},
                    format='json',
                )
                events = self._parse_ndjson(response)

        self.assertEqual([e['type'] for e in events], ['start', 'token', 'citations', 'complete'])
        self.assertEqual(events[1]['text'], 'Streamed via fallback after 429.')
        calls = mock_client.models.generate_content_stream.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].kwargs['model'], 'gemini-3.8-flash')
        self.assertEqual(calls[1].kwargs['model'], 'gemini-3.5-flash-lite')
        mock_sleep.assert_not_called()

    @patch('documents.services.retrieval.time.sleep')
    def test_stream_primary_429_and_fallback_429_returns_non_retryable_quota_error(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                doc = self._create_document(self.alice, 'Both 429 Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Content.',
                        token_count=2,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content_stream.side_effect = [
                errors.APIError(code=429, response_json={'error': {'message': 'Primary quota'}}),
                errors.APIError(code=429, response_json={'error': {'message': 'Fallback quota'}}),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash-lite',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': 'Both 429?', 'document_id': doc.id},
                    format='json',
                )
                events = self._parse_ndjson(response)

        self.assertEqual([e['type'] for e in events], ['start', 'error'])
        self.assertEqual(events[1]['detail'], QUOTA_EXCEEDED_MESSAGE)
        self.assertFalse(events[1]['retryable'])
        self.assertEqual(mock_client.models.generate_content_stream.call_count, 2)
        mock_sleep.assert_not_called()

    @patch('documents.services.retrieval.time.sleep')
    def test_stream_primary_429_and_fallback_503_retries_fallback(self, mock_sleep):
        self.client.force_authenticate(user=self.alice)

        with tempfile.TemporaryDirectory() as tmp_media, tempfile.TemporaryDirectory() as tmp_chroma:
            with override_settings(MEDIA_ROOT=tmp_media):
                doc = self._create_document(self.alice, '429 then 503 Doc')

            upsert_document_chunks(
                [
                    DocumentChunk(
                        document_id=doc.id,
                        page_number=1,
                        chunk_index=0,
                        text='Content.',
                        token_count=2,
                    )
                ],
                [_make_vector(1.0, 0.0)],
                persist_directory=tmp_chroma,
            )

            mock_client = MagicMock()
            mock_client.models.generate_content_stream.side_effect = [
                errors.APIError(code=429, response_json={'error': {'message': 'Primary quota'}}),
                errors.APIError(code=503, response_json={'error': {'message': 'Fallback busy'}}),
                errors.APIError(code=503, response_json={'error': {'message': 'Fallback busy'}}),
                errors.APIError(code=503, response_json={'error': {'message': 'Fallback busy'}}),
            ]

            with patch.dict(
                'os.environ',
                {
                    'CHROMA_PERSIST_DIRECTORY': tmp_chroma,
                    'GEMINI_API_KEY': 'test-key',
                    'GEMINI_GENERATION_MODEL': 'gemini-3.8-flash',
                    'GEMINI_FALLBACK_MODEL': 'gemini-3.5-flash-lite',
                },
            ), patch(
                'documents.services.retrieval.generate_embeddings',
                return_value=[_make_vector(1.0, 0.0)],
            ), patch(
                'documents.services.retrieval._build_client',
                return_value=mock_client,
            ):
                response = self.client.post(
                    self.url,
                    {'question': '429 then 503?', 'document_id': doc.id},
                    format='json',
                )
                events = self._parse_ndjson(response)

        self.assertEqual([e['type'] for e in events], ['start', 'error'])
        self.assertTrue(events[1]['retryable'])
        # 1 primary 429 + 3 fallback 503 attempts = 4 calls
        self.assertEqual(mock_client.models.generate_content_stream.call_count, 4)
        self.assertEqual(mock_sleep.call_count, 2)
