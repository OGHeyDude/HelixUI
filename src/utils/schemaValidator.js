/**
 * Schema Validator - PHASE-006
 *
 * Validates output JSON files against expected schemas.
 * Build fails on validation errors (floats in duration fields, mixed units).
 */

/**
 * Validate that a value is an integer (no floats allowed for durations/counts)
 */
function isInteger(value) {
  return typeof value === 'number' && Number.isInteger(value);
}

/**
 * Validate meta.json schema
 */
function validateMetaSchema(data) {
  const errors = [];

  if (!data.extractedAt || typeof data.extractedAt !== 'string') {
    errors.push('meta: missing or invalid extractedAt');
  }
  if (!data.sourceUrl || typeof data.sourceUrl !== 'string') {
    errors.push('meta: missing or invalid sourceUrl');
  }
  if (!data.viewport || typeof data.viewport !== 'object') {
    errors.push('meta: missing or invalid viewport');
  } else {
    if (!isInteger(data.viewport.width)) errors.push('meta: viewport.width must be integer');
    if (!isInteger(data.viewport.height)) errors.push('meta: viewport.height must be integer');
  }
  if (!isInteger(data.duration)) {
    errors.push('meta: duration must be integer milliseconds');
  }

  return errors;
}

/**
 * Validate tokens.json schema
 */
function validateTokensSchema(data) {
  const errors = [];

  if (!data.colors || !Array.isArray(data.colors.all)) {
    errors.push('tokens: missing colors.all array');
  }
  if (!data.typography || !Array.isArray(data.typography.all)) {
    errors.push('tokens: missing typography.all array');
  }

  // Check for float values in any numeric fields
  if (data.spacing?.all) {
    for (const item of data.spacing.all) {
      if (item.value && typeof item.value === 'number' && !Number.isInteger(item.value)) {
        errors.push(`tokens: spacing value ${item.value} should be integer`);
      }
    }
  }

  return errors;
}

/**
 * Validate physics.json schema
 */
function validatePhysicsSchema(data) {
  const errors = [];

  if (!Array.isArray(data.transitions)) {
    errors.push('physics: missing transitions array');
  } else {
    for (let i = 0; i < data.transitions.length; i++) {
      const t = data.transitions[i];
      if (t.duration !== undefined && !isInteger(t.duration)) {
        errors.push(`physics: transitions[${i}].duration must be integer ms (got ${t.duration})`);
      }
      if (t.delay !== undefined && !isInteger(t.delay)) {
        errors.push(`physics: transitions[${i}].delay must be integer ms (got ${t.delay})`);
      }
    }
  }

  if (!data.summary || typeof data.summary !== 'object') {
    errors.push('physics: missing summary object');
  }

  return errors;
}

/**
 * Validate components.json schema
 */
function validateComponentsSchema(data) {
  const errors = [];

  if (!data.components || typeof data.components !== 'object') {
    errors.push('components: missing components object');
  }
  if (!data.summary || typeof data.summary !== 'object') {
    errors.push('components: missing summary object');
  }

  return errors;
}

/**
 * Validate layout.json schema
 */
function validateLayoutSchema(data) {
  const errors = [];

  if (!data.breakpoints || typeof data.breakpoints !== 'object') {
    errors.push('layout: missing breakpoints object');
  }
  if (!data.grid || typeof data.grid !== 'object') {
    errors.push('layout: missing grid object');
  }

  // Check breakpoint values are integers
  if (data.breakpoints?.detected) {
    for (const bp of data.breakpoints.detected) {
      if (bp.value !== undefined && !isInteger(bp.value)) {
        errors.push(`layout: breakpoint value ${bp.value} must be integer`);
      }
    }
  }

  return errors;
}

/**
 * Validate voice.json schema
 */
function validateVoiceSchema(data) {
  const errors = [];

  if (!data.casing || typeof data.casing !== 'object') {
    errors.push('voice: missing casing object');
  }
  if (!data.copyLength || typeof data.copyLength !== 'object') {
    errors.push('voice: missing copyLength object');
  }
  if (!data.formality || typeof data.formality !== 'object') {
    errors.push('voice: missing formality object');
  }
  if (data.formality && (data.formality.score < 0 || data.formality.score > 100)) {
    errors.push('voice: formality.score must be 0-100');
  }

  return errors;
}

/**
 * Validate templates.json schema
 */
function validateTemplatesSchema(data) {
  const errors = [];

  if (!data.hero || typeof data.hero !== 'object') {
    errors.push('templates: missing hero object');
  }
  if (!Array.isArray(data.sections)) {
    errors.push('templates: missing sections array');
  }
  if (!data.archetype || typeof data.archetype !== 'object') {
    errors.push('templates: missing archetype object');
  }

  return errors;
}

/**
 * Validate accessibility.json schema
 */
function validateAccessibilitySchema(data) {
  const errors = [];

  if (!Array.isArray(data.violations)) {
    errors.push('accessibility: missing violations array');
  }
  if (data.score === undefined || data.score < 0 || data.score > 100) {
    errors.push('accessibility: score must be 0-100');
  }
  if (!data.wcagLevel || !['AA', 'A', 'fail', 'unknown'].includes(data.wcagLevel)) {
    errors.push('accessibility: wcagLevel must be AA, A, fail, or unknown');
  }

  return errors;
}

/**
 * Schema validators by file type
 */
const validators = {
  '00_meta.json': validateMetaSchema,
  '01_tokens.json': validateTokensSchema,
  '02_physics.json': validatePhysicsSchema,
  '03_components.json': validateComponentsSchema,
  '04_layout.json': validateLayoutSchema,
  '05_voice.json': validateVoiceSchema,
  '06_templates.json': validateTemplatesSchema,
  '07_accessibility.json': validateAccessibilitySchema,
};

/**
 * Validate a single output file
 * @param {string} filename - The filename (e.g., '00_meta.json')
 * @param {Object} data - The parsed JSON data
 * @returns {{ valid: boolean, errors: string[] }}
 */
export function validateOutputFile(filename, data) {
  const validator = validators[filename];
  if (!validator) {
    return { valid: true, errors: [] };
  }

  const errors = validator(data);
  return {
    valid: errors.length === 0,
    errors,
  };
}

/**
 * Validate all output files in a result object
 * @param {Object} result - Extraction result with all data
 * @returns {{ valid: boolean, errors: string[] }}
 */
export function validateAllOutputs(result) {
  const allErrors = [];

  if (result.meta) {
    const { errors } = validateOutputFile('00_meta.json', result.meta);
    allErrors.push(...errors);
  }
  if (result.tokens) {
    const { errors } = validateOutputFile('01_tokens.json', result.tokens);
    allErrors.push(...errors);
  }
  if (result.physics) {
    const { errors } = validateOutputFile('02_physics.json', result.physics);
    allErrors.push(...errors);
  }
  if (result.components) {
    const { errors } = validateOutputFile('03_components.json', result.components);
    allErrors.push(...errors);
  }
  if (result.layout) {
    const { errors } = validateOutputFile('04_layout.json', result.layout);
    allErrors.push(...errors);
  }
  if (result.voice) {
    const { errors } = validateOutputFile('05_voice.json', result.voice);
    allErrors.push(...errors);
  }
  if (result.templates) {
    const { errors } = validateOutputFile('06_templates.json', result.templates);
    allErrors.push(...errors);
  }
  if (result.accessibility) {
    const { errors } = validateOutputFile('07_accessibility.json', result.accessibility);
    allErrors.push(...errors);
  }

  return {
    valid: allErrors.length === 0,
    errors: allErrors,
  };
}
