---
name: code-review
description: >-
  Review uncommitted changes per the agentmem guide. Use during the code review
  workflow stage, when asked for a code review, diff review, or local change
  check before tests.
---

# Code review (uncommitted changes)

## When to apply

After feature implementation, before writing tests (stage 4 of the workflow in project-standards). **Local** changes only — staged and unstaged; no comparison with a base branch.

## Inputs

1. **FEATURE_NAME** — kebab-case feature name (e.g. `entity-resolve`, `hybrid-search`).
   - If the user specified it explicitly — use it.
   - Otherwise infer from context: `docs/<FEATURE_NAME>/` folder, recent conversation, or the dominant theme of the diff.
   - If the name is ambiguous — ask the user **before** writing the report.
2. Read for context (if present): `docs/<FEATURE_NAME>/feature-spec.md`, `docs/<FEATURE_NAME>/implementation-spec.md`.

## Steps

### 1. Collect the diff

Run in parallel at the repository root:

```bash
git status --short
git diff
git diff --cached
```

If the diff is empty — tell the user and **do not** create a report file.

### 2. Read the guide

Read [guide.md](guide.md) in full and follow its priorities, checklists, and output format.

Additional context as needed:

- `.cursor/rules/coding-guidelines.mdc`
- `docs/architecture/` (data model, ingest, search, multi-tenancy)
- `docs/user/api-reference.md` (public `KnowledgeBase` surface)
- Related `docs/<FEATURE_NAME>/feature-spec.md` and `docs/<FEATURE_NAME>/implementation-spec.md`

### 3. Perform the review

- Scope: **only** changes from the diff and code the diff directly affects.
- Focus: bugs, invariant violations, tenant isolation, pipeline/search contracts, missing tests — not style or cosmetics.
- At most **5** findings, except for explicit high-impact issues (see guide).
- No praise or generic advice.

### 4. Write the result

File: **`docs/<FEATURE_NAME>/code-review.md`**

Create the `docs/<FEATURE_NAME>/` directory if it does not exist.

File structure:

```markdown
# Code review: <FEATURE_NAME>

**Date:** YYYY-MM-DD  
**Scope:** uncommitted changes (staged + unstaged)  
**Diff summary:** brief — which areas are affected (1–3 sentences)

---

<findings per format in guide.md>

---

### Summary

- High: X
- Medium: X
- Low: X

### Top priorities

1. ...
2. ...
3. ...
```

Report language — **English**; technical identifiers (class names, fields, pytest markers, Area values) — as in the code.

### 5. Tell the user

Briefly:

- path to `docs/<FEATURE_NAME>/code-review.md`
- counts by severity
- top 1–3 priorities

**Do not** fix code or write tests unless the user explicitly asks for the next step.

## Constraints

- Do not review committed-only diff on a branch — use a different workflow for that (PR / branch review).
- Do not duplicate spec requirements in the report — reference the invariant or spec section when violated.
- Do not create markdown outside `docs/<FEATURE_NAME>/code-review.md` unless the user asks otherwise.
