/**
 * Voice Extractor - PHASE-006
 *
 * Extracts text voice patterns from a page:
 * - Casing patterns (Title Case, sentence case, ALL CAPS)
 * - Copy length distribution
 * - Contractions usage
 * - Emoji presence
 * - Punctuation patterns
 * - Formality indicators
 */

/**
 * Browser-side script to collect visible text content
 */
const collectTextScript = `
(() => {
  const textNodes = [];
  const maxNodes = 500;

  // Walk the DOM and collect text from visible elements
  const walker = document.createTreeWalker(
    document.body,
    NodeFilter.SHOW_TEXT,
    {
      acceptNode: (node) => {
        const parent = node.parentElement;
        if (!parent) return NodeFilter.FILTER_REJECT;

        // Skip script, style, and hidden elements
        const tag = parent.tagName.toLowerCase();
        if (['script', 'style', 'noscript', 'iframe'].includes(tag)) {
          return NodeFilter.FILTER_REJECT;
        }

        const style = window.getComputedStyle(parent);
        if (style.display === 'none' || style.visibility === 'hidden') {
          return NodeFilter.FILTER_REJECT;
        }

        const text = node.textContent.trim();
        if (text.length < 2) return NodeFilter.FILTER_REJECT;

        return NodeFilter.FILTER_ACCEPT;
      }
    }
  );

  while (walker.nextNode() && textNodes.length < maxNodes) {
    const text = walker.currentNode.textContent.trim();
    const parent = walker.currentNode.parentElement;

    textNodes.push({
      text,
      tagName: parent.tagName,
      isHeading: /^H[1-6]$/.test(parent.tagName),
      isButton: parent.tagName === 'BUTTON' || parent.getAttribute('role') === 'button',
      isLink: parent.tagName === 'A',
      isNav: parent.closest('nav') !== null,
    });
  }

  return textNodes;
})()
`;

/**
 * Detect casing pattern of a string
 */
function detectCasing(text) {
  if (!text || text.length < 2) return 'mixed';

  // Remove numbers and special chars for analysis
  const words = text.split(/\s+/).filter(w => /[a-zA-Z]/.test(w));
  if (words.length === 0) return 'mixed';

  // ALL CAPS
  if (text === text.toUpperCase() && /[A-Z]/.test(text)) {
    return 'allCaps';
  }

  // all lowercase
  if (text === text.toLowerCase()) {
    return 'lowercase';
  }

  // Title Case: Most words start with uppercase
  const titleCaseWords = words.filter(w => /^[A-Z]/.test(w));
  if (titleCaseWords.length / words.length >= 0.8 && words.length > 1) {
    return 'titleCase';
  }

  // Sentence case: First word capitalized, rest lowercase (mostly)
  const firstWord = words[0];
  if (/^[A-Z]/.test(firstWord)) {
    const restLowercase = words.slice(1).filter(w => /^[a-z]/.test(w));
    if (words.length === 1 || restLowercase.length / (words.length - 1) >= 0.7) {
      return 'sentenceCase';
    }
  }

  return 'mixed';
}

/**
 * Detect contractions in text
 */
function detectContractions(text) {
  const contractionPatterns = [
    /\b(i'm|i'll|i've|i'd)\b/gi,
    /\b(you're|you'll|you've|you'd)\b/gi,
    /\b(we're|we'll|we've|we'd)\b/gi,
    /\b(they're|they'll|they've|they'd)\b/gi,
    /\b(he's|she's|it's|that's|there's|here's)\b/gi,
    /\b(can't|won't|don't|doesn't|didn't|couldn't|wouldn't|shouldn't)\b/gi,
    /\b(isn't|aren't|wasn't|weren't|hasn't|haven't|hadn't)\b/gi,
    /\b(let's|what's|who's|how's)\b/gi,
  ];

  const found = [];
  for (const pattern of contractionPatterns) {
    const matches = text.match(pattern);
    if (matches) {
      found.push(...matches.map(m => m.toLowerCase()));
    }
  }

  return [...new Set(found)];
}

/**
 * Extract emojis from text
 */
function extractEmojis(text) {
  // Emoji regex pattern
  const emojiRegex = /[\u{1F600}-\u{1F64F}]|[\u{1F300}-\u{1F5FF}]|[\u{1F680}-\u{1F6FF}]|[\u{1F1E0}-\u{1F1FF}]|[\u{2600}-\u{26FF}]|[\u{2700}-\u{27BF}]|[\u{1F900}-\u{1F9FF}]|[\u{1FA00}-\u{1FA6F}]|[\u{1FA70}-\u{1FAFF}]/gu;

  const matches = text.match(emojiRegex);
  return matches ? [...new Set(matches)] : [];
}

/**
 * Analyze punctuation patterns
 */
function analyzePunctuation(text) {
  return {
    exclamation: (text.match(/!/g) || []).length,
    question: (text.match(/\?/g) || []).length,
    ellipsis: (text.match(/\.{3}|…/g) || []).length,
    period: (text.match(/\.(?!\.)/g) || []).length,
    comma: (text.match(/,/g) || []).length,
  };
}

/**
 * Calculate formality score (0-100)
 * Higher = more formal
 */
function calculateFormality(texts, contractions, emojis, punctuation) {
  let score = 50; // Start neutral
  const indicators = [];

  // Contractions reduce formality
  if (contractions.length > 0) {
    score -= Math.min(contractions.length * 3, 15);
    indicators.push('contractions');
  }

  // Emojis reduce formality significantly
  if (emojis.length > 0) {
    score -= Math.min(emojis.length * 5, 20);
    indicators.push('emojis');
  }

  // Exclamation marks reduce formality
  if (punctuation.exclamation > 2) {
    score -= Math.min(punctuation.exclamation * 2, 10);
    indicators.push('exclamations');
  }

  // ALL CAPS sections reduce formality
  const allCapsCount = texts.filter(t => t.text === t.text.toUpperCase() && t.text.length > 3).length;
  if (allCapsCount > 2) {
    score -= 5;
    indicators.push('all-caps');
  }

  // Longer average sentence length increases formality
  const avgLength = texts.reduce((sum, t) => sum + t.text.length, 0) / Math.max(texts.length, 1);
  if (avgLength > 50) {
    score += 10;
    indicators.push('long-form');
  }

  // Title case in non-headings suggests marketing copy (slightly less formal)
  const titleCaseNonHeading = texts.filter(t => !t.isHeading && detectCasing(t.text) === 'titleCase').length;
  if (titleCaseNonHeading > 5) {
    score -= 5;
    indicators.push('marketing-style');
  }

  return {
    score: Math.max(0, Math.min(100, Math.round(score))),
    indicators,
  };
}

/**
 * Extract voice patterns from a Playwright page
 * @param {Object} page - Playwright page object
 * @param {Object} options - Extraction options
 * @returns {Object} Voice data for 05_voice.json
 */
export async function extractVoiceFromPage(page, options = {}) {
  const { verbose = false } = options;

  if (verbose) console.log('  Collecting text content...');

  // Collect text from page
  const textNodes = await page.evaluate(collectTextScript);

  if (verbose) console.log(`  Found ${textNodes.length} text nodes`);

  // Analyze casing patterns
  const casing = {
    titleCase: 0,
    sentenceCase: 0,
    allCaps: 0,
    lowercase: 0,
    mixed: 0,
  };

  for (const node of textNodes) {
    const pattern = detectCasing(node.text);
    casing[pattern]++;
  }

  // Analyze copy length
  const lengths = textNodes.map(n => n.text.length);
  const copyLength = {
    short: lengths.filter(l => l < 20).length,
    medium: lengths.filter(l => l >= 20 && l <= 100).length,
    long: lengths.filter(l => l > 100).length,
    averageLength: Math.round(lengths.reduce((a, b) => a + b, 0) / Math.max(lengths.length, 1)),
  };

  // Analyze contractions
  const allText = textNodes.map(n => n.text).join(' ');
  const contractionsFound = detectContractions(allText);
  const contractions = {
    used: contractionsFound.length > 0,
    count: contractionsFound.length,
    examples: contractionsFound.slice(0, 10),
  };

  // Analyze emojis
  const emojisFound = extractEmojis(allText);
  const emoji = {
    present: emojisFound.length > 0,
    count: emojisFound.length,
    unique: emojisFound.slice(0, 20),
  };

  // Analyze punctuation
  const punctuation = analyzePunctuation(allText);

  // Calculate formality
  const formality = calculateFormality(textNodes, contractionsFound, emojisFound, punctuation);

  // Categorize by context
  const byContext = {
    headings: textNodes.filter(n => n.isHeading).length,
    buttons: textNodes.filter(n => n.isButton).length,
    links: textNodes.filter(n => n.isLink).length,
    navigation: textNodes.filter(n => n.isNav).length,
    body: textNodes.filter(n => !n.isHeading && !n.isButton && !n.isLink && !n.isNav).length,
  };

  const result = {
    casing,
    copyLength,
    contractions,
    emoji,
    punctuation,
    formality,
    byContext,
    summary: {
      totalTextNodes: textNodes.length,
      analyzedChars: allText.length,
      dominantCasing: Object.entries(casing).sort((a, b) => b[1] - a[1])[0]?.[0] || 'mixed',
    },
  };

  if (verbose) {
    console.log(`  Formality score: ${formality.score}/100`);
    console.log(`  Contractions: ${contractions.count}`);
    console.log(`  Emojis: ${emoji.count}`);
  }

  return result;
}

/**
 * Create empty voice structure
 */
export function createEmptyVoice() {
  return {
    casing: { titleCase: 0, sentenceCase: 0, allCaps: 0, lowercase: 0, mixed: 0 },
    copyLength: { short: 0, medium: 0, long: 0, averageLength: 0 },
    contractions: { used: false, count: 0, examples: [] },
    emoji: { present: false, count: 0, unique: [] },
    punctuation: { exclamation: 0, question: 0, ellipsis: 0, period: 0, comma: 0 },
    formality: { score: 50, indicators: [] },
    byContext: { headings: 0, buttons: 0, links: 0, navigation: 0, body: 0 },
    summary: { totalTextNodes: 0, analyzedChars: 0, dominantCasing: 'mixed' },
  };
}
