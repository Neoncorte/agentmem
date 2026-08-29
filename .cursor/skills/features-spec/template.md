# [Feature / entity name]

## Context
[Why this is needed. What problem it solves. Where it fits in the system.
One or two paragraphs, no implementation details.]

---

## Constraints

**MUST** (required)
- [Hard requirement]
- [Hard requirement]

**MUST NOT** (forbidden) — product-level prohibitions for **this** step only; future steps / adjacent features → "Out of scope". Omit this section if none apply.
- [Explicit prohibition]
- [Explicit prohibition]

**INVARIANTS**
- [What is always true regardless of actions]
- [What is always true regardless of actions]

---

## Scenarios

### [Name — happy path]
**Given** [initial system state]  
**When** [action]  
**Then** [expected outcome]  
**And** [additional outcome if needed]  

---

### [Name — negative case]
**Given** [state where the action is not possible]  
**When** [same action]  
**Then** [error or rejection]  
**And** [system remains in a consistent state]  

---

### [Name — edge case]
**Given** [borderline or atypical state]  
**When** [action]  
**Then** [expected outcome]  

---

## Out of scope
- [Boundaries of this feature / iteration — what is not in the plan]
- [No history of rejections or references to deleted drafts]

## Open questions
- [Question that does not yet have an answer]
- [Ambiguity that must be resolved before implementation]
