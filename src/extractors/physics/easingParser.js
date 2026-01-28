/**
 * Easing parser
 * Converts CSS timing functions to cubic-bezier arrays [n,n,n,n]
 *
 * NORTHSTAR: Goal 1 - Deterministic Output
 * Easing curves as 4-value arrays
 */

/**
 * Common easing keywords mapped to cubic-bezier values
 */
const EASING_KEYWORDS = {
  'linear': [0, 0, 1, 1],
  'ease': [0.25, 0.1, 0.25, 1],
  'ease-in': [0.42, 0, 1, 1],
  'ease-out': [0, 0, 0.58, 1],
  'ease-in-out': [0.42, 0, 0.58, 1],
};

/**
 * Parse CSS timing function to cubic-bezier array
 * @param {string} easing - CSS timing function
 * @returns {number[]} - [x1, y1, x2, y2] cubic-bezier values
 */
export function parseEasing(easing) {
  if (!easing || typeof easing !== 'string') {
    return EASING_KEYWORDS['ease'];
  }

  const trimmed = easing.trim().toLowerCase();

  // Check keywords
  if (EASING_KEYWORDS[trimmed]) {
    return EASING_KEYWORDS[trimmed];
  }

  // Parse cubic-bezier(x1, y1, x2, y2)
  const cubicMatch = trimmed.match(/cubic-bezier\s*\(\s*([^)]+)\s*\)/);
  if (cubicMatch) {
    const values = cubicMatch[1].split(',').map(v => parseFloat(v.trim()));
    if (values.length === 4 && values.every(v => !isNaN(v))) {
      // Round to 3 decimal places for consistency
      return values.map(v => Math.round(v * 1000) / 1000);
    }
  }

  // Parse steps() - convert to linear approximation
  const stepsMatch = trimmed.match(/steps\s*\(\s*(\d+)/);
  if (stepsMatch) {
    // Steps don't map cleanly to bezier, return linear
    return EASING_KEYWORDS['linear'];
  }

  // Default to ease
  return EASING_KEYWORDS['ease'];
}

/**
 * Serialize cubic-bezier array back to CSS
 * @param {number[]} bezier - [x1, y1, x2, y2]
 * @returns {string}
 */
export function serializeEasing(bezier) {
  if (!Array.isArray(bezier) || bezier.length !== 4) {
    return 'ease';
  }

  // Check if it matches a keyword
  for (const [keyword, values] of Object.entries(EASING_KEYWORDS)) {
    if (
      bezier[0] === values[0] &&
      bezier[1] === values[1] &&
      bezier[2] === values[2] &&
      bezier[3] === values[3]
    ) {
      return keyword;
    }
  }

  return `cubic-bezier(${bezier.join(', ')})`;
}

/**
 * Get easing category for classification
 * @param {number[]} bezier
 * @returns {'linear' | 'ease-in' | 'ease-out' | 'ease-in-out' | 'custom'}
 */
export function getEasingCategory(bezier) {
  if (!Array.isArray(bezier) || bezier.length !== 4) {
    return 'custom';
  }

  const [x1, y1, x2, y2] = bezier;

  // Linear check
  if (x1 === 0 && y1 === 0 && x2 === 1 && y2 === 1) {
    return 'linear';
  }

  // Ease-in: slow start (x1 > 0.2, y1 near 0)
  if (x1 >= 0.2 && y1 < 0.1 && y2 >= 0.9) {
    return 'ease-in';
  }

  // Ease-out: slow end (x2 < 0.8, y2 near 1)
  if (x2 <= 0.8 && y2 >= 0.9 && y1 < 0.1) {
    return 'ease-out';
  }

  // Ease-in-out: slow start and end
  if (x1 >= 0.2 && x2 <= 0.8) {
    return 'ease-in-out';
  }

  return 'custom';
}
