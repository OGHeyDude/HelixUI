/**
 * E2E Test Suite - PHASE-006
 *
 * Tests extraction on 10 diverse sites and validates:
 * - All output files generated
 * - Schema validation passes
 * - Bot bypass rate >80%
 */

import { extract } from '../../src/extractor/index.js';
import { validateAllOutputs } from '../../src/utils/schemaValidator.js';
import { existsSync, readdirSync, readFileSync, rmSync } from 'fs';
import { join } from 'path';

// Test sites covering different archetypes
const TEST_SITES = [
  { url: 'example.com', type: 'simple', expectBlocked: false },
  { url: 'httpbin.org', type: 'api-docs', expectBlocked: false },
  { url: 'wikipedia.org', type: 'content', expectBlocked: false },
  { url: 'github.com', type: 'webapp', expectBlocked: false },
  { url: 'news.ycombinator.com', type: 'forum', expectBlocked: false },
  { url: 'stackoverflow.com', type: 'qa', expectBlocked: false },
  { url: 'dev.to', type: 'blog', expectBlocked: false },
  { url: 'npmjs.com', type: 'registry', expectBlocked: false },
  { url: 'mdn.mozilla.org', type: 'docs', expectBlocked: false },
  { url: 'rust-lang.org', type: 'landing', expectBlocked: false },
];

const OUTPUT_DIR = './test_output/e2e';
const EXPECTED_FILES = [
  '00_meta.json',
  '01_tokens.json',
  '02_physics.json',
  '03_components.json',
  '04_layout.json',
  '05_voice.json',
  '06_templates.json',
  '07_accessibility.json',
];

// Track results
const results = {
  total: 0,
  passed: 0,
  blocked: 0,
  failed: 0,
  schemaErrors: 0,
  sites: [],
};

/**
 * Run extraction test on a single site
 */
async function testSite(site) {
  console.log(`\n[TEST] ${site.url} (${site.type})`);
  results.total++;

  try {
    const startTime = Date.now();
    const result = await extract(site.url, {
      output: OUTPUT_DIR,
      verbose: false,
    });
    const duration = Date.now() - startTime;

    const siteResult = {
      url: site.url,
      type: site.type,
      duration,
      blocked: result.blocked,
      success: false,
      errors: [],
    };

    // Check blocked status
    if (result.blocked) {
      console.log(`  BLOCKED (${duration}ms)`);
      results.blocked++;
      siteResult.errors.push('Bot detection blocked');
    } else {
      // Verify output files exist
      const outputPath = result.outputPath;
      const files = existsSync(outputPath) ? readdirSync(outputPath) : [];
      const missingFiles = EXPECTED_FILES.filter(f => !files.includes(f));

      if (missingFiles.length > 0) {
        siteResult.errors.push(`Missing files: ${missingFiles.join(', ')}`);
      }

      // Validate schemas
      const validation = validateAllOutputs(result);
      if (!validation.valid) {
        siteResult.errors.push(...validation.errors);
        results.schemaErrors += validation.errors.length;
      }

      if (siteResult.errors.length === 0) {
        console.log(`  PASS (${duration}ms)`);
        results.passed++;
        siteResult.success = true;
      } else {
        console.log(`  FAIL (${duration}ms)`);
        siteResult.errors.forEach(e => console.log(`    - ${e}`));
        results.failed++;
      }
    }

    results.sites.push(siteResult);
    return siteResult;
  } catch (error) {
    console.log(`  ERROR: ${error.message}`);
    results.failed++;
    results.sites.push({
      url: site.url,
      type: site.type,
      success: false,
      errors: [error.message],
    });
    return null;
  }
}

/**
 * Run all tests
 */
async function runE2ETests() {
  console.log('═'.repeat(60));
  console.log('Helix E2E Test Suite');
  console.log('═'.repeat(60));
  console.log(`Testing ${TEST_SITES.length} diverse sites`);

  // Clean output directory
  if (existsSync(OUTPUT_DIR)) {
    rmSync(OUTPUT_DIR, { recursive: true });
  }

  const startTime = Date.now();

  // Run tests sequentially to avoid overwhelming resources
  for (const site of TEST_SITES) {
    await testSite(site);
  }

  const totalDuration = Date.now() - startTime;

  // Summary
  console.log('\n' + '═'.repeat(60));
  console.log('SUMMARY');
  console.log('═'.repeat(60));
  console.log(`Total:          ${results.total}`);
  console.log(`Passed:         ${results.passed}`);
  console.log(`Failed:         ${results.failed}`);
  console.log(`Blocked:        ${results.blocked}`);
  console.log(`Schema Errors:  ${results.schemaErrors}`);
  console.log(`Duration:       ${Math.round(totalDuration / 1000)}s`);

  // Bot bypass rate
  const bypassRate = Math.round(((results.total - results.blocked) / results.total) * 100);
  console.log(`Bot Bypass:     ${bypassRate}%`);

  // Pass/fail determination
  const success = results.passed >= 8 && bypassRate >= 80;
  console.log('\n' + (success ? 'SUITE PASSED' : 'SUITE FAILED'));

  return { results, success };
}

// Run if executed directly
const isMain = import.meta.url === `file://${process.argv[1]}`;
if (isMain) {
  runE2ETests()
    .then(({ success }) => process.exit(success ? 0 : 1))
    .catch(error => {
      console.error('Suite error:', error);
      process.exit(1);
    });
}

export { runE2ETests, testSite, TEST_SITES };
