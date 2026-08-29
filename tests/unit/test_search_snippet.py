from tests.helpers import load_document

from agentmem.pipeline.chunking import _chunk_algorithmic
from agentmem.pipeline.normalize import normalize_markdown
from agentmem.search.fuzzy import build_alignment_snippet

_LEADERSHIP_SECTION = """\
#### Leadership Team

**Nikolay Russkikh – CEO**
10+ years in machine learning research engineering – BioTech industry
[ResearchGate profile](https://www.researchgate.net/profile/Nikolai-Russkikh)

**Igor Yi – Chief Data Scientist**
5+ years in Deep Learning product development – BioTech industry

**Mark Pitman – CBDO**
25+ years in sales and business development of proteomics data analysis products – BioTech, Pharma, Proteomics, Genomics industries
[ResearchGate profile](https://www.researchgate.net/profile/Mark-Pitman-2)

**Evgeny Tarasenko – CTO**
20+ years in software engineering – FinTech, BioTech industries
[GitHub profile](https://github.com/RoadRoller)

**Vladimir Shibanov – CMO**
20+ years in marketing & PR in venture building, BioTech, E‑media, E‑commerce

### Proud Member of Leading Global AI Programs

Neoncorte Bio is part of the **NVIDIA Inception** and **Nebius for Startups** programs.
"""


def _team_doc_chunk_two() -> str:
    normalized = normalize_markdown(load_document("neoncorte_team.md"))
    chunks = _chunk_algorithmic(normalized)
    assert len(chunks) >= 2
    return chunks[1]


def test_build_alignment_snippet_returns_none_when_content_fits():
    short = "Hello world"
    assert build_alignment_snippet(short, "hello", 400) is None


def test_build_alignment_snippet_ceo_query_anchors_on_nikolay_not_later_neoncorte():
    snippet = build_alignment_snippet(
        _LEADERSHIP_SECTION,
        "Neoncorte team CEO Nikolay Russkikh",
        400,
    )
    assert snippet is not None
    assert "Nikolay Russkikh" in snippet
    assert "Vladimir Shibanov" not in snippet
    assert "NVIDIA Inception" not in snippet


def test_build_alignment_snippet_cto_query_anchors_on_tarasenko_not_mark_pitman():
    snippet = build_alignment_snippet(
        _LEADERSHIP_SECTION,
        "Evgeny Tarasenko CTO GitHub",
        400,
    )
    assert snippet is not None
    assert "Evgeny Tarasenko" in snippet
    assert "GitHub" in snippet
    assert "Mark Pitman" not in snippet
    assert "proteomics" not in snippet


def test_build_alignment_snippet_cmo_query_anchors_on_vladimir_not_evgeny():
    snippet = build_alignment_snippet(
        _LEADERSHIP_SECTION,
        "Vladimir Shibanov CMO marketing biotech",
        400,
    )
    assert snippet is not None
    assert "Vladimir Shibanov" in snippet
    assert "Evgeny Tarasenko" not in snippet


def test_build_alignment_snippet_e2e_team_doc_chunk_two_queries():
    chunk = _team_doc_chunk_two()
    cases = [
        (
            "Neoncorte team CEO Nikolay Russkikh",
            "Nikolay Russkikh",
            ("Vladimir Shibanov", "NVIDIA Inception"),
        ),
        (
            "Evgeny Tarasenko CTO GitHub",
            "Evgeny Tarasenko",
            ("Mark Pitman", "proteomics"),
        ),
        (
            "Vladimir Shibanov CMO marketing biotech",
            "Vladimir Shibanov",
            ("Evgeny Tarasenko",),
        ),
    ]
    for query, expected_person, excluded in cases:
        snippet = build_alignment_snippet(chunk, query, 400)
        assert snippet is not None, query
        assert expected_person in snippet, query
        for fragment in excluded:
            assert fragment not in snippet, (query, fragment)
