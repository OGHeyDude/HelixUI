/**
 * CandidateScorer - Probability-based component classification
 *
 * Scores elements based on weighted heuristics to determine component type.
 * Thresholds: Primary (>50), Secondary (20-50), Link (<20)
 */

// Scoring weights for component classification
const WEIGHTS = {
  // Tag-based signals
  tag: {
    button: 40,
    a: 10,
    input: 35,
    select: 35,
    textarea: 35,
    label: 5,
    article: 30,
    section: 20,
    aside: 15,
    nav: 20,
    header: 15,
    footer: 15,
    form: 25,
  },

  // ARIA role signals (strong)
  role: {
    button: 50,
    link: 15,
    textbox: 40,
    checkbox: 40,
    radio: 40,
    switch: 40,
    slider: 40,
    spinbutton: 40,
    combobox: 40,
    listbox: 40,
    menu: 35,
    menuitem: 30,
    tab: 35,
    tabpanel: 25,
    dialog: 35,
    alertdialog: 35,
    navigation: 20,
    banner: 15,
    main: 10,
    complementary: 10,
    contentinfo: 10,
    article: 25,
    region: 15,
  },

  // Event listener signals
  events: {
    click: 15,
    submit: 20,
    change: 10,
    input: 10,
    focus: 5,
    keydown: 10,
  },

  // Cursor style signals
  cursor: {
    pointer: 10,
    text: 5,
    grab: 8,
    move: 8,
  },

  // Class name patterns (case-insensitive)
  classPatterns: {
    btn: 20,
    button: 20,
    card: 25,
    input: 15,
    form: 10,
    nav: 10,
    menu: 15,
    modal: 20,
    dialog: 20,
    dropdown: 15,
    tab: 15,
    icon: 5,
    link: 5,
    primary: 5,
    secondary: 3,
    cta: 10,
  },
};

// Component type thresholds
const THRESHOLDS = {
  primary: 50,
  secondary: 20,
  ambiguous_min: 40,
  ambiguous_max: 50,
};

/**
 * Score an element for component classification
 * @param {Object} elementData - Element analysis data from browser
 * @returns {Object} Scoring result with type, score, breakdown
 */
export function scoreElement(elementData) {
  const breakdown = {
    tag: 0,
    role: 0,
    events: 0,
    cursor: 0,
    classes: 0,
  };

  // Tag scoring
  const tagName = (elementData.tagName || '').toLowerCase();
  if (WEIGHTS.tag[tagName]) {
    breakdown.tag = WEIGHTS.tag[tagName];
  }

  // Role scoring
  const role = (elementData.role || '').toLowerCase();
  if (WEIGHTS.role[role]) {
    breakdown.role = WEIGHTS.role[role];
  }

  // Event scoring
  const events = elementData.eventListeners || [];
  for (const event of events) {
    const eventName = event.toLowerCase();
    if (WEIGHTS.events[eventName]) {
      breakdown.events += WEIGHTS.events[eventName];
    }
  }

  // Cursor scoring
  const cursor = (elementData.cursor || '').toLowerCase();
  if (WEIGHTS.cursor[cursor]) {
    breakdown.cursor = WEIGHTS.cursor[cursor];
  }

  // Class pattern scoring
  const classes = (elementData.className || '').toLowerCase();
  for (const [pattern, weight] of Object.entries(WEIGHTS.classPatterns)) {
    if (classes.includes(pattern)) {
      breakdown.classes += weight;
    }
  }

  // Calculate total score
  const totalScore = Object.values(breakdown).reduce((a, b) => a + b, 0);

  // Determine component type
  let type = 'unknown';
  let confidence = 'low';

  if (totalScore >= THRESHOLDS.primary) {
    type = classifyPrimaryComponent(elementData, totalScore);
    confidence = 'high';
  } else if (totalScore >= THRESHOLDS.secondary) {
    type = classifySecondaryComponent(elementData, totalScore);
    confidence = totalScore >= THRESHOLDS.ambiguous_min ? 'medium' : 'low';
  } else {
    type = 'link';
    confidence = 'low';
  }

  // Check if ambiguous
  const isAmbiguous = totalScore >= THRESHOLDS.ambiguous_min &&
                      totalScore <= THRESHOLDS.ambiguous_max;

  return {
    type,
    score: totalScore,
    confidence,
    isAmbiguous,
    breakdown,
  };
}

/**
 * Classify high-scoring components
 */
function classifyPrimaryComponent(elementData, score) {
  const tagName = (elementData.tagName || '').toLowerCase();
  const role = (elementData.role || '').toLowerCase();
  const classes = (elementData.className || '').toLowerCase();

  // Button detection
  if (tagName === 'button' || role === 'button' ||
      classes.includes('btn') || classes.includes('button')) {
    return 'button';
  }

  // Input detection
  if (['input', 'select', 'textarea'].includes(tagName) ||
      ['textbox', 'checkbox', 'radio', 'combobox', 'listbox'].includes(role)) {
    return 'input';
  }

  // Card detection
  if (tagName === 'article' || classes.includes('card')) {
    return 'card';
  }

  // Dialog/Modal detection
  if (role === 'dialog' || role === 'alertdialog' ||
      classes.includes('modal') || classes.includes('dialog')) {
    return 'dialog';
  }

  // Navigation detection
  if (tagName === 'nav' || role === 'navigation') {
    return 'navigation';
  }

  // Default to button for high interactive score
  return 'button';
}

/**
 * Classify medium-scoring components
 */
function classifySecondaryComponent(elementData, score) {
  const tagName = (elementData.tagName || '').toLowerCase();
  const role = (elementData.role || '').toLowerCase();
  const classes = (elementData.className || '').toLowerCase();

  // Link detection
  if (tagName === 'a' || role === 'link') {
    return 'link';
  }

  // Tab detection
  if (role === 'tab' || classes.includes('tab')) {
    return 'tab';
  }

  // Menu item detection
  if (role === 'menuitem' || classes.includes('menu-item')) {
    return 'menuitem';
  }

  // Card detection for article-like elements
  if (tagName === 'section' || tagName === 'article' ||
      classes.includes('card') || classes.includes('item')) {
    return 'card';
  }

  return 'interactive';
}

/**
 * Score multiple elements and return classified components
 * @param {Array} elements - Array of element data objects
 * @returns {Object} Classification result with components and review items
 */
export function classifyElements(elements) {
  const components = {
    buttons: [],
    inputs: [],
    cards: [],
    links: [],
    navigation: [],
    dialogs: [],
    tabs: [],
    other: [],
  };

  const reviewItems = [];

  for (const element of elements) {
    const result = scoreElement(element);

    const classifiedElement = {
      selector: element.selector,
      type: result.type,
      score: result.score,
      confidence: result.confidence,
      tagName: element.tagName,
      role: element.role,
      text: element.textContent?.slice(0, 100) || '',
    };

    // Route to appropriate category
    switch (result.type) {
      case 'button':
        components.buttons.push(classifiedElement);
        break;
      case 'input':
        components.inputs.push(classifiedElement);
        break;
      case 'card':
        components.cards.push(classifiedElement);
        break;
      case 'link':
        components.links.push(classifiedElement);
        break;
      case 'navigation':
        components.navigation.push(classifiedElement);
        break;
      case 'dialog':
        components.dialogs.push(classifiedElement);
        break;
      case 'tab':
      case 'menuitem':
        components.tabs.push(classifiedElement);
        break;
      default:
        components.other.push(classifiedElement);
    }

    // Flag ambiguous items for review
    if (result.isAmbiguous) {
      reviewItems.push({
        ...classifiedElement,
        breakdown: result.breakdown,
        reason: 'Score in ambiguous range (40-50)',
      });
    }
  }

  return { components, reviewItems };
}
