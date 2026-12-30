// When a page load does not measure the page that was asked for. No imports,
// so unit tests run without the harness dependencies.

/** Titles of interstitial pages: Cloudflare challenges (English and Finnish) and similar bot walls. */
export const CHALLENGE_TITLE = /just a moment|pieni hetki|attention required|checking your browser|verify you are human|access denied/i;

/**
 * The reason a load is invalid, or null when it measured the requested page.
 * A redirect that ends on the same host with a 2xx status is valid (the
 * recurring-slug route answers 301 to its canonical URL by design).
 */
export function invalidReason({ status, mitigated = null, title = null, finalUrl = null, expectedHost = null }) {
  if (mitigated) return `Cloudflare ${mitigated} (cf-mitigated, HTTP ${status})`;
  if (status == null) return 'no response';
  if (status < 200 || status >= 300) return `HTTP ${status}`;
  if (title && CHALLENGE_TITLE.test(title)) return `interstitial page titled "${title.slice(0, 60)}"`;
  if (expectedHost && finalUrl) {
    const host = new URL(finalUrl).host;
    if (host !== expectedHost) return `ended on ${host}, not ${expectedHost}`;
  }
  return null;
}

/**
 * Why a load in a fixture or loopback run is invalid because it reached for
 * the live site, or null. site_requests counts requests that went out to the
 * site's hosts; site_blocked lists the ones the browser's safety net failed.
 * Either one voids the run: such runs must never touch the live site.
 */
export function siteContactReason({ site_requests: sent = 0, site_blocked: blocked = [] } = {}) {
  const failed = blocked ?? [];
  if (!(sent > 0) && !failed.length) return null;
  return `reached for the live site: ${sent ?? 0} request(s) went out and ${failed.length} were failed by the safety net${failed.length ? ` (first: ${failed[0]})` : ''}`;
}
