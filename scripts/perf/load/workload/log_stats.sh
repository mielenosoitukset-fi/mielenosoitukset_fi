#!/bin/bash
# Aggregate request statistics from Apache access logs, for load-test workload models.
#
#   log_stats.sh web=/path/site.log.2.gz web=/path/site.log.1 web=/path/site.log api=/path/api.log ... | gzip -dc
#
# Arguments are tag=file pairs in time order (gzip or plain). "web" files use the
# site format `%a %{c}a %l %u %t "%r" %>s %O "%{Referer}i" "%{User-Agent}i" "%{request-id}" %D`;
# any other tag is read the same way and counted as its own class. Output is a
# gzip-compressed TSV of counts per minute, per route family, latency histograms
# and per-second peaks. It never prints an IP address, a query string or a user
# agent below 500 requests. Runs at the lowest CPU and IO priority, so it is safe
# on a production host; it only reads the files it is given.
set -euo pipefail
[ $# -gt 0 ] || { echo "usage: $0 tag=file ..." >&2; exit 2; }
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
LOW=(nice -n 19)
command -v ionice >/dev/null && LOW+=(ionice -c3)

for arg in "$@"; do
  tag=${arg%%=*}; file=${arg#*=}
  echo "##FILE $tag"
  zcat -f "$file"
done | "${LOW[@]}" awk -F'"' -v out="$OUT" '
function fam(path, method,   p) {
  p = path
  if (p == "/health") return "health"
  if (p ~ /^\/app-assets\// || p ~ /^\/static\// || p ~ /\.(js|css|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|map|webmanifest)$/) return "static"
  if (p ~ /^\/(robots\.txt|sitemap[^\/]*\.xml|ads\.txt|\.well-known\/)/) return "seo"
  if (p ~ /^\/api\/demonstrations\/?$/) return "api_list"
  if (p ~ /^\/api\/demonstrations\/[^\/]+/) return "api_detail"
  if (p ~ /^\/api\/home/) return "api_home"
  if (p ~ /^\/api\/(session|auth\/me)/) return "api_session"
  if (p ~ /^\/api\/analytics\/vitals/) return "api_vitals"
  if (p ~ /^\/api\/analytics/) return "api_analytics"
  if (p ~ /^\/api\/(cities|calendar|series|organizations?|tags|public-status|today)/) return "api_public_other"
  if (p ~ /^\/api\//) return "api_other"
  if (p == "/") return "html_home"
  if (p ~ /^\/(demonstrations|cities|mielenosoitukset-tanaan)\/?$/ || p ~ /^\/city\/[^\/]+\/?$/ || p ~ /^\/city\/[^\/]+\/tanaan$/ || p ~ /^\/tag\/[^\/]+\/?$/) return "html_listing"
  if (p ~ /^\/demonstration\//) return "html_detail"
  if (p ~ /calendar/) return "html_calendar"
  if (p ~ /^\/organization\//) return "html_org"
  if (p ~ /^\/admin/) return "admin"
  if (p ~ /^\/(users|auth|login|logout)/) return "auth"
  if (p ~ /^\/(submit|contact|suggest_change|cancel_demonstration)/) return "forms"
  return "other"
}
function cls(f) {
  if (f ~ /^html_/) return "html"
  if (f ~ /^api_/) return "api"
  if (f == "static" || f == "seo") return "static"
  if (f == "health") return "health"
  return "other"
}
function lbucket(ms) {
  if (ms < 1000) return int(ms / 5) * 5
  if (ms < 10000) return int(ms / 100) * 100
  if (ms < 60000) return int(ms / 1000) * 1000
  return 60000
}
function flush_seconds(   s) {
  for (s in sec) { sech[tag, sec[s]]++; if (sec[s] > secmax[tag]) { secmax[tag] = sec[s]; secmaxat[tag] = s } }
  split("", sec)
}
/^##FILE / { flush_seconds(); split($0, a, " "); tag = a[2]; next }
{
  head = $1
  n = split(head, h, " ")
  if (n < 5) next
  ip = h[1]
  ts = ""
  for (i = 2; i <= n; i++) if (substr(h[i], 1, 1) == "[") { ts = substr(h[i], 2); break }
  if (ts == "") next
  minute = substr(ts, 1, 17)
  day = substr(ts, 1, 11)
  split($2, r, " ")
  method = r[1]; path = r[2]
  q = index(path, "?"); if (q > 0) path = substr(path, 1, q - 1)
  split($3, sb, " "); status = sb[1] + 0
  ua = tolower($6)
  d = $NF; gsub(/ /, "", d)
  ms = (d ~ /^[0-9]+$/) ? d / 1000 : -1
  if (tag != "web") f = tag; else f = fam(path, method)
  c = (tag != "web") ? tag : cls(f)
  bot = (ua ~ /bot|crawl|spider|slurp|facebookexternalhit|meta-external|bytespider|gptbot|claude|perplexity|ahrefs|semrush|petal|yandex|headless|python|curl|wget|go-http|node|okhttp|java\/|scrapy|uptimerobot|monitor|lighthouse|pingdom|feed/) ? 1 : 0

  key = tag SUBSEP minute
  mtot[key]++; mcls[key, c]++
  if (bot) mbot[key]++; else { mh[key, c]++; if (f == "html_detail" || f == "html_listing" || f == "html_home" || f == "api_list" || f == "api_detail") mess[key]++ }
  if (ms >= 0) { msum[key] += ms }
  if (!((key, ip) in mip)) { mip[key, ip] = 1; mdist[key]++ }
  sec[ts]++

  dtot[tag, day]++; dfam[tag, day, f]++
  fcount[f]++; if (bot) fbot[f]++
  sc = int(status / 100); fstat[f, sc]++
  if (method != "GET" && method != "HEAD") fwrite[f]++
  if (ms >= 0) lh[f, lbucket(ms)]++
  uak = substr($6, 1, 70); gsub(/\t/, " ", uak); uac[c, uak]++

}
END {
  flush_seconds()
  for (k in mtot) { split(k, kk, SUBSEP); printf "M\t%s\t%s\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%.1f\t%d\t%d\t%d\t%d\t%d\n", kk[1], kk[2], mtot[k], mcls[k, "html"], mcls[k, "api"], mcls[k, "static"], mcls[k, "health"], mcls[k, "other"], mbot[k], msum[k], mdist[k], mh[k, "html"], mh[k, "api"], mh[k, "static"], mess[k] }
  for (k in dtot) { split(k, kk, SUBSEP); printf "D\t%s\t%s\t%d\n", kk[1], kk[2], dtot[k] }
  for (k in dfam) { split(k, kk, SUBSEP); printf "DF\t%s\t%s\t%s\t%d\n", kk[1], kk[2], kk[3], dfam[k] }
  for (f in fcount) printf "F\t%s\t%d\t%d\t%d\n", f, fcount[f], fbot[f], fwrite[f]
  for (k in fstat) { split(k, kk, SUBSEP); printf "S\t%s\t%s\t%d\n", kk[1], kk[2], fstat[k] }
  for (k in lh) { split(k, kk, SUBSEP); printf "L\t%s\t%s\t%d\n", kk[1], kk[2], lh[k] }
  for (k in sech) { split(k, kk, SUBSEP); printf "PS\t%s\t%s\t%d\n", kk[1], kk[2], sech[k] }
  for (t in secmax) printf "PSMAX\t%s\t%s\t%d\n", t, secmaxat[t], secmax[t]
  for (k in uac) { split(k, kk, SUBSEP); if (uac[k] >= 500) printf "UA\t%s\t%s\t%d\n", kk[1], kk[2], uac[k] }
}' > "$OUT/stats.tsv"
gzip -c "$OUT/stats.tsv"
