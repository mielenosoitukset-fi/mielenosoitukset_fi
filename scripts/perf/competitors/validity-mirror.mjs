// Copy of the mission harness sample validity rules, scripts/perf/lib/validity.mjs at
// 9cdaef8c (PR #1632), used only while that file is not on this branch. Delete once it has merged.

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
