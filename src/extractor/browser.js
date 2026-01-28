import { chromium } from 'playwright';
import { getRandomUserAgent, parseViewport } from '../utils/ua.js';

/**
 * Create a stealth-configured browser context
 *
 * Stealth techniques applied:
 * - Random user agent from real browser pool
 * - Realistic viewport dimensions
 * - WebDriver property masked (bypasses navigator.webdriver checks)
 * - Plugins array spoofed (mimics real Chrome)
 * - Languages array set (consistent with locale)
 * - Chrome runtime object present (bypasses window.chrome checks)
 * - Permissions API overridden (bypasses permission-based detection)
 * - Canvas fingerprint randomization (defeats canvas fingerprinting)
 * - WebGL vendor/renderer spoofed (defeats WebGL fingerprinting)
 * - Hardware concurrency consistent (defeats CPU fingerprinting)
 * - Console.debug preserved (some detectors check this)
 */
export async function createStealthBrowser(options = {}) {
  const viewport = options.viewport
    ? parseViewport(options.viewport)
    : { width: 1920, height: 1080 };

  const userAgent = getRandomUserAgent();

  const browser = await chromium.launch({
    headless: true,
    args: [
      // Disable automation detection features
      '--disable-blink-features=AutomationControlled',
      '--disable-features=IsolateOrigins,site-per-process',
      // Performance/stability
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--disable-dev-shm-usage',
      '--disable-accelerated-2d-canvas',
      '--disable-gpu',
      // Additional stealth args
      '--disable-background-networking',
      '--disable-default-apps',
      '--disable-extensions',
      '--disable-sync',
      '--disable-translate',
      '--metrics-recording-only',
      '--no-first-run',
      // Window size consistency
      `--window-size=${viewport.width},${viewport.height}`,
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
    javaScriptEnabled: true,
    // Extra headers to appear more legitimate
    extraHTTPHeaders: {
      'Accept-Language': 'en-US,en;q=0.9',
      'Accept-Encoding': 'gzip, deflate, br',
      'Sec-Fetch-Dest': 'document',
      'Sec-Fetch-Mode': 'navigate',
      'Sec-Fetch-Site': 'none',
      'Sec-Fetch-User': '?1',
      'Upgrade-Insecure-Requests': '1',
    }
  });

  // Apply comprehensive stealth scripts
  await context.addInitScript(() => {
    // ========================================
    // 1. Navigator property masking
    // ========================================

    // Mask webdriver property (primary detection method)
    Object.defineProperty(navigator, 'webdriver', {
      get: () => undefined,
      configurable: true
    });

    // Mask automation-related properties with realistic plugin list
    Object.defineProperty(navigator, 'plugins', {
      get: () => {
        const plugins = [
          { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
          { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai', description: '' },
          { name: 'Native Client', filename: 'internal-nacl-plugin', description: '' }
        ];
        plugins.item = (i) => plugins[i];
        plugins.namedItem = (name) => plugins.find(p => p.name === name);
        plugins.refresh = () => {};
        return plugins;
      },
      configurable: true
    });

    // Spoof languages consistently with Accept-Language header
    Object.defineProperty(navigator, 'languages', {
      get: () => ['en-US', 'en'],
      configurable: true
    });

    // Hardware concurrency (consistent value)
    Object.defineProperty(navigator, 'hardwareConcurrency', {
      get: () => 8,
      configurable: true
    });

    // Device memory (realistic value)
    Object.defineProperty(navigator, 'deviceMemory', {
      get: () => 8,
      configurable: true
    });

    // ========================================
    // 2. Chrome object spoofing
    // ========================================

    // Full chrome object (detectors check for this)
    window.chrome = {
      app: {
        isInstalled: false,
        InstallState: { DISABLED: 'disabled', INSTALLED: 'installed', NOT_INSTALLED: 'not_installed' },
        RunningState: { CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run', RUNNING: 'running' }
      },
      runtime: {
        OnInstalledReason: { CHROME_UPDATE: 'chrome_update', INSTALL: 'install', SHARED_MODULE_UPDATE: 'shared_module_update', UPDATE: 'update' },
        OnRestartRequiredReason: { APP_UPDATE: 'app_update', OS_UPDATE: 'os_update', PERIODIC: 'periodic' },
        PlatformArch: { ARM: 'arm', ARM64: 'arm64', MIPS: 'mips', MIPS64: 'mips64', X86_32: 'x86-32', X86_64: 'x86-64' },
        PlatformNaclArch: { ARM: 'arm', MIPS: 'mips', MIPS64: 'mips64', X86_32: 'x86-32', X86_64: 'x86-64' },
        PlatformOs: { ANDROID: 'android', CROS: 'cros', LINUX: 'linux', MAC: 'mac', OPENBSD: 'openbsd', WIN: 'win' },
        RequestUpdateCheckStatus: { NO_UPDATE: 'no_update', THROTTLED: 'throttled', UPDATE_AVAILABLE: 'update_available' }
      },
      loadTimes: function() {
        return {
          commitLoadTime: Date.now() / 1000 - Math.random() * 2,
          connectionInfo: 'http/1.1',
          finishDocumentLoadTime: Date.now() / 1000 - Math.random(),
          finishLoadTime: Date.now() / 1000 - Math.random() * 0.5,
          firstPaintAfterLoadTime: 0,
          firstPaintTime: Date.now() / 1000 - Math.random() * 1.5,
          navigationType: 'Other',
          npnNegotiatedProtocol: 'unknown',
          requestTime: Date.now() / 1000 - Math.random() * 3,
          startLoadTime: Date.now() / 1000 - Math.random() * 2.5,
          wasAlternateProtocolAvailable: false,
          wasFetchedViaSpdy: false,
          wasNpnNegotiated: false
        };
      },
      csi: function() {
        return {
          onloadT: Date.now(),
          pageT: Date.now() - performance.timing.navigationStart,
          startE: performance.timing.navigationStart,
          tran: 15
        };
      }
    };

    // ========================================
    // 3. Permissions API override
    // ========================================

    const originalQuery = window.navigator.permissions.query;
    window.navigator.permissions.query = (parameters) => {
      if (parameters.name === 'notifications') {
        return Promise.resolve({ state: Notification.permission, onchange: null });
      }
      return originalQuery.call(navigator.permissions, parameters);
    };

    // ========================================
    // 4. Canvas fingerprint defense
    // ========================================

    const originalToDataURL = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function(type) {
      if (type === 'image/png' && this.width > 16 && this.height > 16) {
        // Add subtle noise to canvas output
        const ctx = this.getContext('2d');
        if (ctx) {
          const imageData = ctx.getImageData(0, 0, this.width, this.height);
          for (let i = 0; i < imageData.data.length; i += 4) {
            // Very subtle noise (imperceptible but changes hash)
            imageData.data[i] = Math.max(0, Math.min(255, imageData.data[i] + (Math.random() > 0.5 ? 1 : -1)));
          }
          ctx.putImageData(imageData, 0, 0);
        }
      }
      return originalToDataURL.apply(this, arguments);
    };

    // ========================================
    // 5. WebGL fingerprint defense
    // ========================================

    const getParameterProto = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function(parameter) {
      // UNMASKED_VENDOR_WEBGL
      if (parameter === 37445) {
        return 'Google Inc. (NVIDIA)';
      }
      // UNMASKED_RENDERER_WEBGL
      if (parameter === 37446) {
        return 'ANGLE (NVIDIA, NVIDIA GeForce GTX 1080 Direct3D11 vs_5_0 ps_5_0, D3D11)';
      }
      return getParameterProto.call(this, parameter);
    };

    // ========================================
    // 6. Console preservation
    // ========================================

    // Some detectors check if console.debug exists and works
    if (!console.debug) {
      console.debug = console.log;
    }

    // ========================================
    // 7. Screen dimensions consistency
    // ========================================

    // Make screen dimensions match viewport
    Object.defineProperty(screen, 'availWidth', { get: () => window.innerWidth + 10, configurable: true });
    Object.defineProperty(screen, 'availHeight', { get: () => window.innerHeight + 90, configurable: true });
    Object.defineProperty(screen, 'width', { get: () => window.innerWidth + 10, configurable: true });
    Object.defineProperty(screen, 'height', { get: () => window.innerHeight + 150, configurable: true });
    Object.defineProperty(screen, 'colorDepth', { get: () => 24, configurable: true });
    Object.defineProperty(screen, 'pixelDepth', { get: () => 24, configurable: true });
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
 *
 * Checks for signatures from:
 * - Cloudflare (ray ID, challenge pages)
 * - Akamai (access denied patterns)
 * - PerimeterX (px-captcha, perimeterx)
 * - DataDome (datadome cookie/script)
 * - Imperva/Incapsula
 * - reCAPTCHA and hCaptcha
 * - Generic JavaScript challenges
 */
async function detectBotBlock(page) {
  const blockIndicators = await page.evaluate(() => {
    const html = document.documentElement.innerHTML.toLowerCase();
    const title = document.title.toLowerCase();
    const url = window.location.href.toLowerCase();
    const bodyText = document.body?.innerText?.trim() || '';
    const bodyLength = bodyText.length;

    // Strong indicators - these alone indicate blocking
    const strongPatterns = [
      'ray id',                          // Cloudflare signature
      'cf-browser-verification',         // Cloudflare challenge
      'challenge-running',               // Cloudflare challenge
      'checking your browser',           // Cloudflare/generic
      'perimeterx',                       // PerimeterX
      'px-captcha',                       // PerimeterX
      'datadome',                         // DataDome
      'incapsula',                        // Imperva
      'verify you are human',             // CAPTCHA
      'bot detected',                     // Explicit bot detection
      'automated access',                 // Explicit bot detection
      'please complete the security check', // Challenge page
    ];

    // Weak indicators - only count if page has minimal content (< 1000 chars)
    const weakPatterns = [
      'access denied',
      'blocked',
      'captcha',
      'ddos protection',
      'please wait',
      'security check',
      'unusual traffic',
      'suspicious activity',
      'enable javascript and cookies',
    ];

    // Check for CAPTCHA iframes
    const hasCaptchaIframe = !!document.querySelector(
      'iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="captcha"]'
    );

    // Check for CAPTCHA divs (but not just any element with "captcha" in class)
    const hasCaptchaDiv = !!document.querySelector(
      '.g-recaptcha, .h-captcha, #px-captcha, #captcha-container'
    );

    // Check for Cloudflare challenge
    const hasCloudflareChallenge = !!document.querySelector(
      '#challenge-form, #cf-challenge-running, .cf-browser-verification'
    );

    // Check for JavaScript challenge (page has minimal content with challenge script)
    const isJsChallenge = bodyLength < 500 &&
      (html.includes('javascript') && (html.includes('challenge') || html.includes('redirect')));

    // Check URL for block indicators
    const urlBlocked = url.includes('/blocked') || url.includes('/captcha') || url.includes('/challenge');

    // Strong pattern match
    const strongMatch = strongPatterns.some(p => html.includes(p) || title.includes(p));

    // Weak pattern match - only if page is suspiciously short
    const weakMatch = bodyLength < 1000 && weakPatterns.some(p => html.includes(p) || title.includes(p));

    return strongMatch || weakMatch || hasCaptchaIframe || hasCaptchaDiv || hasCloudflareChallenge || isJsChallenge || urlBlocked;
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
