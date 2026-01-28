/**
 * Physics processor
 * Normalizes captured transition/animation data
 *
 * NORTHSTAR: Goal 1 - Deterministic Output
 * All durations as integer milliseconds
 */

import { parseEasing, getEasingCategory } from './easingParser.js';

/**
 * Process captured transition data into normalized schema
 * @param {Array} capturedElements - Elements with captured state changes
 * @returns {Object} Normalized physics schema
 */
export function processPhysicsData(capturedElements) {
  const transitions = [];
  const animations = [];
  const patterns = new Map();

  for (const element of capturedElements) {
    if (!element.captured) continue;

    // Process hover transitions
    if (element.captured.hover) {
      const processed = processTransition(element, 'hover');
      if (processed) {
        transitions.push(processed);
        trackPattern(patterns, processed);
      }
    }

    // Process focus transitions
    if (element.captured.focus) {
      const processed = processTransition(element, 'focus');
      if (processed) {
        transitions.push(processed);
        trackPattern(patterns, processed);
      }
    }

    // Process active transitions
    if (element.captured.active) {
      const processed = processTransition(element, 'active');
      if (processed) {
        transitions.push(processed);
        trackPattern(patterns, processed);
      }
    }
  }

  // Convert patterns to array
  const commonPatterns = Array.from(patterns.entries())
    .filter(([, count]) => count >= 2)
    .map(([key]) => parsePatternKey(key))
    .sort((a, b) => b.frequency - a.frequency);

  return {
    transitions,
    animations,
    patterns: commonPatterns,
    summary: {
      totalElements: capturedElements.length,
      elementsWithTransitions: transitions.length,
      captureRate: capturedElements.length > 0
        ? Math.round((transitions.length / capturedElements.length) * 100)
        : 0,
    },
  };
}

/**
 * Process a single transition capture
 * @param {Object} element
 * @param {'hover' | 'focus' | 'active'} trigger
 * @returns {Object | null}
 */
function processTransition(element, trigger) {
  const capture = element.captured[trigger];
  if (!capture || !capture.diff || Object.keys(capture.diff).length === 0) {
    return null;
  }

  const transition = capture.transition || {};
  const duration = transition.duration || 0;
  const delay = transition.delay || 0;

  // Skip if no meaningful transition
  if (duration === 0 && Object.keys(capture.diff).length === 0) {
    return null;
  }

  const easing = parseEasing(transition.timing || 'ease');

  return {
    trigger,
    elementType: element.type,
    selector: element.selector,
    duration,  // Already integer ms
    delay,     // Already integer ms
    easing,    // [n,n,n,n] array
    easingCategory: getEasingCategory(easing),
    properties: Object.keys(capture.diff),
    changes: normalizeChanges(capture.diff),
  };
}

/**
 * Normalize CSS value changes
 * @param {Object} diff
 * @returns {Object}
 */
function normalizeChanges(diff) {
  const normalized = {};

  for (const [prop, change] of Object.entries(diff)) {
    normalized[prop] = {
      from: normalizeValue(prop, change.from),
      to: normalizeValue(prop, change.to),
    };
  }

  return normalized;
}

/**
 * Normalize a CSS value based on property type
 * @param {string} prop
 * @param {string} value
 * @returns {string | number}
 */
function normalizeValue(prop, value) {
  if (value === undefined || value === null) return null;

  // Opacity to number
  if (prop === 'opacity') {
    return Math.round(parseFloat(value) * 100) / 100;
  }

  // Keep transform as string
  if (prop === 'transform') {
    return value === 'none' ? null : value;
  }

  // Keep colors as string
  if (prop.toLowerCase().includes('color') || prop === 'boxShadow') {
    return value;
  }

  // Dimension values - parse to integer px
  const pxMatch = value.match && value.match(/^([\d.]+)px$/);
  if (pxMatch) {
    return Math.round(parseFloat(pxMatch[1]));
  }

  return value;
}

/**
 * Track pattern frequency
 * @param {Map} patterns
 * @param {Object} transition
 */
function trackPattern(patterns, transition) {
  const key = `${transition.duration}|${transition.easing.join(',')}|${transition.properties.sort().join(',')}`;
  patterns.set(key, (patterns.get(key) || 0) + 1);
}

/**
 * Parse pattern key back to object
 * @param {string} key
 * @returns {Object}
 */
function parsePatternKey(key) {
  const [duration, easing, properties] = key.split('|');
  return {
    duration: parseInt(duration, 10),
    easing: easing.split(',').map(Number),
    properties: properties.split(','),
    frequency: 1,  // Will be updated by caller
  };
}

/**
 * Create empty physics schema (for fallback)
 * @returns {Object}
 */
export function createEmptyPhysics() {
  return {
    transitions: [],
    animations: [],
    patterns: [],
    summary: {
      totalElements: 0,
      elementsWithTransitions: 0,
      captureRate: 0,
    },
  };
}
