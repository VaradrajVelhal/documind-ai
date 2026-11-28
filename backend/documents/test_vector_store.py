import tempfile
from unittest.mock import patch

from django.test import SimpleTestCase

from documents.services.chunker import DocumentChunk
from documents.services.vector_store import (
    SearchResult,
    VectorStoreError,
    delete_document_chunks,
    make_chunk_id,
    search_similar_chunks,
    upsert_document_chunks,
)


def _make_vector(primary: float, secondary: float = 0.0) -> list[float]:
    """Create a 768-dimensional unit-like test vector."""
    vec = [0.0] * 768
    vec[0] = primary
    vec[1] = secondary
    return vec


class VectorStoreTests(SimpleTestCase):
    def test_upsert_and_search_with_persistence_across_calls(self):
        chunks = [
            DocumentChunk(document_id=1, page_number=1, chunk_index=0, text='Alpha policy', token_count=3),
            DocumentChunk(document_id=1, page_number=2, chunk_index=1, text='Beta contract', token_count=3),
            DocumentChunk(document_id=2, page_number=1, chunk_index=0, text='Gamma invoice', token_count=3),
        ]
        embeddings = [
            _make_vector(1.0, 0.0),
            _make_vector(0.0, 1.0),
            _make_vector(0.9, 0.1),
        ]

        with tempfile.TemporaryDirectory() as tmp_dir:
            count = upsert_document_chunks(chunks, embeddings, persist_directory=tmp_dir)
            self.assertEqual(count, 3)

            # Search across all documents using a fresh PersistentClient
            results = search_similar_chunks(
                _make_vector(1.0, 0.0),
                top_k=2,
                persist_directory=tmp_dir,
            )
            self.assertEqual(len(results), 2)
            self.assertIsInstance(results[0], SearchResult)
            self.assertEqual(results[0].chunk_id, make_chunk_id(1, 0))
            self.assertEqual(results[0].text, 'Alpha policy')
            self.assertEqual(
                results[0].metadata,
                {'document_id': 1, 'page_number': 1, 'chunk_index': 0},
            )
            self.assertAlmostEqual(results[0].distance, 0.0, places=5)
            self.assertAlmostEqual(results[0].similarity, 1.0, places=5)

            # Filter search by document_id=2
            filtered = search_similar_chunks(
                _make_vector(1.0, 0.0),
                top_k=5,
                document_id=2,
                persist_directory=tmp_dir,
            )
            self.assertEqual(len(filtered), 1)
            self.assertEqual(filtered[0].metadata['document_id'], 2)
            self.assertEqual(filtered[0].text, 'Gamma invoice')

    def test_upsert_updates_existing_chunk_idempotently(self):
        chunk_v1 = [DocumentChunk(document_id=10, page_number=1, chunk_index=0, text='Old text', token_count=2)]
        chunk_v2 = [DocumentChunk(document_id=10, page_number=1, chunk_index=0, text='Updated text', token_count=2)]
        vec = [_make_vector(1.0)]

        with tempfile.TemporaryDirectory() as tmp_dir:
            upsert_document_chunks(chunk_v1, vec, persist_directory=tmp_dir)
            upsert_document_chunks(chunk_v2, vec, persist_directory=tmp_dir)

            results = search_similar_chunks(_make_vector(1.0), top_k=5, persist_directory=tmp_dir)
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].text, 'Updated text')

    def test_delete_document_chunks_removes_only_target_document(self):
        chunks = [
            DocumentChunk(document_id=1, page_number=1, chunk_index=0, text='Doc 1 chunk', token_count=3),
            DocumentChunk(document_id=2, page_number=1, chunk_index=0, text='Doc 2 chunk', token_count=3),
        ]
        embeddings = [_make_vector(1.0), _make_vector(1.0)]

        with tempfile.TemporaryDirectory() as tmp_dir:
            upsert_document_chunks(chunks, embeddings, persist_directory=tmp_dir)
            delete_document_chunks(1, persist_directory=tmp_dir)

            results = search_similar_chunks(_make_vector(1.0), top_k=5, persist_directory=tmp_dir)
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].metadata['document_id'], 2)

    def test_handles_empty_inputs_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            self.assertEqual(upsert_document_chunks([], [], persist_directory=tmp_dir), 0)
            self.assertEqual(search_similar_chunks([], persist_directory=tmp_dir), [])
            self.assertEqual(
                search_similar_chunks(_make_vector(1.0), persist_directory=tmp_dir),
                [],
            )

    def test_rejects_duplicate_ids_in_same_batch_and_mismatched_lengths(self):
        dup_chunks = [
            DocumentChunk(document_id=1, page_number=1, chunk_index=0, text='A', token_count=1),
            DocumentChunk(document_id=1, page_number=1, chunk_index=0, text='B', token_count=1),
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            with self.assertRaises(VectorStoreError):
                upsert_document_chunks(dup_chunks, [_make_vector(1.0), _make_vector(1.0)], persist_directory=tmp_dir)

            with self.assertRaises(VectorStoreError):
                upsert_document_chunks(dup_chunks[:1], [], persist_directory=tmp_dir)

    def test_wraps_chromadb_errors_in_vector_store_error(self):
        with patch('documents.services.vector_store.chromadb.PersistentClient', side_effect=RuntimeError('disk full')):
            with tempfile.TemporaryDirectory() as tmp_dir:
                with self.assertRaises(VectorStoreError):
                    search_similar_chunks(_make_vector(1.0), persist_directory=tmp_dir)
