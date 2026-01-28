/**
 * Component Extraction Module - PHASE-004
 *
 * Exports:
 * - extractComponentsFromPage: Main extraction function
 * - createEmptyComponents: Default empty structure
 * - scoreElement, classifyElements: CandidateScorer functions
 * - processIcons, deduplicateIcons: Icon processing functions
 */

export {
  extractComponentsFromPage,
  createEmptyComponents,
} from './componentExtractor.js';

export {
  scoreElement,
  classifyElements,
} from './candidateScorer.js';

export {
  extractIconsScript,
  processIcons,
  deduplicateIcons,
} from './iconExtractor.js';
