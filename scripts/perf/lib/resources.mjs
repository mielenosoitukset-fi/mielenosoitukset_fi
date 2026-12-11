// Static analysis of a served HTML document: which resources a browser fetches
// for the initial view, which of them block rendering, and which are
// third-party. Deterministic: no browser, no timing.
import { gzipSync, brotliCompressSync, constants } from 'node:zlib';

const ATTR = /([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g;

export function compressedSizes(buffer, level = 6) {
  return {
    raw: buffer.length,
    gzip: gzipSync(buffer, { level }).length,
    br: brotliCompressSync(buffer, { params: { [constants.BROTLI_PARAM_QUALITY]: 11 } }).length,
  };
}

function attributes(source) {
  const attrs = {};
  for (const match of source.matchAll(ATTR)) {
    attrs[match[1].toLowerCase()] = match[2] ?? match[3] ?? match[4] ?? '';
  }
  return attrs;
}

/** Apply a removal until nothing more matches, so a removal cannot leave a new match behind. */
function removeAll(text, pattern) {
  let previous;
  do {
    previous = text;
    text = text.replace(pattern, '');
  } while (text !== previous);
  return text;
}

/**
 * Remove what a scripting browser never fetches from: noscript and comments.
 * This measures the site's own served HTML; it is not a sanitizer and its
 * output is never rendered.
 */
export function stripInert(html) {
  return removeAll(removeAll(html, /<!--[\s\S]*?--!?>/g), /<noscript\b[\s\S]*?<\/noscript[^>]*>/gi);
}

const ENTITIES = { amp: '&', quot: '"', '#39': "'", lt: '<', gt: '>' };

/** Body text of the document as served, without head, scripts, styles or noscript. */
export function servedText(html) {
  const live = stripInert(html);
  const headEnd = live.search(/<\/head>/i);
  return (headEnd < 0 ? live : live.slice(headEnd))
    .replace(/<script\b[\s\S]*?<\/script[^>]*>/gi, ' ')
    .replace(/<style\b[\s\S]*?<\/style[^>]*>/gi, ' ')
    .replace(/<template\b[\s\S]*?<\/template[^>]*>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    // One pass, so "&amp;lt;" becomes "&lt;" and is not decoded twice.
    .replace(/&(amp|quot|#39|lt|gt);/g, (_, name) => ENTITIES[name])
    .replace(/\s+/g, ' ');
}

/** Tags that make the browser fetch something, in document order. */
export function fetchTags(html) {
  const live = stripInert(html);
  const headEnd = live.search(/<\/head>/i);
  const tags = [];
  for (const match of live.matchAll(/<(link|script|img)\b([^>]*)>/gi)) {
    tags.push({ tag: match[1].toLowerCase(), attrs: attributes(match[2]), inHead: headEnd < 0 || match.index < headEnd });
  }
  return tags;
}

export function party(url, pageOrigin, firstPartyDomains) {
  const target = new URL(url);
  if (target.origin === pageOrigin) return 'same-origin';
  const host = target.hostname.replace(/\.$/, '').toLowerCase();
  return firstPartyDomains.some(domain => host === domain || host.endsWith(`.${domain}`)) ? 'first-party' : 'third-party';
}

function mediaApplies(media) {
  if (!media) return true;
  return !/^\s*print\s*$/i.test(media) && !/^\s*not\s+all\s*$/i.test(media);
}

/**
 * Initial resources named by the document, before CSS @import expansion.
 * Hints (preconnect, dns-prefetch, prefetch) are not fetches of a resource and
 * are left out. Icons and the web manifest are low-priority fetches that are
 * not part of JS/CSS budgets; they are kept as kind "other".
 */
export function documentResources(html, pageUrl) {
  const resources = [];
  for (const { tag, attrs, inHead } of fetchTags(html)) {
    if (tag === 'link') {
      const rel = (attrs.rel ?? '').toLowerCase().split(/\s+/);
      if (!attrs.href) continue;
      const url = new URL(attrs.href, pageUrl).href;
      if (rel.includes('stylesheet') && !('disabled' in attrs)) {
        resources.push({ url, kind: 'css', via: 'stylesheet', renderBlocking: inHead && mediaApplies(attrs.media), inHead });
      } else if (rel.includes('preload')) {
        const as = (attrs.as ?? '').toLowerCase();
        const kind = as === 'style' ? 'css' : as === 'script' ? 'js' : as === 'font' ? 'font' : as === 'image' ? 'image' : 'other';
        resources.push({ url, kind, via: 'preload', renderBlocking: false, inHead });
      } else if (rel.includes('modulepreload')) {
        resources.push({ url, kind: 'js', via: 'modulepreload', renderBlocking: false, inHead });
      } else if (rel.some(value => ['icon', 'shortcut', 'apple-touch-icon', 'manifest'].includes(value))) {
        resources.push({ url, kind: 'other', via: rel.join(' '), renderBlocking: false, inHead });
      }
    } else if (tag === 'script' && attrs.src) {
      const module = (attrs.type ?? '').toLowerCase() === 'module';
      const deferred = module || 'async' in attrs || 'defer' in attrs;
      resources.push({ url: new URL(attrs.src, pageUrl).href, kind: 'js', via: module ? 'module' : 'script',
        renderBlocking: inHead && !deferred, inHead });
    } else if (tag === 'img' && attrs.src && (attrs.loading ?? '').toLowerCase() !== 'lazy') {
      resources.push({ url: new URL(attrs.src, pageUrl).href, kind: 'image', via: 'img', renderBlocking: false, inHead });
    }
  }
  return resources;
}

/** URLs a stylesheet pulls in with @import, resolved against the stylesheet. */
export function cssImports(css, cssUrl) {
  const imports = [];
  const body = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const pattern = /@import\s+(?:url\(\s*(?:"([^"]*)"|'([^']*)'|([^)\s]*))\s*\)|"([^"]*)"|'([^']*)')([^;]*);/gi;
  for (const match of body.matchAll(pattern)) {
    const target = match.slice(1, 6).find(part => part !== undefined);
    imports.push({ url: new URL(target, cssUrl).href, media: match[6].trim() });
  }
  return imports;
}

/** Static imports of a Vite chunk, by output file name, from the client manifest. */
export function manifestImports(manifest) {
  const byFile = new Map(Object.values(manifest).map(entry => [entry.file, entry]));
  const keyed = manifest;
  return function closure(file) {
    const seen = new Set();
    const visit = name => {
      const entry = byFile.get(name);
      if (!entry) return;
      for (const key of entry.imports ?? []) {
        const imported = keyed[key]?.file;
        if (imported && !seen.has(imported)) { seen.add(imported); visit(imported); }
      }
    };
    visit(file);
    return [...seen];
  };
}
