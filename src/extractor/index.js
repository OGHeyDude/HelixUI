import { createStealthBrowser, navigateWithStealth, humanMouseMove, jitter } from './browser.js';
import { createMeta, validateMeta } from './meta.js';
import { getDomainFromUrl, ensureOutputDir, writeJsonFile } from '../utils/output.js';
import { parseViewport } from '../utils/ua.js';

/**
 * Main extraction function
 *
 * Orchestrates the extraction pipeline:
 * 1. Launch stealth browser
 * 2. Navigate to URL
 * 3. Perform human-like mouse movement
 * 4. Extract design tokens (Phase 2+)
 * 5. Generate output files
 */
export async function extract(url, options = {}) {
  const startTime = Date.now();
  const warnings = [];

  // Normalize URL
  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    url = 'https://' + url;
  }

  const domain = getDomainFromUrl(url);
  const outputPath = await ensureOutputDir(options.output || './helix_output', domain);

  if (options.verbose) {
    console.log(`Extracting: ${url}`);
    console.log(`Output: ${outputPath}`);
    console.log(`Viewport: ${options.viewport || '1920x1080'}`);
  }

  // Create stealth browser
  const { browser, context, viewport, userAgent } = await createStealthBrowser({
    viewport: options.viewport
  });

  let blocked = false;
  let finalUrl = url;

  try {
    const page = await context.newPage();

    // Navigate with stealth
    const navResult = await navigateWithStealth(page, url, options);
    blocked = navResult.blocked;
    finalUrl = navResult.url;

    if (blocked) {
      warnings.push('Bot detection challenge detected');
    }

    // Perform human-like mouse movement to appear more natural
    if (!blocked) {
      await humanMouseMove(page);
      await new Promise(r => setTimeout(r, jitter(500)));
    }

    // TODO: Phase 2+ - Extract tokens, components, layout, etc.
    // For now, we just generate meta.json

    const endTime = Date.now();

    // Generate metadata
    const meta = createMeta({
      sourceUrl: url,
      finalUrl,
      viewport,
      userAgent,
      blocked,
      startTime,
      endTime,
      warnings
    });

    // Validate meta
    const validation = validateMeta(meta);
    if (!validation.valid) {
      throw new Error(`Meta validation failed: ${validation.errors.join(', ')}`);
    }

    // Write output files
    await writeJsonFile(outputPath, '00_meta.json', meta);

    if (options.verbose) {
      console.log(`Duration: ${endTime - startTime}ms`);
      console.log(`Blocked: ${blocked}`);
    }

    return {
      success: !blocked,
      blocked,
      outputPath,
      warnings,
      meta
    };
  } finally {
    await browser.close();
  }
}
