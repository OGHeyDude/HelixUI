/**
 * Layout Extraction Module - PHASE-004
 *
 * Exports:
 * - extractMediaQueriesScript, parseBreakpoints, categorizeBreakpoints, extractBreakpoints, summarizeBreakpoints: Media query functions
 * - extractGridDataScript, analyzeGridData, detectContainers: Grid detection functions
 * - extractLayoutFromPage, createEmptyLayout: Main extraction functions
 * - LAYOUT_SCHEMA, validateLayout, isValidBreakpoint, isValidGrid, isValidRegion: Validation functions
 */

export {
  extractMediaQueriesScript,
  parseBreakpoints,
  categorizeBreakpoints,
  extractBreakpoints,
  summarizeBreakpoints,
} from './mediaQueryParser.js';

export {
  extractGridDataScript,
  analyzeGridData,
  detectContainers,
} from './gridDetector.js';

export {
  extractLayoutFromPage,
  createEmptyLayout,
} from './layoutExtractor.js';

export {
  LAYOUT_SCHEMA,
  validateLayout,
  isValidBreakpoint,
  isValidGrid,
  isValidRegion,
} from './schema.js';
