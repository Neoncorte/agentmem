import json

from agentmem.clients.protocols import ChatMessage
from agentmem.models.extraction import CarryOverEntity
from agentmem.pipeline.prompts.chunk_text import format_current_chunk_text_block
from agentmem.pipeline.prompts.prompt_sections import format_entity_list_section
from agentmem.pipeline.short_id import CarryOverIdMapper

_PREV_CHUNK_ENTITIES_SECTION_TITLE = "Entities extracted from the previous chunk:"
_GRAPH_SIMILAR_ENTITIES_SECTION_TITLE = "Similar entities found in the graph:"
_SECTION_PATH_SECTION_TITLE = (
    "Section path (background only — do NOT extract entities from this line):"
)

_ENTITY_EXCLUSIONS = """
NEVER extract entities that are:

Vague references
- Pronouns or unresolved references ("he", "the city", "this issue", "that rule")

Abstract and generic nouns
- Wide abstract concepts or feelings (joy, balance, growth, motivation, resilience)
- Generic common nouns or bare object words (day, life, people, work, stuff, things, time)
- Generic media/event nouns unless uniquely identified ("photo", "game", "meeting", "event")
- Broad institutional nouns unless explicitly named ("government", "company", "team")

Measurements and time
- Dates, times, timestamps, durations, quantities, prices, or coordinates as entities
  (keep them in fact text as properties of the relevant entity)

Bare relational terms
- Bare relational or kinship terms ("dad", "boss", "dog", "cat") — qualify with possessor
  ("Nisha's dad", "Jordan's cat") when the possessor is named in the chunk

Non-entity phrasing
- Sentence fragments, clauses, imperative verb phrases, or quoted slogans as entity names
- Multiple-choice labels, template tokens, or rubric scaffolding from structured forms

When in doubt, do NOT extract the entity.
"""

_ENTITY_NEGATIVE_EXAMPLES = """
NEGATIVE EXAMPLES (illustrative — apply the same logic to the current chunk):

<EXAMPLE>
Chunk text: "Services include custom software development, cloud migration, and 24/7 support packages."
Good extractions: none — no uniquely named discrete things in this snippet.
Do NOT extract: "custom software development", "cloud migration", "support packages" (generic service
category labels, not named products or organizations).
</EXAMPLE>

<EXAMPLE>
Chunk text: "Visit example.org for details. Dr. Chen's LinkedIn profile has recent publications."
Good extractions: "Dr. Chen" (named person).
Do NOT extract: "example.org", "homepage", "LinkedIn profile" (URL/path or platform-reference artifacts —
extract the person, not the link or page type).
</EXAMPLE>

<EXAMPLE>
Chunk text: "Acme Corp expanded its Denver office. Acme Corp now partners with Riverside University."
Reference list (previous chunk): e1 Acme Corp
Good output: unchanged e1 (mentioned again with no name/qualifier change); insert Riverside University.
Do NOT: insert a new {"name": "Acme Corp"} when e1 is in the reference list and Acme Corp appears in
this chunk — use unchanged e1 instead.
</EXAMPLE>

<EXAMPLE>
Section path (background): About Us > Our Team
Chunk text: "We combine AI and domain expertise. Our team builds production-grade platforms."
Reference list (previous chunk): e1 Acme Corp
Good output: unchanged e1 — deictic "We" / "Our team" refers to Acme Corp given the reference list and
section context.
Do NOT: insert {"name": "Acme Corp team"}, {"name": "Our team"}, or any bare "team" entity — emit
unchanged e1 instead.
</EXAMPLE>
"""

_ENTITY_RULES = f"""
ENTITY RULES:

Scope and grounding
- Extract every entity explicitly mentioned in the current chunk text below.
- Do not use outside or world knowledge. Ground new inserts in the current chunk text; the section
  path and reference lists may disambiguate deictic references within the chunk (see below).

Names and qualifiers
- Use the most specific form present ("road cycling" not "cycling", "wool coat" not "coat").
- Prefer full names when the chunk provides them.
- Entity names must be noun phrases for discrete things — at most 5 words.
- When someone owns, uses, or created something specific, qualify it with the possessor
  when helpful ("James's notebook", "Calvin's guitar") rather than a bare generic noun.
- Extract a mention only when it names a discrete thing specific enough to
  distinguish it from other items of the same kind.
- Qualifier: one brief factual sentence that disambiguates this entity from similarly
  named or related entities.
- Name and qualifier must identify the entity without the chunk; if a name is ambiguous
  on its own, disambiguate in name or qualifier from chunk meaning, or omit the entity.

Relationship endpoints
- Do NOT extract relationships, actions, roles, or temporal information as entities.
- If the chunk explicitly supports a relationship between two discrete things, extract both
  as separate entities. Do not leave one endpoint implicit and expect later fact extraction
  to supply it.

Section path (background)
- An optional section path line may appear for disambiguation only — do not extract
  entities from it unless the same name also appears in the current chunk text.
- When a section path line is present, use it only to decide which reference-list organization
  or page subject a deictic reference points to — not to insert entities that appear only in
  the path.

Reference lists and deictic carry-over
- Two optional reference lists may appear below — entities from the previous chunk, and
  similar entities found in the graph. Use an entry when that entity is mentioned in the current
  chunk text, OR when the chunk uses a deictic or generic organizational reference (e.g. we, our,
  us, our team, our platform, our company, the company in organizational voice) that clearly
  refers to that list entry and no other discrete referent — treat the deictic reference as a
  mention for carry-over purposes.
- Do not include reference-list entities that are not mentioned in the current chunk (including
  via deictic reference above). An empty list is valid only when the chunk has no
  extractable entities.
- When a deictic org reference maps to a reference-list entry, emit unchanged (or update) on that
  entry — do NOT insert a new entity whose name is a generic compound of the org plus a role or
  descriptor word ("Acme Corp team", "Acme platform", "company team").

{_ENTITY_EXCLUSIONS.strip()}

{_ENTITY_NEGATIVE_EXAMPLES.strip()}
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Output the full chunk-relevant entity set — one item per mentioned entity:
  - insert: new entity mentioned in this chunk — {name, qualifier} without id;
  - unchanged: carry-over entity mentioned without field changes — {id, action: "unchanged"};
  - update: carry-over entity with changed name and/or qualifier — {id, action: "update", ...}.
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""

_DOMAIN_ENTITY_TYPES_HINT = """
DOMAIN ENTITY TYPE HINT (soft recommendation, not a whitelist):
When this chunk explicitly names discrete entities typical of these categories, consider extracting them: {labels}.
Also extract any other discrete entities that satisfy the ENTITY RULES above.
This hint does not override chunk-only extraction, no world knowledge, carry-over policy, or post-validation.
"""

_SYSTEM_PIPELINE_INTRO = (
    "Entities you return are endpoints for fact extraction on the same chunk: later steps "
    "create directed relationships only between entities in this output. "
    "Return the full set of entities mentioned in this chunk — including every discrete thing "
    "that the chunk treats as a subject or object of such a relationship."
)

_USER_PIPELINE_INTRO = (
    "Your entity list is the endpoint set for fact extraction on this chunk — facts can link "
    "only entities you include. List every discrete thing from the current chunk text that must be "
    "available as a relationship endpoint (subject or object)."
)


def format_section_path_block(section_path: str | None) -> str:
    if not section_path:
        return ""
    return f"{_SECTION_PATH_SECTION_TITLE}\n{section_path}\n\n"


def build_entity_extract_messages(
        chunk_text: str,
        prev_chunk_entities: list[CarryOverEntity],
        graph_similar_entities: list[CarryOverEntity],
        id_mapper: CarryOverIdMapper,
        *,
        recommended_entity_types: list[str] | None = None,
        section_path: str | None = None,
) -> list[ChatMessage]:
    reference_sections = (
            format_entity_list_section(
                _PREV_CHUNK_ENTITIES_SECTION_TITLE,
                prev_chunk_entities,
                id_mapper,
            )
            + format_entity_list_section(
        _GRAPH_SIMILAR_ENTITIES_SECTION_TITLE,
        graph_similar_entities,
        id_mapper,
    )
    )
    rules_block = _ENTITY_RULES.strip()
    if recommended_entity_types:
        rules_block = (
            f"{rules_block}\n\n"
            f"{_DOMAIN_ENTITY_TYPES_HINT.format(labels=', '.join(recommended_entity_types)).strip()}"
        )
    system = (
        "You extract entities from a single text chunk for a structured knowledge graph. "
        f"{_SYSTEM_PIPELINE_INTRO}\n\n"
        f"{rules_block}\n\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        f"{_USER_PIPELINE_INTRO}\n\n"
        f"{format_section_path_block(section_path)}"
        f"{reference_sections}"
        f"{format_current_chunk_text_block(chunk_text)}\n\n"
        "Return structured entities mentioned in this chunk only."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]
