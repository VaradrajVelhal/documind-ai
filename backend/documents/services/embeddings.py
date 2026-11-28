import logging
import os
import threading
import time
from typing import Sequence

from google import genai
from google.genai import errors, types

logger = logging.getLogger(__name__)

DEFAULT_EMBEDDING_MODEL = 'gemini-embedding-001'
DEFAULT_EMBEDDING_DIMENSIONS = 768
DEFAULT_BATCH_SIZE = 100
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BASE_DELAY = 1.0
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


class EmbeddingRateLimitError(EmbeddingError):
    """Raised when the embedding API rate limit is exceeded after retries."""


def get_embedding_model() -> str:
    """Return the configured Gemini embedding model name."""
    return os.getenv('GEMINI_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL)


def get_embedding_dimensions() -> int:
    """Return the configured output vector dimensionality."""
    raw = os.getenv('GEMINI_EMBEDDING_DIMENSIONS')
    if not raw:
        return DEFAULT_EMBEDDING_DIMENSIONS
    try:
        dims = int(raw)
    except ValueError as exc:
        raise EmbeddingError('GEMINI_EMBEDDING_DIMENSIONS must be an integer.') from exc
    if dims <= 0:
        raise EmbeddingError('GEMINI_EMBEDDING_DIMENSIONS must be positive.')
    return dims


def generate_embeddings(
    texts: Sequence[str],
    *,
    task_type: str = 'RETRIEVAL_DOCUMENT',
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_retries: int = DEFAULT_MAX_RETRIES,
    client: genai.Client | None = None,
) -> list[list[float]]:
    """
    Generate vector embeddings for a sequence of texts in batches.

    Args:
        texts: Non-empty text strings to embed.
        task_type: Gemini embedding task type (e.g. 'RETRIEVAL_DOCUMENT' or 'RETRIEVAL_QUERY').
        batch_size: Number of texts per API batch request (1 to 100).
        max_retries: Maximum retry attempts for rate limits and transient errors.
        client: Optional pre-configured genai.Client (useful for testing).

    Returns:
        A list of embedding vectors aligned with `texts`.
    """
    if not texts:
        return []
    if batch_size <= 0 or batch_size > 100:
        raise ValueError('batch_size must be between 1 and 100.')

    genai_client = client or _build_client()
    model = get_embedding_model()
    dimensions = get_embedding_dimensions()
    config = types.EmbedContentConfig(
        task_type=task_type,
        output_dimensionality=dimensions,
    )

    all_embeddings: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = list(texts[start:start + batch_size])
        batch_vectors = _embed_batch_with_retry(
            client=genai_client,
            model=model,
            contents=batch,
            config=config,
            max_retries=max_retries,
        )
        all_embeddings.extend(batch_vectors)

    return all_embeddings


_CLIENT_CACHE: dict[str, genai.Client] = {}
_CLIENT_LOCK = threading.Lock()


def _build_client() -> genai.Client:
    """Return a cached Gemini API client keyed by GEMINI_API_KEY."""
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key:
        raise EmbeddingError('GEMINI_API_KEY environment variable is not set.')
    with _CLIENT_LOCK:
        client = _CLIENT_CACHE.get(api_key)
        if client is None:
            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
            _CLIENT_CACHE[api_key] = client
        return client


def _embed_batch_with_retry(
    *,
    client: genai.Client,
    model: str,
    contents: list[str],
    config: types.EmbedContentConfig,
    max_retries: int,
) -> list[list[float]]:
    """Call embed_content for a single batch with exponential backoff on rate limits."""
    attempt = 0
    while True:
        try:
            response = client.models.embed_content(
                model=model,
                contents=contents,
                config=config,
            )
            if not response.embeddings or len(response.embeddings) != len(contents):
                raise EmbeddingError('Embedding response count does not match input batch size.')
            return [list(item.values) for item in response.embeddings]

        except errors.APIError as exc:
            status_code = getattr(exc, 'code', None)
            is_retryable = status_code in RETRYABLE_STATUS_CODES
            if is_retryable and attempt < max_retries:
                delay = DEFAULT_RETRY_BASE_DELAY * (2 ** attempt)
                logger.warning(
                    'Embedding API error (status=%s), retrying in %.1fs (attempt %d/%d)',
                    status_code,
                    delay,
                    attempt + 1,
                    max_retries,
                )
                time.sleep(delay)
                attempt += 1
                continue

            if status_code == 429:
                raise EmbeddingRateLimitError(
                    'Gemini embedding API rate limit exceeded.'
                ) from exc
            raise EmbeddingError(f'Gemini embedding API error: {exc}') from exc

        except EmbeddingError:
            raise

        except Exception as exc:
            if attempt < max_retries:
                delay = DEFAULT_RETRY_BASE_DELAY * (2 ** attempt)
                logger.warning(
                    'Unexpected embedding error (%s), retrying in %.1fs (attempt %d/%d)',
                    type(exc).__name__,
                    delay,
                    attempt + 1,
                    max_retries,
                )
                time.sleep(delay)
                attempt += 1
                continue
            raise EmbeddingError(f'Failed to generate embeddings: {exc}') from exc
