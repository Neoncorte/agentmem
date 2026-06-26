from agentmem.clients.protocols import ChatMessage
from agentmem.config import MAX_ENTITY_SUMMARY_LENGTH
from datetime import datetime

_ENTITY_EXCLUSIONS = """
NEVER extract entities that are:
- Pronouns or unresolved references ("he", "the city", "this issue", "that rule")
- Abstract concepts or feelings (joy, balance, growth, motivation, resilience)
- Generic common nouns or bare object words (day, life, people, work, stuff, things, time)
- Generic media/event nouns unless uniquely identified ("photo", "game", "meeting", "event")
- Broad institutional nouns unless explicitly named ("government", "company", "team")
- Dates, times, timestamps, durations, quantities, prices, or coordinates as entities
  (keep them in fact text as properties of the relevant entity)
- Bare relational or kinship terms ("dad", "boss", "dog", "cat") — qualify with possessor
  ("Nisha's dad", "Jordan's cat") when the possessor is named in the chunk
- Sentence fragments, clauses, imperative verb phrases, or quoted slogans as entity names
- Multiple-choice labels, template tokens, or rubric scaffolding from structured forms
When in doubt, do NOT extract the entity.
"""

_ENTITY_RULES = f"""
ENTITY RULES:
1. Extract ONLY entities explicitly mentioned in the chunk text below.
2. Use the most specific form present ("road cycling" not "cycling", "wool coat" not "coat").
3. Prefer full names when the chunk provides them.
4. Entity names must be noun phrases for discrete things — at most 5 words.
5. When someone owns, uses, or created something specific, qualify it with the possessor
   when helpful ("James's notebook", "Calvin's guitar") rather than a bare generic noun.
6. Extract named objects, places, organizations, and activities when specific enough to
   distinguish them from other items of the same category.
7. Each real-world entity appears at most once in the output list.
8. Do NOT extract relationships, actions, roles, or temporal information as entities.
9. Optional entity_type: classify when obvious (Person, Organization, Location, ...).
10. Summary: 1-3 factual sentences from this chunk only; max ~{MAX_ENTITY_SUMMARY_LENGTH} chars.
    State facts directly; avoid filler verbs like "mentioned", "discussed", "noted", "stated".
{_ENTITY_EXCLUSIONS.strip()}
"""

_FACT_RULES = """
FACT RULES:
1. source_name and target_name MUST exactly match names in your extracted entities list.
2. Binary facts (two distinct entities): both endpoints must appear in the fact text.
3. Unary facts (attribute of one entity): set source_name == target_name; predicate names
   the attribute in SCREAMING_SNAKE_CASE (e.g. FOUNDED_IN, HAS_REVENUE). Do NOT create
   synthetic entities for scalar values ("CompanyX founding", "2020" as a target entity).
4. Facts must be self-contained — understandable without the original chunk. Use entity
   names, not pronouns.
5. The fact field is one clear standalone sentence. Preserve all specific details from the
   chunk: proper nouns, brand names, model numbers, quantities, colors, locations, and
   named activities. Paraphrase structure but NEVER generalize:
   BAD: "Gamecube" → "gaming console", "Ford Mustang" → "car", "three screenplays" → "several"
6. Prefer direct edges between the relevant entities. Do not route relationships through
   descriptive intermediary nouns when a person, organization, or named thing is the subject.
7. Extract facts that are clearly stated or unambiguously implied in the chunk only.
8. Do not emit semantically redundant facts. If a later statement adds concrete detail to an
   earlier one, extract the more detailed version.
9. Optional evidence: verbatim quote snippet(s) from the chunk supporting the fact.
"""

_PREDICATE_RULES = """
PREDICATE RULES:
- Predicates must be SCREAMING_SNAKE_CASE (e.g. WORKS_AT, FOUNDED_IN, LIVES_IN).
- Reuse an existing predicate from the list below when semantically equivalent.
- Introduce a new SCREAMING_SNAKE_CASE predicate only when none of the existing ones fit.
- Do not stretch a close-but-wrong existing predicate to fit.
"""

_DATETIME_RULES = """
DATETIME RULES (valid_at / invalid_at on facts):
- Resolve relative expressions ("last week", "yesterday", "two years ago") using Reference time.
- Use ISO 8601 with Z suffix (e.g. 2025-04-30T00:00:00Z).
- If the fact is ongoing (present tense), set valid_at to Reference time when no explicit
  start is stated.
- If a change or end is expressed, set invalid_at to the relevant time.
- Leave both null when no explicit or resolvable time is stated.
- If only a date is mentioned (no time), assume 00:00:00. If only a year, use January 1.
- Do NOT hallucinate or infer temporal bounds from unrelated events.
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Entity name: a literal mention from the chunk, not a full sentence or action item.
- Fact: one self-contained sentence. No reasoning, hedging ("appears to", "suggests"),
  or parenthetical commentary.
- Predicate: SCREAMING_SNAKE_CASE letters, digits, and underscores only.
- mentions: optional exact quote snippets from the chunk for each entity.
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""


def build_extraction_messages(
        *,
        chunk_text: str,
        reference_time: datetime,
        existing_predicates: list[str],
) -> list[ChatMessage]:
    predicate_block = (
        "\n".join(f"- {predicate}" for predicate in existing_predicates)
        if existing_predicates
        else "(none yet — define new predicates as needed)"
    )
    reference_time_iso = reference_time.isoformat()
    system = (
        "You extract entities and facts from a single text chunk for a structured "
        "knowledge graph. The extracted graph will be searched later — only what you "
        "extract survives, not the original chunk.\n"
        "Rules:\n"
        "- Extract ONLY information explicitly stated in the chunk text.\n"
        "- Do not use outside or world knowledge.\n"
        f"{_ENTITY_RULES.strip()}\n"
        f"{_FACT_RULES.strip()}\n"
        f"{_PREDICATE_RULES.strip()}\n"
        f"{_DATETIME_RULES.strip()}\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        f"Reference time: {reference_time_iso}\n\n"
        f"Existing predicates in this tenant (prefer reuse when equivalent):\n"
        f"{predicate_block}\n\n"
        f"Chunk text:\n"
        f"---\n"
        f"{chunk_text}\n"
        f"---\n\n"
        "Return structured entities and facts extracted from this chunk only."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]
