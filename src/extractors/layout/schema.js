/**
 * Layout Schema - Validation for 03_layout.json
 *
 * Validates:
 * - All required fields exist
 * - Correct types (integers for dimensions, strings for selectors)
 * - No float values in numeric fields
 * - Nested structures are valid
 */

/**
 * Schema definition for 03_layout.json structure
 * Used for documentation and validation reference
 */
export const LAYOUT_SCHEMA = {
  grid: {
    primary: {
      columns: 'integer',
      gap: 'integer',
      maxWidth: 'integer',
      type: 'string (grid|flex)',
      selector: 'string',
    },
    all: [{
      selector: 'string',
      type: 'string (grid|flex)',
      columns: 'integer',
      gap: { row: 'integer', column: 'integer' },
      bounds: { width: 'integer', height: 'integer' },
    }],
  },
  breakpoints: {
    detected: [{
      value: 'integer',
      unit: 'string',
      type: 'string (min-width|max-width)',
      device: 'string (mobile|tablet|desktop)',
    }],
    summary: {
      mobile: { count: 'integer', values: ['integer'] },
      tablet: { count: 'integer', values: ['integer'] },
      desktop: { count: 'integer', values: ['integer'] },
    },
    warnings: ['object'],
  },
  regions: {
    header: {
      selector: 'string',
      bounds: { x: 'integer', y: 'integer', width: 'integer', height: 'integer' },
      position: 'string',
      isSticky: 'boolean',
      isFixed: 'boolean',
    },
    footer: '(same as header)',
    main: '(same as header)',
  },
  containers: [{
    selector: 'string',
    maxWidth: 'integer',
    centered: 'boolean',
  }],
  meta: {
    extractedAt: 'string (ISO timestamp)',
    elementsScanned: 'integer',
    stats: {
      totalGrids: 'integer',
      cssGridCount: 'integer',
      flexCount: 'integer',
      containerCount: 'integer',
      breakpointCount: 'integer',
    },
  },
};

/**
 * Check if value is an integer (no floats)
 * @param {*} value - Value to check
 * @returns {boolean}
 */
function isInteger(value) {
  return typeof value === 'number' && Number.isInteger(value);
}

/**
 * Check if value is a non-negative integer
 * @param {*} value - Value to check
 * @returns {boolean}
 */
function isNonNegativeInteger(value) {
  return isInteger(value) && value >= 0;
}

/**
 * Check if value is a string
 * @param {*} value - Value to check
 * @returns {boolean}
 */
function isString(value) {
  return typeof value === 'string';
}

/**
 * Check if value is a boolean
 * @param {*} value - Value to check
 * @returns {boolean}
 */
function isBoolean(value) {
  return typeof value === 'boolean';
}

/**
 * Validate bounds object { x, y, width, height } or { width, height }
 * @param {Object} bounds - Bounds object
 * @param {string} path - Path for error messages
 * @param {boolean} requirePosition - Whether x/y are required
 * @returns {string[]} Array of error messages
 */
function validateBounds(bounds, path, requirePosition = false) {
  const errors = [];

  if (!bounds || typeof bounds !== 'object') {
    errors.push(`${path}: must be an object`);
    return errors;
  }

  if (!isNonNegativeInteger(bounds.width)) {
    errors.push(`${path}.width: must be a non-negative integer`);
  }
  if (!isNonNegativeInteger(bounds.height)) {
    errors.push(`${path}.height: must be a non-negative integer`);
  }

  if (requirePosition) {
    if (!isInteger(bounds.x)) {
      errors.push(`${path}.x: must be an integer`);
    }
    if (!isInteger(bounds.y)) {
      errors.push(`${path}.y: must be an integer`);
    }
  }

  return errors;
}

/**
 * Validate gap object { row, column }
 * @param {Object} gap - Gap object
 * @param {string} path - Path for error messages
 * @returns {string[]} Array of error messages
 */
function validateGap(gap, path) {
  const errors = [];

  if (!gap || typeof gap !== 'object') {
    errors.push(`${path}: must be an object`);
    return errors;
  }

  if (!isNonNegativeInteger(gap.row)) {
    errors.push(`${path}.row: must be a non-negative integer`);
  }
  if (!isNonNegativeInteger(gap.column)) {
    errors.push(`${path}.column: must be a non-negative integer`);
  }

  return errors;
}

/**
 * Validate a single breakpoint entry
 * @param {Object} bp - Breakpoint object
 * @returns {{ valid: boolean, errors: string[] }}
 */
export function isValidBreakpoint(bp) {
  const errors = [];

  if (!bp || typeof bp !== 'object') {
    return { valid: false, errors: ['Breakpoint must be an object'] };
  }

  if (!isNonNegativeInteger(bp.value)) {
    errors.push('value: must be a non-negative integer');
  }

  if (!isString(bp.unit)) {
    errors.push('unit: must be a string');
  } else if (bp.unit !== 'px') {
    errors.push('unit: must be "px" (normalized)');
  }

  if (!isString(bp.type)) {
    errors.push('type: must be a string');
  } else if (!['min-width', 'max-width'].includes(bp.type)) {
    errors.push('type: must be "min-width" or "max-width"');
  }

  if (bp.device !== undefined) {
    if (!isString(bp.device)) {
      errors.push('device: must be a string');
    } else if (!['mobile', 'tablet', 'desktop', 'unknown'].includes(bp.device)) {
      errors.push('device: must be "mobile", "tablet", "desktop", or "unknown"');
    }
  }

  return { valid: errors.length === 0, errors };
}

/**
 * Validate a single grid entry
 * @param {Object} grid - Grid object
 * @returns {{ valid: boolean, errors: string[] }}
 */
export function isValidGrid(grid) {
  const errors = [];

  if (!grid || typeof grid !== 'object') {
    return { valid: false, errors: ['Grid must be an object'] };
  }

  if (!isString(grid.selector)) {
    errors.push('selector: must be a string');
  }

  if (!isString(grid.type)) {
    errors.push('type: must be a string');
  } else if (!['grid', 'flex'].includes(grid.type)) {
    errors.push('type: must be "grid" or "flex"');
  }

  if (!isNonNegativeInteger(grid.columns)) {
    errors.push('columns: must be a non-negative integer');
  }

  errors.push(...validateGap(grid.gap, 'gap'));
  errors.push(...validateBounds(grid.bounds, 'bounds', false));

  return { valid: errors.length === 0, errors };
}

/**
 * Validate a single region entry (header, footer, main)
 * @param {Object} region - Region object
 * @returns {{ valid: boolean, errors: string[] }}
 */
export function isValidRegion(region) {
  // null is valid (region not found)
  if (region === null) {
    return { valid: true, errors: [] };
  }

  const errors = [];

  if (typeof region !== 'object') {
    return { valid: false, errors: ['Region must be an object or null'] };
  }

  if (!isString(region.selector)) {
    errors.push('selector: must be a string');
  }

  errors.push(...validateBounds(region.bounds, 'bounds', true));

  if (!isString(region.position)) {
    errors.push('position: must be a string');
  }

  if (!isBoolean(region.isSticky)) {
    errors.push('isSticky: must be a boolean');
  }

  if (!isBoolean(region.isFixed)) {
    errors.push('isFixed: must be a boolean');
  }

  return { valid: errors.length === 0, errors };
}

/**
 * Validate a container entry
 * @param {Object} container - Container object
 * @returns {{ valid: boolean, errors: string[] }}
 */
function isValidContainer(container) {
  const errors = [];

  if (!container || typeof container !== 'object') {
    return { valid: false, errors: ['Container must be an object'] };
  }

  if (!isString(container.selector)) {
    errors.push('selector: must be a string');
  }

  if (!isNonNegativeInteger(container.maxWidth)) {
    errors.push('maxWidth: must be a non-negative integer');
  }

  if (!isBoolean(container.centered)) {
    errors.push('centered: must be a boolean');
  }

  return { valid: errors.length === 0, errors };
}

/**
 * Validate primary grid (can be null)
 * @param {Object|null} primary - Primary grid object
 * @returns {{ valid: boolean, errors: string[] }}
 */
function validatePrimaryGrid(primary) {
  // null is valid (no primary grid found)
  if (primary === null) {
    return { valid: true, errors: [] };
  }

  const errors = [];

  if (typeof primary !== 'object') {
    return { valid: false, errors: ['grid.primary: must be an object or null'] };
  }

  if (!isNonNegativeInteger(primary.columns)) {
    errors.push('grid.primary.columns: must be a non-negative integer');
  }

  if (!isNonNegativeInteger(primary.gap)) {
    errors.push('grid.primary.gap: must be a non-negative integer');
  }

  if (!isNonNegativeInteger(primary.maxWidth)) {
    errors.push('grid.primary.maxWidth: must be a non-negative integer');
  }

  if (!isString(primary.type)) {
    errors.push('grid.primary.type: must be a string');
  } else if (!['grid', 'flex'].includes(primary.type)) {
    errors.push('grid.primary.type: must be "grid" or "flex"');
  }

  if (!isString(primary.selector)) {
    errors.push('grid.primary.selector: must be a string');
  }

  return { valid: errors.length === 0, errors };
}

/**
 * Validate breakpoint summary
 * @param {Object} summary - Summary object
 * @returns {string[]} Array of error messages
 */
function validateBreakpointSummary(summary) {
  const errors = [];
  const devices = ['mobile', 'tablet', 'desktop'];

  if (!summary || typeof summary !== 'object') {
    return ['breakpoints.summary: must be an object'];
  }

  for (const device of devices) {
    if (!summary[device]) {
      errors.push(`breakpoints.summary.${device}: missing`);
      continue;
    }

    if (!isNonNegativeInteger(summary[device].count)) {
      errors.push(`breakpoints.summary.${device}.count: must be a non-negative integer`);
    }

    if (!Array.isArray(summary[device].values)) {
      errors.push(`breakpoints.summary.${device}.values: must be an array`);
    } else {
      for (let i = 0; i < summary[device].values.length; i++) {
        if (!isNonNegativeInteger(summary[device].values[i])) {
          errors.push(`breakpoints.summary.${device}.values[${i}]: must be a non-negative integer`);
        }
      }
    }
  }

  return errors;
}

/**
 * Validate stats object
 * @param {Object} stats - Stats object
 * @returns {string[]} Array of error messages
 */
function validateStats(stats) {
  const errors = [];
  const requiredFields = ['totalGrids', 'cssGridCount', 'flexCount', 'containerCount', 'breakpointCount'];

  if (!stats || typeof stats !== 'object') {
    return ['meta.stats: must be an object'];
  }

  for (const field of requiredFields) {
    if (!isNonNegativeInteger(stats[field])) {
      errors.push(`meta.stats.${field}: must be a non-negative integer`);
    }
  }

  return errors;
}

/**
 * Validate complete layout data against schema
 * @param {Object} data - Layout data object
 * @returns {{ valid: boolean, errors: string[] }}
 */
export function validateLayout(data) {
  const errors = [];

  if (!data || typeof data !== 'object') {
    return { valid: false, errors: ['Layout data must be an object'] };
  }

  // Validate grid section
  if (!data.grid || typeof data.grid !== 'object') {
    errors.push('grid: must be an object');
  } else {
    // Validate grid.primary
    const primaryResult = validatePrimaryGrid(data.grid.primary);
    errors.push(...primaryResult.errors);

    // Validate grid.all
    if (!Array.isArray(data.grid.all)) {
      errors.push('grid.all: must be an array');
    } else {
      for (let i = 0; i < data.grid.all.length; i++) {
        const gridResult = isValidGrid(data.grid.all[i]);
        if (!gridResult.valid) {
          errors.push(...gridResult.errors.map(e => `grid.all[${i}].${e}`));
        }
      }
    }
  }

  // Validate breakpoints section
  if (!data.breakpoints || typeof data.breakpoints !== 'object') {
    errors.push('breakpoints: must be an object');
  } else {
    // Validate breakpoints.detected
    if (!Array.isArray(data.breakpoints.detected)) {
      errors.push('breakpoints.detected: must be an array');
    } else {
      for (let i = 0; i < data.breakpoints.detected.length; i++) {
        const bpResult = isValidBreakpoint(data.breakpoints.detected[i]);
        if (!bpResult.valid) {
          errors.push(...bpResult.errors.map(e => `breakpoints.detected[${i}].${e}`));
        }
      }
    }

    // Validate breakpoints.summary
    errors.push(...validateBreakpointSummary(data.breakpoints.summary));

    // Validate breakpoints.warnings
    if (!Array.isArray(data.breakpoints.warnings)) {
      errors.push('breakpoints.warnings: must be an array');
    }
  }

  // Validate regions section
  if (!data.regions || typeof data.regions !== 'object') {
    errors.push('regions: must be an object');
  } else {
    const regionNames = ['header', 'footer', 'main'];
    for (const name of regionNames) {
      if (!(name in data.regions)) {
        errors.push(`regions.${name}: missing`);
      } else {
        const regionResult = isValidRegion(data.regions[name]);
        if (!regionResult.valid) {
          errors.push(...regionResult.errors.map(e => `regions.${name}.${e}`));
        }
      }
    }
  }

  // Validate containers section
  if (!Array.isArray(data.containers)) {
    errors.push('containers: must be an array');
  } else {
    for (let i = 0; i < data.containers.length; i++) {
      const containerResult = isValidContainer(data.containers[i]);
      if (!containerResult.valid) {
        errors.push(...containerResult.errors.map(e => `containers[${i}].${e}`));
      }
    }
  }

  // Validate meta section
  if (!data.meta || typeof data.meta !== 'object') {
    errors.push('meta: must be an object');
  } else {
    if (!isString(data.meta.extractedAt)) {
      errors.push('meta.extractedAt: must be a string');
    }

    if (!isNonNegativeInteger(data.meta.elementsScanned)) {
      errors.push('meta.elementsScanned: must be a non-negative integer');
    }

    errors.push(...validateStats(data.meta.stats));
  }

  return { valid: errors.length === 0, errors };
}
