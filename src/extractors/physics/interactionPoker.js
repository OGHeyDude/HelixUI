/**
 * Interaction Poker
 * Identifies interactive elements and triggers state changes
 *
 * NORTHSTAR: Goal 1 - Interaction Physics Engine
 * Human-like timing jitter for stealth
 */

/**
 * Browser script to find interactive elements
 * @returns {Function}
 */
export const findInteractiveElementsScript = () => {
  const elements = [];
  const seen = new Set();

  // Interactive selectors
  const selectors = [
    'button',
    'a[href]',
    'input',
    'select',
    'textarea',
    '[role="button"]',
    '[tabindex]',
    '[onclick]',
    '.btn',
    '.button',
    '[class*="btn"]',
    '[class*="button"]',
  ];

  // Find elements matching selectors
  for (const selector of selectors) {
    const found = document.querySelectorAll(selector);
    for (const el of found) {
      // Skip hidden elements
      const style = getComputedStyle(el);
      if (
        style.display === 'none' ||
        style.visibility === 'hidden' ||
        style.opacity === '0'
      ) {
        continue;
      }

      // Skip off-screen elements
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      if (rect.bottom < 0 || rect.top > window.innerHeight) continue;

      // Create unique key
      const key = `${el.tagName}|${el.className}|${rect.x}|${rect.y}`;
      if (seen.has(key)) continue;
      seen.add(key);

      // Get computed styles for base state
      const baseStyles = {
        opacity: style.opacity,
        transform: style.transform,
        backgroundColor: style.backgroundColor,
        color: style.color,
        borderColor: style.borderColor,
        boxShadow: style.boxShadow,
        width: style.width,
        height: style.height,
        padding: style.padding,
        margin: style.margin,
      };

      // Generate selector for this element
      let uniqueSelector = '';
      if (el.id) {
        uniqueSelector = `#${el.id}`;
      } else {
        // Build path selector
        const path = [];
        let current = el;
        while (current && current !== document.body) {
          let selector = current.tagName.toLowerCase();
          if (current.className && typeof current.className === 'string') {
            const classes = current.className.trim().split(/\s+/).slice(0, 2);
            if (classes.length > 0 && classes[0]) {
              selector += '.' + classes.join('.');
            }
          }
          path.unshift(selector);
          current = current.parentElement;
        }
        uniqueSelector = path.join(' > ');
      }

      elements.push({
        selector: uniqueSelector,
        tag: el.tagName.toLowerCase(),
        type: getElementType(el),
        rect: {
          x: Math.round(rect.x),
          y: Math.round(rect.y),
          width: Math.round(rect.width),
          height: Math.round(rect.height),
        },
        baseStyles,
        hasTransition: style.transitionDuration !== '0s',
      });
    }
  }

  function getElementType(el) {
    if (el.tagName === 'BUTTON' || el.getAttribute('role') === 'button') {
      return 'button';
    }
    if (el.tagName === 'A') return 'link';
    if (el.tagName === 'INPUT') return 'input';
    if (el.className && el.className.includes && (
      el.className.includes('card') ||
      el.className.includes('Card')
    )) {
      return 'card';
    }
    return 'interactive';
  }

  return elements;
};

/**
 * Get stringified script for page.evaluate
 */
export function getFindInteractiveElementsScript() {
  return `(${findInteractiveElementsScript.toString()})()`;
}

/**
 * Add jitter to timing for human-like behavior
 * @param {number} baseMs - Base milliseconds
 * @param {number} variance - Variance percentage (0-1)
 * @returns {number}
 */
export function jitter(baseMs, variance = 0.2) {
  const variation = baseMs * variance;
  return Math.round(baseMs + (Math.random() - 0.5) * 2 * variation);
}

/**
 * Generate hover coordinates with slight randomness
 * @param {{ x: number, y: number, width: number, height: number }} rect
 * @returns {{ x: number, y: number }}
 */
export function getHoverPoint(rect) {
  // Aim for center with slight randomness
  const offsetX = (Math.random() - 0.5) * rect.width * 0.3;
  const offsetY = (Math.random() - 0.5) * rect.height * 0.3;

  return {
    x: Math.round(rect.x + rect.width / 2 + offsetX),
    y: Math.round(rect.y + rect.height / 2 + offsetY),
  };
}
