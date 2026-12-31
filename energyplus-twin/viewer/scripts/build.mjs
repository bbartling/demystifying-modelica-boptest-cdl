#!/usr/bin/env node
/** Production build invoked from Python (deploy_nf.py / CI). It installs only what is missing: `npm ci` empties node_modules under everybody who uses it. */
import { execSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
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

/** What a page needs to command an output, by the names that a build can not shorten. To list the active commands is a read and stays. */
export const OUTPUT_CODE = [/\/api\/v2\/command\//, /new_expiration/, /cancel_on_conflict/, /command_id/, /writeproperty/i];
export function outputCode(dist) {
  return readdirSync(dist, { recursive: true, withFileTypes: true }).filter((f) => f.isFile() && /\.(js|mjs|html)$/.test(f.name)).flatMap((f) => {
    const text = readFileSync(path.join(f.parentPath, f.name), 'utf8');
    return OUTPUT_CODE.filter((r) => r.test(text)).map((r) => `${f.name} ${r.source}`);
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  if (!installed(root)) execSync('npm ci', { cwd: root, stdio: 'inherit' });
  // --read-only: a page without any code that commands an output, in dist-read-only
  if (process.argv.includes('--read-only')) {
    execSync('node scripts/copy-streaming.mjs && npx tsc -b && npx vite build', { cwd: root, stdio: 'inherit', env: { ...process.env, TWIN_READ_ONLY: '1' } });
    const found = outputCode(path.join(root, 'dist-read-only'));
    if (found.length) throw new Error(`the read-only page has code that commands an output: ${found.join('; ')}`);
  }
  else execSync('npm run build', { cwd: root, stdio: 'inherit' });
}
