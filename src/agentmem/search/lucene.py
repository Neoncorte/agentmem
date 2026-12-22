import re

from agentmem.config import LUCENE_MAX_QUERY_CLAUSES

_LUCENE_SPECIAL_RE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')
_LUCENE_OPERATOR_RE = re.compile(r"(?<!\S)(?:AND|OR|NOT)(?!\S)")
# Approximates the Neo4j default analyzer: ideographs and kana are single-character terms.
_TERM_RE = re.compile(
    r"[぀-ゟ㐀-䶿一-鿿豈-﫿\U00020000-\U0003ffff]"
    r"|[^\W぀-ゟ㐀-䶿一-鿿豈-﫿\U00020000-\U0003ffff]+"
)


def escape_lucene_query(text: str) -> str:
    """Escape Lucene query parser metacharacters and boolean operators."""
    escaped = _LUCENE_SPECIAL_RE.sub(r"\\\1", text)
    return _LUCENE_OPERATOR_RE.sub(lambda match: match.group(0).lower(), escaped)


def _term_priority(term: str) -> tuple[bool, int]:
    """Prefer names and acronyms, then longer (usually more specific) terms."""
    return term != term.lower(), len(term)


def build_fulltext_query(text: str, *, field_count: int) -> str:
    """Build an escaped query that stays within Lucene's clause limit.

    Lucene expands every term into one clause per indexed field and fails the whole
    query above the limit, so long texts are reduced to their most specific terms.
    """
    max_terms = LUCENE_MAX_QUERY_CLAUSES // field_count
    terms = _TERM_RE.findall(text)
    distinct: dict[str, str] = {}
    for term in terms:
        distinct.setdefault(term.lower(), term)
    if len(distinct) <= max_terms and len(terms) <= LUCENE_MAX_QUERY_CLAUSES:
        return escape_lucene_query(text)

    kept = set(
        sorted(distinct, key=lambda key: _term_priority(distinct[key]), reverse=True)[:max_terms]
    )
    return " ".join(key for key in distinct if key in kept)
