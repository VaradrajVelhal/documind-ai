import math
import re
from dataclasses import dataclass

DEFAULT_TARGET_TOKENS = 800
DEFAULT_OVERLAP_TOKENS = 150
_PARAGRAPH_SPLIT_RE = re.compile(r'\n\s*\n+')
_SENTENCE_SPLIT_RE = re.compile(r'(?<=[.!?])\s+')


@dataclass(frozen=True, slots=True)
class DocumentChunk:
    """A text chunk derived from a specific document page."""

    document_id: int
    page_number: int
    chunk_index: int
    text: str
    token_count: int


def estimate_tokens(text: str) -> int:
    """Estimate token count using ~4 characters per token."""
    stripped = text.strip()
    if not stripped:
        return 0
    return max(1, math.ceil(len(stripped) / 4))


def chunk_document_pages(
    document_id: int,
    pages: list[dict],
    target_tokens: int = DEFAULT_TARGET_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[DocumentChunk]:
    """
    Split extracted document pages into overlapping chunks while respecting
    paragraph and sentence boundaries.

    Args:
        document_id: Primary key of the owning Document record.
        pages: List of dicts containing 'page_number' and 'text'.
        target_tokens: Approximate maximum tokens per chunk.
        overlap_tokens: Approximate overlap tokens carried between consecutive chunks.
    """
    if target_tokens <= 0:
        raise ValueError('target_tokens must be greater than 0.')
    if overlap_tokens < 0 or overlap_tokens >= target_tokens:
        raise ValueError('overlap_tokens must be >= 0 and less than target_tokens.')

    chunks: list[DocumentChunk] = []
    chunk_index = 0

    for page in pages:
        page_number = page['page_number']
        raw_text = (page.get('text') or '').strip()
        if not raw_text:
            continue

        units = _split_into_units(raw_text, target_tokens=target_tokens)
        page_texts = _assemble_chunks(
            units,
            target_tokens=target_tokens,
            overlap_tokens=overlap_tokens,
        )

        for text in page_texts:
            chunks.append(
                DocumentChunk(
                    document_id=document_id,
                    page_number=page_number,
                    chunk_index=chunk_index,
                    text=text,
                    token_count=estimate_tokens(text),
                )
            )
            chunk_index += 1

    return chunks


def _split_into_units(text: str, target_tokens: int) -> list[tuple[str, str]]:
    """
    Split text into (unit_text, join_separator) pairs.
    Paragraphs use '\\n\\n' as separator; sentences and words use ' '.
    """
    units: list[tuple[str, str]] = []
    for paragraph in _PARAGRAPH_SPLIT_RE.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        if estimate_tokens(paragraph) <= target_tokens:
            units.append((paragraph, '\n\n'))
            continue

        for sentence in _SENTENCE_SPLIT_RE.split(paragraph):
            sentence = sentence.strip()
            if not sentence:
                continue

            if estimate_tokens(sentence) <= target_tokens:
                units.append((sentence, ' '))
                continue

            for segment in _split_by_words(sentence, target_tokens=target_tokens):
                units.append((segment, ' '))

    return units


def _split_by_words(text: str, target_tokens: int) -> list[str]:
    """Fallback splitter for single sentences exceeding target_tokens."""
    words = text.split()
    segments: list[str] = []
    current: list[str] = []

    for word in words:
        candidate = ' '.join([*current, word])
        if current and estimate_tokens(candidate) > target_tokens:
            segments.append(' '.join(current))
            current = [word]
        else:
            current.append(word)

    if current:
        segments.append(' '.join(current))

    return segments


def _join_units(units: list[tuple[str, str]]) -> str:
    """Join (text, separator) units using the separator attached to each following unit."""
    if not units:
        return ''
    parts = [units[0][0]]
    for text, sep in units[1:]:
        parts.append(sep)
        parts.append(text)
    return ''.join(parts)


def _assemble_chunks(
    units: list[tuple[str, str]],
    target_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    """Group semantic units into chunks with trailing overlap."""
    if not units:
        return []

    assembled: list[str] = []
    current_units: list[tuple[str, str]] = []

    for unit in units:
        candidate = _join_units([*current_units, unit]) if current_units else unit[0]
        if current_units and estimate_tokens(candidate) > target_tokens:
            assembled.append(_join_units(current_units))
            current_units = _trailing_overlap_units(current_units, overlap_tokens)
            while current_units and estimate_tokens(_join_units([*current_units, unit])) > target_tokens:
                current_units.pop(0)
        current_units.append(unit)

    if current_units:
        assembled.append(_join_units(current_units))

    return assembled


def _trailing_overlap_units(
    units: list[tuple[str, str]],
    overlap_tokens: int,
) -> list[tuple[str, str]]:
    """Select trailing units from the previous chunk up to overlap_tokens."""
    if overlap_tokens <= 0:
        return []

    selected: list[tuple[str, str]] = []
    for unit in reversed(units):
        candidate = _join_units([unit, *selected]) if selected else unit[0]
        if selected and estimate_tokens(candidate) > overlap_tokens:
            break
        if not selected and estimate_tokens(unit[0]) > overlap_tokens:
            break
        selected.insert(0, unit)

    return selected
