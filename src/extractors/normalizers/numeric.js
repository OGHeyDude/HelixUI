/**
 * Numeric normalization utilities
 * Rounds sub-pixel values to integers - NO FLOATS ALLOWED
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens - Deterministic Output
 * All numeric values MUST be integers (px, ms, weights)
 */

/**
 * Parse a numeric value with optional unit
 * @param {string | number} value
 * @returns {{ value: number, unit: string } | null}
 */
export function parseNumericValue(value) {
  if (typeof value === 'number') {
    return { value, unit: 'px' };
  }

  if (!value || typeof value !== 'string') return null;

  const trimmed = value.trim().toLowerCase();

  // Handle special values
  if (trimmed === 'auto' || trimmed === 'normal' || trimmed === 'none') {
    return null;
  }

  // Match number with optional unit
  const match = trimmed.match(/^(-?[\d.]+)(px|em|rem|%|vw|vh|pt|pc|cm|mm|in|ms|s)?$/i);
  if (!match) return null;

  const num = parseFloat(match[1]);
  const unit = match[2] || 'px';

  if (isNaN(num)) return null;

  return { value: num, unit };
}

/**
 * Normalize to integer pixels (rounds to nearest integer)
 * @param {string | number} value
 * @returns {number}
 */
export function normalizePixels(value) {
  if (typeof value === 'number') {
    return Math.round(value);
  }

  const parsed = parseNumericValue(value);
  if (!parsed) return 0;

  // Convert common units to pixels (approximate)
  let px = parsed.value;

  switch (parsed.unit) {
    case 'em':
    case 'rem':
      px = parsed.value * 16; // Assume 16px base
      break;
    case 'pt':
      px = parsed.value * (96 / 72);
      break;
    case 'pc':
      px = parsed.value * 16;
      break;
    case 'cm':
      px = parsed.value * (96 / 2.54);
      break;
    case 'mm':
      px = parsed.value * (96 / 25.4);
      break;
    case 'in':
      px = parsed.value * 96;
      break;
    default:
      px = parsed.value;
  }

  return Math.round(px);
}

/**
 * Normalize to integer milliseconds
 * @param {string | number} value
 * @returns {number}
 */
export function normalizeTime(value) {
  if (typeof value === 'number') {
    return Math.round(value);
  }

  const parsed = parseNumericValue(value);
  if (!parsed) return 0;

  let ms = parsed.value;

  if (parsed.unit === 's') {
    ms = parsed.value * 1000;
  }

  return Math.round(ms);
}

/**
 * Normalize size values (font-size, width, height)
 * Returns integer pixels
 * @param {string | number} value
 * @returns {number | null}
 */
export function normalizeSize(value) {
  if (value === null || value === undefined) return null;
  if (value === 'auto' || value === 'normal') return null;

  const px = normalizePixels(value);
  return px === 0 ? null : px;
}

/**
 * Normalize duration (transition, animation)
 * Returns integer milliseconds
 * @param {string | number} value
 * @returns {number}
 */
export function normalizeDuration(value) {
  return normalizeTime(value);
}

/**
 * Normalize font-weight to standard integer values
 * @param {string | number} weight
 * @returns {number}
 */
export function normalizeFontWeight(weight) {
  if (typeof weight === 'number') {
    return Math.round(weight / 100) * 100;
  }

  if (!weight || typeof weight !== 'string') return 400;

  const trimmed = weight.trim().toLowerCase();

  // Named weights
  const namedWeights = {
    thin: 100,
    hairline: 100,
    extralight: 200,
    'extra-light': 200,
    ultralight: 200,
    'ultra-light': 200,
    light: 300,
    normal: 400,
    regular: 400,
    book: 400,
    medium: 500,
    semibold: 600,
    'semi-bold': 600,
    demibold: 600,
    'demi-bold': 600,
    bold: 700,
    extrabold: 800,
    'extra-bold': 800,
    ultrabold: 800,
    'ultra-bold': 800,
    black: 900,
    heavy: 900,
  };

  if (namedWeights[trimmed]) {
    return namedWeights[trimmed];
  }

  // Numeric string
  const num = parseInt(trimmed, 10);
  if (!isNaN(num)) {
    return Math.round(num / 100) * 100;
  }

  return 400;
}

/**
 * Normalize line-height to integer pixels
 * @param {string | number} lineHeight
 * @param {number} fontSize - Font size in pixels for relative calculations
 * @returns {number}
 */
export function normalizeLineHeight(lineHeight, fontSize) {
  if (typeof lineHeight === 'number') {
    // Unitless values are multipliers
    if (lineHeight <= 3) {
      return Math.round(lineHeight * fontSize);
    }
    return Math.round(lineHeight);
  }

  if (!lineHeight || typeof lineHeight !== 'string') {
    return Math.round(fontSize * 1.2);
  }

  const trimmed = lineHeight.trim().toLowerCase();

  if (trimmed === 'normal') {
    return Math.round(fontSize * 1.2);
  }

  // Percentage
  if (trimmed.endsWith('%')) {
    const percent = parseFloat(trimmed) / 100;
    return Math.round(percent * fontSize);
  }

  // Unitless multiplier
  const num = parseFloat(trimmed);
  if (!isNaN(num) && !trimmed.endsWith('px') && !trimmed.endsWith('em') && !trimmed.endsWith('rem')) {
    if (num <= 3) {
      return Math.round(num * fontSize);
    }
    return Math.round(num);
  }

  // With unit
  return normalizePixels(trimmed);
}

/**
 * Normalize letter-spacing to integer pixels
 * @param {string | number} letterSpacing
 * @param {number} fontSize - Font size in pixels for em calculations
 * @returns {number}
 */
export function normalizeLetterSpacing(letterSpacing, fontSize) {
  if (!letterSpacing) return 0;

  if (typeof letterSpacing === 'number') {
    return Math.round(letterSpacing);
  }

  const trimmed = letterSpacing.trim().toLowerCase();

  if (trimmed === 'normal') {
    return 0;
  }

  const parsed = parseNumericValue(trimmed);
  if (!parsed) return 0;

  if (parsed.unit === 'em') {
    return Math.round(parsed.value * fontSize);
  }

  return normalizePixels(trimmed);
}

/**
 * Normalize border-radius to integer pixels
 * Handles shorthand like "4px 8px" by taking first value
 * @param {string | number} radius
 * @returns {number}
 */
export function normalizeBorderRadius(radius) {
  if (typeof radius === 'number') {
    return Math.round(radius);
  }

  if (!radius || typeof radius !== 'string') return 0;

  const trimmed = radius.trim();

  // Handle shorthand - take first value
  const firstValue = trimmed.split(/\s+/)[0];

  return normalizePixels(firstValue);
}
