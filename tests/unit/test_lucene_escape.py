from agentmem.search.lucene import escape_lucene_query


def test_escape_lucene_query_escapes_slashes_and_operators():
    assert escape_lucene_query("chemical/physical processing") == (
        r"chemical\/physical processing"
    )
    assert escape_lucene_query('foo "bar"') == r'foo \"bar\"'
