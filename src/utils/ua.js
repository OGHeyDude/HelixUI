// Real desktop user agents for rotation
// Updated periodically to match current browser versions

const USER_AGENTS = [
  // Chrome on Windows
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',

  // Chrome on macOS
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',

  // Firefox on Windows
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0',
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0',

  // Firefox on macOS
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:122.0) Gecko/20100101 Firefox/122.0',

  // Safari on macOS
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15',

  // Edge on Windows
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36 Edg/121.0.0.0'
];

// Realistic viewport sizes (accounting for taskbars/docks)
const VIEWPORTS = [
  { width: 1920, height: 1040 },  // 1080p with taskbar
  { width: 1920, height: 1080 },  // 1080p full
  { width: 1440, height: 820 },   // Common laptop
  { width: 1536, height: 824 },   // Windows scaled
  { width: 1680, height: 944 },   // Larger laptop
  { width: 2560, height: 1400 }   // 1440p
];

/**
 * Get a random user agent string
 */
export function getRandomUserAgent() {
  return USER_AGENTS[Math.floor(Math.random() * USER_AGENTS.length)];
}

/**
 * Get a random viewport size
 */
export function getRandomViewport() {
  return VIEWPORTS[Math.floor(Math.random() * VIEWPORTS.length)];
}

/**
 * Parse viewport string (e.g., "1920x1080") into object
 */
export function parseViewport(viewportStr) {
  const match = viewportStr.match(/^(\d+)x(\d+)$/);
  if (!match) {
    throw new Error(`Invalid viewport format: ${viewportStr}. Use WIDTHxHEIGHT (e.g., 1920x1080)`);
  }
  return {
    width: parseInt(match[1], 10),
    height: parseInt(match[2], 10)
  };
}
