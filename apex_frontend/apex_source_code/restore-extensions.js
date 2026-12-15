#!/usr/bin/env node
/**
 * Restore all .txt-converted files back to their original filenames and extensions.
 *
 * Usage:
 *   1. Unzip apex_source_code_txt.zip
 *   2. Rename this file from restore-extensions.js.txt to restore-extensions.js
 *   3. Run: node restore-extensions.js
 *      (Optional: node restore-extensions.js --dry-run)
 */

const fs = require("fs");
const path = require("path");

const ROOT_DIR = __dirname;
const DRY_RUN = process.argv.includes("--dry-run");
const SKIP_DIRS = new Set([".git", "node_modules", ".next"]);
const SELF_NAMES = new Set(["restore-extensions.js", "restore-extensions.js.txt"]);

let restoredCount = 0;
let skippedCount = 0;

function restoreDir(dirPath) {
  const entries = fs.readdirSync(dirPath, { withFileTypes: true });

  for (const entry of entries) {
    const fullPath = path.join(dirPath, entry.name);

    if (entry.isDirectory()) {
      if (SKIP_DIRS.has(entry.name)) continue;
      restoreDir(fullPath);
      continue;
    }

    if (dirPath === ROOT_DIR && SELF_NAMES.has(entry.name)) {
      skippedCount++;
      continue;
    }

    if (entry.name.endsWith(".txt")) {
      const originalName = entry.name.slice(0, -4);
      if (!originalName) {
        skippedCount++;
        continue;
      }
      const targetPath = path.join(dirPath, originalName);
      if (DRY_RUN) {
        console.log(`[dry-run] ${path.relative(ROOT_DIR, fullPath)} -> ${path.relative(ROOT_DIR, targetPath)}`);
      } else {
        fs.renameSync(fullPath, targetPath);
      }
      restoredCount++;
    } else {
      skippedCount++;
    }
  }
}

restoreDir(ROOT_DIR);

if (DRY_RUN) {
  console.log(`\nDry run complete: ${restoredCount} files would be restored (${skippedCount} skipped).`);
} else {
  console.log(`Restored ${restoredCount} files to their original extensions (${skippedCount} skipped).`);
}
