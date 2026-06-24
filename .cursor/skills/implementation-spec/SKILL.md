---
name: implementation-spec
description: >-
  Write agentmem feature implementation specifications using template.md. Use
  when asked for an implementation spec, impl spec, implementation plan, or
  technical design for a feature.
---

# Implementation specification

## Inputs

1. **FEATURE_NAME** — kebab-case feature name (same identifier as for feature spec and code review).
   - If the user specified it explicitly — use it.
   - Otherwise infer from context or from an existing `docs/<FEATURE_NAME>/` folder.
   - If the name is ambiguous — ask the user **before** writing the spec.
2. Read [template.md](template.md) and follow its structure.
3. Before filling in — read `docs/<FEATURE_NAME>/feature-spec.md` (if present) and cross-check with `docs/knowledge-base-specification.md` (invariants I1–I9, data model, API §9).

## Content

- **Implementation plan**: layers, signatures, Cypher, tests, work order.
- Do not duplicate requirements from the feature spec — only reference `docs/<FEATURE_NAME>/feature-spec.md`.
- Language — English; class names, methods, fields, Cypher parameters, and pytest markers — as in the code (English).

## Output

File: **`docs/<FEATURE_NAME>/implementation-spec.md`**

Create the `docs/<FEATURE_NAME>/` directory if it does not exist.

If the user explicitly specified a different path — use it.

## Required checks when filling in

- Every read/write in the graph layer — with `tenant_id`.
- Ingest: chunk-first, sequential; lock on `tenant_id` in `add_document`.
- Read path (search): no LLM; BM25 + vector + RRF + cutoff.
- Tests: specify markers (`replay`, `integration`, `golden`) and whether record/replay fixtures are needed.
- Dependencies — via `uv add` / `uv add --dev`, not manual edits to `pyproject.toml`.

## After writing

Briefly tell the user the file path and remind them: the spec must be agreed before implementation.
