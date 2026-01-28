/**
 * Physics Extractor
 * Orchestrates interaction poking and transition capture
 *
 * NORTHSTAR: Goal 1 - Interaction Physics Engine
 * Captures 80%+ interactive element transitions
 */

import { getFindInteractiveElementsScript, jitter, getHoverPoint } from './interactionPoker.js';
import { processPhysicsData, createEmptyPhysics } from './physicsProcessor.js';

/**
 * Extract physics (transitions/animations) from page
 * @param {import('playwright').Page} page
 * @param {{ verbose?: boolean, maxElements?: number }} options
 * @returns {Promise<Object>}
 */
export async function extractPhysicsFromPage(page, options = {}) {
  const { verbose = false, maxElements = 50 } = options;

  try {
    // Find interactive elements
    const findScript = getFindInteractiveElementsScript();
    const elements = await page.evaluate(findScript);

    if (verbose) {
      console.log(`Found ${elements.length} interactive elements`);
    }

    // Limit to prevent excessive capture time
    const toCapture = elements
      .filter(el => el.hasTransition)
      .slice(0, maxElements);

    if (verbose) {
      console.log(`Capturing transitions for ${toCapture.length} elements with transitions`);
    }

    // Capture transitions for each element
    const capturedElements = [];

    for (const element of toCapture) {
      try {
        const captured = await captureElementTransitions(page, element, verbose);
        capturedElements.push({
          ...element,
          captured,
        });
      } catch (err) {
        // Graceful degradation - log but continue
        if (verbose) {
          console.log(`  Capture failed for ${element.selector}: ${err.message}`);
        }
        capturedElements.push({
          ...element,
          captured: null,
        });
      }

      // Jittered delay between elements for stealth
      await page.waitForTimeout(jitter(100, 0.3));
    }

    // Process captured data
    return processPhysicsData(capturedElements);
  } catch (err) {
    if (verbose) {
      console.log(`Physics extraction failed: ${err.message}`);
    }
    return createEmptyPhysics();
  }
}

/**
 * Capture transitions for a single element
 * @param {import('playwright').Page} page
 * @param {Object} element
 * @param {boolean} verbose
 * @returns {Promise<Object>}
 */
async function captureElementTransitions(page, element, verbose) {
  const captured = {};

  // Get base transition definition
  const baseTransition = await page.evaluate((selector) => {
    const el = document.querySelector(selector);
    if (!el) return null;

    const style = getComputedStyle(el);
    const properties = style.transitionProperty.split(',').map(p => p.trim());
    const durations = style.transitionDuration.split(',').map(d => d.trim());
    const delays = style.transitionDelay.split(',').map(d => d.trim());
    const timings = style.transitionTimingFunction.split(/,(?![^(]*\))/).map(t => t.trim());

    const parseTime = (timeStr) => {
      const match = timeStr.match(/^([\d.]+)(s|ms)?$/);
      if (!match) return 0;
      const value = parseFloat(match[1]);
      const unit = match[2] || 'ms';
      return Math.round(unit === 's' ? value * 1000 : value);
    };

    if (properties.includes('all')) {
      return {
        mode: 'all',
        duration: parseTime(durations[0]),
        delay: parseTime(delays[0]),
        timing: timings[0],
      };
    }

    return {
      mode: 'specific',
      duration: parseTime(durations[0] || '0s'),
      delay: parseTime(delays[0] || '0s'),
      timing: timings[0] || 'ease',
    };
  }, element.selector);

  // Capture hover state
  try {
    const hoverPoint = getHoverPoint(element.rect);

    // Move to element
    await page.mouse.move(hoverPoint.x, hoverPoint.y, {
      steps: 5,
    });

    // Wait for transition to complete
    const transitionDuration = baseTransition?.duration || 300;
    await page.waitForTimeout(transitionDuration + 50);

    // Capture style difference
    const hoverDiff = await page.evaluate(({ selector, baseStyles }) => {
      const el = document.querySelector(selector);
      if (!el) return null;

      const currentStyle = getComputedStyle(el);
      const diff = {};

      const trackedProps = [
        'opacity', 'transform', 'backgroundColor', 'color',
        'borderColor', 'boxShadow', 'scale'
      ];

      for (const prop of trackedProps) {
        const current = currentStyle[prop];
        const base = baseStyles[prop];
        if (current !== base) {
          diff[prop] = { from: base, to: current };
        }
      }

      return diff;
    }, { selector: element.selector, baseStyles: element.baseStyles });

    captured.hover = {
      transition: baseTransition,
      diff: hoverDiff,
    };

    // Move away to reset state
    await page.mouse.move(0, 0);
    await page.waitForTimeout(jitter(100));
  } catch (err) {
    captured.hover = null;
  }

  // Capture focus state (for focusable elements)
  if (['button', 'input', 'link'].includes(element.type)) {
    try {
      // Focus element
      await page.focus(element.selector);
      await page.waitForTimeout(jitter(150));

      const focusDiff = await page.evaluate(({ selector, baseStyles }) => {
        const el = document.querySelector(selector);
        if (!el) return null;

        const currentStyle = getComputedStyle(el);
        const diff = {};

        const trackedProps = [
          'opacity', 'transform', 'backgroundColor', 'color',
          'borderColor', 'boxShadow', 'outline', 'outlineColor'
        ];

        for (const prop of trackedProps) {
          const current = currentStyle[prop];
          const base = baseStyles[prop];
          if (current !== base) {
            diff[prop] = { from: base, to: current };
          }
        }

        return diff;
      }, { selector: element.selector, baseStyles: element.baseStyles });

      captured.focus = {
        transition: baseTransition,
        diff: focusDiff,
      };

      // Blur to reset
      await page.evaluate(() => {
        if (document.activeElement) {
          document.activeElement.blur();
        }
      });
      await page.waitForTimeout(jitter(50));
    } catch (err) {
      captured.focus = null;
    }
  }

  // Capture active state (mouse down)
  try {
    const activePoint = getHoverPoint(element.rect);

    await page.mouse.move(activePoint.x, activePoint.y);
    await page.mouse.down();
    await page.waitForTimeout(jitter(100));

    const activeDiff = await page.evaluate(({ selector, baseStyles }) => {
      const el = document.querySelector(selector);
      if (!el) return null;

      const currentStyle = getComputedStyle(el);
      const diff = {};

      const trackedProps = [
        'opacity', 'transform', 'backgroundColor', 'color',
        'borderColor', 'boxShadow', 'scale'
      ];

      for (const prop of trackedProps) {
        const current = currentStyle[prop];
        const base = baseStyles[prop];
        if (current !== base) {
          diff[prop] = { from: base, to: current };
        }
      }

      return diff;
    }, { selector: element.selector, baseStyles: element.baseStyles });

    captured.active = {
      transition: baseTransition,
      diff: activeDiff,
    };

    await page.mouse.up();
    await page.waitForTimeout(jitter(50));
  } catch (err) {
    captured.active = null;
  }

  return captured;
}

export { createEmptyPhysics };
