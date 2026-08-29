from agentmem.pipeline.chunking import (
    compute_section_breadcrumbs,
    format_section_breadcrumb,
)
from agentmem.pipeline.prompts.entity_extract import (
    build_entity_extract_messages,
)
from agentmem.pipeline.prompts.entity_extract import (
    format_section_path_block as format_entity_section_path_block,
)
from agentmem.pipeline.prompts.fact_extract import (
    build_fact_extract_messages,
)
from agentmem.pipeline.prompts.fact_extract import (
    format_section_path_block as format_fact_section_path_block,
)
from agentmem.pipeline.short_id import (
    build_carry_over_id_mapper,
    build_entity_id_mapper,
    build_fact_carry_over_id_mapper,
)


def test_format_section_breadcrumb_joins_titles():
    stack = [(1, "About"), (2, "Team"), (3, "Leadership")]
    assert format_section_breadcrumb(stack) == "About > Team > Leadership"


def test_compute_section_breadcrumbs_uses_first_heading_in_chunk():
    text = (
        "# Company\n\n"
        "Intro.\n\n"
        "## Team\n\n"
        "Our team section.\n\n"
        "## Publications\n\n"
        "Paper one.\n\n"
        "## Contact\n\n"
        "Email us."
    )
    chunks = [
        "# Company\n\nIntro.",
        "## Team\n\nOur team section.",
        "## Publications\n\nPaper one.\n\n## Contact\n\nEmail us.",
    ]
    assert compute_section_breadcrumbs(text, chunks) == [
        "Company",
        "Company > Team",
        "Company > Publications",
    ]


def test_format_section_path_block_omits_when_empty():
    assert format_entity_section_path_block(None) == ""
    assert format_entity_section_path_block("") == ""
    assert format_fact_section_path_block(None) == ""
    assert format_fact_section_path_block("") == ""


def test_entity_extract_system_includes_deictic_carry_over_rules():
    messages = build_entity_extract_messages(
        "Our team ships weekly.",
        prev_chunk_entities=[],
        graph_similar_entities=[],
        id_mapper=build_carry_over_id_mapper([]),
    )
    system = messages[0].content
    assert "deictic or generic organizational reference" in system
    assert 'id=e12 "Acme Corp" — unchanged' in system
    assert "Acme Corp team" in system

    messages = build_entity_extract_messages(
        "We expanded our platform.",
        prev_chunk_entities=[],
        graph_similar_entities=[],
        id_mapper=build_carry_over_id_mapper([]),
        section_path="About > Platform",
    )
    user = messages[1].content
    assert user.index("Section path (background only") < user.index("Current chunk text:")
    assert "About > Platform" in user


def test_fact_extract_user_includes_section_path_before_chunk_text():
    from agentmem.models.extraction import CarryOverEntity

    target_entities = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            qualifier="Technology company.",
            summary="Technology company.",
        ),
    ]
    entity_id_mapper = build_entity_id_mapper(target_entities)
    fact_id_mapper = build_fact_carry_over_id_mapper([])
    messages, _ = build_fact_extract_messages(
        "We expanded our platform.",
        target_entities,
        [],
        entity_id_mapper,
        fact_id_mapper,
        section_path="About > Platform",
    )
    user = messages[1].content
    assert user.index("Section path (use to restore context") < user.index("<current_chunk_text>")
    assert "About > Platform" in user
    system = messages[0].content
    assert "When a section path is present" in system
    assert "resolve" in system and "deictic" in system
