// One-time copy of the Google Fonts CSS the frozen page uses, and its latin and latin-ext woff2 files.
import fs from 'node:fs'; import path from 'node:path'; import crypto from 'node:crypto';
const M = process.argv[2]; // mirror directory
const UA = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Mobile Safari/537.36';
const CSS = [
  '/css2?family=Inter:wght@300;400;500;600;700;800&display=swap',
  '/css2?family=Montserrat:ital,wght@0,100..900;1,100..900&display=swap',
  '/css2?family=Montserrat:ital,wght@0,100..900;1,100..900&family=Roboto:ital,wght@0,100;0,300;0,400;0,500;0,700;0,900;1,100;1,300;1,400;1,500;1,700;1,900&display=swap',
];
const sleep = ms => new Promise(r => setTimeout(r, ms));
// Only Google Fonts woff2 files of the expected shape are written, each under 1 MB, inside the mirror directory.
const FONT_PATH = /^\/s\/[a-z0-9]+\/v\d+\/[A-Za-z0-9_-]+\.woff2$/;
const MAX_FONT_BYTES = 1 << 20;
const MAX_CSS_BYTES = 256 << 10;
// Reads a response body only if the status is OK, the content type is the expected one and the body stays
// under max bytes; returns null otherwise. The size is checked before reading (Content-Length) and while
// reading, so an oversized body is never held whole.
const contentType = r => String(r.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
async function readCapped(r, max, type) {
  if (!r.ok || contentType(r) !== type || Number(r.headers.get('content-length') || 0) > max || !r.body) {
    await r.body?.cancel(); return null;
  }
  const chunks = []; let size = 0;
  for await (const chunk of r.body) {
    size += chunk.length;
    if (size > max) return null; // leaving the loop cancels the stream
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}
const map = {}; let fonts = new Set();
for (const p of CSS) {
  const r = await fetch('https://fonts.googleapis.com' + p, { headers: { 'user-agent': UA } });
  const body = await readCapped(r, MAX_CSS_BYTES, 'text/css');
  if (!body) { console.error('skipped a stylesheet that failed or was too large'); continue; }
  const t = body.toString('utf8');
  const f = crypto.createHash('sha1').update(p).digest('hex').slice(0, 12) + '.css';
  fs.mkdirSync(path.join(M, 'fonts.googleapis.com', '_css'), { recursive: true });
  // Writing fetched files is this lab tool's purpose: a fixed stylesheet list, text/css only, under 256 KB,
  // stored under a hashed name in the mirror directory.
  fs.writeFileSync(path.join(M, 'fonts.googleapis.com', '_css', f), t);
  map[p] = '_css/' + f;
  // keep only latin and latin-ext blocks' files
  for (const block of t.split('/*').slice(1)) {
    const subset = block.slice(0, block.indexOf('*/')).trim();
    if (subset !== 'latin' && subset !== 'latin-ext') continue;
    for (const m of block.matchAll(/url\((https:\/\/fonts\.gstatic\.com[^)]+)\)/g)) fonts.add(m[1]);
  }
  await sleep(300);
}
fs.writeFileSync(path.join(M, 'fonts.googleapis.com', 'map.json'), JSON.stringify(map, null, 1));
let n = 0, bytes = 0;
for (const u of fonts) {
  const { hostname, pathname } = new URL(u);
  if (hostname !== 'fonts.gstatic.com' || !FONT_PATH.test(pathname)) { console.error('skipped unexpected font URL'); continue; }
  const b = await readCapped(await fetch(u), MAX_FONT_BYTES, 'font/woff2');
  if (!b || b.subarray(0, 4).toString('latin1') !== 'wOF2') { console.error('skipped a font that failed, was too large or is not woff2'); continue; }
  const root = path.resolve(M, 'fonts.gstatic.com');
  const out = path.resolve(root, '.' + pathname);
  if (!out.startsWith(root + path.sep)) { console.error('skipped a font path outside the mirror'); continue; }
  // Writing fetched files is this lab tool's purpose: host, path pattern, content type, size, woff2 magic and
  // the output directory are checked above.
  fs.mkdirSync(path.dirname(out), { recursive: true }); fs.writeFileSync(out, b); n++; bytes += b.length;
  await sleep(200);
}
console.log('css', Object.keys(map).length, 'fonts', n, 'bytes', bytes);
