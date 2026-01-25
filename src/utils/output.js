import { mkdir, writeFile } from 'fs/promises';
import { join } from 'path';

/**
 * Extract domain name from URL for folder naming
 */
export function getDomainFromUrl(url) {
  try {
    const urlObj = new URL(url);
    // Remove www. prefix if present
    return urlObj.hostname.replace(/^www\./, '');
  } catch {
    throw new Error(`Invalid URL: ${url}`);
  }
}

/**
 * Ensure output directory exists and return the path
 */
export async function ensureOutputDir(baseDir, domain) {
  const outputPath = join(baseDir, domain);
  await mkdir(outputPath, { recursive: true });
  return outputPath;
}

/**
 * Write JSON file with consistent formatting
 */
export async function writeJsonFile(outputPath, filename, data) {
  const filePath = join(outputPath, filename);
  await writeFile(filePath, JSON.stringify(data, null, 2), 'utf-8');
  return filePath;
}
