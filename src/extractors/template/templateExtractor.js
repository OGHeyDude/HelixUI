/**
 * Template Extractor - PHASE-006
 *
 * Detects high-level page template patterns:
 * - Hero sections
 * - Section rhythm
 * - Card grids
 * - Feature blocks
 * - CTA placement
 * - Page archetype classification
 */

/**
 * Browser-side script to analyze page structure
 */
const analyzeStructureScript = `
(() => {
  const result = {
    viewportHeight: window.innerHeight,
    sections: [],
    potentialHeroes: [],
    cardGrids: [],
    featureBlocks: [],
    ctas: [],
  };

  // Find main content sections
  const sectionSelectors = ['section', 'article', 'main > div', '[class*="section"]', '[class*="container"] > div'];
  const seenSections = new Set();

  for (const selector of sectionSelectors) {
    try {
      const elements = document.querySelectorAll(selector);
      for (const el of elements) {
        const rect = el.getBoundingClientRect();
        if (rect.height < 100 || rect.width < 300) continue;

        const id = el.id || el.className || rect.top;
        if (seenSections.has(id)) continue;
        seenSections.add(id);

        const style = window.getComputedStyle(el);

        result.sections.push({
          selector: el.id ? '#' + el.id : el.tagName.toLowerCase() + (el.className ? '.' + el.className.split(' ')[0] : ''),
          top: Math.round(rect.top),
          height: Math.round(rect.height),
          isAboveFold: rect.top < window.innerHeight,
          hasBackgroundImage: style.backgroundImage !== 'none',
          backgroundColor: style.backgroundColor,
          display: style.display,
        });
      }
    } catch (e) {}
  }

  // Detect potential hero sections (large, above-fold, prominent)
  for (const section of result.sections) {
    if (section.isAboveFold && section.height > window.innerHeight * 0.4) {
      const el = document.querySelector(section.selector);
      if (!el) continue;

      const headings = el.querySelectorAll('h1, h2');
      const buttons = el.querySelectorAll('button, a[class*="btn"], a[class*="button"], [role="button"]');
      const images = el.querySelectorAll('img, [style*="background-image"]');

      result.potentialHeroes.push({
        selector: section.selector,
        height: section.height,
        hasHeading: headings.length > 0,
        headingText: headings[0]?.textContent?.trim().slice(0, 100) || '',
        hasCta: buttons.length > 0,
        ctaText: buttons[0]?.textContent?.trim().slice(0, 50) || '',
        hasImage: images.length > 0 || section.hasBackgroundImage,
        position: section.top,
      });
    }
  }

  // Detect card grids (repeated similar structures)
  const cardSelectors = ['[class*="card"]', '[class*="grid"] > div', '[class*="row"] > div', 'article'];
  for (const selector of cardSelectors) {
    try {
      const cards = document.querySelectorAll(selector);
      if (cards.length < 3) continue;

      // Check if cards have similar dimensions
      const dimensions = Array.from(cards).slice(0, 10).map(c => {
        const r = c.getBoundingClientRect();
        return { width: Math.round(r.width / 10) * 10, height: Math.round(r.height / 10) * 10 };
      });

      const commonSize = dimensions.filter(d =>
        dimensions.filter(d2 => d2.width === d.width && Math.abs(d2.height - d.height) < 50).length >= 2
      );

      if (commonSize.length >= 2) {
        const parent = cards[0].parentElement;
        const parentStyle = window.getComputedStyle(parent);
        const isGrid = parentStyle.display === 'grid';
        const isFlex = parentStyle.display === 'flex';

        let columns = 1;
        if (isGrid) {
          const cols = parentStyle.gridTemplateColumns.split(' ').filter(c => !c.includes('0px')).length;
          columns = cols || 1;
        } else if (isFlex) {
          const parentRect = parent.getBoundingClientRect();
          const cardRect = cards[0].getBoundingClientRect();
          columns = Math.round(parentRect.width / cardRect.width) || 1;
        }

        result.cardGrids.push({
          selector,
          cardCount: cards.length,
          columns: Math.min(columns, 6),
          layoutType: isGrid ? 'grid' : isFlex ? 'flex' : 'block',
        });
      }
    } catch (e) {}
  }

  // Detect feature blocks (icon + heading + text pattern)
  const featureSelectors = ['[class*="feature"]', '[class*="benefit"]', '[class*="service"]'];
  for (const selector of featureSelectors) {
    try {
      const features = document.querySelectorAll(selector);
      for (const feature of features) {
        const svg = feature.querySelector('svg');
        const icon = feature.querySelector('i[class*="icon"], i[class*="fa-"]');
        const heading = feature.querySelector('h2, h3, h4, [class*="title"]');
        const text = feature.querySelector('p, [class*="description"]');

        if ((svg || icon) && (heading || text)) {
          result.featureBlocks.push({
            selector,
            hasIcon: !!(svg || icon),
            iconType: svg ? 'svg' : icon ? 'font' : 'none',
            hasHeading: !!heading,
            hasDescription: !!text,
          });
        }
      }
    } catch (e) {}
  }

  // Detect CTAs
  const ctaSelectors = ['button', 'a[class*="btn"]', 'a[class*="button"]', '[role="button"]', 'a[class*="cta"]'];
  for (const selector of ctaSelectors) {
    try {
      const ctas = document.querySelectorAll(selector);
      for (const cta of ctas) {
        const rect = cta.getBoundingClientRect();
        if (rect.width < 50 || rect.height < 20) continue;

        const style = window.getComputedStyle(cta);
        const text = cta.textContent?.trim() || '';
        if (!text || text.length > 50) continue;

        const isPrimary =
          style.backgroundColor !== 'transparent' &&
          style.backgroundColor !== 'rgba(0, 0, 0, 0)' &&
          rect.width > 100;

        let position = 'body';
        if (rect.top < window.innerHeight * 0.3) position = 'header';
        else if (rect.top < window.innerHeight) position = 'hero';
        else if (rect.top > document.body.scrollHeight - window.innerHeight) position = 'footer';

        result.ctas.push({
          text: text.slice(0, 30),
          position,
          isPrimary,
          top: Math.round(rect.top),
        });
      }
    } catch (e) {}
  }

  // Deduplicate CTAs by text
  const seenCtas = new Set();
  result.ctas = result.ctas.filter(cta => {
    if (seenCtas.has(cta.text)) return false;
    seenCtas.add(cta.text);
    return true;
  }).slice(0, 20);

  return result;
})()
`;

/**
 * Classify page archetype based on detected patterns
 */
function classifyArchetype(analysis) {
  const scores = {
    landing: 0,
    product: 0,
    blog: 0,
    docs: 0,
    ecommerce: 0,
    portfolio: 0,
    corporate: 0,
  };

  // Landing page indicators
  if (analysis.hero) scores.landing += 30;
  if (analysis.ctas.filter(c => c.isPrimary).length >= 2) scores.landing += 20;
  if (analysis.featureBlocks.length >= 3) scores.landing += 15;

  // E-commerce indicators
  if (analysis.cardGrids.some(g => g.cardCount >= 6)) scores.ecommerce += 25;
  if (analysis.ctas.some(c => /cart|buy|shop|add/i.test(c.text))) scores.ecommerce += 30;

  // Blog indicators
  if (analysis.sections.some(s => s.selector.includes('article'))) scores.blog += 25;
  if (analysis.cardGrids.some(g => g.cardCount >= 3 && g.cardCount <= 10)) scores.blog += 15;

  // Documentation indicators
  if (analysis.sections.filter(s => s.height < 500).length >= 5) scores.docs += 20;
  // Navigation-heavy with many sections suggests docs

  // Portfolio indicators
  if (analysis.cardGrids.some(g => g.columns >= 3)) scores.portfolio += 20;
  if (!analysis.hero && analysis.cardGrids.length >= 1) scores.portfolio += 15;

  // Corporate indicators
  if (analysis.hero && analysis.featureBlocks.length >= 2) scores.corporate += 25;
  if (analysis.ctas.filter(c => /contact|demo|learn/i.test(c.text)).length >= 1) scores.corporate += 15;

  const sorted = Object.entries(scores).sort((a, b) => b[1] - a[1]);
  const [type, score] = sorted[0];

  // Calculate confidence based on score gap
  const secondScore = sorted[1]?.[1] || 0;
  const confidence = Math.min(100, Math.round(((score - secondScore) / Math.max(score, 1)) * 100 + 50));

  return {
    type: score > 10 ? type : 'unknown',
    confidence: score > 10 ? confidence : 0,
    scores,
  };
}

/**
 * Analyze section rhythm (alternating patterns)
 */
function analyzeRhythm(sections) {
  if (sections.length < 3) return { pattern: 'none', description: 'insufficient sections' };

  // Check for alternating background colors
  const backgrounds = sections.map(s => s.backgroundColor);
  const alternating = backgrounds.slice(1).every((bg, i) =>
    (i % 2 === 0 && bg !== backgrounds[0]) || (i % 2 === 1 && bg === backgrounds[0])
  );

  // Check for consistent heights
  const heights = sections.map(s => s.height);
  const avgHeight = heights.reduce((a, b) => a + b, 0) / heights.length;
  const consistent = heights.every(h => Math.abs(h - avgHeight) < avgHeight * 0.3);

  if (alternating && consistent) return { pattern: 'alternating', description: 'alternating backgrounds, consistent heights' };
  if (alternating) return { pattern: 'alternating', description: 'alternating backgrounds' };
  if (consistent) return { pattern: 'uniform', description: 'consistent section heights' };

  return { pattern: 'varied', description: 'mixed section styles' };
}

/**
 * Extract template patterns from a Playwright page
 * @param {Object} page - Playwright page object
 * @param {Object} options - Extraction options
 * @returns {Object} Template data for 06_templates.json
 */
export async function extractTemplatesFromPage(page, options = {}) {
  const { verbose = false } = options;

  if (verbose) console.log('  Analyzing page structure...');

  // Analyze structure
  const analysis = await page.evaluate(analyzeStructureScript);

  if (verbose) console.log(`  Found ${analysis.sections.length} sections`);

  // Determine hero section
  const hero = analysis.potentialHeroes.length > 0
    ? {
        detected: true,
        ...analysis.potentialHeroes[0],
      }
    : {
        detected: false,
        height: 0,
        hasCta: false,
        hasImage: false,
        hasHeading: false,
      };

  // Analyze section rhythm
  const rhythm = analyzeRhythm(analysis.sections);

  // Map sections with rhythm info
  const sections = analysis.sections.map((s, i) => ({
    position: i + 1,
    selector: s.selector,
    height: s.height,
    isAboveFold: s.isAboveFold,
    hasBackground: s.hasBackgroundImage || (s.backgroundColor !== 'rgba(0, 0, 0, 0)' && s.backgroundColor !== 'transparent'),
  }));

  // Classify archetype
  const archetype = classifyArchetype({
    hero: hero.detected,
    sections,
    cardGrids: analysis.cardGrids,
    featureBlocks: analysis.featureBlocks,
    ctas: analysis.ctas,
  });

  const result = {
    hero,
    sections,
    rhythm,
    cardGrids: analysis.cardGrids.slice(0, 5),
    featureBlocks: analysis.featureBlocks.slice(0, 10),
    ctas: analysis.ctas,
    archetype,
    summary: {
      sectionCount: sections.length,
      ctaCount: analysis.ctas.length,
      primaryCtaCount: analysis.ctas.filter(c => c.isPrimary).length,
      cardGridCount: analysis.cardGrids.length,
      featureBlockCount: analysis.featureBlocks.length,
      hasHero: hero.detected,
    },
  };

  if (verbose) {
    console.log(`  Hero detected: ${hero.detected}`);
    console.log(`  Archetype: ${archetype.type} (${archetype.confidence}% confidence)`);
    console.log(`  CTAs found: ${analysis.ctas.length}`);
  }

  return result;
}

/**
 * Create empty templates structure
 */
export function createEmptyTemplates() {
  return {
    hero: { detected: false, height: 0, hasCta: false, hasImage: false, hasHeading: false },
    sections: [],
    rhythm: { pattern: 'none', description: 'no data' },
    cardGrids: [],
    featureBlocks: [],
    ctas: [],
    archetype: { type: 'unknown', confidence: 0, scores: {} },
    summary: {
      sectionCount: 0,
      ctaCount: 0,
      primaryCtaCount: 0,
      cardGridCount: 0,
      featureBlockCount: 0,
      hasHero: false,
    },
  };
}
