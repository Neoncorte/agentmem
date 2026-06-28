---
name: features-spec
description: >-
  Write feature specifications using template.md. Use when asked for a feature
  spec, feature specification, or entity specification.
---

# Feature specification

## Inputs

1. **FEATURE_NAME** — kebab-case feature name (e.g. `entity-resolve`, `hybrid-search`).
   - If the user specified it explicitly — use it.
   - Otherwise infer from conversation context or the feature topic.
   - If the name is ambiguous — ask the user **before** writing the spec.
2. Read [template.md](template.md) and follow its structure.

## Content

- **Requirements** specification: behavior, constraints, scenarios.
- No implementation details — classes, API, data schemas, algorithms, or source files.
- **Language — Russian.** Шаблон [template.md](template.md) на русском намеренно: заголовки разделов, описания, ограничения и сценарии пишутся по-русски. Ключевые слова сценариев — **Given / When / Then / And** (на английском, как в шаблоне).
- **Только план, без «археологии».** Спека описывает то, что **будет** — требования, scope, сценарии. Не упоминать удалённые черновики, отвергнутые альтернативы и отказ от сущностей («убрали X», «без отдельного Y», «раньше было Z»). Если что-то выкинули при согласовании — просто не пишем об этом. Исключение: раздел **«Вне scope»** — границы **этой** итерации, без истории решений.
- **MUST NOT** — только **продуктовые запреты этой фичи** (поведение, которое шаг обязан не делать). Не перечислять будущие шаги pipeline и соседние фичи («не persist facts — Step 7», «не classify — Step 6») — это **«Вне scope»**, не MUST NOT. Если секция MUST NOT пустая — опустить её.

## Output

File: **`docs/<FEATURE_NAME>/feature-spec.md`**

Create the `docs/<FEATURE_NAME>/` directory if it does not exist.

If the user explicitly specified a different path — use it.

## After writing

Briefly tell the user the file path and remind them: open questions must be resolved before the implementation spec and implementation.
