/**
 * Media Query Parser - Extracts and categorizes CSS breakpoints
 *
 * NORTHSTAR: Goal 1 - Deterministic Output
 * All values as integer pixels (no floats, no string units)
 *
 * Phase 5: Layout Detection
 */

// Device category thresholds (pixels)
const DEVICE_THRESHOLDS = {
  mobile: 768,    // < 768px
  tablet: 1024,   // 768px - 1024px
  desktop: 1024,  // > 1024px
};

/**
 * Browser-injectable script to extract media queries from stylesheets
 * Runs inside page.evaluate (browser context)
 * @returns {Array} Raw media query strings
 */
export const extractMediaQueriesScript = `
(function() {
  const mediaQueries = new Set();
  const warnings = [];

  try {
    // Iterate through all stylesheets
    for (const sheet of document.styleSheets) {
      try {
        // Cross-origin check - accessing cssRules throws if blocked
        const rules = sheet.cssRules || sheet.rules;
        if (!rules) continue;

        for (const rule of rules) {
          // CSSMediaRule has type 4
          if (rule.type === CSSRule.MEDIA_RULE) {
            const mediaText = rule.media.mediaText;
            if (mediaText && mediaText.trim()) {
              mediaQueries.add(mediaText.trim());
            }
          }

          // Handle @import rules that may contain media queries
          if (rule.type === CSSRule.IMPORT_RULE && rule.media && rule.media.length > 0) {
            const mediaText = rule.media.mediaText;
            if (mediaText && mediaText.trim() && mediaText !== 'all') {
              mediaQueries.add(mediaText.trim());
            }
          }
        }
      } catch (e) {
        // Cross-origin stylesheet - cannot access rules
        if (e.name === 'SecurityError') {
          const href = sheet.href || 'inline';
          warnings.push({
            type: 'cross-origin',
            href: href,
            message: 'Cannot access cross-origin stylesheet'
          });
        }
      }
    }
  } catch (e) {
    warnings.push({
      type: 'error',
      message: e.message
    });
  }

  return {
    queries: Array.from(mediaQueries),
    warnings: warnings
  };
})()
`;

/**
 * Parse a single media query value to extract breakpoint info
 * @param {string} query - Raw media query string
 * @returns {Array} Parsed breakpoint objects
 */
function parseMediaQueryValue(query) {
  const breakpoints = [];

  // Match patterns: (min-width: 768px), (max-width: 1024px), etc.
  const widthPattern = /\((min-width|max-width)\s*:\s*(\d+(?:\.\d+)?)(px|em|rem)\)/gi;

  let match;
  while ((match = widthPattern.exec(query)) !== null) {
    const type = match[1].toLowerCase();
    let value = parseFloat(match[2]);
    const unit = match[3].toLowerCase();

    // Convert em/rem to px (assuming 16px base)
    if (unit === 'em' || unit === 'rem') {
      value = value * 16;
    }

    // Round to integer (no floats)
    value = Math.round(value);

    breakpoints.push({
      value,
      unit: 'px', // Always normalize to px
      type,
      raw: match[0],
    });
  }

  return breakpoints;
}

/**
 * Parse raw media query data into structured breakpoints
 * @param {Object} rawData - Data from browser script { queries: [], warnings: [] }
 * @returns {Object} Parsed breakpoints with deduplication
 */
export function parseBreakpoints(rawData) {
  if (!rawData || !rawData.queries || !Array.isArray(rawData.queries)) {
    return {
      breakpoints: [],
      raw: [],
      warnings: rawData?.warnings || [],
    };
  }

  const breakpointMap = new Map();

  for (const query of rawData.queries) {
    const parsed = parseMediaQueryValue(query);

    for (const bp of parsed) {
      // Deduplicate by value + type combination
      const key = `${bp.type}:${bp.value}`;

      if (!breakpointMap.has(key)) {
        breakpointMap.set(key, {
          value: bp.value,
          unit: bp.unit,
          type: bp.type,
        });
      }
    }
  }

  // Convert to array and sort by value ascending
  const breakpoints = Array.from(breakpointMap.values())
    .sort((a, b) => a.value - b.value);

  return {
    breakpoints,
    raw: rawData.queries,
    warnings: rawData.warnings || [],
  };
}

/**
 * Determine device category for a breakpoint value
 * @param {number} value - Pixel value
 * @param {string} type - 'min-width' or 'max-width'
 * @returns {string} Device category
 */
function getDeviceCategory(value, type) {
  if (type === 'min-width') {
    // min-width: X means styles apply AT X and above
    if (value >= DEVICE_THRESHOLDS.desktop) {
      return 'desktop';
    }
    if (value >= DEVICE_THRESHOLDS.mobile) {
      return 'tablet';
    }
    return 'mobile';
  }

  if (type === 'max-width') {
    // max-width: X means styles apply AT X and below
    if (value < DEVICE_THRESHOLDS.mobile) {
      return 'mobile';
    }
    if (value <= DEVICE_THRESHOLDS.tablet) {
      return 'tablet';
    }
    return 'desktop';
  }

  return 'unknown';
}

/**
 * Add device category labels to breakpoints
 * @param {Object} parsedData - Output from parseBreakpoints
 * @returns {Object} Breakpoints with device categories added
 */
export function categorizeBreakpoints(parsedData) {
  if (!parsedData || !parsedData.breakpoints) {
    return {
      breakpoints: [],
      raw: parsedData?.raw || [],
      warnings: parsedData?.warnings || [],
    };
  }

  const categorized = parsedData.breakpoints.map(bp => ({
    ...bp,
    device: getDeviceCategory(bp.value, bp.type),
  }));

  return {
    breakpoints: categorized,
    raw: parsedData.raw,
    warnings: parsedData.warnings,
  };
}

/**
 * Full extraction pipeline: parse and categorize in one call
 * @param {Object} rawData - Data from browser script
 * @returns {Object} Fully processed breakpoint data
 */
export function extractBreakpoints(rawData) {
  const parsed = parseBreakpoints(rawData);
  return categorizeBreakpoints(parsed);
}

/**
 * Get common breakpoint ranges detected in the data
 * Useful for identifying responsive design patterns
 * @param {Object} categorizedData - Output from categorizeBreakpoints
 * @returns {Object} Summary of breakpoint ranges by device
 */
export function summarizeBreakpoints(categorizedData) {
  if (!categorizedData || !categorizedData.breakpoints) {
    return {
      mobile: { count: 0, values: [] },
      tablet: { count: 0, values: [] },
      desktop: { count: 0, values: [] },
    };
  }

  const summary = {
    mobile: { count: 0, values: [] },
    tablet: { count: 0, values: [] },
    desktop: { count: 0, values: [] },
  };

  for (const bp of categorizedData.breakpoints) {
    if (summary[bp.device]) {
      summary[bp.device].count++;
      summary[bp.device].values.push(bp.value);
    }
  }

  // Deduplicate values in each category
  for (const device of Object.keys(summary)) {
    summary[device].values = [...new Set(summary[device].values)].sort((a, b) => a - b);
  }

  return summary;
}
