/**
 * Color normalization utilities
 * Converts CSS colors (hex, rgb, hsl, named) to normalized hex/rgba
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens - Deterministic Output
 */

/**
 * Named colors map (CSS Level 4)
 */
const NAMED_COLORS = {
  black: '#000000',
  white: '#ffffff',
  red: '#ff0000',
  green: '#008000',
  blue: '#0000ff',
  yellow: '#ffff00',
  cyan: '#00ffff',
  magenta: '#ff00ff',
  gray: '#808080',
  grey: '#808080',
  silver: '#c0c0c0',
  maroon: '#800000',
  olive: '#808000',
  lime: '#00ff00',
  aqua: '#00ffff',
  teal: '#008080',
  navy: '#000080',
  fuchsia: '#ff00ff',
  purple: '#800080',
  orange: '#ffa500',
  pink: '#ffc0cb',
  brown: '#a52a2a',
  transparent: 'transparent',
};

/**
 * Parse a CSS color string into RGBA components
 * @param {string} color - CSS color value
 * @returns {{ r: number, g: number, b: number, a: number } | null}
 */
export function parseColor(color) {
  if (!color || typeof color !== 'string') return null;

  const trimmed = color.trim().toLowerCase();

  // Handle transparent
  if (trimmed === 'transparent' || trimmed === 'rgba(0, 0, 0, 0)') {
    return null;
  }

  // Handle named colors
  if (NAMED_COLORS[trimmed]) {
    if (trimmed === 'transparent') return null;
    return parseColor(NAMED_COLORS[trimmed]);
  }

  // Handle hex colors
  if (trimmed.startsWith('#')) {
    return parseHex(trimmed);
  }

  // Handle rgb/rgba
  if (trimmed.startsWith('rgb')) {
    return parseRgba(trimmed);
  }

  // Handle hsl/hsla
  if (trimmed.startsWith('hsl')) {
    return parseHsla(trimmed);
  }

  return null;
}

/**
 * Parse hex color to RGBA
 * @param {string} hex
 * @returns {{ r: number, g: number, b: number, a: number } | null}
 */
function parseHex(hex) {
  const cleaned = hex.replace('#', '');
  let r, g, b, a = 255;

  if (cleaned.length === 3) {
    r = parseInt(cleaned[0] + cleaned[0], 16);
    g = parseInt(cleaned[1] + cleaned[1], 16);
    b = parseInt(cleaned[2] + cleaned[2], 16);
  } else if (cleaned.length === 4) {
    r = parseInt(cleaned[0] + cleaned[0], 16);
    g = parseInt(cleaned[1] + cleaned[1], 16);
    b = parseInt(cleaned[2] + cleaned[2], 16);
    a = parseInt(cleaned[3] + cleaned[3], 16);
  } else if (cleaned.length === 6) {
    r = parseInt(cleaned.slice(0, 2), 16);
    g = parseInt(cleaned.slice(2, 4), 16);
    b = parseInt(cleaned.slice(4, 6), 16);
  } else if (cleaned.length === 8) {
    r = parseInt(cleaned.slice(0, 2), 16);
    g = parseInt(cleaned.slice(2, 4), 16);
    b = parseInt(cleaned.slice(4, 6), 16);
    a = parseInt(cleaned.slice(6, 8), 16);
  } else {
    return null;
  }

  if (isNaN(r) || isNaN(g) || isNaN(b) || isNaN(a)) return null;

  return { r, g, b, a };
}

/**
 * Parse rgb/rgba string to RGBA
 * @param {string} rgba
 * @returns {{ r: number, g: number, b: number, a: number } | null}
 */
function parseRgba(rgba) {
  // Modern syntax: rgb(255 128 64 / 0.5) or legacy: rgba(255, 128, 64, 0.5)
  const match = rgba.match(/rgba?\s*\(\s*([^)]+)\s*\)/i);
  if (!match) return null;

  const content = match[1];

  // Try modern syntax with /
  if (content.includes('/')) {
    const [colorPart, alphaPart] = content.split('/');
    const values = colorPart.trim().split(/\s+/).map(parseFloat);
    const alpha = parseFloat(alphaPart.trim());

    if (values.length >= 3) {
      return {
        r: Math.round(values[0]),
        g: Math.round(values[1]),
        b: Math.round(values[2]),
        a: Math.round(alpha * 255),
      };
    }
  }

  // Legacy syntax with commas
  const values = content.split(',').map(v => v.trim());

  if (values.length >= 3) {
    const r = parseFloat(values[0]);
    const g = parseFloat(values[1]);
    const b = parseFloat(values[2]);
    const a = values.length >= 4 ? parseFloat(values[3]) : 1;

    return {
      r: Math.round(r),
      g: Math.round(g),
      b: Math.round(b),
      a: Math.round(a * 255),
    };
  }

  return null;
}

/**
 * Parse hsl/hsla string to RGBA
 * @param {string} hsla
 * @returns {{ r: number, g: number, b: number, a: number } | null}
 */
function parseHsla(hsla) {
  const match = hsla.match(/hsla?\s*\(\s*([^)]+)\s*\)/i);
  if (!match) return null;

  const content = match[1];
  let h, s, l, a = 1;

  // Modern syntax with /
  if (content.includes('/')) {
    const [colorPart, alphaPart] = content.split('/');
    const values = colorPart.trim().split(/\s+/);
    h = parseFloat(values[0]);
    s = parseFloat(values[1]) / 100;
    l = parseFloat(values[2]) / 100;
    a = parseFloat(alphaPart.trim());
  } else {
    // Legacy syntax
    const values = content.split(',').map(v => v.trim());
    h = parseFloat(values[0]);
    s = parseFloat(values[1]) / 100;
    l = parseFloat(values[2]) / 100;
    if (values.length >= 4) a = parseFloat(values[3]);
  }

  // HSL to RGB conversion
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = l - c / 2;

  let r, g, b;

  if (h < 60) { r = c; g = x; b = 0; }
  else if (h < 120) { r = x; g = c; b = 0; }
  else if (h < 180) { r = 0; g = c; b = x; }
  else if (h < 240) { r = 0; g = x; b = c; }
  else if (h < 300) { r = x; g = 0; b = c; }
  else { r = c; g = 0; b = x; }

  return {
    r: Math.round((r + m) * 255),
    g: Math.round((g + m) * 255),
    b: Math.round((b + m) * 255),
    a: Math.round(a * 255),
  };
}

/**
 * Convert RGBA to hex string
 * @param {{ r: number, g: number, b: number, a: number }} rgba
 * @returns {string}
 */
export function rgbaToHex(rgba) {
  const r = rgba.r.toString(16).padStart(2, '0');
  const g = rgba.g.toString(16).padStart(2, '0');
  const b = rgba.b.toString(16).padStart(2, '0');

  if (rgba.a < 255) {
    const a = rgba.a.toString(16).padStart(2, '0');
    return `#${r}${g}${b}${a}`;
  }

  return `#${r}${g}${b}`;
}

/**
 * Convert RGBA to rgba() string
 * @param {{ r: number, g: number, b: number, a: number }} rgba
 * @returns {string}
 */
export function rgbaToString(rgba) {
  const alpha = Math.round((rgba.a / 255) * 100) / 100;
  if (alpha < 1) {
    return `rgba(${rgba.r}, ${rgba.g}, ${rgba.b}, ${alpha})`;
  }
  return `rgb(${rgba.r}, ${rgba.g}, ${rgba.b})`;
}

/**
 * Normalize a CSS color to hex (or rgba for transparent colors)
 * @param {string} color
 * @returns {string | null}
 */
export function normalizeColor(color) {
  const parsed = parseColor(color);
  if (!parsed) return null;

  // Use rgba string for colors with transparency
  if (parsed.a < 255) {
    return rgbaToString(parsed);
  }

  // Use hex for opaque colors
  return rgbaToHex(parsed).toLowerCase();
}

/**
 * Check if a color has transparency
 * @param {string} color
 * @returns {boolean}
 */
export function hasTransparency(color) {
  const parsed = parseColor(color);
  return parsed !== null && parsed.a < 255;
}
