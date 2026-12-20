#!/usr/bin/env bash
# Record or check a fingerprint of the active Apache configuration.
#
#   apache_known_good.sh hash             print the fingerprint of the active config
#   apache_known_good.sh write <sha>      record it as known good for commit <sha> (root)
#   apache_known_good.sh check            exit 0 only if the active config matches the record
#
# The fingerprint is the sha256 of the sorted "sha256  path" list of every file under the
# Apache config directory, following symlinks, so a changed, added, removed, enabled or
# disabled file changes it. A config-syntax test only checks syntax; this tells a later
# operator that the config on disk is the one a release verified.
#
# The record is written only after a release's health checks pass (release_routing.sh).
# Format: one line "<fingerprint> <UTC time> <commit sha>".
set -euo pipefail

conf_dir=${APACHE_CONF_DIR:-/etc/apache2}
record=${APACHE_KNOWN_GOOD_FILE:-/var/lib/mielenosoitukset/apache-known-good}

fingerprint() {
  (cd "$conf_dir" && find -L . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) | sha256sum | cut -d' ' -f1
}

case "${1:-}" in
  hash) fingerprint ;;
  write)
    sha=${2:?commit sha required}
    [[ $sha =~ ^[0-9a-f]{40}$ ]] || { echo "apache_known_good.sh: expected a full 40-character commit SHA" >&2; exit 2; }
    install -d -m 0755 "$(dirname "$record")"
    tmp=$(mktemp "${record}.XXXXXX")
    printf '%s %s %s\n' "$(fingerprint)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$sha" > "$tmp"
    chmod 0644 "$tmp"
    mv -f "$tmp" "$record"
    ;;
  check)
    [[ -f $record ]] || { echo "apache_known_good.sh: no known-good record" >&2; exit 1; }
    want=$(cut -d' ' -f1 "$record")
    [[ $want == "$(fingerprint)" ]] || { echo "apache_known_good.sh: the active config differs from the known-good record" >&2; exit 1; }
    ;;
  *) echo "usage: apache_known_good.sh hash | write <sha> | check" >&2; exit 2 ;;
esac
