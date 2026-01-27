import { Command } from 'commander';
import { extract } from './extractor/index.js';

const EXIT_CODES = {
  SUCCESS: 0,
  UNREACHABLE: 1,
  BLOCKED: 2,
  VALIDATION_ERROR: 3
};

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
    .action(async (url, options) => {
      try {
        const result = await extract(url, options);

        if (result.blocked) {
          console.error('Bot detection blocked access');
          process.exit(EXIT_CODES.BLOCKED);
        }

        console.log(`Extraction complete: ${result.outputPath}`);

        if (result.warnings?.length > 0) {
          console.log('\nWarnings:');
          result.warnings.forEach(w => console.log(`  - ${w}`));
        }

        process.exit(EXIT_CODES.SUCCESS);
      } catch (error) {
        if (options.verbose) {
          console.error('Error:', error);
        } else {
          console.error('Error:', error.message);
        }

        if (error.code === 'UNREACHABLE') {
          process.exit(EXIT_CODES.UNREACHABLE);
        }
        process.exit(EXIT_CODES.VALIDATION_ERROR);
      }
    });

  program.parse(argv);
}
