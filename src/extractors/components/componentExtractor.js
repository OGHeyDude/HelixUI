/**
 * Component Extractor - Main orchestrator for PHASE-004
 *
 * Extracts and classifies components from a page using:
 * - CandidateScorer for probability-based classification
 * - IconExtractor for SVG and font icon detection
 *
 * Outputs:
 * - 02_components.json: Classified components
 * - 99_review.json: Ambiguous elements for manual review
 */

import { classifyElements } from './candidateScorer.js';
import { extractIconsScript, processIcons, deduplicateIcons } from './iconExtractor.js';

/**
 * Browser-side script to collect element data for classification
 */
const collectElementsScript = `
(() => {
  const elements = [];
  const maxElements = 200;

  // Interactive element selectors
  const selectors = [
    'button',
    'a[href]',
    'input',
    'select',
    'textarea',
    '[role="button"]',
    '[role="link"]',
    '[role="textbox"]',
    '[role="checkbox"]',
    '[role="radio"]',
    '[role="switch"]',
    '[role="tab"]',
    '[role="menuitem"]',
    '[role="dialog"]',
    '[onclick]',
    '[tabindex]',
    'article',
    '.card',
    '.btn',
    '.button',
    'nav',
    '[role="navigation"]',
  ];

  const seen = new Set();

  for (const selector of selectors) {
    if (elements.length >= maxElements) break;

    try {
      const found = document.querySelectorAll(selector);
      for (const el of found) {
        if (elements.length >= maxElements) break;

        // Skip duplicates
        const id = el.id || el.outerHTML.slice(0, 100);
        if (seen.has(id)) continue;
        seen.add(id);

        // Skip hidden elements
        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') continue;

        const rect = el.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) continue;

        // Generate unique selector
        let uniqueSelector = '';
        if (el.id) {
          uniqueSelector = '#' + el.id;
        } else {
          const path = [];
          let current = el;
          while (current.parentElement && path.length < 5) {
            const parent = current.parentElement;
            const siblings = Array.from(parent.children).filter(c => c.tagName === current.tagName);
            const index = siblings.indexOf(current);
            let part = current.tagName.toLowerCase();
            if (current.className && typeof current.className === 'string') {
              const classes = current.className.split(' ').filter(c => c && !c.includes(':'));
              if (classes.length > 0) {
                part += '.' + classes.slice(0, 2).join('.');
              }
            }
            if (siblings.length > 1) {
              part += ':nth-of-type(' + (index + 1) + ')';
            }
            path.unshift(part);
            current = parent;
          }
          uniqueSelector = path.join(' > ');
        }

        // Get event listeners (approximate - check for onclick, onmouseover, etc.)
        const eventListeners = [];
        for (const attr of el.attributes) {
          if (attr.name.startsWith('on')) {
            eventListeners.push(attr.name.slice(2));
          }
        }
        // Check for cursor pointer as interaction hint
        if (style.cursor === 'pointer') {
          eventListeners.push('click');
        }

        elements.push({
          selector: uniqueSelector,
          tagName: el.tagName,
          role: el.getAttribute('role') || '',
          className: typeof el.className === 'string' ? el.className : '',
          id: el.id || '',
          textContent: el.textContent?.trim().slice(0, 100) || '',
          ariaLabel: el.getAttribute('aria-label') || '',
          type: el.getAttribute('type') || '',
          href: el.getAttribute('href') || '',
          eventListeners,
          cursor: style.cursor,
          dimensions: {
            width: Math.round(rect.width),
            height: Math.round(rect.height),
          },
        });
      }
    } catch (e) {
      // Ignore selector errors
    }
  }

  return elements;
})()
`;

/**
 * Extract components from a Playwright page
 * @param {Object} page - Playwright page object
 * @param {Object} options - Extraction options
 * @returns {Object} Components data for 02_components.json
 */
export async function extractComponentsFromPage(page, options = {}) {
  const { verbose = false, maxElements = 200 } = options;

  if (verbose) console.log('  Collecting interactive elements...');

  // Collect element data
  const elements = await page.evaluate(collectElementsScript);
  if (verbose) console.log(`  Found ${elements.length} interactive elements`);

  // Classify elements using CandidateScorer
  if (verbose) console.log('  Classifying components...');
  const { components, reviewItems } = classifyElements(elements);

  // Extract icons
  if (verbose) console.log('  Extracting icons...');
  const rawIcons = await page.evaluate(extractIconsScript);
  const processedIcons = processIcons(rawIcons);
  const icons = deduplicateIcons(processedIcons);

  if (verbose) {
    console.log(`  Found ${icons.summary.uniqueSvg} unique SVG icons`);
    console.log(`  Found ${icons.summary.uniqueFontIcons} unique font icons`);
    console.log(`  ${reviewItems.length} elements flagged for review`);
  }

  // Build output structure
  const result = {
    components: {
      buttons: normalizeComponents(components.buttons),
      inputs: normalizeComponents(components.inputs),
      cards: normalizeComponents(components.cards),
      navigation: normalizeComponents(components.navigation),
      dialogs: normalizeComponents(components.dialogs),
      tabs: normalizeComponents(components.tabs),
      links: {
        count: components.links.length,
        samples: components.links.slice(0, 10).map(l => ({
          selector: l.selector,
          text: l.text,
          score: l.score,
        })),
      },
    },
    icons,
    summary: {
      totalElements: elements.length,
      classified: {
        buttons: components.buttons.length,
        inputs: components.inputs.length,
        cards: components.cards.length,
        links: components.links.length,
        navigation: components.navigation.length,
        dialogs: components.dialogs.length,
        tabs: components.tabs.length,
        other: components.other.length,
      },
      icons: {
        svg: icons.summary.uniqueSvg,
        fontIcons: icons.summary.uniqueFontIcons,
        families: icons.summary.fontFamilies,
      },
      reviewRequired: reviewItems.length,
    },
  };

  return { result, reviewItems };
}

/**
 * Normalize component list for output
 */
function normalizeComponents(components) {
  return components.map(c => ({
    selector: c.selector,
    type: c.type,
    score: c.score,
    confidence: c.confidence,
    tagName: c.tagName,
    role: c.role,
    text: c.text,
  }));
}

/**
 * Create empty components structure
 */
export function createEmptyComponents() {
  return {
    components: {
      buttons: [],
      inputs: [],
      cards: [],
      navigation: [],
      dialogs: [],
      tabs: [],
      links: { count: 0, samples: [] },
    },
    icons: {
      svg: [],
      fontIcons: [],
      summary: {
        uniqueSvg: 0,
        uniqueFontIcons: 0,
        totalSvg: 0,
        totalFontIcons: 0,
        fontFamilies: [],
      },
    },
    summary: {
      totalElements: 0,
      classified: {},
      icons: { svg: 0, fontIcons: 0, families: [] },
      reviewRequired: 0,
    },
  };
}
