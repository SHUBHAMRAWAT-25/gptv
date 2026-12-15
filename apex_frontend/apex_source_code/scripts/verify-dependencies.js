#!/usr/bin/env node

/**
 * Dependency Verification Script
 * 
 * This script verifies that all critical dependencies required by Next.js
 * are present in node_modules before deployment to Linux server.
 * 
 * Run this on Windows before copying to Linux:
 *   node scripts/verify-dependencies.js
 */

const fs = require('fs');
const path = require('path');

const CRITICAL_DEPENDENCIES = [
  'watchpack',
  'next',
  'react',
  'react-dom',
  'webpack',
  'webpack-dev-middleware', // Required by Next.js start-server
  'compression', // Required by Next.js start-server
  'serve-static', // Required by Next.js start-server
  'chokidar', // File watcher, often required
  'sharp', // Optional but recommended
];

const OPTIONAL_DEPENDENCIES = [
  'sharp',
];

function checkDependency(depName) {
  const nodeModulesPath = path.join(process.cwd(), 'node_modules', depName);
  const exists = fs.existsSync(nodeModulesPath);
  
  if (exists) {
    // Check if it's a valid directory (not a broken symlink)
    try {
      const stats = fs.statSync(nodeModulesPath);
      return stats.isDirectory() || stats.isSymbolicLink();
    } catch (err) {
      return false;
    }
  }
  
  return false;
}

function findDependencyInTree(depName, startPath = path.join(process.cwd(), 'node_modules'), depth = 0, maxDepth = 5) {
  if (depth > maxDepth) return null;
  
  const directPath = path.join(startPath, depName);
  if (fs.existsSync(directPath)) {
    return directPath;
  }
  
  // Search in subdirectories
  try {
    const entries = fs.readdirSync(startPath, { withFileTypes: true });
    for (const entry of entries) {
      if (entry.isDirectory() && !entry.name.startsWith('.')) {
        const found = findDependencyInTree(depName, path.join(startPath, entry.name), depth + 1, maxDepth);
        if (found) return found;
      }
    }
  } catch (err) {
    // Ignore permission errors
  }
  
  return null;
}

console.log('🔍 Verifying critical dependencies...\n');

let allPassed = true;
const missing = [];
const found = [];

// Check critical dependencies
for (const dep of CRITICAL_DEPENDENCIES) {
  const exists = checkDependency(dep);
  if (exists) {
    console.log(`✅ ${dep}`);
    found.push(dep);
  } else {
    // Try to find it in the dependency tree
    const foundPath = findDependencyInTree(dep);
    if (foundPath) {
      console.log(`⚠️  ${dep} (found at: ${foundPath})`);
      found.push(dep);
    } else {
      console.log(`❌ ${dep} - MISSING`);
      missing.push(dep);
      allPassed = false;
    }
  }
}

// Check optional dependencies
console.log('\n📦 Optional dependencies:');
for (const dep of OPTIONAL_DEPENDENCIES) {
  const exists = checkDependency(dep);
  if (exists) {
    console.log(`✅ ${dep}`);
  } else {
    console.log(`⚠️  ${dep} - Not installed (optional, but recommended)`);
  }
}

console.log('\n' + '='.repeat(60));

if (allPassed) {
  console.log('✅ All critical dependencies are present!');
  console.log('\n📋 Next steps:');
  console.log('1. Run: npm run build');
  console.log('2. Copy entire project folder (including node_modules) to Linux server');
  console.log('3. On Linux server, run: npm start');
  process.exit(0);
} else {
  console.log('❌ Some critical dependencies are missing!');
  console.log('\nMissing dependencies:', missing.join(', '));
  console.log('\n🔧 Fix:');
  console.log('Run: npm install --include=optional');
  console.log('Or install missing packages explicitly:');
  missing.forEach(dep => {
    console.log(`  npm install ${dep}`);
  });
  process.exit(1);
}

