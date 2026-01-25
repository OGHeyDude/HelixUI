# Blocker Report: {phase_name}

## Status: BLOCKED

This phase cannot proceed until the following questions are answered.

---

## Questions for User

<!--
Categories:
- UX Decision: User interface choices
- Design Decision: Visual/interaction design
- Copy Decision: Text, labels, messages
- Scope Decision: Feature boundaries
- Priority Decision: What to include/exclude
-->

1. **{category}:** {specific_question}

2. **{category}:** {specific_question}

---

## Risks Identified

| ID | Risk | Severity | Notes |
|----|------|----------|-------|
| R1 | {description} | {LOW/MEDIUM/HIGH} | {mitigation_if_known} |

---

## Prerequisites Status

| Prerequisite | Status | Notes |
|--------------|--------|-------|
| {item} | ✅ Met / ❌ Missing | {details} |

---

## Context

### What This Phase Does
{brief_description_of_phase_goals}

### Why It's Blocked
{explanation_of_what_information_is_missing}

### Impact of Delay
{what_happens_if_this_stays_blocked}

---

## Resolution Path

1. Answer the questions above
2. Update relevant documents:
   - [ ] ADR if architectural decision
   - [ ] UserStory if requirements change
   - [ ] NORTHSTAR if scope change
3. Re-run: `/think-tank --plan {phase_id}`

---

## Automatic Fields

- **Generated:** {timestamp}
- **Phase ID:** {phase_id}
- **Strategist Model:** Pro (2411)
- **Source:** NORTHSTAR.md, ROADMAP.yaml

---

<!--
TEMPLATE USAGE NOTES (remove in actual reports):

1. Replace all {placeholders} with actual values
2. Remove unused rows from tables
3. Be specific in questions - vague questions get vague answers
4. Link to relevant docs where helpful
5. Keep the report focused - this is not a design document
-->
