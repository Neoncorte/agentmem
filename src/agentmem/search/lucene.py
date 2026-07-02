import re

_LUCENE_SPECIAL_RE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def escape_lucene_query(text: str) -> str:
    """Escape Lucene query parser metacharacters for Neo4j fulltext indexes."""
    return _LUCENE_SPECIAL_RE.sub(r"\\\1", text)
