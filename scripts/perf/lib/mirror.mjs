// Keeps lab runs off the live site. Pages served by the fixture stack refer to
// the site's own subdomains (cdn2 for the Bootstrap stylesheet, the web-vitals
// script, the default profile picture and guide videos). The stack's gzip
// proxy rewrites every such absolute URL in text responses to
// <mirror>/__site-mirror/<subdomain>/<path> (cdn2 for cdn2.mielenosoitukset.fi;
// the site's domain never appears in a mirror URL, so the browser's safety net
// cannot mistake one for the site), where <mirror> is a separate local origin
// of the stack that answers:
// - bootstrap.min.css 5.3.0 and web-vitals.iife.js 6.2.2 from the npm
//   packages, after checking their sha256 against the copies pinned in
//   scripts/upload_vendor_assets.py;
// - anything else with 404, which the stack records.
// The bare origin (canonical links, og:url) is left alone; the harness also
// makes every host of the site unresolvable in the browser as a safety net.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { StringDecoder } from 'node:string_decoder';
import { Transform } from 'node:stream';
import { vendorHashes } from './vendor.mjs';

export const SITE_MIRROR_PREFIX = '/__site-mirror/';
const SITE_DOMAIN = 'mielenosoitukset.fi';

/** The original URL for a mirror path (/__site-mirror/cdn2/x -> https://cdn2.mielenosoitukset.fi/x), or null. */
export function mirroredUrl(path) {
  if (!path.startsWith(SITE_MIRROR_PREFIX)) return null;
  const rest = path.slice(SITE_MIRROR_PREFIX.length);
  const slash = rest.indexOf('/');
  const subdomain = slash < 0 ? rest : rest.slice(0, slash);
  if (!/^[a-z0-9-]+(\.[a-z0-9-]+)*$/i.test(subdomain)) return null;
  return `https://${subdomain}.${SITE_DOMAIN}${slash < 0 ? '/' : rest.slice(slash)}`;
}
const modules = new URL('../node_modules/', import.meta.url);

const FILES = [
  { url: 'https://cdn2.mielenosoitukset.fi/vendor/bootstrap/5.3.0/bootstrap.min.css',
    module: 'bootstrap/dist/css/bootstrap.min.css', contentType: 'text/css; charset=utf-8' },
  { url: 'https://cdn2.mielenosoitukset.fi/vendor/web-vitals/6.2.2/web-vitals.iife.js',
    module: 'web-vitals/dist/web-vitals.iife.js', contentType: 'application/javascript; charset=utf-8' },
];

/**
 * Chromium switch that makes the site's hosts unresolvable, so nothing that
 * escapes the mirror leaves the machine. The fully qualified form with a
 * trailing dot needs rules of its own: Chromium matches the rules against the
 * name as written.
 */
export function unresolvableHosts(domains) {
  return `--host-resolver-rules=${domains.flatMap(domain => [domain, `*.${domain}`, `${domain}.`, `*.${domain}.`])
    .map(name => `MAP ${name} ~NOTFOUND`).join(',')}`;
}

/**
 * Chromium launch options for a run. With siteBlock (the site's domains, for
 * every run that is not on the live site) the browser cannot resolve the
 * site's hosts. The harness handles SIGINT and SIGTERM itself (finish the
 * load, write the results); Playwright's own handlers would close the
 * browser under the load in flight.
 */
export function launchOptions({ headed = false, siteBlock = null } = {}) {
  return { headless: !headed, handleSIGINT: false, handleSIGTERM: false, args: siteBlock?.length ? [unresolvableHosts(siteBlock)] : [] };
}

/**
 * URL patterns (DevTools Fetch syntax) for every host of the domains, with or
 * without a port and in the fully qualified form with a trailing dot.
 */
export function sitePatterns(domains) {
  return domains.flatMap(domain => [domain, `*.${domain}`, `${domain}.`, `*.${domain}.`])
    .flatMap(host => [`*://${host}/*`, `*://${host}:*`]);
}

/** The mirrored files: lookup(url) gives { body, contentType } or null. */
export function siteMirror(repoRoot) {
  const pinned = vendorHashes(repoRoot);
  const files = new Map();
  for (const file of FILES) {
    const body = readFileSync(new URL(file.module, modules));
    const key = new URL(file.url).pathname.slice(1);
    const sha256 = createHash('sha256').update(body).digest('hex');
    if (pinned.get(key) !== sha256) {
      throw new Error(`${file.module} does not match the sha256 pinned for ${key} in scripts/upload_vendor_assets.py`);
    }
    files.set(file.url, { body, contentType: file.contentType });
  }
  return { lookup: url => files.get(url.split('#')[0].split('?')[0]) ?? null };
}

// Absolute URLs to a subdomain of the site, plain or with JSON-escaped slashes.
const SUBDOMAIN_URL = /https?:(\/\/|\\\/\\\/)((?:[a-z0-9-]+\.)*[a-z0-9-]+)\.mielenosoitukset\.fi(?![a-z0-9.-])/gi;
// Longer than any match, so a match never straddles the part held back between chunks.
const HOLD_BACK = 256;

function rewriteChunk(text, mirrorBase, final) {
  const safe = final ? text.length : text.length - HOLD_BACK;
  let out = '';
  let last = 0;
  let cut = Math.max(0, safe);
  for (const match of text.matchAll(SUBDOMAIN_URL)) {
    if (!final && match.index + match[0].length > safe) { cut = Math.min(cut, match.index); break; }
    const base = `${mirrorBase}${SITE_MIRROR_PREFIX}${match[2]}`;
    out += text.slice(last, match.index) + (match[1] === '//' ? base : base.replaceAll('/', '\\/'));
    last = match.index + match[0].length;
  }
  cut = Math.max(cut, last);
  return { out: out + text.slice(last, cut), rest: text.slice(cut) };
}

/** Rewrite the site's subdomain URLs in a whole text to mirrorBase. */
export function rewriteSiteUrls(text, mirrorBase) {
  return rewriteChunk(text, mirrorBase, true).out;
}

/** The same rewrite as a stream, so a streamed HTML response stays streamed. */
export function siteUrlRewriter(mirrorBase) {
  const decoder = new StringDecoder('utf8');
  let rest = '';
  return new Transform({
    transform(chunk, _encoding, done) {
      const result = rewriteChunk(rest + decoder.write(chunk), mirrorBase, false);
      rest = result.rest;
      done(null, result.out || undefined);
    },
    flush(done) {
      done(null, rewriteChunk(rest + decoder.end(), mirrorBase, true).out || undefined);
    },
  });
}
