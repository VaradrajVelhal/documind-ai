import json
import logging
import os
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from google import genai
from google.genai import errors, types

from documents.models import Document

from .embeddings import EmbeddingError, generate_embeddings
from .vector_store import SearchResult, VectorStoreError, search_similar_chunks

logger = logging.getLogger(__name__)

DEFAULT_GENERATION_MODEL = 'gemini-3.8-flash'
DEFAULT_FALLBACK_MODEL = 'gemini-3.5-flash-lite'
DEFAULT_TOP_K = 4
DEFAULT_MAX_OUTPUT_TOKENS = 768
DEFAULT_GENERATION_TIMEOUT_MS = 15000
MAX_GENERATION_ATTEMPTS = 3
BASE_RETRY_DELAY_SECONDS = 0.5
MAX_RETRY_DELAY_SECONDS = 4.0
TRANSIENT_STATUS_CODES = {500, 502, 503, 504}
QUOTA_EXCEEDED_MESSAGE = (
    'The AI service rate limit or quota was exceeded. Please try again later.'
)
NO_RELEVANT_CHUNKS_ANSWER = (
    'I could not find any relevant information in your uploaded documents to answer this question.'
)

SYSTEM_INSTRUCTION = (
    'You are a document question-answering assistant. '
    'Answer the user question using ONLY the provided document context excerpts. '
    'Cite page numbers in your explanation when helpful. '
    'If the provided context does not contain enough information to answer the question, '
    'explicitly state that the answer is not supported by the provided documents. '
    'Do not use outside knowledge or fabricate facts.'
)


class RetrievalError(Exception):
    """Raised when RAG retrieval or answer generation fails."""


class ServiceTemporarilyUnavailableError(RetrievalError):
    """Raised when Gemini generation is temporarily unavailable across retries and fallback."""


class DocumentAccessError(RetrievalError):
    """Raised when a requested document does not exist or is not owned by the user."""


@dataclass(frozen=True, slots=True)
class Citation:
    """Source citation backing a generated answer."""

    document_id: int
    document_title: str
    page_number: int
    text: str


@dataclass(frozen=True, slots=True)
class AnswerResult:
    """Structured RAG answer and source citations."""

    answer: str
    citations: list[Citation]


def get_generation_model() -> str:
    """Return the configured primary Gemini generation model name."""
    return os.getenv('GEMINI_GENERATION_MODEL') or DEFAULT_GENERATION_MODEL


def get_fallback_model() -> str:
    """Return the configured fallback Gemini generation model name."""
    return os.getenv('GEMINI_FALLBACK_MODEL') or DEFAULT_FALLBACK_MODEL


def get_generation_timeout_ms() -> int:
    """Return the per-request Gemini HTTP timeout in milliseconds."""
    raw = os.getenv('GEMINI_GENERATION_TIMEOUT_MS')
    if not raw:
        return DEFAULT_GENERATION_TIMEOUT_MS
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_GENERATION_TIMEOUT_MS
    except ValueError:
        return DEFAULT_GENERATION_TIMEOUT_MS


def get_max_output_tokens() -> int:
    """Return the configured maximum output tokens for Gemini generation."""
    raw = os.getenv('GEMINI_MAX_OUTPUT_TOKENS')
    if not raw:
        return DEFAULT_MAX_OUTPUT_TOKENS
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_MAX_OUTPUT_TOKENS
    except ValueError:
        return DEFAULT_MAX_OUTPUT_TOKENS


def get_default_top_k() -> int:
    """Return the default number of chunks retrieved from ChromaDB."""
    raw = os.getenv('RAG_TOP_K')
    if not raw:
        return DEFAULT_TOP_K
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_TOP_K
    except ValueError:
        return DEFAULT_TOP_K


def answer_question(
    *,
    user,
    question: str,
    document_id: int | None = None,
    top_k: int | None = None,
    persist_directory: str | Path | None = None,
    client: genai.Client | None = None,
) -> AnswerResult:
    """
    Retrieve relevant document chunks for an authenticated user and generate
    a grounded answer with citations using Gemini.
    """
    t_total_start = time.perf_counter()
    cleaned_question = (question or '').strip()
    if not cleaned_question:
        raise ValueError('Question must not be empty.')

    effective_top_k = top_k if top_k is not None else get_default_top_k()

    doc_titles = _resolve_accessible_documents(user=user, document_id=document_id)
    if not doc_titles:
        return AnswerResult(answer=NO_RELEVANT_CHUNKS_ANSWER, citations=[])

    t0 = time.perf_counter()
    try:
        query_embeddings = generate_embeddings(
            [cleaned_question],
            task_type='RETRIEVAL_QUERY',
            client=client,
        )
    except EmbeddingError as exc:
        raise RetrievalError(f'Failed to embed question: {exc}') from exc
    embed_ms = (time.perf_counter() - t0) * 1000.0

    if not query_embeddings:
        return AnswerResult(answer=NO_RELEVANT_CHUNKS_ANSWER, citations=[])

    t0 = time.perf_counter()
    try:
        results = search_similar_chunks(
            query_embeddings[0],
            top_k=effective_top_k,
            document_id=document_id,
            document_ids=None if document_id is not None else list(doc_titles.keys()),
            persist_directory=persist_directory,
        )
    except VectorStoreError as exc:
        raise RetrievalError(f'Failed to search document chunks: {exc}') from exc
    chroma_ms = (time.perf_counter() - t0) * 1000.0

    if not results:
        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        logger.info(
            'RAG timing document_id=%s chunks=0 embed_ms=%.1f chroma_ms=%.1f context_ms=0.0 gen_ms=0.0 total_ms=%.1f',
            document_id,
            embed_ms,
            chroma_ms,
            total_ms,
        )
        return AnswerResult(answer=NO_RELEVANT_CHUNKS_ANSWER, citations=[])

    t0 = time.perf_counter()
    context = _build_context(results, doc_titles)
    citations = _build_citations(results, doc_titles)
    context_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    try:
        answer_text = _generate_grounded_answer(
            question=cleaned_question,
            context=context,
            client=client,
        )
    finally:
        gen_ms = (time.perf_counter() - t0) * 1000.0
        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        logger.info(
            'RAG timing document_id=%s chunks=%d embed_ms=%.1f chroma_ms=%.1f context_ms=%.1f gen_ms=%.1f total_ms=%.1f',
            document_id,
            len(results),
            embed_ms,
            chroma_ms,
            context_ms,
            gen_ms,
            total_ms,
        )

    return AnswerResult(answer=answer_text, citations=citations)


def stream_answer_question(
    *,
    user,
    question: str,
    document_id: int | None = None,
    top_k: int | None = None,
    persist_directory: str | Path | None = None,
    client: genai.Client | None = None,
) -> Iterator[dict]:
    """
    Stream RAG answer events as dicts:
    - {'type': 'start'}
    - {'type': 'token', 'text': '...'}
    - {'type': 'citations', 'citations': [...]}
    - {'type': 'complete'}
    - {'type': 'error', 'detail': '...', 'retryable': bool}

    Raises DocumentAccessError or ValueError before streaming begins if input
    or document ownership is invalid.
    """
    t_total_start = time.perf_counter()
    cleaned_question = (question or '').strip()
    if not cleaned_question:
        raise ValueError('Question must not be empty.')

    effective_top_k = top_k if top_k is not None else get_default_top_k()
    doc_titles = _resolve_accessible_documents(user=user, document_id=document_id)

    if not doc_titles:
        yield {'type': 'start'}
        yield {'type': 'token', 'text': NO_RELEVANT_CHUNKS_ANSWER}
        yield {'type': 'citations', 'citations': []}
        yield {'type': 'complete'}
        return

    t0 = time.perf_counter()
    try:
        query_embeddings = generate_embeddings(
            [cleaned_question],
            task_type='RETRIEVAL_QUERY',
            client=client,
        )
    except EmbeddingError as exc:
        yield {
            'type': 'error',
            'detail': f'Failed to embed question: {exc}',
            'retryable': True,
        }
        return
    embed_ms = (time.perf_counter() - t0) * 1000.0

    if not query_embeddings:
        yield {'type': 'start'}
        yield {'type': 'token', 'text': NO_RELEVANT_CHUNKS_ANSWER}
        yield {'type': 'citations', 'citations': []}
        yield {'type': 'complete'}
        return

    t0 = time.perf_counter()
    try:
        results = search_similar_chunks(
            query_embeddings[0],
            top_k=effective_top_k,
            document_id=document_id,
            document_ids=None if document_id is not None else list(doc_titles.keys()),
            persist_directory=persist_directory,
        )
    except VectorStoreError as exc:
        yield {
            'type': 'error',
            'detail': f'Failed to search document chunks: {exc}',
            'retryable': True,
        }
        return
    chroma_ms = (time.perf_counter() - t0) * 1000.0

    if not results:
        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        logger.info(
            'RAG stream timing document_id=%s chunks=0 embed_ms=%.1f chroma_ms=%.1f context_ms=0.0 gen_ms=0.0 total_ms=%.1f',
            document_id,
            embed_ms,
            chroma_ms,
            total_ms,
        )
        yield {'type': 'start'}
        yield {'type': 'token', 'text': NO_RELEVANT_CHUNKS_ANSWER}
        yield {'type': 'citations', 'citations': []}
        yield {'type': 'complete'}
        return

    t0 = time.perf_counter()
    context = _build_context(results, doc_titles)
    citations = _build_citations(results, doc_titles)
    context_ms = (time.perf_counter() - t0) * 1000.0

    citation_dicts = [
        {
            'document_id': c.document_id,
            'document_title': c.document_title,
            'page_number': c.page_number,
            'text': c.text,
        }
        for c in citations
    ]

    yield {'type': 'start'}

    t0 = time.perf_counter()
    try:
        for text_chunk in _stream_grounded_answer(
            question=cleaned_question,
            context=context,
            client=client,
        ):
            yield {'type': 'token', 'text': text_chunk}
    except ServiceTemporarilyUnavailableError as exc:
        yield {'type': 'error', 'detail': str(exc), 'retryable': True}
        return
    except RetrievalError as exc:
        yield {'type': 'error', 'detail': str(exc), 'retryable': False}
        return
    finally:
        gen_ms = (time.perf_counter() - t0) * 1000.0
        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        logger.info(
            'RAG stream timing document_id=%s chunks=%d embed_ms=%.1f chroma_ms=%.1f context_ms=%.1f gen_ms=%.1f total_ms=%.1f',
            document_id,
            len(results),
            embed_ms,
            chroma_ms,
            context_ms,
            gen_ms,
            total_ms,
        )

    yield {'type': 'citations', 'citations': citation_dicts}
    yield {'type': 'complete'}


def format_ndjson_event(event: dict) -> bytes:
    """Serialize a streaming event dict into an NDJSON line."""
    return (json.dumps(event) + '\n').encode('utf-8')


def _resolve_accessible_documents(*, user, document_id: int | None) -> dict[int, str]:
    """Return a mapping of {document_id: title} owned by `user`."""
    if document_id is not None:
        document = Document.objects.filter(id=document_id, user=user).first()
        if document is None:
            raise DocumentAccessError('Document not found or access denied.')
        return {document.id: document.title}

    rows = Document.objects.filter(
        user=user,
        status=Document.Status.COMPLETED,
    ).values_list('id', 'title')
    return {doc_id: title for doc_id, title in rows}


def _build_context(results: list[SearchResult], doc_titles: dict[int, str]) -> str:
    """Format retrieved chunks with document titles and page numbers."""
    sections: list[str] = []
    for result in results:
        doc_id = int(result.metadata.get('document_id', 0))
        page_number = int(result.metadata.get('page_number', 0))
        title = doc_titles.get(doc_id, f'Document {doc_id}')
        sections.append(f'[{title} | Page {page_number}]\n{result.text}')
    return '\n\n---\n\n'.join(sections)


def _build_citations(results: list[SearchResult], doc_titles: dict[int, str]) -> list[Citation]:
    """Convert search results into structured citation objects."""
    citations: list[Citation] = []
    for result in results:
        doc_id = int(result.metadata.get('document_id', 0))
        page_number = int(result.metadata.get('page_number', 0))
        citations.append(
            Citation(
                document_id=doc_id,
                document_title=doc_titles.get(doc_id, f'Document {doc_id}'),
                page_number=page_number,
                text=result.text,
            )
        )
    return citations


def _generate_grounded_answer(
    *,
    question: str,
    context: str,
    client: genai.Client | None = None,
) -> str:
    """
    Generate an answer from Gemini constrained to the retrieved context.
    Retries transient 500/502/503/504 and timeout errors with bounded exponential
    backoff + jitter up to MAX_GENERATION_ATTEMPTS on the primary model, then
    falls back to the fallback model only after primary retries are exhausted.
    """
    genai_client = client or _build_client()
    prompt = f'Context:\n{context}\n\nQuestion:\n{question}'
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        max_output_tokens=get_max_output_tokens(),
    )

    primary_model = get_generation_model()
    fallback_model = get_fallback_model()

    try:
        return _call_model_with_retry(
            client=genai_client,
            model=primary_model,
            prompt=prompt,
            config=config,
        )
    except (ServiceTemporarilyUnavailableError, _ModelQuotaExceededError) as exc:
        if not fallback_model or fallback_model == primary_model:
            if isinstance(exc, _ModelQuotaExceededError):
                raise RetrievalError(QUOTA_EXCEEDED_MESSAGE) from exc
            raise
        logger.warning(
            'Primary model %s unavailable (%s); falling back to %s.',
            primary_model,
            'quota exceeded' if isinstance(exc, _ModelQuotaExceededError) else 'transient errors',
            fallback_model,
        )
        try:
            return _call_model_with_retry(
                client=genai_client,
                model=fallback_model,
                prompt=prompt,
                config=config,
            )
        except _ModelQuotaExceededError as fallback_exc:
            raise RetrievalError(QUOTA_EXCEEDED_MESSAGE) from fallback_exc


def _is_timeout_exception(exc: Exception) -> bool:
    """Return True if the exception represents a network/HTTP timeout."""
    if isinstance(exc, TimeoutError):
        return True
    name = type(exc).__name__.lower()
    return 'timeout' in name


def _call_model_with_retry(
    *,
    client: genai.Client,
    model: str,
    prompt: str,
    config: types.GenerateContentConfig,
) -> str:
    """Invoke generate_content with bounded exponential backoff + jitter for transient errors."""
    for attempt in range(MAX_GENERATION_ATTEMPTS):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
            answer_text = (getattr(response, 'text', None) or '').strip()
            if not answer_text:
                raise RetrievalError('The AI service returned an empty response.')
            return answer_text

        except errors.APIError as exc:
            status_code = getattr(exc, 'code', None)
            if status_code == 429:
                logger.warning('Gemini API quota/rate limit reached (model=%s, status=429).', model)
                raise _ModelQuotaExceededError(QUOTA_EXCEEDED_MESSAGE) from exc
            if status_code in TRANSIENT_STATUS_CODES:
                if attempt + 1 < MAX_GENERATION_ATTEMPTS:
                    delay = min(
                        MAX_RETRY_DELAY_SECONDS,
                        BASE_RETRY_DELAY_SECONDS * (2 ** attempt),
                    ) + random.uniform(0.0, 0.25)
                    logger.warning(
                        'Transient Gemini error (model=%s, status=%s); retrying in %.2fs (attempt %d/%d).',
                        model,
                        status_code,
                        delay,
                        attempt + 1,
                        MAX_GENERATION_ATTEMPTS,
                    )
                    time.sleep(delay)
                    continue
                raise ServiceTemporarilyUnavailableError(
                    'The AI service is temporarily unavailable due to high demand. Please try again in a moment.'
                ) from exc

            logger.warning('Permanent Gemini API error (model=%s, status=%s).', model, status_code)
            raise RetrievalError(
                'Unable to generate an answer right now due to an AI service error.'
            ) from exc

        except RetrievalError:
            raise

        except Exception as exc:
            if _is_timeout_exception(exc):
                if attempt + 1 < MAX_GENERATION_ATTEMPTS:
                    delay = min(
                        MAX_RETRY_DELAY_SECONDS,
                        BASE_RETRY_DELAY_SECONDS * (2 ** attempt),
                    ) + random.uniform(0.0, 0.25)
                    logger.warning(
                        'Gemini request timeout (model=%s); retrying in %.2fs (attempt %d/%d).',
                        model,
                        delay,
                        attempt + 1,
                        MAX_GENERATION_ATTEMPTS,
                    )
                    time.sleep(delay)
                    continue
                raise ServiceTemporarilyUnavailableError(
                    'The AI service timed out due to high demand. Please try again in a moment.'
                ) from exc

            logger.exception('Unexpected error generating answer with model %s', model)
            raise RetrievalError('An unexpected error occurred while generating the answer.') from exc

    raise ServiceTemporarilyUnavailableError(
        'The AI service is temporarily unavailable due to high demand. Please try again in a moment.'
    )


def _stream_grounded_answer(
    *,
    question: str,
    context: str,
    client: genai.Client | None = None,
) -> Iterator[str]:
    """
    Stream text chunks from Gemini with retry and fallback on pre-token transient errors.
    """
    genai_client = client or _build_client()
    prompt = f'Context:\n{context}\n\nQuestion:\n{question}'
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        max_output_tokens=get_max_output_tokens(),
    )

    primary_model = get_generation_model()
    fallback_model = get_fallback_model()

    try:
        yield from _stream_model_with_retry(
            client=genai_client,
            model=primary_model,
            prompt=prompt,
            config=config,
        )
    except (_PreTokenTransientError, _ModelQuotaExceededError) as exc:
        if not fallback_model or fallback_model == primary_model:
            if isinstance(exc, _ModelQuotaExceededError):
                raise RetrievalError(QUOTA_EXCEEDED_MESSAGE) from exc
            raise ServiceTemporarilyUnavailableError(
                'The AI service is temporarily unavailable due to high demand. Please try again in a moment.'
            ) from exc
        logger.warning(
            'Primary stream model %s unavailable (%s); falling back to %s.',
            primary_model,
            'quota exceeded' if isinstance(exc, _ModelQuotaExceededError) else 'transient errors',
            fallback_model,
        )
        try:
            yield from _stream_model_with_retry(
                client=genai_client,
                model=fallback_model,
                prompt=prompt,
                config=config,
            )
        except _PreTokenTransientError as fallback_exc:
            raise ServiceTemporarilyUnavailableError(
                'The AI service is temporarily unavailable due to high demand. Please try again in a moment.'
            ) from fallback_exc
        except _ModelQuotaExceededError as fallback_exc:
            raise RetrievalError(QUOTA_EXCEEDED_MESSAGE) from fallback_exc


class _PreTokenTransientError(Exception):
    """Internal marker for transient errors occurring before any token is yielded."""


class _ModelQuotaExceededError(Exception):
    """Internal marker for HTTP 429 rate limit or quota exhaustion."""


def _stream_model_with_retry(
    *,
    client: genai.Client,
    model: str,
    prompt: str,
    config: types.GenerateContentConfig,
) -> Iterator[str]:
    """
    Stream generate_content_stream for a single model.
    Retries transient errors only if no token has been yielded yet; mid-stream
    failures raise ServiceTemporarilyUnavailableError or RetrievalError immediately.
    """
    for attempt in range(MAX_GENERATION_ATTEMPTS):
        emitted_any = False
        stream = None
        try:
            stream = client.models.generate_content_stream(
                model=model,
                contents=prompt,
                config=config,
            )
            for chunk in stream:
                text = getattr(chunk, 'text', None)
                if text:
                    emitted_any = True
                    yield text
            if not emitted_any:
                raise RetrievalError('The AI service returned an empty response.')
            return

        except errors.APIError as exc:
            status_code = getattr(exc, 'code', None)
            if status_code == 429:
                logger.warning('Gemini stream quota/rate limit reached (model=%s, status=429).', model)
                if not emitted_any:
                    raise _ModelQuotaExceededError(QUOTA_EXCEEDED_MESSAGE) from exc
                raise RetrievalError(QUOTA_EXCEEDED_MESSAGE) from exc
            if status_code in TRANSIENT_STATUS_CODES:
                if not emitted_any and attempt + 1 < MAX_GENERATION_ATTEMPTS:
                    delay = min(
                        MAX_RETRY_DELAY_SECONDS,
                        BASE_RETRY_DELAY_SECONDS * (2 ** attempt),
                    ) + random.uniform(0.0, 0.25)
                    logger.warning(
                        'Transient Gemini stream error (model=%s, status=%s); retrying in %.2fs (attempt %d/%d).',
                        model,
                        status_code,
                        delay,
                        attempt + 1,
                        MAX_GENERATION_ATTEMPTS,
                    )
                    time.sleep(delay)
                    continue
                if not emitted_any:
                    raise _PreTokenTransientError() from exc
                raise ServiceTemporarilyUnavailableError(
                    'The AI response was interrupted due to temporary high demand. Please retry.'
                ) from exc

            logger.warning('Permanent Gemini stream error (model=%s, status=%s).', model, status_code)
            raise RetrievalError(
                'Unable to generate an answer right now due to an AI service error.'
            ) from exc

        except RetrievalError:
            raise

        except Exception as exc:
            if _is_timeout_exception(exc):
                if not emitted_any and attempt + 1 < MAX_GENERATION_ATTEMPTS:
                    delay = min(
                        MAX_RETRY_DELAY_SECONDS,
                        BASE_RETRY_DELAY_SECONDS * (2 ** attempt),
                    ) + random.uniform(0.0, 0.25)
                    logger.warning(
                        'Gemini stream timeout (model=%s); retrying in %.2fs (attempt %d/%d).',
                        model,
                        delay,
                        attempt + 1,
                        MAX_GENERATION_ATTEMPTS,
                    )
                    time.sleep(delay)
                    continue
                if not emitted_any:
                    raise _PreTokenTransientError() from exc
                raise ServiceTemporarilyUnavailableError(
                    'The AI response timed out due to high demand. Please retry.'
                ) from exc

            logger.exception('Unexpected error streaming answer with model %s', model)
            raise RetrievalError('An unexpected error occurred while generating the answer.') from exc

        finally:
            if stream is not None and hasattr(stream, 'close'):
                try:
                    stream.close()
                except Exception:
                    pass

    raise _PreTokenTransientError()


_CLIENT_CACHE: dict[tuple[str, int], genai.Client] = {}
_CLIENT_LOCK = threading.Lock()


def _build_client() -> genai.Client:
    """
    Return a cached Gemini API client with bounded HTTP timeout and SDK retries
    disabled to avoid duplicate retry layers.
    """
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key:
        raise RetrievalError('GEMINI_API_KEY environment variable is not set.')
    timeout_ms = get_generation_timeout_ms()
    cache_key = (api_key, timeout_ms)
    with _CLIENT_LOCK:
        client = _CLIENT_CACHE.get(cache_key)
        if client is None:
            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
            _CLIENT_CACHE[cache_key] = client
        return client
