/**
 * Accessibility Extractor - PHASE-006
 *
 * Uses axe-core to audit accessibility:
 * - WCAG AA violations
 * - Color contrast issues
 * - Missing ARIA labels
 * - Keyboard navigation analysis
 */

import AxeBuilder from '@axe-core/playwright';

/**
 * Extract accessibility data from a Playwright page
 * @param {Object} page - Playwright page object
 * @param {Object} options - Extraction options
 * @returns {Object} Accessibility data
 */
export async function extractAccessibilityFromPage(page, options = {}) {
  const { verbose = false } = options;

  if (verbose) console.log('  Running accessibility audit...');

  try {
    // Run axe-core audit
    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();

    // Process violations
    const violations = results.violations.map(v => ({
      id: v.id,
      impact: v.impact || 'unknown',
      description: v.description,
      helpUrl: v.helpUrl,
      nodes: v.nodes.length,
      tags: v.tags.filter(t => t.startsWith('wcag')),
    }));

    // Extract contrast issues specifically
    const contrastViolations = results.violations.filter(v => v.id === 'color-contrast');
    const contrastIssues = [];

    for (const cv of contrastViolations) {
      for (const node of cv.nodes.slice(0, 10)) {
        const data = node.any?.[0]?.data || {};
        contrastIssues.push({
          ratio: parseFloat(data.contrastRatio) || 0,
          required: parseFloat(data.expectedContrastRatio) || 4.5,
          selector: node.target?.[0] || '',
          fgColor: data.fgColor || '',
          bgColor: data.bgColor || '',
        });
      }
    }

    // Analyze ARIA issues
    const ariaViolations = results.violations.filter(v =>
      v.id.includes('aria') || v.id.includes('label')
    );
    const ariaStats = {
      missingLabels: ariaViolations.reduce((sum, v) => sum + v.nodes.length, 0),
      missingRoles: results.violations.filter(v => v.id.includes('role')).reduce((sum, v) => sum + v.nodes.length, 0),
    };

    // Analyze image issues
    const imageViolations = results.violations.filter(v =>
      v.id.includes('image') || v.id.includes('alt')
    );
    const imageStats = {
      missingAlt: imageViolations.reduce((sum, v) => sum + v.nodes.length, 0),
    };

    // Get keyboard navigation stats
    const keyboardStats = await page.evaluate(() => {
      const focusable = document.querySelectorAll(
        'a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])'
      );
      return {
        focusableCount: focusable.length,
      };
    });

    // Calculate overall score (0-100)
    // Start at 100, deduct based on violations
    let score = 100;
    for (const v of violations) {
      const deduction = v.impact === 'critical' ? 15 : v.impact === 'serious' ? 10 : v.impact === 'moderate' ? 5 : 2;
      score -= deduction * Math.min(v.nodes, 3); // Cap deduction per violation type
    }
    score = Math.max(0, Math.round(score));

    // Determine WCAG level
    const criticalCount = violations.filter(v => v.impact === 'critical').length;
    const seriousCount = violations.filter(v => v.impact === 'serious').length;

    let wcagLevel = 'AA';
    if (criticalCount > 0) wcagLevel = 'fail';
    else if (seriousCount > 3) wcagLevel = 'A';

    const result = {
      violations: violations.slice(0, 20),
      passes: results.passes.length,
      incomplete: results.incomplete.length,
      inapplicable: results.inapplicable.length,
      contrast: {
        issues: contrastIssues,
        issueCount: contrastIssues.length,
        passRate: contrastIssues.length === 0 ? 100 : Math.round((1 - contrastIssues.length / 10) * 100),
      },
      aria: ariaStats,
      images: imageStats,
      keyboard: keyboardStats,
      score,
      wcagLevel,
      summary: {
        totalViolations: violations.length,
        criticalCount,
        seriousCount,
        moderateCount: violations.filter(v => v.impact === 'moderate').length,
        minorCount: violations.filter(v => v.impact === 'minor').length,
      },
    };

    if (verbose) {
      console.log(`  Accessibility score: ${score}/100 (${wcagLevel})`);
      console.log(`  Violations: ${violations.length} (${criticalCount} critical, ${seriousCount} serious)`);
      console.log(`  Contrast issues: ${contrastIssues.length}`);
    }

    return result;
  } catch (error) {
    if (verbose) console.log(`  Accessibility audit failed: ${error.message}`);

    return {
      ...createEmptyAccessibility(),
      error: error.message,
    };
  }
}

/**
 * Create empty accessibility structure
 */
export function createEmptyAccessibility() {
  return {
    violations: [],
    passes: 0,
    incomplete: 0,
    inapplicable: 0,
    contrast: { issues: [], issueCount: 0, passRate: 100 },
    aria: { missingLabels: 0, missingRoles: 0 },
    images: { missingAlt: 0 },
    keyboard: { focusableCount: 0 },
    score: 100,
    wcagLevel: 'unknown',
    summary: {
      totalViolations: 0,
      criticalCount: 0,
      seriousCount: 0,
      moderateCount: 0,
      minorCount: 0,
    },
  };
}
