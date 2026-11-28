from django.test import SimpleTestCase

from documents.services.chunker import (
    DocumentChunk,
    chunk_document_pages,
    estimate_tokens,
)


class ChunkerTests(SimpleTestCase):
    def test_preserves_document_and_page_metadata(self):
        pages = [
            {'page_number': 1, 'text': 'First page paragraph.'},
            {'page_number': 2, 'text': 'Second page paragraph.'},
        ]

        chunks = chunk_document_pages(document_id=42, pages=pages)

        self.assertEqual(len(chunks), 2)
        self.assertIsInstance(chunks[0], DocumentChunk)
        self.assertEqual(chunks[0].document_id, 42)
        self.assertEqual(chunks[0].page_number, 1)
        self.assertEqual(chunks[0].chunk_index, 0)
        self.assertEqual(chunks[1].document_id, 42)
        self.assertEqual(chunks[1].page_number, 2)
        self.assertEqual(chunks[1].chunk_index, 1)

    def test_splits_large_page_with_overlap_without_breaking_sentences(self):
        # Each sentence is ~20 tokens (80 chars). 60 sentences -> ~1200 tokens.
        sentences = [
            f'Sentence {i:02d} has enough characters to test chunking boundaries cleanly.'
            for i in range(60)
        ]
        paragraph = ' '.join(sentences)
        pages = [{'page_number': 1, 'text': paragraph}]

        chunks = chunk_document_pages(
            document_id=7,
            pages=pages,
            target_tokens=800,
            overlap_tokens=150,
        )

        self.assertGreaterEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertLessEqual(chunk.token_count, 800)
            self.assertTrue(chunk.text.endswith('.'))

        # Verify overlap exists between consecutive chunks
        last_sentence_of_first = chunks[0].text.split('. ')[-1]
        self.assertTrue(chunks[1].text.startswith(last_sentence_of_first) or last_sentence_of_first in chunks[1].text)

    def test_skips_empty_pages(self):
        pages = [
            {'page_number': 1, 'text': ''},
            {'page_number': 2, 'text': '   '},
            {'page_number': 3, 'text': 'Actual content.'},
        ]

        chunks = chunk_document_pages(document_id=1, pages=pages)

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].page_number, 3)

    def test_invalid_token_parameters_raise_value_error(self):
        with self.assertRaises(ValueError):
            chunk_document_pages(document_id=1, pages=[], target_tokens=0)

        with self.assertRaises(ValueError):
            chunk_document_pages(document_id=1, pages=[], target_tokens=100, overlap_tokens=100)

    def test_estimate_tokens_handles_empty_and_non_empty_text(self):
        self.assertEqual(estimate_tokens('   '), 0)
        self.assertGreater(estimate_tokens('Hello world'), 0)
