import logging
from pathlib import Path

from documents.models import Document

from .chunker import chunk_document_pages
from .embeddings import EmbeddingError, generate_embeddings
from .pdf_extractor import PDFExtractionError, extract_text_from_pdf
from .vector_store import VectorStoreError, delete_document_chunks, upsert_document_chunks

logger = logging.getLogger(__name__)


def process_document(
    document: Document,
    *,
    persist_directory: str | Path | None = None,
) -> Document:
    """
    Run the full ingestion pipeline for a Document:
    1. Extract page-wise text from the PDF and persist `extracted_pages`.
    2. Chunk the extracted text while preserving document_id and page_number.
    3. Generate embeddings for each chunk.
    4. Replace any existing vectors for this document in ChromaDB.
    5. Mark the document COMPLETED only after all steps succeed.

    On failure, cleans up any vectors for the document, logs the error,
    and marks the document FAILED.
    """
    if document.status != Document.Status.PROCESSING:
        document.status = Document.Status.PROCESSING
        document.save(update_fields=['status', 'updated_at'])

    try:
        with document.file.open('rb') as pdf_file:
            pages = extract_text_from_pdf(pdf_file)

        extracted_pages = [
            {'page_number': page.page_number, 'text': page.text}
            for page in pages
        ]
        document.extracted_pages = extracted_pages
        document.save(update_fields=['extracted_pages', 'updated_at'])

        if not extracted_pages:
            logger.info(
                'Document %s has no extractable text; skipping chunking and indexing.',
                document.id,
            )
            delete_document_chunks(document.id, persist_directory=persist_directory)
            document.status = Document.Status.COMPLETED
            document.save(update_fields=['status', 'updated_at'])
            return document

        chunks = chunk_document_pages(
            document_id=document.id,
            pages=extracted_pages,
        )
        if chunks:
            embeddings = generate_embeddings(
                [chunk.text for chunk in chunks],
                task_type='RETRIEVAL_DOCUMENT',
            )
            # Clear prior vectors first so reprocessing never leaves stale or duplicate chunks.
            delete_document_chunks(document.id, persist_directory=persist_directory)
            upsert_document_chunks(
                chunks,
                embeddings,
                persist_directory=persist_directory,
            )

        document.status = Document.Status.COMPLETED
        document.save(update_fields=['status', 'updated_at'])
        return document

    except (PDFExtractionError, EmbeddingError, VectorStoreError) as exc:
        logger.warning('Ingestion failed for document %s: %s', document.id, exc)
    except Exception:
        logger.exception('Unexpected ingestion error for document %s', document.id)

    _cleanup_vectors_safely(document.id, persist_directory=persist_directory)
    document.status = Document.Status.FAILED
    document.save(update_fields=['status', 'updated_at'])
    return document


def _cleanup_vectors_safely(
    document_id: int,
    *,
    persist_directory: str | Path | None = None,
) -> None:
    """Best-effort deletion of ChromaDB vectors for a failed document."""
    try:
        delete_document_chunks(document_id, persist_directory=persist_directory)
    except Exception:
        logger.exception(
            'Failed to clean up ChromaDB vectors for document %s after ingestion error',
            document_id,
        )
