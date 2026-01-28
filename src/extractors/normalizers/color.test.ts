/**
 * Tests for color normalization utilities
 * Following TDD approach: test behavior, edge cases, and deterministic output
 */

import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import {
  parseColor,
  rgbaToHex,
  rgbaToString,
  normalizeColor,
  hasTransparency,
  type RGBA,
} from './color.js';

describe('parseColor', () => {
  test('returns null for invalid inputs', () => {
    assert.equal(parseColor(''), null);
    assert.equal(parseColor('   '), null);
    assert.equal(parseColor('invalid'), null);
    assert.equal(parseColor('transparent'), null);
    assert.equal(parseColor('rgba(0, 0, 0, 0)'), null);
  });

  test('parses 3-digit hex colors', () => {
    const result = parseColor('#abc');
    assert.deepEqual(result, { r: 170, g: 187, b: 204, a: 255 });
  });

  test('parses 4-digit hex colors with alpha', () => {
    const result = parseColor('#abcd');
    assert.deepEqual(result, { r: 170, g: 187, b: 204, a: 221 });
  });

  test('parses 6-digit hex colors', () => {
    const result = parseColor('#ff5733');
    assert.deepEqual(result, { r: 255, g: 87, b: 51, a: 255 });
  });

  test('parses 8-digit hex colors with alpha', () => {
    const result = parseColor('#ff573380');
    assert.deepEqual(result, { r: 255, g: 87, b: 51, a: 128 });
  });

  test('parses legacy rgb() syntax', () => {
    const result = parseColor('rgb(255, 128, 64)');
    assert.deepEqual(result, { r: 255, g: 128, b: 64, a: 255 });
  });

  test('parses legacy rgba() syntax', () => {
    const result = parseColor('rgba(255, 128, 64, 0.5)');
    assert.deepEqual(result, { r: 255, g: 128, b: 64, a: 128 });
  });

  test('parses modern rgb() syntax with slashes', () => {
    const result = parseColor('rgb(255 128 64 / 0.5)');
    assert.deepEqual(result, { r: 255, g: 128, b: 64, a: 128 });
  });

  test('parses hsl() colors', () => {
    // hsl(0, 100%, 50%) = red
    const result = parseColor('hsl(0, 100%, 50%)');
    assert.deepEqual(result, { r: 255, g: 0, b: 0, a: 255 });
  });

  test('parses hsla() colors with alpha', () => {
    // hsla(120, 100%, 50%, 0.5) = green with 50% alpha
    const result = parseColor('hsla(120, 100%, 50%, 0.5)');
    assert.deepEqual(result, { r: 0, g: 255, b: 0, a: 128 });
  });

  test('parses modern hsl() syntax with slashes', () => {
    // hsl(240 100% 50% / 0.5) = blue with 50% alpha
    const result = parseColor('hsl(240 100% 50% / 0.5)');
    assert.deepEqual(result, { r: 0, g: 0, b: 255, a: 128 });
  });

  test('parses named colors', () => {
    assert.deepEqual(parseColor('red'), { r: 255, g: 0, b: 0, a: 255 });
    assert.deepEqual(parseColor('white'), { r: 255, g: 255, b: 255, a: 255 });
    assert.deepEqual(parseColor('black'), { r: 0, g: 0, b: 0, a: 255 });
    assert.deepEqual(parseColor('blue'), { r: 0, g: 0, b: 255, a: 255 });
  });

  test('is case-insensitive', () => {
    const lower = parseColor('rgb(255, 128, 64)');
    const upper = parseColor('RGB(255, 128, 64)');
    assert.deepEqual(lower, upper);
  });

  test('handles whitespace', () => {
    const result = parseColor('  rgb( 255 , 128 , 64 )  ');
    assert.deepEqual(result, { r: 255, g: 128, b: 64, a: 255 });
  });
});

describe('rgbaToHex', () => {
  test('converts opaque color to 6-digit hex', () => {
    const rgba: RGBA = { r: 255, g: 87, b: 51, a: 255 };
    assert.equal(rgbaToHex(rgba), '#ff5733');
  });

  test('converts transparent color to 8-digit hex', () => {
    const rgba: RGBA = { r: 255, g: 87, b: 51, a: 128 };
    assert.equal(rgbaToHex(rgba), '#ff573380');
  });

  test('handles black color', () => {
    const rgba: RGBA = { r: 0, g: 0, b: 0, a: 255 };
    assert.equal(rgbaToHex(rgba), '#000000');
  });

  test('handles white color', () => {
    const rgba: RGBA = { r: 255, g: 255, b: 255, a: 255 };
    assert.equal(rgbaToHex(rgba), '#ffffff');
  });

  test('pads single-digit hex values', () => {
    const rgba: RGBA = { r: 1, g: 2, b: 3, a: 255 };
    assert.equal(rgbaToHex(rgba), '#010203');
  });
});

describe('rgbaToString', () => {
  test('converts opaque color to rgb() string', () => {
    const rgba: RGBA = { r: 255, g: 128, b: 64, a: 255 };
    assert.equal(rgbaToString(rgba), 'rgb(255, 128, 64)');
  });

  test('converts transparent color to rgba() string', () => {
    const rgba: RGBA = { r: 255, g: 128, b: 64, a: 128 };
    assert.equal(rgbaToString(rgba), 'rgba(255, 128, 64, 0.5)');
  });

  test('rounds alpha to 2 decimal places', () => {
    const rgba: RGBA = { r: 255, g: 128, b: 64, a: 85 }; // 85/255 ≈ 0.33
    assert.equal(rgbaToString(rgba), 'rgba(255, 128, 64, 0.33)');
  });

  test('handles fully transparent (alpha = 0)', () => {
    const rgba: RGBA = { r: 255, g: 128, b: 64, a: 0 };
    assert.equal(rgbaToString(rgba), 'rgba(255, 128, 64, 0)');
  });
});

describe('normalizeColor', () => {
  test('normalizes hex to lowercase hex', () => {
    assert.equal(normalizeColor('#FF5733'), '#ff5733');
    assert.equal(normalizeColor('#ABC'), '#aabbcc');
  });

  test('normalizes rgb to hex', () => {
    assert.equal(normalizeColor('rgb(255, 87, 51)'), '#ff5733');
  });

  test('normalizes rgba with transparency to rgba string', () => {
    assert.equal(normalizeColor('rgba(255, 87, 51, 0.5)'), 'rgba(255, 87, 51, 0.5)');
  });

  test('normalizes named colors to hex', () => {
    assert.equal(normalizeColor('red'), '#ff0000');
    assert.equal(normalizeColor('white'), '#ffffff');
    assert.equal(normalizeColor('black'), '#000000');
  });

  test('normalizes hsl to hex', () => {
    // hsl(0, 100%, 50%) = red = #ff0000
    assert.equal(normalizeColor('hsl(0, 100%, 50%)'), '#ff0000');
  });

  test('returns null for invalid colors', () => {
    assert.equal(normalizeColor('invalid'), null);
    assert.equal(normalizeColor('transparent'), null);
    assert.equal(normalizeColor(''), null);
  });

  test('produces deterministic output for same input', () => {
    const inputs = [
      '#FF5733',
      'rgb(255, 87, 51)',
      'hsl(11, 100%, 60%)', // Approximately #FF5733
    ];

    // All should normalize to the same hex or very close
    const result1 = normalizeColor(inputs[0]);
    const result2 = normalizeColor(inputs[1]);

    assert.equal(result1, '#ff5733');
    assert.equal(result2, '#ff5733');
  });
});

describe('hasTransparency', () => {
  test('returns true for colors with alpha < 1', () => {
    assert.equal(hasTransparency('rgba(255, 0, 0, 0.5)'), true);
    assert.equal(hasTransparency('#ff000080'), true);
  });

  test('returns false for opaque colors', () => {
    assert.equal(hasTransparency('#ff0000'), false);
    assert.equal(hasTransparency('rgb(255, 0, 0)'), false);
    assert.equal(hasTransparency('rgba(255, 0, 0, 1)'), false);
  });

  test('returns false for invalid colors', () => {
    assert.equal(hasTransparency('invalid'), false);
    assert.equal(hasTransparency('transparent'), false);
  });
});

describe('Integration: RGB to Hex conversion', () => {
  test('converts rgb(255, 255, 255) to #ffffff', () => {
    assert.equal(normalizeColor('rgb(255, 255, 255)'), '#ffffff');
  });

  test('converts rgb(0, 0, 0) to #000000', () => {
    assert.equal(normalizeColor('rgb(0, 0, 0)'), '#000000');
  });

  test('converts rgb(255, 0, 0) to #ff0000', () => {
    assert.equal(normalizeColor('rgb(255, 0, 0)'), '#ff0000');
  });

  test('converts rgba(255, 0, 0, 0) to rgba string (fully transparent)', () => {
    assert.equal(normalizeColor('rgba(255, 0, 0, 0)'), 'rgba(255, 0, 0, 0)');
  });

  test('converts rgba(128, 128, 128, 0.5) to rgba string', () => {
    assert.equal(normalizeColor('rgba(128, 128, 128, 0.5)'), 'rgba(128, 128, 128, 0.5)');
  });
});

describe('Edge cases', () => {
  test('handles hex with invalid characters', () => {
    assert.equal(parseColor('#gggggg'), null);
  });

  test('handles hex with wrong length', () => {
    assert.equal(parseColor('#ff'), null);
    assert.equal(parseColor('#fffff'), null);
  });

  test('handles rgb with missing values', () => {
    assert.equal(parseColor('rgb(255, 128)'), null);
  });

  test('handles hsl with extreme values', () => {
    // Should handle hue wrapping (360+ degrees)
    const result1 = parseColor('hsl(0, 100%, 50%)');
    const result2 = parseColor('hsl(360, 100%, 50%)');
    // Both should be red
    assert.deepEqual(result1, result2);
  });

  test('handles decimal rgb values', () => {
    const result = parseColor('rgb(255.7, 128.3, 64.9)');
    // Should round to integers
    assert.deepEqual(result, { r: 256, g: 128, b: 65, a: 255 });
  });
});
