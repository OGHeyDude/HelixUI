/**
 * Transition capture
 * Browser-side script to capture CSS transition values
 *
 * NORTHSTAR: Goal 1 - Deterministic Output
 * All durations as integer milliseconds
 */

/**
 * Script to inject for capturing element transitions
 * @returns {Function}
 */
export const captureTransitionsScript = () => {
  return (selector) => {
    const element = document.querySelector(selector);
    if (!element) return null;

    const style = getComputedStyle(element);

    // Get transition properties
    const properties = style.transitionProperty.split(',').map(p => p.trim());
    const durations = style.transitionDuration.split(',').map(d => d.trim());
    const delays = style.transitionDelay.split(',').map(d => d.trim());
    const timings = style.transitionTimingFunction.split(/,(?![^(]*\))/).map(t => t.trim());

    // Parse duration string to milliseconds
    const parseTime = (timeStr) => {
      const match = timeStr.match(/^([\d.]+)(s|ms)?$/);
      if (!match) return 0;
      const value = parseFloat(match[1]);
      const unit = match[2] || 'ms';
      return Math.round(unit === 's' ? value * 1000 : value);
    };

    // Build transition list
    const transitions = [];
    for (let i = 0; i < properties.length; i++) {
      const prop = properties[i];
      if (prop === 'all' || prop === 'none') continue;

      transitions.push({
        property: prop,
        duration: parseTime(durations[i % durations.length]),
        delay: parseTime(delays[i % delays.length]),
        timing: timings[i % timings.length],
      });
    }

    // Handle 'all' property
    if (properties.includes('all')) {
      const duration = parseTime(durations[0]);
      const delay = parseTime(delays[0]);
      const timing = timings[0];

      return {
        mode: 'all',
        duration,
        delay,
        timing,
        transitions: [],
      };
    }

    return {
      mode: 'specific',
      transitions,
    };
  };
};

/**
 * Script to capture style differences between states
 * @returns {Function}
 */
export const captureStyleDiffScript = () => {
  return (selector, baseStyles) => {
    const element = document.querySelector(selector);
    if (!element) return null;

    const currentStyle = getComputedStyle(element);
    const diff = {};

    // Properties we care about for transitions
    const trackedProps = [
      'opacity',
      'transform',
      'backgroundColor',
      'color',
      'borderColor',
      'boxShadow',
      'width',
      'height',
      'padding',
      'margin',
      'scale',
      'translateX',
      'translateY',
    ];

    for (const prop of trackedProps) {
      const current = currentStyle[prop];
      const base = baseStyles[prop];

      if (current !== base) {
        diff[prop] = {
          from: base,
          to: current,
        };
      }
    }

    return diff;
  };
};

/**
 * Get stringified scripts for page.evaluate
 */
export function getCaptureTransitionsScript() {
  return `(${captureTransitionsScript.toString()})()`;
}

export function getCaptureStyleDiffScript() {
  return `(${captureStyleDiffScript.toString()})()`;
}
