// The CDN vendor files and their sha256, as pinned in
// scripts/upload_vendor_assets.py, the script that uploads them.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

/** Map of "vendor/<package>/<version>/<file>" to its pinned sha256. */
export function vendorHashes(repoRoot) {
  const hashes = new Map();
  let prefix = null;
  let file = null;
  for (const line of readFileSync(join(repoRoot, 'scripts/upload_vendor_assets.py'), 'utf8').split('\n')) {
    const key = /^\s*"([^"]+)":\s*\{\s*$/.exec(line);
    if (key) { if (key[1].startsWith('vendor/')) prefix = key[1]; else file = key[1]; continue; }
    const sha = /"sha256":\s*"([0-9a-f]{64})"/.exec(line);
    if (sha && prefix && file) hashes.set(`${prefix}/${file}`, sha[1]);
  }
  return hashes;
}
