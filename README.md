# Helix

**UI/UX Design Extraction Engine** — Extract "Design DNA" from any website.

Helix is a headless CLI tool that visits a target URL, performs dynamic interaction testing, accessibility analysis, and semantic extraction, then outputs a modular JSON package containing the site's complete design system.

## Features

- **Design Token Extraction** — Colors, typography, spacing, border-radius, shadows
- **Physics Engine** — Captures hover/click/focus transitions with precise timing and easing curves
- **Component Detection** — Buttons, cards, inputs, navigation with confidence scoring
- **Layout Analysis** — Grid systems, breakpoints, container widths, page structure
- **Accessibility Audit** — WCAG contrast analysis via axe-core
- **Icon Extraction** — SVG paths and font icons with usage counts
- **Voice Analysis** — Casing patterns, copy length, formality indicators

## Installation

```bash
npm install -g helix-ui
```

Or run directly:

```bash
npx helix-ui extract https://example.com
```

## Usage

```bash
# Basic extraction
helix extract https://example.com

# Custom viewport
helix extract https://example.com --width 1440 --height 900

# Output to specific directory
helix extract https://example.com --output ./my-output
```

## Output Structure

Helix generates a modular JSON package in `./helix_output/[domain]/`:

| File | Contents |
|------|----------|
| `00_meta.json` | Extraction metadata, timestamps, warnings |
| `01_tokens.json` | Colors, typography, spacing, shadows |
| `02_physics.json` | Transition timings, easing curves |
| `03_components.json` | Buttons, cards, inputs, icons |
| `04_layout.json` | Grid systems, breakpoints, containers |
| `05_voice.json` | Copy patterns, casing, formality |
| `06_templates.json` | Page sections, hero patterns, CTAs |
| `07_accessibility.json` | WCAG compliance, contrast ratios |
| `99_review.json` | Low-confidence items for manual review |

## Example Output

```json
// 01_tokens.json
{
  "colors": {
    "primary": [
      { "value": "#4312ae", "frequency": 24, "contexts": ["background", "border"] }
    ],
    "text": [
      { "value": "#d8e0e8", "frequency": 2275, "contexts": ["text"] }
    ]
  },
  "typography": {
    "headings": [
      { "fontFamily": "Inter", "fontSize": 48, "fontWeight": 700, "lineHeight": 56 }
    ]
  },
  "spacing": {
    "scale": [4, 8, 16, 24, 32, 48, 64, 96]
  }
}
```

## Use Cases

- **AI-Assisted Development** — Feed design tokens to AI agents for accurate UI generation
- **Design System Audits** — Analyze consistency across pages
- **Competitor Analysis** — Extract and compare design patterns
- **Migration Projects** — Document existing designs before rebuilding

## Tech Stack

- **Node.js** — Runtime
- **Playwright** — Browser automation
- **playwright-stealth** — Bot detection evasion
- **axe-core** — Accessibility testing

## Requirements

- Node.js 18+
- Chromium (installed automatically by Playwright)

## Contributing

Contributions welcome! Please read our contributing guidelines before submitting PRs.

```bash
# Clone the repo
git clone https://github.com/yourusername/helix-ui.git
cd helix-ui

# Install dependencies
npm install

# Run tests
npm test

# Run locally
node bin/helix.js extract https://example.com
```

## License

MIT License — see [LICENSE](LICENSE) for details.

---

**Note:** Helix is designed for legitimate design analysis. Please respect robots.txt and terms of service when extracting from websites you don't own.
