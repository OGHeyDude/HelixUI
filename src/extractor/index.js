import { createStealthBrowser, navigateWithStealth, humanMouseMove, jitter } from './browser.js';
import { createMeta, validateMeta } from './meta.js';
import { getDomainFromUrl, ensureOutputDir, writeJsonFile } from '../utils/output.js';
import { parseViewport } from '../utils/ua.js';
import { extractTokensFromPage, createEmptyTokens } from '../extractors/tokenExtractor.js';
import { extractPhysicsFromPage, createEmptyPhysics } from '../extractors/physics/index.js';
import { extractComponentsFromPage, createEmptyComponents } from '../extractors/components/index.js';
import { extractLayoutFromPage, createEmptyLayout } from '../extractors/layout/index.js';
import { extractVoiceFromPage, createEmptyVoice } from '../extractors/voice/index.js';
import { extractTemplatesFromPage, createEmptyTemplates } from '../extractors/template/index.js';
import { extractAccessibilityFromPage, createEmptyAccessibility } from '../extractors/accessibility/index.js';

/**
 * Main extraction function
 *
 * Orchestrates the extraction pipeline:
 * 1. Launch stealth browser
 * 2. Navigate to URL
 * 3. Perform human-like mouse movement
 * 4. Extract design tokens (Phase 2)
 * 5. Capture interaction physics (Phase 3)
 * 6. Classify components (Phase 4)
 * 7. Extract layout (Phase 5)
 * 8. Analyze voice patterns (Phase 6)
 * 9. Detect templates (Phase 6)
 * 10. Run accessibility audit (Phase 6)
 * 11. Generate output files
 */
export async function extract(url, options = {}) {
  const startTime = Date.now();
  const warnings = [];

  // Normalize URL
  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    url = 'https://' + url;
  }

  const domain = getDomainFromUrl(url);
  const outputPath = await ensureOutputDir(options.output || './helix_output', domain);

  if (options.verbose) {
    console.log(`Extracting: ${url}`);
    console.log(`Output: ${outputPath}`);
    console.log(`Viewport: ${options.viewport || '1920x1080'}`);
  }

  // Create stealth browser
  const { browser, context, viewport, userAgent } = await createStealthBrowser({
    viewport: options.viewport
  });

  let blocked = false;
  let finalUrl = url;

  try {
    const page = await context.newPage();

    // Navigate with stealth
    const navResult = await navigateWithStealth(page, url, options);
    blocked = navResult.blocked;
    finalUrl = navResult.url;

    if (blocked) {
      warnings.push('Bot detection challenge detected');
    }

    // Perform human-like mouse movement to appear more natural
    if (!blocked) {
      await humanMouseMove(page);
      await new Promise(r => setTimeout(r, jitter(500)));
    }

    // Extract design tokens (Phase 2)
    let tokens;
    if (!blocked) {
      try {
        if (options.verbose) {
          console.log('Extracting design tokens...');
        }
        tokens = await extractTokensFromPage(page, {
          url: finalUrl,
          viewport,
          minFrequency: 1,
        });
        if (options.verbose) {
          console.log(`Found ${tokens.colors.all.length} colors, ${tokens.typography.all.length} typography styles`);
        }
      } catch (tokenError) {
        warnings.push(`Token extraction failed: ${tokenError.message}`);
        tokens = createEmptyTokens(finalUrl, viewport);
      }
    } else {
      tokens = createEmptyTokens(finalUrl, viewport);
    }

    // Extract interaction physics (Phase 3)
    let physics;
    if (!blocked && !options.skipPhysics) {
      try {
        if (options.verbose) {
          console.log('Capturing interaction physics...');
        }
        physics = await extractPhysicsFromPage(page, {
          verbose: options.verbose,
          maxElements: 50,
        });
        if (options.verbose) {
          console.log(`Captured ${physics.transitions.length} transitions (${physics.summary.captureRate}% coverage)`);
        }
      } catch (physicsError) {
        warnings.push(`Physics extraction failed: ${physicsError.message}`);
        physics = createEmptyPhysics();
      }
    } else {
      physics = createEmptyPhysics();
      if (options.skipPhysics && options.verbose) {
        console.log('Skipping physics capture (--skip-physics flag)');
      }
    }

    // Extract components (Phase 4)
    let components;
    let reviewItems = [];
    if (!blocked && !options.skipComponents) {
      try {
        if (options.verbose) {
          console.log('Classifying components...');
        }
        const componentResult = await extractComponentsFromPage(page, {
          verbose: options.verbose,
          maxElements: 200,
        });
        components = componentResult.result;
        reviewItems = componentResult.reviewItems;
        if (options.verbose) {
          console.log(`Classified ${components.summary.totalElements} elements`);
          console.log(`  Buttons: ${components.summary.classified.buttons}`);
          console.log(`  Inputs: ${components.summary.classified.inputs}`);
          console.log(`  Cards: ${components.summary.classified.cards}`);
          console.log(`  Icons: ${components.summary.icons.svg} SVG, ${components.summary.icons.fontIcons} fonts`);
          if (reviewItems.length > 0) {
            console.log(`  Review: ${reviewItems.length} ambiguous elements`);
          }
        }
      } catch (componentError) {
        warnings.push(`Component extraction failed: ${componentError.message}`);
        components = createEmptyComponents();
      }
    } else {
      components = createEmptyComponents();
      if (options.skipComponents && options.verbose) {
        console.log('Skipping component classification (--skip-components flag)');
      }
    }

    // Extract layout (Phase 5)
    let layout;
    if (!blocked && !options.skipLayout) {
      try {
        if (options.verbose) {
          console.log('Extracting layout patterns...');
        }
        layout = await extractLayoutFromPage(page, {
          verbose: options.verbose,
        });
        if (options.verbose) {
          const bpCount = layout.breakpoints?.detected?.length || 0;
          const gridCount = layout.grid?.all?.length || 0;
          const regionCount = [layout.regions?.header, layout.regions?.footer, layout.regions?.main].filter(Boolean).length;
          console.log(`Found ${bpCount} breakpoints, ${gridCount} grids, ${regionCount} regions`);
        }
      } catch (layoutError) {
        warnings.push(`Layout extraction failed: ${layoutError.message}`);
        layout = createEmptyLayout();
      }
    } else {
      layout = createEmptyLayout();
      if (options.skipLayout && options.verbose) {
        console.log('Skipping layout extraction (--skip-layout flag)');
      }
    }

    // Extract voice patterns (Phase 6)
    let voice;
    if (!blocked && !options.skipVoice) {
      try {
        if (options.verbose) {
          console.log('Analyzing voice patterns...');
        }
        voice = await extractVoiceFromPage(page, {
          verbose: options.verbose,
        });
        if (options.verbose) {
          console.log(`Voice: ${voice.summary.totalTextNodes} text nodes, formality ${voice.formality.score}/100`);
        }
      } catch (voiceError) {
        warnings.push(`Voice extraction failed: ${voiceError.message}`);
        voice = createEmptyVoice();
      }
    } else {
      voice = createEmptyVoice();
      if (options.skipVoice && options.verbose) {
        console.log('Skipping voice extraction (--skip-voice flag)');
      }
    }

    // Extract templates (Phase 6)
    let templates;
    if (!blocked && !options.skipTemplates) {
      try {
        if (options.verbose) {
          console.log('Detecting template patterns...');
        }
        templates = await extractTemplatesFromPage(page, {
          verbose: options.verbose,
        });
        if (options.verbose) {
          console.log(`Template: ${templates.archetype.type} (${templates.archetype.confidence}% confidence)`);
          console.log(`  Hero: ${templates.hero.detected ? 'yes' : 'no'}, Sections: ${templates.summary.sectionCount}, CTAs: ${templates.summary.ctaCount}`);
        }
      } catch (templateError) {
        warnings.push(`Template extraction failed: ${templateError.message}`);
        templates = createEmptyTemplates();
      }
    } else {
      templates = createEmptyTemplates();
      if (options.skipTemplates && options.verbose) {
        console.log('Skipping template extraction (--skip-templates flag)');
      }
    }

    // Extract accessibility data (Phase 6)
    let accessibility;
    if (!blocked && !options.skipAccessibility) {
      try {
        if (options.verbose) {
          console.log('Running accessibility audit...');
        }
        accessibility = await extractAccessibilityFromPage(page, {
          verbose: options.verbose,
        });
        if (options.verbose) {
          console.log(`Accessibility: ${accessibility.score}/100 (${accessibility.wcagLevel})`);
          if (accessibility.summary.criticalCount > 0) {
            console.log(`  ${accessibility.summary.criticalCount} critical violations`);
          }
        }
        // Add accessibility warnings to main warnings
        if (accessibility.summary.criticalCount > 0) {
          warnings.push(`${accessibility.summary.criticalCount} critical accessibility violations`);
        }
        if (accessibility.summary.seriousCount > 0) {
          warnings.push(`${accessibility.summary.seriousCount} serious accessibility violations`);
        }
      } catch (accessibilityError) {
        warnings.push(`Accessibility audit failed: ${accessibilityError.message}`);
        accessibility = createEmptyAccessibility();
      }
    } else {
      accessibility = createEmptyAccessibility();
      if (options.skipAccessibility && options.verbose) {
        console.log('Skipping accessibility audit (--skip-accessibility flag)');
      }
    }

    const endTime = Date.now();

    // Generate metadata with accessibility score
    const meta = createMeta({
      sourceUrl: url,
      finalUrl,
      viewport,
      userAgent,
      blocked,
      startTime,
      endTime,
      warnings,
      accessibilityScore: accessibility.score,
      wcagLevel: accessibility.wcagLevel,
    });

    // Validate meta
    const validation = validateMeta(meta);
    if (!validation.valid) {
      throw new Error(`Meta validation failed: ${validation.errors.join(', ')}`);
    }

    // Write output files
    await writeJsonFile(outputPath, '00_meta.json', meta);
    await writeJsonFile(outputPath, '01_tokens.json', tokens);
    if (!options.skipPhysics) {
      await writeJsonFile(outputPath, '02_physics.json', physics);
    }
    if (!options.skipComponents) {
      await writeJsonFile(outputPath, '03_components.json', components);
      if (reviewItems.length > 0) {
        await writeJsonFile(outputPath, '99_review.json', {
          generated: new Date().toISOString(),
          source: finalUrl,
          items: reviewItems,
          count: reviewItems.length,
          reason: 'Elements with ambiguous classification scores (40-50)',
        });
      }
    }
    if (!options.skipLayout) {
      await writeJsonFile(outputPath, '04_layout.json', layout);
    }
    if (!options.skipVoice) {
      await writeJsonFile(outputPath, '05_voice.json', voice);
    }
    if (!options.skipTemplates) {
      await writeJsonFile(outputPath, '06_templates.json', templates);
    }
    if (!options.skipAccessibility) {
      await writeJsonFile(outputPath, '07_accessibility.json', accessibility);
    }

    if (options.verbose) {
      console.log(`Duration: ${endTime - startTime}ms`);
      console.log(`Blocked: ${blocked}`);
    }

    return {
      success: !blocked,
      blocked,
      outputPath,
      warnings,
      meta,
      tokens,
      physics,
      components,
      layout,
      voice,
      templates,
      accessibility,
      reviewItems,
    };
  } finally {
    await browser.close();
  }
}
