/**
 * Token processor
 * Transforms raw browser styles into normalized TokensSchema
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens - Deterministic Output
 */

import {
  normalizeColor,
  normalizeSize,
  normalizeFontWeight,
  normalizeLineHeight,
  normalizeLetterSpacing,
  normalizeBorderRadius,
  parseFontFamily,
  parseBoxShadow,
} from '../normalizers/index.js';

/**
 * Process raw browser data into normalized tokens
 * @param {Object} data - Raw browser style data
 * @param {{ url: string, viewport: { width: number, height: number }, minFrequency?: number }} config
 * @returns {Object} Normalized tokens schema
 */
export function processTokens(data, config) {
  const minFreq = config.minFrequency || 1;

  return {
    meta: {
      url: config.url,
      extractedAt: new Date().toISOString(),
      viewport: config.viewport,
    },
    colors: processColors(data.colors, minFreq),
    typography: processTypography(data.typography, minFreq),
    spacing: processSpacing(data.spacing, minFreq),
    borderRadius: processBorderRadius(data.borderRadius, minFreq),
    shadows: processShadows(data.shadows, minFreq),
  };
}

/**
 * Process color data into normalized tokens
 * @param {Array} colors
 * @param {number} minFreq
 * @returns {Object}
 */
function processColors(colors, minFreq) {
  // Deduplicate and normalize
  const colorMap = new Map();

  for (const item of colors) {
    const normalized = normalizeColor(item.value);
    if (!normalized) continue;

    const existing = colorMap.get(normalized);
    if (existing) {
      existing.count += item.count;
      existing.contexts.add(item.context);
    } else {
      colorMap.set(normalized, {
        count: item.count,
        contexts: new Set([item.context]),
      });
    }
  }

  // Convert to tokens
  const all = [];
  const backgrounds = [];
  const text = [];
  const borders = [];

  for (const [value, data] of colorMap) {
    if (data.count < minFreq) continue;

    const token = {
      value,
      frequency: data.count,
      contexts: Array.from(data.contexts),
    };

    all.push(token);

    if (data.contexts.has('background')) backgrounds.push(token);
    if (data.contexts.has('text')) text.push(token);
    if (data.contexts.has('border')) borders.push(token);
  }

  // Sort by frequency (most common first)
  const sortByFreq = (a, b) => b.frequency - a.frequency;
  all.sort(sortByFreq);
  backgrounds.sort(sortByFreq);
  text.sort(sortByFreq);
  borders.sort(sortByFreq);

  // Primary colors are the top 5 most frequent
  const primary = all.slice(0, 5);

  return { primary, backgrounds, text, borders, all };
}

/**
 * Process typography data into normalized tokens
 * @param {Array} typography
 * @param {number} minFreq
 * @returns {Object}
 */
function processTypography(typography, minFreq) {
  const all = [];
  const headings = [];
  const body = [];

  // Deduplicate by key
  const typeMap = new Map();

  for (const item of typography) {
    const fontStack = parseFontFamily(item.fontFamily);
    const fontSize = normalizeSize(item.fontSize) || 16;
    const fontWeight = normalizeFontWeight(item.fontWeight);
    const lineHeight = normalizeLineHeight(item.lineHeight, fontSize);
    const letterSpacing = normalizeLetterSpacing(item.letterSpacing, fontSize);

    const key = `${fontStack.primary}|${fontSize}|${fontWeight}`;
    const existing = typeMap.get(key);

    if (existing) {
      existing.token.frequency += item.count;
    } else {
      const token = {
        fontFamily: fontStack,
        fontSize,
        fontWeight,
        lineHeight,
        letterSpacing,
        frequency: item.count,
      };
      typeMap.set(key, { token, isHeading: item.isHeading });
    }
  }

  // Collect and categorize
  for (const [, data] of typeMap) {
    if (data.token.frequency < minFreq) continue;

    all.push(data.token);

    if (data.isHeading) {
      headings.push(data.token);
    } else {
      body.push(data.token);
    }
  }

  // Sort by frequency
  const sortByFreq = (a, b) => b.frequency - a.frequency;
  all.sort(sortByFreq);
  headings.sort((a, b) => b.fontSize - a.fontSize); // Sort headings by size
  body.sort(sortByFreq);

  return { headings, body, all };
}

/**
 * Process spacing data into normalized tokens
 * @param {Array} spacing
 * @param {number} minFreq
 * @returns {Object}
 */
function processSpacing(spacing, minFreq) {
  const spacingMap = new Map();

  for (const item of spacing) {
    const value = normalizeSize(item.value);
    if (value === null || value === 0) continue;

    const existing = spacingMap.get(value);
    if (existing) {
      existing.count += item.count;
      existing.contexts.add(item.context);
    } else {
      spacingMap.set(value, {
        count: item.count,
        contexts: new Set([item.context]),
      });
    }
  }

  const tokens = [];
  const scale = [];

  for (const [value, data] of spacingMap) {
    if (data.count < minFreq) continue;

    tokens.push({
      value,
      frequency: data.count,
      contexts: Array.from(data.contexts),
    });

    if (!scale.includes(value)) {
      scale.push(value);
    }
  }

  tokens.sort((a, b) => b.frequency - a.frequency);
  scale.sort((a, b) => a - b);

  return { scale, tokens };
}

/**
 * Process border-radius data into normalized tokens
 * @param {Array} borderRadius
 * @param {number} minFreq
 * @returns {Object}
 */
function processBorderRadius(borderRadius, minFreq) {
  const radiusMap = new Map();

  for (const item of borderRadius) {
    const value = normalizeBorderRadius(item.value);
    if (value === 0) continue;

    radiusMap.set(value, (radiusMap.get(value) || 0) + item.count);
  }

  const tokens = [];
  const scale = [];

  for (const [value, count] of radiusMap) {
    if (count < minFreq) continue;

    tokens.push({ value, frequency: count });

    if (!scale.includes(value)) {
      scale.push(value);
    }
  }

  tokens.sort((a, b) => b.frequency - a.frequency);
  scale.sort((a, b) => a - b);

  return { scale, tokens };
}

/**
 * Process shadow data into normalized tokens
 * @param {Array} shadows
 * @param {number} minFreq
 * @returns {Array}
 */
function processShadows(shadows, minFreq) {
  const shadowMap = new Map();

  for (const item of shadows) {
    const layers = parseBoxShadow(item.value);
    if (layers.length === 0) continue;

    // Create normalized key for deduplication
    const key = layers
      .map(l => `${l.x},${l.y},${l.blur},${l.spread},${l.color},${l.inset}`)
      .join('|');

    const existing = shadowMap.get(key);
    if (existing) {
      existing.count += item.count;
    } else {
      shadowMap.set(key, {
        raw: item.value,
        layers,
        count: item.count,
      });
    }
  }

  const tokens = [];

  for (const [, data] of shadowMap) {
    if (data.count < minFreq) continue;

    tokens.push({
      raw: data.raw,
      layers: data.layers,
      frequency: data.count,
    });
  }

  tokens.sort((a, b) => b.frequency - a.frequency);

  return tokens;
}
