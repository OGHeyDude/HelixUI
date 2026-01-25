/**
 * Generate 00_meta.json - Extraction metadata
 *
 * Contains:
 * - Source URL and final URL (after redirects)
 * - Extraction timestamp
 * - Viewport dimensions
 * - Extraction duration
 * - Bot detection status
 * - Review warnings
 */

/**
 * Create metadata object for extraction
 */
export function createMeta(options) {
  const {
    sourceUrl,
    finalUrl,
    viewport,
    userAgent,
    blocked,
    startTime,
    endTime,
    warnings = []
  } = options;

  const duration = endTime - startTime;

  return {
    version: '1.0',
    extraction: {
      source_url: sourceUrl,
      final_url: finalUrl,
      timestamp: new Date(startTime).toISOString(),
      duration_ms: duration,
      viewport: {
        width: viewport.width,
        height: viewport.height
      },
      user_agent: userAgent
    },
    status: {
      success: !blocked,
      blocked: blocked,
      partial_data: blocked && warnings.length > 0
    },
    warnings: warnings,
    files: {
      tokens: '01_tokens.json',
      components: '02_components.json',
      layout: '03_layout.json',
      voice: '04_voice.json',
      templates: '05_templates.json',
      review: '99_review.json'
    }
  };
}

/**
 * Validate meta object structure
 */
export function validateMeta(meta) {
  const errors = [];

  if (!meta.version) {
    errors.push('Missing version');
  }

  if (!meta.extraction?.source_url) {
    errors.push('Missing source_url');
  }

  if (!meta.extraction?.timestamp) {
    errors.push('Missing timestamp');
  }

  if (typeof meta.extraction?.duration_ms !== 'number') {
    errors.push('duration_ms must be an integer');
  }

  if (!Number.isInteger(meta.extraction?.duration_ms)) {
    errors.push('duration_ms must be an integer (no floats)');
  }

  if (!meta.extraction?.viewport?.width || !meta.extraction?.viewport?.height) {
    errors.push('Missing viewport dimensions');
  }

  return {
    valid: errors.length === 0,
    errors
  };
}
