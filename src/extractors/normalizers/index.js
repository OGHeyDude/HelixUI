/**
 * Normalizers barrel export
 * Clean import path for all normalization utilities
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens
 */

export {
  normalizeColor,
  hasTransparency,
  parseColor,
  rgbaToHex,
  rgbaToString,
} from './color.js';

export {
  parseNumericValue,
  normalizePixels,
  normalizeTime,
  normalizeSize,
  normalizeDuration,
  normalizeFontWeight,
  normalizeLineHeight,
  normalizeLetterSpacing,
  normalizeBorderRadius,
} from './numeric.js';

export {
  parseFontFamily,
  isSystemFontStack,
  getFontIdentifier,
} from './fontFamily.js';

export {
  parseBoxShadow,
  serializeShadow,
  getShadowKey,
} from './boxShadow.js';
