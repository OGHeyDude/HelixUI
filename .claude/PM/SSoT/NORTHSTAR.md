# Project NORTHSTAR: Helix

**The guiding document for all agents working on this project.**

---

## Purpose

Helix bridges the "Experience Gap" in AI-generated interfaces. Unlike standard scrapers that capture static pixels, Helix acts as a "Design Scientist"—visiting target URLs, performing dynamic audits (interaction testing, accessibility analysis, semantic extraction), and extracting the site's "Design DNA" into modular JSON packages.

**Core Mission:** Empower downstream AI agents to build high-end, "million-dollar feel" applications by providing them with physics-accurate, accessible, and structurally sound design tokens.

---

## Vision

A world where AI-generated interfaces are indistinguishable from hand-crafted premium designs. Helix makes this possible by capturing not just what a design looks like, but how it *feels*—the micro-interactions, the animation physics, the accessibility compliance, and the semantic structure that separates good from great.

**Success looks like:**
- Any AI agent can consume Helix output and produce premium-feeling interfaces
- Deterministic, reproducible design extraction for CI/CD integration
- Zero external dependencies—fully offline operation

---

## Goals

1. **Extract Design Tokens** - Color palettes, typography scales (with fallbacks), spacing units, border-radius, animation physics
2. **Capture Interaction Physics** - Hover/active/focus state transitions with precise timing (ms) and easing curves
3. **Classify Components** - Probability-scored component detection (buttons, cards, inputs) avoiding "div soup"
4. **Report Accessibility** - WCAG AA contrast analysis without auto-correction
5. **Extract Iconography** - Inline SVG paths and icon font classes for visual completeness
6. **Analyze Voice Patterns** - Rule-based text pattern extraction (casing, copy length, punctuation)

---

## Constraints

| Constraint | Rationale |
|------------|-----------|
| **Node.js + Playwright** | Reliable rendering, stealth capabilities, accessibility tooling |
| **Zero External APIs** | V1.0 must work fully offline |
| **Deterministic Output** | Same URL + viewport = identical JSON (CI/CD requirement) |
| **Integer Milliseconds** | All durations as integers, no floats or string units |
| **Vector Icons Only** | SVG/icon fonts; raster images out of scope for V1.0 |
| **Report, Don't Fix** | Accessibility issues are reported, not auto-corrected |

---

## Non-Goals

- LLM-powered semantic analysis (deferred to V1.1+)
- Auto-correction of accessibility failures
- Raster image extraction (PNG/JPG icons)
- JavaScript behavior cloning
- Real-time monitoring/diff detection
- Browser extension version
- Font file downloading

---

## Quality Standards

| Aspect | Standard |
|--------|----------|
| Documentation | Clear, concise, actionable |
| Testing | Unit tests for scoring algorithms, E2E for extraction pipeline |
| Decisions | Documented as ADRs |
| Changes | Logged in CHANGELOG.md |
| Validation | Build fails on unit inconsistencies (floats, mixed units) |

---

## Key Metrics (V1.0)

| Metric | Target |
|--------|--------|
| Extraction success (10 diverse sites) | 100% |
| Bot detection bypass rate | > 80% |
| Unit normalization accuracy | 100% |
| Classification confidence (non-ambiguous) | > 85% |
| Icon detection rate | > 90% |
| Font fallback coverage | 100% |

---

## Activated Work

<!--
Pattern: - [ ] Title → [ID](Path)
Unchecked [ ] = Activated (ready for Orchestrator)
Checked [x] = Complete
-->

- [x] Initial project roadmap → [ROADMAP](ROADMAP.yaml)
- [x] PHASE-001: Foundation & CLI → [ROADMAP](ROADMAP.yaml#PHASE-001)
- [x] PHASE-002: Static Token Extraction → [ROADMAP](ROADMAP.yaml#PHASE-002)
- [x] PHASE-003: Interaction Physics Engine → [ROADMAP](ROADMAP.yaml#PHASE-003)
- [x] PHASE-004: Component Classification → [ROADMAP](ROADMAP.yaml#PHASE-004)
- [x] PHASE-005: Layout Architecture → [ROADMAP](ROADMAP.yaml#PHASE-005)
