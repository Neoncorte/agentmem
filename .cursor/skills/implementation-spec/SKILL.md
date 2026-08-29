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
3. Before filling in — read `docs/<FEATURE_NAME>/feature-spec.md` (if present) and cross-check with `docs/architecture/` (data model, ingest, search) and `docs/user/api-reference.md`.

## Content

- **Implementation plan**: layers, signatures, Cypher, tests, work order.
- Do not duplicate requirements from the feature spec — only reference `docs/<FEATURE_NAME>/feature-spec.md`.
- **Language — Russian.** Шаблон [template.md](template.md) на русском намеренно: заголовки разделов, описания, таблицы и шаги реализации пишутся по-русски. Имена классов, методов, полей, Cypher-параметров и pytest-маркеров — **на английском**, как в коде.
- **Только план, без «археологии».** Спека описывает то, что **будет** реализовано. Не оставлять упоминаний удалённого при согласовании: «без X», «убрали Y», «не отдельный Z», «explicit non-goal» про то, чего в плане и так нет. Исключение: **«Вне scope»** — краткие границы итерации; не дублировать feature spec и не вести changelog.
- **Только изменённые слои.** Разделы шаблона (Graph, Models, Graph layer, Pipeline/Search, API и подразделы внутри них) **не включать**, если для этой фичи нет изменений. Не писать «без изменений» — просто опускать секцию целиком.

## Output

File: **`docs/<FEATURE_NAME>/implementation-spec.md`**

Create the `docs/<FEATURE_NAME>/` directory if it does not exist.

If the user explicitly specified a different path — use it.

## Required checks when filling in

- Every read/write in the graph layer — with `tenant_id`.
- Ingest: chunk-first, sequential; lock on `tenant_id` in `add_document`.
- Read path (search): no LLM; BM25 + vector + hybrid ranker (facts/entities) or RRF (chunks) + cutoff.
- Tests: specify markers (`replay`, `integration`) and whether record/replay fixtures are needed.
- Dependencies — via `uv add` / `uv add --dev`, not manual edits to `pyproject.toml`.

## After writing

Briefly tell the user the file path and remind them: the spec must be agreed before implementation.
