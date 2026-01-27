/**
 * Layout Extractor - Main orchestrator for PHASE-005
 *
 * Extracts layout structure from a page:
 * - Breakpoints from media queries
 * - Grid/Flex layouts
 * - Header/Footer regions with sticky/fixed detection
 * - Content containers
 *
 * Outputs: 03_layout.json
 */

import {
  extractMediaQueriesScript,
  extractBreakpoints,
  summarizeBreakpoints,
} from './mediaQueryParser.js';

import {
  extractGridDataScript,
  analyzeGridData,
} from './gridDetector.js';

/**
 * Browser-side script to extract page regions (header, footer, main)
 * Detects semantic elements and position: fixed/sticky
 */
const extractRegionsScript = `
(() => {
  const regions = {
    header: null,
    footer: null,
    main: null,
  };

  /**
   * Generate a unique selector for an element
   */
  function getSelector(el) {
    if (!el) return '';
    if (el.id) return '#' + CSS.escape(el.id);

    const path = [];
    let current = el;

    while (current && current !== document.body && current !== document.documentElement) {
      let selector = current.tagName.toLowerCase();

      if (current.id) {
        path.unshift('#' + CSS.escape(current.id));
        break;
      }

      if (current.className && typeof current.className === 'string') {
        const classes = current.className.trim().split(/\\s+/).filter(c => c.length > 0);
        if (classes.length > 0) {
          selector += '.' + classes.slice(0, 2).map(c => CSS.escape(c)).join('.');
        }
      }

      const parent = current.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(c => c.tagName === current.tagName);
        if (siblings.length > 1) {
          const index = siblings.indexOf(current) + 1;
          selector += ':nth-of-type(' + index + ')';
        }
      }

      path.unshift(selector);
      current = current.parentElement;
    }

    return path.join(' > ');
  }

  /**
   * Get bounds as integer pixels
   */
  function getBounds(el) {
    const rect = el.getBoundingClientRect();
    return {
      x: Math.round(rect.x),
      y: Math.round(rect.y),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  }

  /**
   * Check if element is visible
   */
  function isVisible(el) {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  /**
   * Extract region data from an element
   */
  function extractRegionData(el) {
    if (!el || !isVisible(el)) return null;

    const style = window.getComputedStyle(el);
    const position = style.position;

    return {
      selector: getSelector(el),
      bounds: getBounds(el),
      position: position,
      isSticky: position === 'sticky',
      isFixed: position === 'fixed',
    };
  }

  // Find header: <header> or [role="banner"]
  const headerCandidates = [
    document.querySelector('header'),
    document.querySelector('[role="banner"]'),
    document.querySelector('.header'),
    document.querySelector('#header'),
  ].filter(Boolean);

  for (const candidate of headerCandidates) {
    const data = extractRegionData(candidate);
    if (data) {
      regions.header = data;
      break;
    }
  }

  // Find footer: <footer> or [role="contentinfo"]
  const footerCandidates = [
    document.querySelector('footer'),
    document.querySelector('[role="contentinfo"]'),
    document.querySelector('.footer'),
    document.querySelector('#footer'),
  ].filter(Boolean);

  for (const candidate of footerCandidates) {
    const data = extractRegionData(candidate);
    if (data) {
      regions.footer = data;
      break;
    }
  }

  // Find main: <main> or [role="main"]
  const mainCandidates = [
    document.querySelector('main'),
    document.querySelector('[role="main"]'),
    document.querySelector('.main'),
    document.querySelector('#main'),
    document.querySelector('.content'),
    document.querySelector('#content'),
  ].filter(Boolean);

  for (const candidate of mainCandidates) {
    const data = extractRegionData(candidate);
    if (data) {
      regions.main = data;
      break;
    }
  }

  return regions;
})()
`;

/**
 * Identify the primary grid from detected grids
 * Heuristic: largest CSS Grid by area, or largest flex if no grids
 * @param {Array} grids - Array of grid objects
 * @returns {Object|null} Primary grid info
 */
function identifyPrimaryGrid(grids) {
  if (!Array.isArray(grids) || grids.length === 0) {
    return null;
  }

  // Prefer CSS Grid over Flexbox
  const cssGrids = grids.filter(g => g.type === 'grid');
  const flexGrids = grids.filter(g => g.type === 'flex');

  // Sort by area (width * height) descending
  const sortByArea = (a, b) => {
    const areaA = (a.bounds?.width || 0) * (a.bounds?.height || 0);
    const areaB = (b.bounds?.width || 0) * (b.bounds?.height || 0);
    return areaB - areaA;
  };

  const primary = cssGrids.length > 0
    ? cssGrids.sort(sortByArea)[0]
    : flexGrids.sort(sortByArea)[0];

  if (!primary) return null;

  return {
    columns: primary.columns,
    gap: primary.gap?.column || primary.gap?.row || 0,
    maxWidth: primary.bounds?.width || 0,
    type: primary.type,
    selector: primary.selector,
  };
}

/**
 * Extract layout data from a Playwright page
 * @param {Object} page - Playwright page object
 * @param {Object} options - Extraction options
 * @returns {Object} Layout data for 03_layout.json
 */
export async function extractLayoutFromPage(page, options = {}) {
  const { verbose = false } = options;
  const extractedAt = new Date().toISOString();
  let elementsScanned = 0;

  try {
    // Run all extraction scripts in parallel
    if (verbose) console.log('  Extracting media queries...');
    const [mediaQueryData, gridData, regionsData] = await Promise.all([
      page.evaluate(extractMediaQueriesScript),
      page.evaluate(extractGridDataScript),
      page.evaluate(extractRegionsScript),
    ]);

    // Process breakpoints
    if (verbose) console.log('  Processing breakpoints...');
    const breakpointsProcessed = extractBreakpoints(mediaQueryData);
    const breakpointSummary = summarizeBreakpoints(breakpointsProcessed);

    // Process grid data
    if (verbose) console.log('  Analyzing grid layouts...');
    const gridAnalysis = analyzeGridData(gridData);
    elementsScanned = gridAnalysis.stats?.elementsScanned || 0;

    // Identify primary grid
    const primaryGrid = identifyPrimaryGrid(gridAnalysis.grids);

    if (verbose) {
      console.log(`  Found ${breakpointsProcessed.breakpoints.length} breakpoints`);
      console.log(`  Found ${gridAnalysis.stats.gridCount} grid/flex layouts`);
      console.log(`  Found ${gridAnalysis.stats.containerCount} containers`);
    }

    // Build output structure
    const result = {
      grid: {
        primary: primaryGrid,
        all: gridAnalysis.grids,
      },
      breakpoints: {
        detected: breakpointsProcessed.breakpoints,
        summary: breakpointSummary,
        warnings: breakpointsProcessed.warnings,
      },
      regions: {
        header: regionsData.header,
        footer: regionsData.footer,
        main: regionsData.main,
      },
      containers: gridAnalysis.containers,
      meta: {
        extractedAt,
        elementsScanned,
        stats: {
          totalGrids: gridAnalysis.stats.gridCount,
          cssGridCount: gridAnalysis.stats.cssGridCount,
          flexCount: gridAnalysis.stats.flexCount,
          containerCount: gridAnalysis.stats.containerCount,
          breakpointCount: breakpointsProcessed.breakpoints.length,
        },
      },
    };

    return result;
  } catch (error) {
    if (verbose) console.error('  Layout extraction failed:', error.message);

    // Return empty structure on failure
    return createEmptyLayout(extractedAt, error.message);
  }
}

/**
 * Create empty layout structure for blocked/error cases
 * @param {string} extractedAt - ISO timestamp
 * @param {string} errorMessage - Optional error message
 * @returns {Object} Empty layout structure
 */
export function createEmptyLayout(extractedAt = null, errorMessage = null) {
  const result = {
    grid: {
      primary: null,
      all: [],
    },
    breakpoints: {
      detected: [],
      summary: {
        mobile: { count: 0, values: [] },
        tablet: { count: 0, values: [] },
        desktop: { count: 0, values: [] },
      },
      warnings: [],
    },
    regions: {
      header: null,
      footer: null,
      main: null,
    },
    containers: [],
    meta: {
      extractedAt: extractedAt || new Date().toISOString(),
      elementsScanned: 0,
      stats: {
        totalGrids: 0,
        cssGridCount: 0,
        flexCount: 0,
        containerCount: 0,
        breakpointCount: 0,
      },
    },
  };

  if (errorMessage) {
    result.meta.error = errorMessage;
  }

  return result;
}
