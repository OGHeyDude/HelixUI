/**
 * Icon Extractor - Extract SVG paths and icon font classes
 *
 * Extracts vector icons from:
 * - Inline SVG elements
 * - Icon font classes (Font Awesome, Material Icons, etc.)
 */

// Common icon font patterns
const ICON_FONT_PATTERNS = [
  // Font Awesome
  { prefix: 'fa-', family: 'fontawesome' },
  { prefix: 'fas ', family: 'fontawesome' },
  { prefix: 'far ', family: 'fontawesome' },
  { prefix: 'fab ', family: 'fontawesome' },
  { prefix: 'fal ', family: 'fontawesome' },
  { prefix: 'fad ', family: 'fontawesome' },

  // Material Icons
  { prefix: 'material-icons', family: 'material' },
  { prefix: 'material-symbols', family: 'material' },
  { prefix: 'mdi-', family: 'mdi' },

  // Bootstrap Icons
  { prefix: 'bi-', family: 'bootstrap' },
  { prefix: 'bi ', family: 'bootstrap' },

  // Feather Icons
  { prefix: 'feather-', family: 'feather' },

  // Heroicons
  { prefix: 'heroicon-', family: 'heroicons' },

  // Phosphor Icons
  { prefix: 'ph-', family: 'phosphor' },

  // Ionicons
  { prefix: 'ion-', family: 'ionicons' },

  // Simple Icons
  { prefix: 'si-', family: 'simple' },
];

// SVG size limits for icons (pixels)
const ICON_SIZE_LIMITS = {
  minWidth: 8,
  maxWidth: 128,
  minHeight: 8,
  maxHeight: 128,
};

/**
 * Browser-side script to extract icons from DOM
 * Run this in page.evaluate()
 */
export const extractIconsScript = `
(() => {
  const icons = {
    svg: [],
    fontIcons: [],
  };

  const ICON_FONT_PATTERNS = ${JSON.stringify(ICON_FONT_PATTERNS)};
  const SIZE_LIMITS = ${JSON.stringify(ICON_SIZE_LIMITS)};

  // Extract inline SVGs
  const svgElements = document.querySelectorAll('svg');
  for (const svg of svgElements) {
    const rect = svg.getBoundingClientRect();

    // Skip if not within icon size limits
    if (rect.width < SIZE_LIMITS.minWidth || rect.width > SIZE_LIMITS.maxWidth ||
        rect.height < SIZE_LIMITS.minHeight || rect.height > SIZE_LIMITS.maxHeight) {
      continue;
    }

    // Skip hidden SVGs
    const style = window.getComputedStyle(svg);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
      continue;
    }

    // Get unique selector
    let selector = '';
    if (svg.id) {
      selector = '#' + svg.id;
    } else if (svg.className) {
      selector = 'svg.' + (typeof svg.className === 'string' ? svg.className : svg.className.baseVal).split(' ').filter(Boolean).join('.');
    } else {
      // Generate path-based selector
      const path = [];
      let el = svg;
      while (el.parentElement) {
        const parent = el.parentElement;
        const siblings = Array.from(parent.children).filter(c => c.tagName === el.tagName);
        const index = siblings.indexOf(el);
        path.unshift(el.tagName.toLowerCase() + (siblings.length > 1 ? ':nth-of-type(' + (index + 1) + ')' : ''));
        el = parent;
        if (path.length > 4) break;
      }
      selector = path.join(' > ');
    }

    // Extract SVG content
    const paths = [];
    for (const pathEl of svg.querySelectorAll('path')) {
      const d = pathEl.getAttribute('d');
      if (d) {
        paths.push({
          d,
          fill: pathEl.getAttribute('fill') || 'currentColor',
          stroke: pathEl.getAttribute('stroke') || 'none',
        });
      }
    }

    // Also get circles, rects, etc.
    const shapes = [];
    for (const circle of svg.querySelectorAll('circle')) {
      shapes.push({
        type: 'circle',
        cx: circle.getAttribute('cx'),
        cy: circle.getAttribute('cy'),
        r: circle.getAttribute('r'),
      });
    }
    for (const rectEl of svg.querySelectorAll('rect')) {
      shapes.push({
        type: 'rect',
        x: rectEl.getAttribute('x'),
        y: rectEl.getAttribute('y'),
        width: rectEl.getAttribute('width'),
        height: rectEl.getAttribute('height'),
        rx: rectEl.getAttribute('rx'),
      });
    }

    const viewBox = svg.getAttribute('viewBox') || '';
    const fill = svg.getAttribute('fill') || style.fill || 'currentColor';

    icons.svg.push({
      selector,
      viewBox,
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      fill,
      paths,
      shapes,
      pathCount: paths.length,
      shapeCount: shapes.length,
    });
  }

  // Extract icon font elements
  const allElements = document.querySelectorAll('i, span, em');
  for (const el of allElements) {
    const className = el.className;
    if (typeof className !== 'string') continue;

    // Check for icon font patterns
    for (const pattern of ICON_FONT_PATTERNS) {
      if (className.includes(pattern.prefix)) {
        const rect = el.getBoundingClientRect();

        // Skip hidden or zero-size elements
        if (rect.width === 0 || rect.height === 0) continue;

        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') continue;

        // Extract the specific icon class
        const classes = className.split(' ').filter(Boolean);
        const iconClass = classes.find(c => c.startsWith(pattern.prefix.trim()));

        icons.fontIcons.push({
          selector: el.id ? '#' + el.id : el.tagName.toLowerCase() + '.' + classes.join('.'),
          family: pattern.family,
          iconClass: iconClass || classes.join(' '),
          fullClass: className,
          fontSize: style.fontSize,
          color: style.color,
          width: Math.round(rect.width),
          height: Math.round(rect.height),
        });
        break;
      }
    }
  }

  return icons;
})()
`;

/**
 * Process extracted icon data
 * @param {Object} rawIcons - Raw icon data from browser
 * @returns {Object} Processed icon data for output
 */
export function processIcons(rawIcons) {
  const result = {
    svg: [],
    fontIcons: [],
    summary: {
      totalSvg: 0,
      totalFontIcons: 0,
      fontFamilies: [],
    },
  };

  // Process SVG icons
  for (const svg of rawIcons.svg || []) {
    result.svg.push({
      selector: svg.selector,
      viewBox: svg.viewBox,
      dimensions: {
        width: svg.width,
        height: svg.height,
      },
      fill: svg.fill,
      paths: svg.paths,
      shapes: svg.shapes || [],
      complexity: svg.pathCount + (svg.shapeCount || 0),
    });
  }

  // Process font icons
  const fontFamilies = new Set();
  for (const icon of rawIcons.fontIcons || []) {
    fontFamilies.add(icon.family);
    result.fontIcons.push({
      selector: icon.selector,
      family: icon.family,
      class: icon.iconClass,
      style: {
        fontSize: icon.fontSize,
        color: icon.color,
      },
      dimensions: {
        width: icon.width,
        height: icon.height,
      },
    });
  }

  // Summary
  result.summary.totalSvg = result.svg.length;
  result.summary.totalFontIcons = result.fontIcons.length;
  result.summary.fontFamilies = Array.from(fontFamilies);

  return result;
}

/**
 * Deduplicate icons by content hash
 * @param {Object} icons - Processed icons
 * @returns {Object} Deduplicated icons with usage counts
 */
export function deduplicateIcons(icons) {
  const svgMap = new Map();
  const fontMap = new Map();

  // Dedupe SVGs by path content
  for (const svg of icons.svg) {
    const key = svg.paths.map(p => p.d).sort().join('|');
    if (svgMap.has(key)) {
      svgMap.get(key).usageCount++;
      svgMap.get(key).selectors.push(svg.selector);
    } else {
      svgMap.set(key, {
        ...svg,
        usageCount: 1,
        selectors: [svg.selector],
      });
    }
  }

  // Dedupe font icons by class
  for (const icon of icons.fontIcons) {
    const key = `${icon.family}:${icon.class}`;
    if (fontMap.has(key)) {
      fontMap.get(key).usageCount++;
      fontMap.get(key).selectors.push(icon.selector);
    } else {
      fontMap.set(key, {
        ...icon,
        usageCount: 1,
        selectors: [icon.selector],
      });
    }
  }

  return {
    svg: Array.from(svgMap.values()),
    fontIcons: Array.from(fontMap.values()),
    summary: {
      uniqueSvg: svgMap.size,
      uniqueFontIcons: fontMap.size,
      totalSvg: icons.summary.totalSvg,
      totalFontIcons: icons.summary.totalFontIcons,
      fontFamilies: icons.summary.fontFamilies,
    },
  };
}
