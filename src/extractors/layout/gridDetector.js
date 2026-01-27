/**
 * GridDetector - CSS Grid and Flexbox layout detection
 *
 * Extracts grid/flex layout data from web pages via browser injection.
 * Detects: CSS Grid, Flexbox containers, and centered content containers.
 * All dimensions are integers in pixels.
 */

/**
 * Browser-injectable script for extracting grid layout data
 * Runs in page context via Playwright's evaluate()
 * @type {string}
 */
export const extractGridDataScript = `
(() => {
  const results = {
    grids: [],
    containers: [],
    _meta: { elementsScanned: 0, timestamp: Date.now() }
  };

  /**
   * Generate a unique selector for an element
   */
  function getSelector(el) {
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

      // Add nth-child for disambiguation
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
   * Parse pixel value to integer
   */
  function parsePx(value) {
    if (!value || value === 'none' || value === 'auto' || value === 'normal') return 0;
    const num = parseFloat(value);
    return Number.isFinite(num) ? Math.round(num) : 0;
  }

  /**
   * Count columns from grid-template-columns
   */
  function countGridColumns(templateColumns) {
    if (!templateColumns || templateColumns === 'none') return 0;
    // Split by spaces, filter out empty strings
    const tracks = templateColumns.trim().split(/\\s+/).filter(t => t.length > 0);
    return tracks.length;
  }

  /**
   * Analyze flex container for column-like behavior
   */
  function analyzeFlexColumns(el, styles) {
    const flexWrap = styles.flexWrap;
    const flexDirection = styles.flexDirection;

    // Only count columns for row-direction flex
    if (flexDirection.includes('column')) return 1;

    // Count direct children as potential columns
    const children = Array.from(el.children).filter(child => {
      const childStyles = window.getComputedStyle(child);
      return childStyles.display !== 'none' && childStyles.position !== 'absolute';
    });

    return children.length;
  }

  /**
   * Check if element is a centered container
   */
  function isCenteredContainer(styles) {
    const marginLeft = styles.marginLeft;
    const marginRight = styles.marginRight;

    // Check for margin: auto centering
    if (marginLeft === 'auto' && marginRight === 'auto') return true;

    // Check for equal computed margins (common with flexbox centering)
    const ml = parsePx(marginLeft);
    const mr = parsePx(marginRight);
    if (ml > 0 && mr > 0 && Math.abs(ml - mr) < 5) return true;

    return false;
  }

  // Query all elements
  const allElements = document.querySelectorAll('*');

  for (const el of allElements) {
    results._meta.elementsScanned++;

    const styles = window.getComputedStyle(el);
    const display = styles.display;
    const rect = el.getBoundingClientRect();

    // Skip invisible or tiny elements
    if (rect.width < 10 || rect.height < 10) continue;

    // Detect CSS Grid
    if (display === 'grid' || display === 'inline-grid') {
      const templateColumns = styles.gridTemplateColumns;
      const gap = parsePx(styles.gap);
      const rowGap = parsePx(styles.rowGap);
      const columnGap = parsePx(styles.columnGap);

      results.grids.push({
        selector: getSelector(el),
        type: 'grid',
        columns: countGridColumns(templateColumns),
        gap: {
          row: rowGap || gap,
          column: columnGap || gap
        },
        bounds: {
          width: Math.round(rect.width),
          height: Math.round(rect.height)
        }
      });
    }

    // Detect Flexbox
    if (display === 'flex' || display === 'inline-flex') {
      const gap = parsePx(styles.gap);
      const rowGap = parsePx(styles.rowGap);
      const columnGap = parsePx(styles.columnGap);

      results.grids.push({
        selector: getSelector(el),
        type: 'flex',
        columns: analyzeFlexColumns(el, styles),
        gap: {
          row: rowGap || gap,
          column: columnGap || gap
        },
        bounds: {
          width: Math.round(rect.width),
          height: Math.round(rect.height)
        }
      });
    }

    // Detect containers (max-width + centered)
    const maxWidth = styles.maxWidth;
    if (maxWidth && maxWidth !== 'none') {
      const maxWidthPx = parsePx(maxWidth);
      if (maxWidthPx > 0 && maxWidthPx < 3000) {
        const centered = isCenteredContainer(styles);
        if (centered || rect.width >= maxWidthPx * 0.9) {
          results.containers.push({
            selector: getSelector(el),
            maxWidth: maxWidthPx,
            centered: centered
          });
        }
      }
    }
  }

  return results;
})()
`;

/**
 * Process raw grid data from browser into structured layout info
 * @param {Object} rawData - Raw data from extractGridDataScript
 * @returns {Object} Processed grid and container data
 */
export function analyzeGridData(rawData) {
  if (!rawData || typeof rawData !== 'object') {
    return { grids: [], containers: [], stats: { total: 0 } };
  }

  const grids = (rawData.grids || []).map(normalizeGridEntry);
  const containers = (rawData.containers || []).map(normalizeContainerEntry);

  // Dedupe by selector (keep first occurrence)
  const seenGrids = new Set();
  const uniqueGrids = grids.filter(g => {
    if (seenGrids.has(g.selector)) return false;
    seenGrids.add(g.selector);
    return true;
  });

  const seenContainers = new Set();
  const uniqueContainers = containers.filter(c => {
    if (seenContainers.has(c.selector)) return false;
    seenContainers.add(c.selector);
    return true;
  });

  return {
    grids: uniqueGrids,
    containers: uniqueContainers,
    stats: {
      total: uniqueGrids.length + uniqueContainers.length,
      gridCount: uniqueGrids.length,
      flexCount: uniqueGrids.filter(g => g.type === 'flex').length,
      cssGridCount: uniqueGrids.filter(g => g.type === 'grid').length,
      containerCount: uniqueContainers.length,
      elementsScanned: rawData._meta?.elementsScanned || 0,
    },
  };
}

/**
 * Normalize a grid entry ensuring integer values
 * @param {Object} entry - Raw grid entry
 * @returns {Object} Normalized grid entry
 */
function normalizeGridEntry(entry) {
  return {
    selector: String(entry.selector || ''),
    type: entry.type === 'grid' ? 'grid' : 'flex',
    columns: Math.max(0, Math.round(Number(entry.columns) || 0)),
    gap: {
      row: Math.max(0, Math.round(Number(entry.gap?.row) || 0)),
      column: Math.max(0, Math.round(Number(entry.gap?.column) || 0)),
    },
    bounds: {
      width: Math.max(0, Math.round(Number(entry.bounds?.width) || 0)),
      height: Math.max(0, Math.round(Number(entry.bounds?.height) || 0)),
    },
  };
}

/**
 * Normalize a container entry ensuring integer values
 * @param {Object} entry - Raw container entry
 * @returns {Object} Normalized container entry
 */
function normalizeContainerEntry(entry) {
  return {
    selector: String(entry.selector || ''),
    maxWidth: Math.max(0, Math.round(Number(entry.maxWidth) || 0)),
    centered: Boolean(entry.centered),
  };
}

/**
 * Identify main content containers from element list
 * Uses heuristics: max-width constraints, centered margins, semantic tags
 * @param {Array} elements - Array of element data with styles
 * @returns {Array} Identified container elements
 */
export function detectContainers(elements) {
  if (!Array.isArray(elements)) return [];

  const containers = [];
  const containerTags = ['main', 'article', 'section', 'div'];
  const containerClasses = ['container', 'wrapper', 'content', 'main', 'page'];

  for (const el of elements) {
    const tagName = (el.tagName || '').toLowerCase();
    const className = (el.className || '').toLowerCase();
    const styles = el.computedStyles || {};

    // Must have max-width constraint
    const maxWidth = parsePixelValue(styles.maxWidth);
    if (maxWidth <= 0 || maxWidth >= 3000) continue;

    // Check centering
    const marginLeft = styles.marginLeft;
    const marginRight = styles.marginRight;
    const isCentered = marginLeft === 'auto' && marginRight === 'auto';

    // Score the container likelihood
    let score = 0;

    if (isCentered) score += 30;
    if (containerTags.includes(tagName)) score += 20;
    if (containerClasses.some(c => className.includes(c))) score += 25;
    if (maxWidth >= 600 && maxWidth <= 1600) score += 15; // Common container widths
    if (el.childCount > 3) score += 10; // Has meaningful content

    if (score >= 30) {
      containers.push({
        selector: el.selector || '',
        maxWidth: maxWidth,
        centered: isCentered,
        confidence: score >= 50 ? 'high' : 'medium',
        score,
      });
    }
  }

  // Sort by score descending
  return containers.sort((a, b) => b.score - a.score);
}

/**
 * Parse a CSS pixel value to integer
 * @param {string} value - CSS value like "1200px"
 * @returns {number} Integer pixel value or 0
 */
function parsePixelValue(value) {
  if (!value || value === 'none' || value === 'auto') return 0;
  const num = parseFloat(value);
  return Number.isFinite(num) ? Math.round(num) : 0;
}
