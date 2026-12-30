#!/usr/bin/env node
/** Production build invoked from Python (deploy_nf.py / CI). It installs only what is missing: `npm ci` empties node_modules under everybody who uses it. */
import { execSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

/** True when node_modules holds exactly the packages of package-lock.json. npm writes down what it installed. */
export function installed(root) {
  const packages = (file) => {
    try {
      return JSON.parse(readFileSync(path.join(root, file), 'utf8')).packages;
    } catch {
      return null;
    }
  };
  const want = packages('package-lock.json'), have = packages('node_modules/.package-lock.json');
  if (!want || !have || !existsSync(path.join(root, 'node_modules/vite/package.json'))) return false;
  const same = (a, b) => a?.version === b?.version && a?.integrity === b?.integrity;
  return Object.entries(have).every(([name, p]) => same(p, want[name]))
    && Object.entries(want).every(([name, p]) => !name || p.optional || p.devOptional || p.peer || name in have);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  if (!installed(root)) execSync('npm ci', { cwd: root, stdio: 'inherit' });
  execSync('npm run build', { cwd: root, stdio: 'inherit' });
}
