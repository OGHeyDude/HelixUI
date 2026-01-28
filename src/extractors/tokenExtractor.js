/**
 * Token Extractor
 * Orchestrates browser automation + token processing
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens
 * Risk R1 mitigation: Stealth layer for bot detection evasion
 */

import { getAggregateStylesScript } from './browser/aggregateStyles.js';
import { processTokens } from './processor/tokenProcessor.js';

/**
 * Extract design tokens from an already-loaded page
 * @param {import('playwright').Page} page - Playwright page instance
 * @param {{ url: string, viewport: { width: number, height: number }, minFrequency?: number }} config
 * @returns {Promise<Object>} Normalized tokens schema
 */
export async function extractTokensFromPage(page, config) {
  // Wait for page to be fully ready
  await waitForPageReady(page);

  // Scroll to trigger lazy loading
  await triggerLazyLoad(page);

  // Extract raw style data from browser
  const script = getAggregateStylesScript();
  const rawData = await page.evaluate(script);

  // Process into normalized tokens
  const processorConfig = {
    url: config.url,
    viewport: config.viewport,
    minFrequency: config.minFrequency || 1,
  };

  return processTokens(rawData, processorConfig);
}

/**
 * Wait for page to be fully ready
 * @param {import('playwright').Page} page
 */
async function waitForPageReady(page) {
  // Wait for DOM content loaded
  await page.waitForLoadState('domcontentloaded');

  // Wait for network to settle
  try {
    await page.waitForLoadState('networkidle', { timeout: 5000 });
  } catch {
    // Timeout is okay - some pages never go idle
  }
}

/**
 * Scroll page to trigger lazy loading
 * @param {import('playwright').Page} page
 */
async function triggerLazyLoad(page) {
  await page.evaluate(async () => {
    const scrollStep = window.innerHeight;
    const totalHeight = document.body.scrollHeight;
    let currentPosition = 0;

    while (currentPosition < totalHeight) {
      window.scrollTo(0, currentPosition);
      await new Promise(resolve => setTimeout(resolve, 100));
      currentPosition += scrollStep;
    }

    // Scroll back to top
    window.scrollTo(0, 0);
  });

  // Wait a bit after scrolling
  await page.waitForTimeout(500);
}

/**
 * Create empty tokens schema (for fallback)
 * @param {string} url
 * @param {{ width: number, height: number }} viewport
 * @returns {Object}
 */
export function createEmptyTokens(url, viewport) {
  return {
    meta: {
      url,
      extractedAt: new Date().toISOString(),
      viewport,
    },
    colors: {
      primary: [],
      backgrounds: [],
      text: [],
      borders: [],
      all: [],
    },
    typography: {
      headings: [],
      body: [],
      all: [],
    },
    spacing: {
      scale: [],
      tokens: [],
    },
    borderRadius: {
      scale: [],
      tokens: [],
    },
    shadows: [],
  };
}
