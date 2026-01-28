/**
 * Box-shadow parser
 * Extracts structured shadow components from CSS box-shadow
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens
 */

import { normalizeColor } from './color.js';
import { normalizePixels } from './numeric.js';

/**
 * Parse a CSS box-shadow value into structured layers
 * Handles multiple shadows (comma-separated)
 * @param {string} boxShadow
 * @returns {Array<{ x: number, y: number, blur: number, spread: number, color: string, inset: boolean }>}
 */
export function parseBoxShadow(boxShadow) {
  if (!boxShadow || boxShadow === 'none') {
    return [];
  }

  // Split by comma, but respect parentheses for rgba()
  const shadowStrings = splitShadows(boxShadow);

  return shadowStrings
    .map(parseSingleShadow)
    .filter(s => s !== null);
}

/**
 * Split multiple shadows respecting rgba() parentheses
 * @param {string} input
 * @returns {string[]}
 */
function splitShadows(input) {
  const shadows = [];
  let current = '';
  let parenDepth = 0;

  for (const char of input) {
    if (char === '(') parenDepth++;
    if (char === ')') parenDepth--;

    if (char === ',' && parenDepth === 0) {
      const trimmed = current.trim();
      if (trimmed) shadows.push(trimmed);
      current = '';
    } else {
      current += char;
    }
  }

  const trimmed = current.trim();
  if (trimmed) shadows.push(trimmed);

  return shadows;
}

/**
 * Parse a single shadow definition
 * @param {string} shadow
 * @returns {{ x: number, y: number, blur: number, spread: number, color: string, inset: boolean } | null}
 */
function parseSingleShadow(shadow) {
  const trimmed = shadow.trim().toLowerCase();

  // Check for inset
  const inset = trimmed.includes('inset');
  const withoutInset = trimmed.replace(/\binset\b/g, '').trim();

  // Extract color (can be at start or end)
  const { color, remainder } = extractColor(withoutInset);

  // Parse numeric values (x, y, blur, spread)
  const values = parseNumericValues(remainder);

  if (values.length < 2) {
    return null; // Need at least x and y
  }

  return {
    x: normalizePixels(values[0]),
    y: normalizePixels(values[1]),
    blur: normalizePixels(values[2] || 0),
    spread: normalizePixels(values[3] || 0),
    color: color || '#000000',
    inset,
  };
}

/**
 * Extract color from shadow string
 * @param {string} shadow
 * @returns {{ color: string | null, remainder: string }}
 */
function extractColor(shadow) {
  // Try to match rgba/rgb first
  const rgbaMatch = shadow.match(/rgba?\s*\([^)]+\)/i);
  if (rgbaMatch) {
    const normalized = normalizeColor(rgbaMatch[0]);
    return {
      color: normalized,
      remainder: shadow.replace(rgbaMatch[0], '').trim(),
    };
  }

  // Try to match hex color
  const hexMatch = shadow.match(/#[0-9a-f]{3,8}\b/i);
  if (hexMatch) {
    const normalized = normalizeColor(hexMatch[0]);
    return {
      color: normalized,
      remainder: shadow.replace(hexMatch[0], '').trim(),
    };
  }

  // Try to match named color at start or end
  const words = shadow.split(/\s+/);
  const colorKeywords = ['black', 'white', 'red', 'blue', 'green', 'gray', 'grey', 'transparent'];

  for (const word of words) {
    if (colorKeywords.includes(word)) {
      const normalized = normalizeColor(word);
      return {
        color: normalized,
        remainder: shadow.replace(new RegExp(`\\b${word}\\b`, 'i'), '').trim(),
      };
    }
  }

  return { color: null, remainder: shadow };
}

/**
 * Parse numeric values from remaining shadow string
 * @param {string} input
 * @returns {number[]}
 */
function parseNumericValues(input) {
  const values = [];
  const regex = /(-?[\d.]+)(px|em|rem)?/g;
  let match;

  while ((match = regex.exec(input)) !== null) {
    values.push(parseFloat(match[1]));
  }

  return values;
}

/**
 * Serialize parsed shadow back to CSS string
 * @param {{ x: number, y: number, blur: number, spread: number, color: string, inset: boolean }} shadow
 * @returns {string}
 */
export function serializeShadow(shadow) {
  const parts = [];

  if (shadow.inset) {
    parts.push('inset');
  }

  parts.push(`${shadow.x}px`);
  parts.push(`${shadow.y}px`);

  if (shadow.blur !== 0 || shadow.spread !== 0) {
    parts.push(`${shadow.blur}px`);
  }

  if (shadow.spread !== 0) {
    parts.push(`${shadow.spread}px`);
  }

  parts.push(shadow.color);

  return parts.join(' ');
}

/**
 * Create a unique key for shadow deduplication
 * @param {Array<{ x: number, y: number, blur: number, spread: number, color: string, inset: boolean }>} shadows
 * @returns {string}
 */
export function getShadowKey(shadows) {
  return shadows
    .map(s => `${s.inset ? 'i' : ''}${s.x},${s.y},${s.blur},${s.spread},${s.color}`)
    .join('|');
}
