import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import chromadb

from .chunker import DocumentChunk

COLLECTION_NAME = 'document_chunks'
DEFAULT_PERSIST_DIRECTORY = Path(__file__).resolve().parents[3] / 'chroma_data'


class VectorStoreError(Exception):
    """Raised when a ChromaDB vector store operation fails."""


@dataclass(frozen=True, slots=True)
class SearchResult:
    """A single similarity search match from ChromaDB."""

    chunk_id: str
    text: str
    metadata: dict
    distance: float
    similarity: float


def get_persist_directory(persist_directory: str | Path | None = None) -> Path:
    """Resolve and ensure the ChromaDB persistence directory exists."""
    if persist_directory is not None:
        path = Path(persist_directory)
    else:
        env_dir = os.getenv('CHROMA_PERSIST_DIRECTORY')
        path = Path(env_dir) if env_dir else DEFAULT_PERSIST_DIRECTORY

    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise VectorStoreError(f'Unable to create ChromaDB directory: {path}') from exc
    return path


_PERSISTENT_CLIENTS: dict[str, object] = {}
_CLIENT_LOCK = threading.Lock()


def _get_persistent_client(path: Path):
    """Return a cached ChromaDB PersistentClient for the resolved directory."""
    key = str(path.resolve())
    with _CLIENT_LOCK:
        client = _PERSISTENT_CLIENTS.get(key)
        if client is None:
            client = chromadb.PersistentClient(path=str(path))
            _PERSISTENT_CLIENTS[key] = client
        return client


def get_collection(persist_directory: str | Path | None = None):
    """
    Return the persistent ChromaDB collection configured for pre-generated
    cosine-similarity embeddings.
    """
    path = get_persist_directory(persist_directory)
    try:
        client = _get_persistent_client(path)
        return client.get_or_create_collection(
            name=COLLECTION_NAME,
            embedding_function=None,
            metadata={'hnsw:space': 'cosine'},
        )
    except Exception as exc:
        raise VectorStoreError(f'Failed to initialize ChromaDB collection: {exc}') from exc


def make_chunk_id(document_id: int, chunk_index: int) -> str:
    """Generate a deterministic unique ID for a document chunk."""
    return f'doc_{document_id}_chunk_{chunk_index}'


def upsert_document_chunks(
    chunks: Sequence[DocumentChunk],
    embeddings: Sequence[Sequence[float]],
    *,
    persist_directory: str | Path | None = None,
) -> int:
    """
    Add or update document chunks with their pre-generated embeddings.

    Returns the number of chunks upserted.
    """
    if not chunks and not embeddings:
        return 0
    if len(chunks) != len(embeddings):
        raise VectorStoreError('Number of chunks must match number of embeddings.')

    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict] = []
    vectors: list[list[float]] = []
    seen_ids: set[str] = set()

    for chunk, embedding in zip(chunks, embeddings):
        if not embedding:
            raise VectorStoreError('Embedding vector cannot be empty.')

        chunk_id = make_chunk_id(chunk.document_id, chunk.chunk_index)
        if chunk_id in seen_ids:
            raise VectorStoreError(f'Duplicate chunk ID in batch: {chunk_id}')
        seen_ids.add(chunk_id)

        ids.append(chunk_id)
        documents.append(chunk.text)
        metadatas.append(
            {
                'document_id': int(chunk.document_id),
                'page_number': int(chunk.page_number),
                'chunk_index': int(chunk.chunk_index),
            }
        )
        vectors.append([float(v) for v in embedding])

    collection = get_collection(persist_directory)
    try:
        collection.upsert(
            ids=ids,
            embeddings=vectors,
            metadatas=metadatas,
            documents=documents,
        )
    except Exception as exc:
        raise VectorStoreError(f'Failed to upsert chunks into ChromaDB: {exc}') from exc

    return len(ids)


def delete_document_chunks(
    document_id: int,
    *,
    persist_directory: str | Path | None = None,
) -> None:
    """Delete all stored chunks belonging to the given document_id."""
    collection = get_collection(persist_directory)
    try:
        collection.delete(where={'document_id': int(document_id)})
    except Exception as exc:
        raise VectorStoreError(
            f'Failed to delete chunks for document {document_id}: {exc}'
        ) from exc


def search_similar_chunks(
    query_embedding: Sequence[float],
    *,
    top_k: int = 5,
    document_id: int | None = None,
    document_ids: Sequence[int] | None = None,
    persist_directory: str | Path | None = None,
) -> list[SearchResult]:
    """
    Search for the most similar chunks using a pre-generated query embedding.

    Optionally filters results to a single document_id or a sequence of document_ids.
    """
    if not query_embedding or top_k <= 0:
        return []
    if document_id is None and document_ids is not None and len(document_ids) == 0:
        return []

    collection = get_collection(persist_directory)
    try:
        total_count = collection.count()
        if total_count == 0:
            return []

        query_kwargs: dict = {
            'query_embeddings': [[float(v) for v in query_embedding]],
            'n_results': min(top_k, total_count),
            'include': ['documents', 'metadatas', 'distances'],
        }
        if document_id is not None:
            query_kwargs['where'] = {'document_id': int(document_id)}
        elif document_ids is not None:
            query_kwargs['where'] = {
                'document_id': {'$in': [int(doc_id) for doc_id in document_ids]}
            }

        raw = collection.query(**query_kwargs)
    except Exception as exc:
        raise VectorStoreError(f'Failed to query ChromaDB: {exc}') from exc

    ids_list = (raw.get('ids') or [[]])[0]
    docs_list = (raw.get('documents') or [[]])[0]
    metas_list = (raw.get('metadatas') or [[]])[0]
    dists_list = (raw.get('distances') or [[]])[0]

    results: list[SearchResult] = []
    for chunk_id, text, metadata, distance in zip(ids_list, docs_list, metas_list, dists_list):
        dist = float(distance)
        results.append(
            SearchResult(
                chunk_id=chunk_id,
                text=text or '',
                metadata=dict(metadata or {}),
                distance=dist,
                similarity=1.0 - dist,
            )
        )

    return results
