/**
 * Browser-side DOM traversal script for style aggregation
 * Runs inside page.evaluate (browser context)
 *
 * NORTHSTAR: Goal 1 - Extract Design Tokens
 * Risk R1 mitigation: Heavy lifting inside browser context
 */

/**
 * Script to inject into page for style aggregation
 * Returns serializable data (no Maps/Sets)
 * @returns {Object} Raw aggregated style data
 */
export const aggregateStylesScript = () => {
  const colorMap = new Map();
  const typographyMap = new Map();
  const spacingMap = new Map();
  const radiusMap = new Map();
  const shadowMap = new Map();

  const isVisible = (el) => {
    const style = getComputedStyle(el);
    return (
      style.display !== 'none' &&
      style.visibility !== 'hidden' &&
      style.opacity !== '0' &&
      el.getBoundingClientRect().width > 0
    );
  };

  const isHeadingElement = (el) => {
    return /^H[1-6]$/.test(el.tagName);
  };

  const addColor = (value, context) => {
    if (!value || value === 'transparent' || value === 'rgba(0, 0, 0, 0)') return;
    const key = `${value}:${context}`;
    const existing = colorMap.get(key);
    if (existing) {
      existing.count++;
    } else {
      colorMap.set(key, { context, count: 1 });
    }
  };

  const addTypography = (style, isHeading) => {
    const key = [
      style.fontFamily,
      style.fontSize,
      style.fontWeight,
      style.lineHeight,
      style.letterSpacing,
    ].join('|');

    const existing = typographyMap.get(key);
    if (existing) {
      existing.count++;
    } else {
      typographyMap.set(key, {
        data: {
          fontFamily: style.fontFamily,
          fontSize: style.fontSize,
          fontWeight: style.fontWeight,
          lineHeight: style.lineHeight,
          letterSpacing: style.letterSpacing,
          isHeading,
        },
        count: 1,
      });
    }
  };

  const addSpacing = (value, context) => {
    if (!value || value === '0px' || value === 'auto' || value === 'normal') return;
    const key = `${value}:${context}`;
    const existing = spacingMap.get(key);
    if (existing) {
      existing.count++;
    } else {
      spacingMap.set(key, { context, count: 1 });
    }
  };

  const addRadius = (value) => {
    if (!value || value === '0px') return;
    radiusMap.set(value, (radiusMap.get(value) || 0) + 1);
  };

  const addShadow = (value) => {
    if (!value || value === 'none') return;
    shadowMap.set(value, (shadowMap.get(value) || 0) + 1);
  };

  // Traverse all visible elements
  const elements = document.querySelectorAll('*');

  for (const el of elements) {
    if (!isVisible(el)) continue;

    const style = getComputedStyle(el);

    // Colors
    addColor(style.backgroundColor, 'background');
    addColor(style.color, 'text');
    addColor(style.borderTopColor, 'border');
    addColor(style.borderRightColor, 'border');
    addColor(style.borderBottomColor, 'border');
    addColor(style.borderLeftColor, 'border');

    // Typography (only for text-containing elements)
    if (el.textContent && el.textContent.trim()) {
      addTypography(style, isHeadingElement(el));
    }

    // Spacing
    addSpacing(style.marginTop, 'margin');
    addSpacing(style.marginRight, 'margin');
    addSpacing(style.marginBottom, 'margin');
    addSpacing(style.marginLeft, 'margin');
    addSpacing(style.paddingTop, 'padding');
    addSpacing(style.paddingRight, 'padding');
    addSpacing(style.paddingBottom, 'padding');
    addSpacing(style.paddingLeft, 'padding');
    addSpacing(style.gap, 'gap');

    // Border radius
    addRadius(style.borderTopLeftRadius);
    addRadius(style.borderTopRightRadius);
    addRadius(style.borderBottomLeftRadius);
    addRadius(style.borderBottomRightRadius);

    // Shadows
    addShadow(style.boxShadow);
  }

  // Convert Maps to arrays for serialization
  const colors = [];
  for (const [key, data] of colorMap) {
    const [value] = key.split(':');
    colors.push({
      value,
      context: data.context,
      count: data.count,
    });
  }

  const typography = [];
  for (const [, entry] of typographyMap) {
    typography.push({
      ...entry.data,
      count: entry.count,
    });
  }

  const spacing = [];
  for (const [key, data] of spacingMap) {
    const [value] = key.split(':');
    spacing.push({
      value,
      context: data.context,
      count: data.count,
    });
  }

  const borderRadius = [];
  for (const [value, count] of radiusMap) {
    borderRadius.push({ value, count });
  }

  const shadows = [];
  for (const [value, count] of shadowMap) {
    shadows.push({ value, count });
  }

  return { colors, typography, spacing, borderRadius, shadows };
};

/**
 * Stringified version for page.evaluate
 * @returns {string}
 */
export function getAggregateStylesScript() {
  return `(${aggregateStylesScript.toString()})()`;
}
