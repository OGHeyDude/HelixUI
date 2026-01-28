import { Command } from 'commander';
import { extract } from './extractor/index.js';

const EXIT_CODES = {
  SUCCESS: 0,
  UNREACHABLE: 1,
  BLOCKED: 2,
  VALIDATION_ERROR: 3,
  ACCESSIBILITY_CRITICAL: 4
};

// ANSI color codes for terminal output
const colors = {
  red: '\x1b[31m',
  yellow: '\x1b[33m',
  green: '\x1b[32m',
  cyan: '\x1b[36m',
  reset: '\x1b[0m',
  bold: '\x1b[1m',
  dim: '\x1b[2m'
};

function formatWarning(msg) {
  return `${colors.yellow}WARNING${colors.reset} ${msg}`;
}

function formatError(msg) {
  return `${colors.red}ERROR${colors.reset} ${msg}`;
}

function formatSuccess(msg) {
  return `${colors.green}OK${colors.reset} ${msg}`;
}

function formatAccessibilityScore(score, level) {
  let color = colors.green;
  if (score < 50) color = colors.red;
  else if (score < 80) color = colors.yellow;

  return `${color}${score}/100${colors.reset} (${level})`;
}

export function cli(argv) {
  const program = new Command();

  program
    .name('helix')
    .description('UI/UX Design Extraction Engine - Extract Design DNA from websites')
    .version('0.1.0');

  program
    .command('extract <url>')
    .description('Extract design tokens from a URL')
    .option('-v, --viewport <size>', 'Viewport size (e.g., 1920x1080)', '1920x1080')
    .option('-o, --output <path>', 'Output directory', './helix_output')
    .option('--verbose', 'Enable verbose output', false)
    .option('--skip-physics', 'Skip interaction physics capture', false)
    .option('--skip-components', 'Skip component classification', false)
    .option('--skip-layout', 'Skip layout extraction', false)
    .option('--skip-voice', 'Skip voice pattern analysis', false)
    .option('--skip-templates', 'Skip template detection', false)
    .option('--skip-accessibility', 'Skip accessibility audit', false)
    .option('--fail-on-a11y-critical', 'Exit with error if critical accessibility issues found', false)
    .action(async (url, options) => {
      try {
        const result = await extract(url, options);

        if (result.blocked) {
          console.error(formatError('Bot detection blocked access'));
          process.exit(EXIT_CODES.BLOCKED);
        }

        // Summary output
        console.log(`\n${colors.bold}Extraction Complete${colors.reset}`);
        console.log(`${colors.dim}${'─'.repeat(50)}${colors.reset}`);
        console.log(`Output: ${colors.cyan}${result.outputPath}${colors.reset}`);

        // Files generated
        const files = ['00_meta.json', '01_tokens.json'];
        if (!options.skipPhysics) files.push('02_physics.json');
        if (!options.skipComponents) files.push('03_components.json');
        if (!options.skipLayout) files.push('04_layout.json');
        if (!options.skipVoice) files.push('05_voice.json');
        if (!options.skipTemplates) files.push('06_templates.json');
        if (!options.skipAccessibility) files.push('07_accessibility.json');
        if (result.reviewItems?.length > 0) files.push('99_review.json');

        console.log(`Files: ${files.length} generated`);

        // Key metrics
        console.log(`\n${colors.bold}Metrics${colors.reset}`);

        if (result.tokens?.colors?.all) {
          console.log(`  Colors: ${result.tokens.colors.all.length}`);
        }
        if (result.tokens?.typography?.all) {
          console.log(`  Typography: ${result.tokens.typography.all.length} styles`);
        }
        if (result.physics?.summary) {
          console.log(`  Physics: ${result.physics.transitions?.length || 0} transitions (${result.physics.summary.captureRate}% capture)`);
        }
        if (result.components?.summary) {
          const s = result.components.summary;
          console.log(`  Components: ${s.totalElements} elements classified`);
        }
        if (result.templates?.archetype) {
          console.log(`  Archetype: ${result.templates.archetype.type} (${result.templates.archetype.confidence}% confidence)`);
        }
        if (result.voice?.formality) {
          console.log(`  Formality: ${result.voice.formality.score}/100`);
        }

        // Accessibility summary
        if (result.accessibility && !options.skipAccessibility) {
          console.log(`\n${colors.bold}Accessibility${colors.reset}`);
          console.log(`  Score: ${formatAccessibilityScore(result.accessibility.score, result.accessibility.wcagLevel)}`);

          const a = result.accessibility.summary;
          if (a.criticalCount > 0) {
            console.log(`  ${formatError(`${a.criticalCount} critical violations`)}`);
          }
          if (a.seriousCount > 0) {
            console.log(`  ${formatWarning(`${a.seriousCount} serious violations`)}`);
          }
          if (a.moderateCount > 0) {
            console.log(`  ${colors.dim}${a.moderateCount} moderate violations${colors.reset}`);
          }
          if (a.criticalCount === 0 && a.seriousCount === 0) {
            console.log(`  ${formatSuccess('No critical or serious violations')}`);
          }

          // Contrast issues
          if (result.accessibility.contrast?.issueCount > 0) {
            console.log(`  ${formatWarning(`${result.accessibility.contrast.issueCount} contrast ratio issues`)}`);
          }
        }

        // Warnings section
        if (result.warnings?.length > 0) {
          console.log(`\n${colors.bold}Warnings${colors.reset}`);
          result.warnings.forEach(w => console.log(`  ${formatWarning(w)}`));
        }

        // Review items
        if (result.reviewItems?.length > 0) {
          console.log(`\n${colors.dim}${result.reviewItems.length} elements flagged for manual review (see 99_review.json)${colors.reset}`);
        }

        console.log('');

        // Check for critical accessibility issues
        if (options.failOnA11yCritical && result.accessibility?.summary?.criticalCount > 0) {
          console.error(formatError('Failing due to critical accessibility violations (--fail-on-a11y-critical)'));
          process.exit(EXIT_CODES.ACCESSIBILITY_CRITICAL);
        }

        process.exit(EXIT_CODES.SUCCESS);
      } catch (error) {
        if (options.verbose) {
          console.error(formatError(error.stack));
        } else {
          console.error(formatError(error.message));
        }

        if (error.code === 'UNREACHABLE') {
          process.exit(EXIT_CODES.UNREACHABLE);
        }
        process.exit(EXIT_CODES.VALIDATION_ERROR);
      }
    });

  program.parse(argv);
}
