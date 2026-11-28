from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase
from google.genai import errors

from documents.services.embeddings import (
    DEFAULT_EMBEDDING_DIMENSIONS,
    DEFAULT_EMBEDDING_MODEL,
    EmbeddingError,
    EmbeddingRateLimitError,
    generate_embeddings,
    get_embedding_dimensions,
    get_embedding_model,
)


def _mock_response(vectors: list[list[float]]):
    return SimpleNamespace(
        embeddings=[SimpleNamespace(values=vec) for vec in vectors]
    )


class EmbeddingServiceTests(SimpleTestCase):
    def test_default_model_and_dimensions(self):
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(get_embedding_model(), DEFAULT_EMBEDDING_MODEL)
            self.assertEqual(get_embedding_dimensions(), DEFAULT_EMBEDDING_DIMENSIONS)

    def test_missing_api_key_raises_embedding_error(self):
        with patch.dict('os.environ', {}, clear=True):
            with self.assertRaises(EmbeddingError):
                generate_embeddings(['hello world'])

    def test_empty_input_returns_empty_list(self):
        self.assertEqual(generate_embeddings([]), [])

    def test_batches_texts_and_returns_aligned_vectors(self):
        mock_client = MagicMock()
        mock_client.models.embed_content.side_effect = [
            _mock_response([[0.1, 0.2], [0.3, 0.4]]),
            _mock_response([[0.5, 0.6]]),
        ]

        vectors = generate_embeddings(
            ['chunk 1', 'chunk 2', 'chunk 3'],
            batch_size=2,
            client=mock_client,
        )

        self.assertEqual(vectors, [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]])
        self.assertEqual(mock_client.models.embed_content.call_count, 2)

    @patch('documents.services.embeddings.time.sleep')
    def test_retries_on_rate_limit_and_raises_after_exhaustion(self, mock_sleep):
        mock_client = MagicMock()
        mock_client.models.embed_content.side_effect = errors.APIError(
            code=429,
            response_json={'error': {'message': 'Rate limit exceeded'}},
        )

        with self.assertRaises(EmbeddingRateLimitError):
            generate_embeddings(['chunk 1'], max_retries=2, client=mock_client)

        self.assertEqual(mock_client.models.embed_content.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    @patch('documents.services.embeddings.time.sleep')
    def test_retries_and_succeeds_after_transient_error(self, mock_sleep):
        mock_client = MagicMock()
        mock_client.models.embed_content.side_effect = [
            errors.APIError(code=503, response_json={'error': {'message': 'Unavailable'}}),
            _mock_response([[0.9, 0.8]]),
        ]

        vectors = generate_embeddings(['chunk 1'], max_retries=2, client=mock_client)

        self.assertEqual(vectors, [[0.9, 0.8]])
        self.assertEqual(mock_client.models.embed_content.call_count, 2)
        mock_sleep.assert_called_once_with(1.0)
