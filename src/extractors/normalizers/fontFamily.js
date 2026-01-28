/**
 * Font family parsing utilities
 * Extracts primary font, fallbacks, and category from CSS font-family
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens
 */

/**
 * System font stacks that should be recognized
 */
const SYSTEM_FONTS = [
  '-apple-system',
  'BlinkMacSystemFont',
  'system-ui',
  'Segoe UI',
  'Roboto',
  'Helvetica Neue',
  'Arial',
  'sans-serif',
  'Apple Color Emoji',
  'Segoe UI Emoji',
];

/**
 * Font category detection patterns
 */
const CATEGORY_PATTERNS = {
  monospace: [
    'mono',
    'consolas',
    'courier',
    'menlo',
    'monaco',
    'source code',
    'fira code',
    'jetbrains',
    'inconsolata',
    'hack',
  ],
  serif: [
    'serif',
    'georgia',
    'times',
    'palatino',
    'garamond',
    'baskerville',
    'cambria',
    'charter',
    'playfair',
    'merriweather',
    'lora',
    'crimson',
  ],
  'sans-serif': [
    'sans',
    'arial',
    'helvetica',
    'verdana',
    'tahoma',
    'roboto',
    'open sans',
    'lato',
    'inter',
    'poppins',
    'montserrat',
    'nunito',
    'raleway',
    'source sans',
    'work sans',
    'dm sans',
  ],
  cursive: ['cursive', 'script', 'brush', 'dancing', 'pacifico', 'satisfy'],
  fantasy: ['fantasy', 'papyrus', 'impact', 'comic'],
  'system-ui': ['system-ui', '-apple-system', 'BlinkMacSystemFont', 'segoe ui'],
};

/**
 * Parse a CSS font-family string into structured data
 * @param {string} fontFamily
 * @returns {{ primary: string, fallbacks: string[], category: string }}
 */
export function parseFontFamily(fontFamily) {
  if (!fontFamily || typeof fontFamily !== 'string') {
    return {
      primary: 'system-ui',
      fallbacks: ['sans-serif'],
      category: 'system-ui',
    };
  }

  const fonts = splitFontFamily(fontFamily);

  if (fonts.length === 0) {
    return {
      primary: 'system-ui',
      fallbacks: ['sans-serif'],
      category: 'system-ui',
    };
  }

  const primary = fonts[0];
  const fallbacks = fonts.slice(1);
  const category = detectCategory(primary, fallbacks);

  return {
    primary,
    fallbacks,
    category,
  };
}

/**
 * Split font-family string into individual font names
 * @param {string} fontFamily
 * @returns {string[]}
 */
function splitFontFamily(fontFamily) {
  const fonts = [];
  let current = '';
  let inQuotes = false;
  let quoteChar = '';

  for (const char of fontFamily) {
    if ((char === '"' || char === "'") && !inQuotes) {
      inQuotes = true;
      quoteChar = char;
    } else if (char === quoteChar && inQuotes) {
      inQuotes = false;
      quoteChar = '';
    } else if (char === ',' && !inQuotes) {
      const trimmed = current.trim();
      if (trimmed) fonts.push(trimmed);
      current = '';
    } else {
      current += char;
    }
  }

  const trimmed = current.trim();
  if (trimmed) fonts.push(trimmed);

  // Clean up quotes from font names
  return fonts.map(f => f.replace(/^["']|["']$/g, ''));
}

/**
 * Detect font category from primary font and fallbacks
 * @param {string} primary
 * @param {string[]} fallbacks
 * @returns {string}
 */
function detectCategory(primary, fallbacks) {
  const allFonts = [primary, ...fallbacks];
  const searchString = allFonts.join(' ').toLowerCase();

  // Check system-ui first
  if (CATEGORY_PATTERNS['system-ui'].some(p => searchString.includes(p.toLowerCase()))) {
    return 'system-ui';
  }

  // Check monospace
  if (CATEGORY_PATTERNS.monospace.some(p => searchString.includes(p.toLowerCase()))) {
    return 'monospace';
  }

  // Check serif (before sans-serif to avoid false matches)
  const hasSerif = CATEGORY_PATTERNS.serif.some(p => searchString.includes(p.toLowerCase()));
  const hasSansSerif = CATEGORY_PATTERNS['sans-serif'].some(p =>
    searchString.includes(p.toLowerCase())
  );

  // If explicitly sans-serif, return that
  if (hasSansSerif && !hasSerif) {
    return 'sans-serif';
  }

  // If serif but not sans
  if (hasSerif && !searchString.includes('sans')) {
    return 'serif';
  }

  // Check other categories
  if (CATEGORY_PATTERNS.cursive.some(p => searchString.includes(p.toLowerCase()))) {
    return 'cursive';
  }

  if (CATEGORY_PATTERNS.fantasy.some(p => searchString.includes(p.toLowerCase()))) {
    return 'fantasy';
  }

  // Default based on fallbacks
  if (fallbacks.includes('serif')) return 'serif';
  if (fallbacks.includes('sans-serif')) return 'sans-serif';
  if (fallbacks.includes('monospace')) return 'monospace';

  return 'unknown';
}

/**
 * Check if font stack is a system font stack
 * @param {string[]} fonts
 * @returns {boolean}
 */
export function isSystemFontStack(fonts) {
  const systemCount = fonts.filter(f =>
    SYSTEM_FONTS.some(sf => f.toLowerCase().includes(sf.toLowerCase()))
  ).length;

  return systemCount >= 2;
}

/**
 * Get a unique identifier for a font stack
 * @param {{ primary: string, fallbacks: string[], category: string }} fontStack
 * @returns {string}
 */
export function getFontIdentifier(fontStack) {
  return `${fontStack.primary}|${fontStack.category}`;
}
