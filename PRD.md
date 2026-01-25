# **PRD: Helix – UI/UX Design Extraction Engine**

**Version:** 1.2
**Date:** January 24, 2026
**Status:** Approved for Development
**Product Owner:** HD (Team Lead)

---

## **1. Executive Summary**

**Helix** is a headless CLI tool designed to bridge the "Experience Gap" in AI-generated interfaces. Unlike standard scrapers that capture static pixels, Helix acts as a "Design Scientist." It visits a target URL, performs a dynamic audit (interaction testing, accessibility analysis, semantic extraction), and extracts the site's "Design DNA" into a modular JSON package.

**Core Mission:** Empower downstream AI agents to build high-end, "million-dollar feel" applications by providing them with physics-accurate, accessible, and structurally sound design tokens.

**V1.0 Principles:**

- **Zero External Dependencies** – Works fully offline, no API keys required
- **Deterministic Output** – Same URL = same JSON every time
- **Fast Extraction** – No network latency beyond the target site

---

## **2. System Architecture**

Helix operates as a local CLI tool (`helix extract <url>`) built on **Node.js**.

| Component                | Technology             | Purpose                             |
| ------------------------ | ---------------------- | ----------------------------------- |
| **Browser Engine**       | Microsoft Playwright   | Reliable rendering and interaction  |
| **Stealth Layer**        | playwright-stealth     | Bot detection evasion               |
| **Accessibility Engine** | @axe-core/playwright   | Contrast and compliance analysis    |
| **Output**               | Strictly typed JSON    | Modular, consumable design tokens   |

**Note:** LLM integration (OpenAI/Gemini) is reserved for V1.1+ as an optional `--with-voice-analysis` flag.

---

## **3. The "Brand Package" (Deliverable Structure)**

Helix generates a **Modular Single Source of Truth (SSoT)** folder.

**Output Directory:** `./helix_output/[domain_name]/`

| File Name              | Purpose                        | Key Data Points                                                                                      |
| ---------------------- | ------------------------------ | ---------------------------------------------------------------------------------------------------- |
| **00_meta.json**       | Audit metadata                 | Source URL, extraction timestamp, contrast scores, viewport, extraction duration, review warnings.   |
| **01_tokens.json**     | The "Atoms" & Physics          | Color palette, typography scale (with fallbacks), spacing units, border-radius, animation physics.   |
| **02_components.json** | The "Molecules"                | Button variants (with confidence scores), Card styles, Input states, Shadows, **Icon definitions**.  |
| **03_layout.json**     | The Structure                  | Grid system, container widths, breakpoints, Header/Footer architecture, Navigation depth.            |
| **04_voice.json**      | The Personality (Rule-Based)   | Casing rules, copy length patterns, formatting patterns (contractions, exclamations, emoji usage).   |
| **05_templates.json**  | Page Patterns                  | Section alternation (light/dark), hero section layout, page rhythm.                                  |
| **99_review.json**     | Ambiguous Elements             | Items with low confidence scores requiring manual review.                                            |

---

## **4. Feature Modules & Technical Specifications**

### **Module A: The Physics Engine (Interaction & Time)**

*Goal: Capture the "feel" of the software.*

**The "Poker" Script:**

- Identify interactive elements (Buttons, Links, Cards)
- Programmatically trigger `hover`, `active` (click), and `focus` states
- Record CSS changes during state transitions

**Data Capture:**

| Property   | Format                  | Example                                        |
| ---------- | ----------------------- | ---------------------------------------------- |
| Duration   | Integer (milliseconds)  | `300`                                          |
| Easing     | Cubic-bezier array      | `[0.25, 0.1, 0.25, 1.0]`                       |
| Properties | Changed CSS properties  | `["transform", "box-shadow", "background-color"]` |

**Unit Normalization (STRICT):**

- All time values normalized to **integers in milliseconds**
- Input: `transition: 0.3s` → Output: `"duration": 300`
- Input: `animation: 500ms` → Output: `"duration": 500`
- **Build fails if output contains floats or string units**

---

### **Module B: The Accessibility Lens (Reporting Only)**

*Goal: Analyze accessibility without altering source data.*

**Contrast Analysis:**

- For every text node, calculate Contrast Ratio against its background
- Report WCAG AA compliance status (pass/fail threshold: 4.5:1)

**Output Format:**

```json
{
  "element": ".hero-title",
  "foreground": "#666666",
  "background": "#ffffff",
  "ratio": 5.74,
  "wcag_aa": "pass"
}
```

**No Auto-Correction:** Helix reports what exists. It does not modify or "fix" colors. Downstream agents decide how to handle failures.

---

### **Module C: Component Classification (Probability Scoring)**

*Goal: Intelligently classify elements without "div soup."*

**The CandidateScorer System:**

Instead of binary logic ("Is it a button? Yes/No"), Helix uses probability scoring across multiple attributes.

**Button Confidence Scoring Example:**

| Attribute                                    | Score |
| -------------------------------------------- | ----- |
| Element is `<button>` or `<a>`               | +20   |
| `cursor: pointer`                            | +10   |
| `background-color` not transparent/white     | +15   |
| `display: flex` or `inline-flex`             | +10   |
| `padding > 10px`                             | +10   |
| `border-radius > 0`                          | +5    |
| `text-decoration: underline`                 | -30   |
| Contains only text (no complex children)     | +10   |

**Classification Thresholds:**

| Score  | Classification                          |
| ------ | --------------------------------------- |
| > 50   | `primary_button`                        |
| 20-50  | `secondary_button` or `link_button`     |
| < 20   | `text_link`                             |

**Ambiguity Handling:**

- Elements scoring 40-50 (ambiguous zone) are logged to `99_review.json`
- No guessing – flag for human review

---

### **Module D: Voice & Tone (Rule-Based Extraction)**

*Goal: Capture measurable text patterns without LLM dependency.*

**Extracted Patterns:**

| Pattern                | Detection Method                                              |
| ---------------------- | ------------------------------------------------------------- |
| **Casing Rules**       | Regex analysis per element type (H1, buttons, body)           |
| **Copy Length**        | Character/word counts (avg H1 length, button text, paragraphs)|
| **Contractions**       | Dictionary match (`don't`, `we're`, `it's`)                   |
| **Exclamations**       | Punctuation frequency                                         |
| **Emoji Usage**        | Unicode range detection                                       |
| **Question Frequency** | Interrogative pattern matching                                |

**Output Example:**

```json
{
  "casing": {
    "headings": "Title Case",
    "buttons": "Sentence case",
    "body": "Sentence case"
  },
  "copy_length": {
    "avg_h1_chars": 42,
    "avg_button_chars": 12,
    "avg_paragraph_words": 85
  },
  "patterns": {
    "uses_exclamation": false,
    "uses_emoji": false,
    "uses_contractions": true,
    "question_frequency": 0.12
  }
}
```

**Future (V1.1+):** Optional `--with-voice-analysis` flag for LLM-powered tone/sentiment detection.

---

### **Module E: The Layout Architect**

*Goal: Capture the structural "bones" of the site.*

**Header Analysis:**

- Position detection: `fixed`, `sticky`, `static`
- Glassmorphism detection: `backdrop-filter` presence
- Height and padding measurements

**Grid Detection:**

- Maximum container width (e.g., `1280px`)
- Most frequent gap between flex/grid items
- Column count patterns

**Breakpoint Inference:**

- Detect media query boundaries from CSS
- Map to common device categories

---

### **Module F: Stealth Layer (Bot Evasion)**

*Goal: Reliably access sites that implement bot detection.*

**Evasion Protocols:**

| Technique                | Implementation                                                      |
| ------------------------ | ------------------------------------------------------------------- |
| **WebDriver Patch**      | `playwright-stealth` plugin to mask `navigator.webdriver`           |
| **User-Agent Rotation**  | Random selection from real desktop UA strings per run               |
| **Viewport Humanization**| Use realistic dimensions (e.g., `1920x1040` accounting for taskbars)|
| **Mouse Behavior**       | Non-linear B-spline cursor paths before extraction                  |
| **Timing Jitter**        | Randomized delays between interactions (200-800ms)                  |

**Detection Response:**

- If Cloudflare/Akamai challenge detected, log to `00_meta.json` with `"blocked": true`
- Do not retry infinitely – fail gracefully with partial data if available

---

### **Module G: Iconography Extraction**

*Goal: Capture visual assets that complete the "premium" feel.*

**The Problem:**
High-end UIs use icons to add visual weight. A "Download" button without its arrow icon looks empty and breaks the premium illusion.

**Icon Detection:**

| Check                     | Action                                                    |
| ------------------------- | --------------------------------------------------------- |
| Contains `<svg>` child    | Extract inline SVG path data (`d` attribute)              |
| Contains `<i>` or `<span>`| Detect icon font class (e.g., `fa-arrow-down`, `material-icons`) |
| Contains `<img>` with SVG | Flag as external icon reference                           |

**Data Captured:**

| Field          | Description                                          | Example                                      |
| -------------- | ---------------------------------------------------- | -------------------------------------------- |
| `has_icon`     | Boolean presence flag                                | `true`                                       |
| `icon_position`| Relative to text                                     | `"left"`, `"right"`, `"only"`                |
| `icon_type`    | How the icon is implemented                          | `"inline_svg"`, `"icon_font"`, `"external"`  |
| `icon_data`    | The SVG path or font class                           | `"M12 4l-1.41 1.41L16.17..."` or `"fa-check"`|
| `icon_size`    | Computed dimensions                                  | `{ "width": 16, "height": 16 }`              |

**Output Example (in `02_components.json`):**

```json
{
  "type": "primary_button",
  "confidence": 78,
  "styles": {
    "padding": "12px 24px",
    "background": "#0066FF",
    "border_radius": 8
  },
  "icon": {
    "has_icon": true,
    "icon_position": "left",
    "icon_type": "inline_svg",
    "icon_data": "M12 4l-1.41 1.41L16.17 11H4v2h12.17l-5.58 5.59L12 20l8-8z",
    "icon_size": { "width": 16, "height": 16 }
  },
  "transitions": {
    "hover": {
      "duration": 200,
      "easing": [0.4, 0, 0.2, 1],
      "properties": ["background-color", "transform"]
    }
  }
}
```

**Scope Limit:** We extract **vector icons only** (SVG paths, icon fonts). Raster images (PNG, JPG icons) are out of scope for V1.0.

---

### **Module H: Typography with Fallbacks**

*Goal: Ensure extracted fonts degrade gracefully.*

**The Problem:**
Helix extracts `font-family: "Sohne"`. Builder Agent tries to use it but doesn't have the font file. UI breaks.

**Solution:** Every font extraction includes a `fallback_category` field.

**Detection Logic:**

| Font Characteristic        | Fallback Category |
| -------------------------- | ----------------- |
| Has serifs                 | `serif`           |
| No serifs, variable width  | `sans-serif`      |
| Fixed width / code font    | `monospace`       |
| Script / decorative        | `cursive`         |

**Output Example (in `01_tokens.json`):**

```json
{
  "typography": {
    "headings": {
      "family": "Sohne",
      "fallback_category": "sans-serif",
      "weights": [400, 600, 700],
      "sizes": {
        "h1": 48,
        "h2": 36,
        "h3": 24
      }
    },
    "body": {
      "family": "Inter",
      "fallback_category": "sans-serif",
      "weights": [400, 500],
      "line_height": 1.6
    },
    "code": {
      "family": "JetBrains Mono",
      "fallback_category": "monospace",
      "weights": [400]
    }
  }
}
```

**Fallback CSS Generation:** Downstream agents can construct: `font-family: "Sohne", sans-serif;`

---

## **5. Critical Constraints**

| Constraint            | Rule                                                              | Failure Behavior                     |
| --------------------- | ----------------------------------------------------------------- | ------------------------------------ |
| **Unit Consistency**  | No floats, no mixed units. All durations in integer ms.           | Build fails validation               |
| **Shadow Depth**      | Support multi-shadow arrays                                       | `["0 1px 2px rgba(...)"]`            |
| **No Div Soup**       | All elements must have semantic classification                    | Ambiguous items go to `99_review.json`|
| **Privacy**           | Extract **styles only**, never PII, faces, or tracking data       | Hard filter on content types         |
| **Determinism**       | Same URL + same viewport = identical output                       | Required for CI/CD integration       |
| **Font Safety**       | All fonts must include `fallback_category`                        | Validation warning if missing        |

---

## **6. CLI Interface**

```bash
# Basic extraction
helix extract <url>

# With options
helix extract <url> --viewport 1440x900
helix extract <url> --output ./custom-path/
helix extract <url> --verbose

# Future (V1.1+)
helix extract <url> --with-voice-analysis --api-key <key>
```

**Exit Codes:**

| Code | Meaning                                |
| ---- | -------------------------------------- |
| 0    | Success                                |
| 1    | Target unreachable                     |
| 2    | Bot detection blocked access           |
| 3    | Validation failed (unit/format errors) |

**CLI Output Warnings:**

When extraction completes, the CLI MUST output actionable warnings:

```
✓ Extraction complete: ./helix_output/example.com/

Warnings:
  ⚠ 12 ambiguous elements logged to 99_review.json
  ⚠ 3 fonts missing fallback detection (manual review needed)
  ⚠ Bot challenge detected on 2 pages (partial data extracted)
```

This ensures the user knows the extraction wasn't 100% perfect and where to look.

---

## **7. Implementation Roadmap**

### **Phase 1: The Physics Core**

- [ ] Playwright script with Stealth Layer integration
- [ ] "Poker" logic for hover/active/focus state capture
- [ ] Transition/animation extraction with unit normalization
- [ ] `00_meta.json` and `01_tokens.json` generation (with font fallbacks)
- [ ] CLI wrapper with basic options and warning output

### **Phase 2: Classification & Layout**

- [ ] CandidateScorer implementation for component detection
- [ ] Icon extraction (Module G) integration
- [ ] `02_components.json` with confidence scores and icon data
- [ ] `03_layout.json` (grid, containers, breakpoints)
- [ ] `99_review.json` for ambiguous elements

### **Phase 3: Voice & Polish**

- [ ] Rule-based voice extraction
- [ ] `04_voice.json` generation
- [ ] `05_templates.json` (page patterns)
- [ ] Accessibility reporting integration
- [ ] End-to-end validation suite

### **Phase 4 (V1.1): Intelligence Layer** *(Future)*

- [ ] Optional LLM integration for tone analysis
- [ ] `--with-voice-analysis` flag
- [ ] API key management

---

## **8. Success Criteria for V1.0**

| Metric                                       | Target     |
| -------------------------------------------- | ---------- |
| Successful extraction on 10 diverse sites    | 100%       |
| Bot detection bypass rate                    | > 80%      |
| Unit normalization accuracy                  | 100%       |
| Classification confidence (non-ambiguous)    | > 85%      |
| Icon detection rate (where icons exist)      | > 90%      |
| Font fallback coverage                       | 100%       |
| Zero external API dependencies               | Required   |
| Offline operation                            | Required   |

---

## **9. Out of Scope for V1.0**

- LLM-powered semantic analysis
- Auto-correction of accessibility failures
- Raster image extraction (PNG/JPG icons)
- JavaScript behavior cloning
- Real-time monitoring/diff detection
- Browser extension version
- Font file downloading

---

**Document History:**

| Version | Date       | Changes                                                                                      |
| ------- | ---------- | -------------------------------------------------------------------------------------------- |
| 1.0     | 2026-01-24 | Initial PRD                                                                                  |
| 1.1     | 2026-01-24 | Added Stealth Layer, CandidateScorer, removed auto-correction, made LLM optional for V1.1+  |
| 1.2     | 2026-01-24 | Added Module G (Iconography), Module H (Typography Fallbacks), CLI warning output           |
