import { chromium } from 'playwright';
import { getRandomUserAgent, parseViewport } from '../utils/ua.js';

/**
 * Create a stealth-configured browser context
 *
 * Stealth techniques applied:
 * - Random user agent from real browser pool
 * - Realistic viewport dimensions
 * - WebDriver property masked
 * - Permissions and plugins spoofed
 */
export async function createStealthBrowser(options = {}) {
  const viewport = options.viewport
    ? parseViewport(options.viewport)
    : { width: 1920, height: 1080 };

  const userAgent = getRandomUserAgent();

  const browser = await chromium.launch({
    headless: true,
    args: [
      '--disable-blink-features=AutomationControlled',
      '--disable-features=IsolateOrigins,site-per-process',
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--disable-dev-shm-usage',
      '--disable-accelerated-2d-canvas',
      '--disable-gpu'
    ]
  });

  const context = await browser.newContext({
    viewport,
    userAgent,
    locale: 'en-US',
    timezoneId: 'America/New_York',
    permissions: ['geolocation'],
    geolocation: { latitude: 40.7128, longitude: -74.0060 },
    colorScheme: 'light',
    deviceScaleFactor: 1,
    hasTouch: false,
    isMobile: false,
    javaScriptEnabled: true
  });

  // Apply stealth scripts to mask automation
  await context.addInitScript(() => {
    // Mask webdriver property
    Object.defineProperty(navigator, 'webdriver', {
      get: () => undefined
    });

    // Mask automation-related properties
    Object.defineProperty(navigator, 'plugins', {
      get: () => [
        { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
        { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
        { name: 'Native Client', filename: 'internal-nacl-plugin' }
      ]
    });

    // Spoof languages
    Object.defineProperty(navigator, 'languages', {
      get: () => ['en-US', 'en']
    });

    // Mask chrome property
    window.chrome = {
      runtime: {},
      loadTimes: function() {},
      csi: function() {},
      app: {}
    };

    // Override permissions query
    const originalQuery = window.navigator.permissions.query;
    window.navigator.permissions.query = (parameters) => (
      parameters.name === 'notifications'
        ? Promise.resolve({ state: Notification.permission })
        : originalQuery(parameters)
    );
  });

  return { browser, context, viewport, userAgent };
}

/**
 * Navigate to URL with human-like behavior
 */
export async function navigateWithStealth(page, url, options = {}) {
  const { verbose = false } = options;

  // Add random delay before navigation (human-like)
  const delay = 200 + Math.random() * 300;
  await new Promise(r => setTimeout(r, delay));

  try {
    const response = await page.goto(url, {
      waitUntil: 'networkidle',
      timeout: 30000
    });

    if (!response) {
      const error = new Error(`Failed to load URL: ${url}`);
      error.code = 'UNREACHABLE';
      throw error;
    }

    // Check for common bot detection patterns
    const blocked = await detectBotBlock(page);

    if (verbose) {
      console.log(`Status: ${response.status()}`);
      console.log(`Blocked: ${blocked}`);
    }

    return {
      status: response.status(),
      blocked,
      url: page.url()
    };
  } catch (error) {
    if (error.message.includes('net::ERR_')) {
      const err = new Error(`Target unreachable: ${url}`);
      err.code = 'UNREACHABLE';
      throw err;
    }
    throw error;
  }
}

/**
 * Detect common bot blocking patterns
 */
async function detectBotBlock(page) {
  const blockIndicators = await page.evaluate(() => {
    const html = document.documentElement.innerHTML.toLowerCase();
    const title = document.title.toLowerCase();

    const patterns = [
      'access denied',
      'blocked',
      'captcha',
      'challenge-running',
      'checking your browser',
      'cloudflare',
      'ddos protection',
      'please wait',
      'ray id',
      'security check',
      'unusual traffic',
      'verify you are human'
    ];

    return patterns.some(p => html.includes(p) || title.includes(p));
  });

  return blockIndicators;
}

/**
 * Perform human-like mouse movement
 */
export async function humanMouseMove(page) {
  const { width, height } = page.viewportSize() || { width: 1920, height: 1080 };

  // Generate random control points for B-spline curve
  const startX = Math.random() * width * 0.3;
  const startY = Math.random() * height * 0.3;
  const endX = width * 0.5 + Math.random() * width * 0.3;
  const endY = height * 0.5 + Math.random() * height * 0.3;

  // Move in steps (simulating natural movement)
  const steps = 10 + Math.floor(Math.random() * 10);

  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    // Ease-in-out curve
    const ease = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;

    const x = startX + (endX - startX) * ease + (Math.random() - 0.5) * 5;
    const y = startY + (endY - startY) * ease + (Math.random() - 0.5) * 5;

    await page.mouse.move(x, y);
    await new Promise(r => setTimeout(r, 20 + Math.random() * 30));
  }
}

/**
 * Add random timing jitter
 */
export function jitter(baseMs = 300) {
  return baseMs + Math.random() * 500;
}
