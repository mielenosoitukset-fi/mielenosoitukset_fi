// Local HTTPS mirror for the lcp-tail lab, so no run touches production.
// Chromium maps the production host names here with --host-resolver-rules; DevTools
// network throttling still applies because these are real network requests.
// Usage: node mirror_server.mjs <mirror-dir> <cert.pem> <key.pem>
// Ports (MIRROR_PORT, default 9443): +0 mielenosoitukset.fi + cdn2 (one HTTP/2 origin pair, as behind Cloudflare),
// +1 fonts.googleapis.com, +2 fonts.gstatic.com.
import http2 from 'node:http2';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import crypto from 'node:crypto';

const [,, MIRROR, CERT, KEY] = process.argv;
const TYPES = { '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.json': 'application/json',
  '.png': 'image/png', '.ico': 'image/x-icon', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.webp': 'image/webp', '.avif': 'image/avif' };
const TEXT = /^(text\/|application\/json|image\/svg)/;
const fontMap = JSON.parse(fs.readFileSync(path.join(MIRROR, 'fonts.googleapis.com', 'map.json'), 'utf8'));
const cache = new Map();

function load(file) {
  if (cache.has(file)) return cache.get(file);
  const body = fs.readFileSync(file);
  const type = TYPES[path.extname(file)] || 'application/octet-stream';
  const entry = { body, type, etag: '"' + crypto.createHash('sha1').update(body).digest('hex').slice(0, 16) + '"',
    br: TEXT.test(type) ? zlib.brotliCompressSync(body, { params: { [zlib.constants.BROTLI_PARAM_QUALITY]: 5 } }) : null };
  cache.set(file, entry);
  return entry;
}

function headersFor(host, pathname) {
  if (host === 'cdn2.mielenosoitukset.fi') return { 'cache-control': 'public, max-age=2678400', 'access-control-allow-origin': '*' };
  if (host === 'fonts.googleapis.com') return { 'cache-control': 'private, max-age=86400', 'access-control-allow-origin': '*' };
  if (host === 'fonts.gstatic.com') return { 'cache-control': 'public, max-age=31536000', 'access-control-allow-origin': '*' };
  if (pathname.startsWith('/app-assets/')) return { 'cache-control': 'public, max-age=31536000, immutable' };
  return { 'cache-control': 'no-cache' };
}

// Only these hosts are mirrored; anything else is a 404, so a request cannot name a directory outside the mirror.
const HOSTS = new Set(['mielenosoitukset.fi', 'cdn2.mielenosoitukset.fi', 'fonts.googleapis.com', 'fonts.gstatic.com']);
// Log lines show request data with control characters replaced, so a request cannot forge log lines.
const printable = s => String(s).replace(/[^\x20-\x7e]/g, '?').slice(0, 300);

function handle(req, res) {
  const host = String(req.headers[':authority'] || req.headers.host || '').replace(/:\d+$/, '');
  if (!HOSTS.has(host)) { res.writeHead(404, { 'content-type': 'text/plain' }); res.end('not in mirror'); return; }
  let url, rel;
  try { url = new URL(req.url, 'https://' + host); rel = decodeURIComponent(url.pathname); } catch {
    res.writeHead(400, { 'content-type': 'text/plain' }); res.end('bad path'); return; // an unparsable URL or % escape
  }
  if (host === 'fonts.googleapis.com') rel = '/' + (fontMap[url.pathname + url.search] || '__missing__');
  const file = path.join(MIRROR, host, path.normalize(rel).replace(/^(\.\.[/\\])+/, ''));
  if (!file.startsWith(path.join(MIRROR, host) + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
    // printable() already replaces every control character; the explicit CR/LF strip is the form CodeQL recognises.
    console.error('404 ' + printable(host + url.pathname + url.search).replace(/\n|\r/g, ''));
    res.writeHead(404, { 'content-type': 'text/plain' }); res.end('not in mirror'); return;
  }
  const e = load(file);
  const h = { 'content-type': e.type, etag: e.etag, vary: 'Accept-Encoding', ...headersFor(host, url.pathname) };
  if (req.headers['if-none-match'] === e.etag) { res.writeHead(304, h); res.end(); return; }
  const br = e.br && /\bbr\b/.test(String(req.headers['accept-encoding'] || ''));
  if (br) h['content-encoding'] = 'br';
  const body = br ? e.br : e.body;
  h['content-length'] = body.length;
  res.writeHead(200, h);
  res.end(req.method === 'HEAD' ? undefined : body);
}

const tls = { cert: fs.readFileSync(CERT), key: fs.readFileSync(KEY), allowHTTP1: true };
const BASE = Number(process.env.MIRROR_PORT || 9443);
for (const port of [BASE, BASE + 1, BASE + 2]) http2.createSecureServer(tls, handle).listen(port, '127.0.0.1');
console.log(`mirror listening on 127.0.0.1:${BASE}-${BASE + 2}`);
