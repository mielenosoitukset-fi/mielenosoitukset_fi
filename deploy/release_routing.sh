#!/usr/bin/env bash
# Activate the reviewed Apache include that routes migrated GETs to the React
# host. This is the one irreversible-looking production step, so it is only run
# on an explicit request, validates the vhost, and restores the previous include
# if Apache, the services or the routed pages do not answer afterwards.
set -euo pipefail

expected_sha=${1:?full commit SHA required}
repo_dir=${PRODUCTION_REPO_DIR:-/var/www/mielenosoitukset_fi}
include=/etc/apache2/mielenosoitukset-react-ssr.conf
vhost=/etc/apache2/sites-enabled/mielenosoitukset-le-ssl.conf
reviewed="$repo_dir/deploy/apache/react-ssr-routing.conf"
backup_root=/root/apache-backups
probe_tmp=/run
# The helper always lives next to this script.
known_good="$(dirname "$0")/apache_known_good.sh"
probe_host=mielenosoitukset.fi
host_http=http://127.0.0.1:8090
# TEST-ONLY: the test harness sets ROUTING_TEST_MODE=1 to move these paths so the script can
# run unprivileged. Production never sets it, and without it these variables are ignored.
if [[ ${ROUTING_TEST_MODE:-} == 1 ]]; then
  include=${APACHE_ROUTING_INCLUDE:-$include}
  vhost=${APACHE_ROUTING_VHOST:-$vhost}
  backup_root=${ROUTING_BACKUP_ROOT:-$backup_root}
  probe_tmp=${ROUTING_PROBE_TMPDIR:-$probe_tmp}
fi
# Read-only: print the resolved paths and stop, before anything is checked or written.
if [[ ${ROUTING_PRINT_PATHS:-} == 1 ]]; then
  printf 'include=%s\nvhost=%s\nbackup_root=%s\nprobe_tmp=%s\nknown_good=%s\n' \
    "$include" "$vhost" "$backup_root" "$probe_tmp" "$known_good"
  exit 0
fi
# Keep this list in sync with the RewriteRules in react-ssr-routing.conf: a path
# is probed here only when the reviewed include is expected to route it.
routed_paths=(/ /cities /mielenosoitukset-tanaan /submit /calendar/ /calendar/2028/ /city/helsinki/calendar/)
# The app host serves its own hashed bundle links; Flask serves /static/**.
host_marker=/app-assets/

[[ $expected_sha =~ ^[0-9a-f]{40}$ ]] || {
  echo "release_routing.sh: expected a full 40-character commit SHA" >&2
  exit 2
}
[[ $(id -u) == 0 ]] || {
  echo "release_routing.sh: root required" >&2
  exit 2
}
log() { printf 'release_routing: %s\n' "$*"; }

# retry ATTEMPTS DELAY COMMAND...: a page can answer 503 for a moment while a
# freshly restarted Go API warms up. A real failure fails every attempt.
retry() {
  local attempts=$1 delay=$2 try
  shift 2
  for ((try = 1; try <= attempts; try++)); do
    "$@" && return 0
    ((try < attempts)) && sleep "$delay"
  done
  return 1
}

[[ -f $reviewed ]] || { log "missing $reviewed"; exit 1; }
[[ -f $vhost ]] || { log "missing vhost $vhost"; exit 1; }
[[ -f $include ]] || {
  log "$include does not exist; install it once by hand before using this command"
  exit 1
}
log "activating routing for ${expected_sha}"

# Match only real directives at the start of a line. The vhost documents the
# expected order in a comment that itself contains ProxyPass "/", and a comment
# must not be mistaken for the rule the include has to precede.
include_line=$(grep -nE '^[[:space:]]*Include[[:space:]]+.*mielenosoitukset-react-ssr\.conf' "$vhost" | head -1 | cut -d: -f1 || true)
proxy_line=$(grep -nE '^[[:space:]]*ProxyPass[[:space:]]+"/"' "$vhost" | head -1 | cut -d: -f1 || true)
if [[ -z $include_line ]]; then
  log "the TLS vhost does not include $include; add it before ProxyPass \"/\" first"
  exit 1
fi
if [[ -n $proxy_line && $include_line -ge $proxy_line ]]; then
  log "the include comes after the catch-all ProxyPass rule; fix the vhost order first"
  exit 1
fi

if cmp -s "$reviewed" "$include"; then
  log "routing include already matches ${expected_sha}"
  # No record is written here: nothing was configtested or reloaded in this run, so the
  # files on disk may differ from what the running Apache loaded. A missing or stale record
  # makes the consumer refuse, which is the safe side.
  exit 0
fi

# This rejected request performs no writes: Origin validation precedes rate
# counters, body parsing and MongoDB intake. A disabled/old Go service returns
# 503/405 instead of 403, and must never take ownership of the working form.
if grep -q 'http://127.0.0.1:8091/api/submissions' "$reviewed"; then
  submit_status=$(curl --silent --show-error --max-time 5 --output /dev/null \
    --write-out '%{http_code}' --request POST http://127.0.0.1:8091/api/submissions)
  if [[ $submit_status != 403 ]]; then
    log "Go submission intake is not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Same idea for the suggestion writes: a cross-site POST is refused (403) by the
# Go handler before any read or write; a disabled Go route falls through (404/405).
if grep -q 'save_suggestion\$" "http://127.0.0.1:8091' "$reviewed"; then
  suggestion_status=$(curl --silent --show-error --max-time 5 --output /dev/null \
    --write-out '%{http_code}' --request POST --header 'Sec-Fetch-Site: cross-site' \
    http://127.0.0.1:8091/suggest_change/000000000000000000000000)
  if [[ $suggestion_status != 403 ]]; then
    log "Go suggestion writes are not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Contact: Go answers a GET to /contact with 405 (Allow: POST) before quotas,
# tokens or any database work; without the flag the route falls through.
if grep -q '^RewriteRule "\^/contact\$" "http://127.0.0.1:8091/contact"' "$reviewed"; then
  # A freshly restarted Go API can take a moment; retry like the page probes.
  contact_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/contact || true) == 405 ]]
  }
  if ! retry 5 2 contact_ready; then
    log "Go contact form is not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Campaign volunteers: Go answers a GET to the signup path with 405 (Allow:
# POST) before any database work; without the flag the route falls through.
if grep -q '^RewriteRule "\^/kampanja/api/volunteers\$" "http://127.0.0.1:8091/' "$reviewed"; then
  volunteers_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/kampanja/api/volunteers || true) == 405 ]]
  }
  if ! retry 5 2 volunteers_ready; then
    log "Go campaign volunteer signup is not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Settings writes: with the write flag Go answers a GET to /api/account/profile
# with 405 (Allow: POST) before any session or database work; without it the
# path is unknown (404). The settings page only posts to Go when the flag is on.
if grep -q '^RewriteRule "\^/api/account/profile\$" "http://127.0.0.1:8091' "$reviewed"; then
  settings_writes_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/api/account/profile || true) == 405 ]]
  }
  if ! retry 5 2 settings_writes_ready; then
    log "Go settings writes are not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Token confirm pages: with the flag Go answers a GET to the confirm POST path
# with 405 (Allow: POST) before any database work; without it the path is
# unknown (404), and the React page's button would have nothing to post to.
if grep -q '^RewriteRule "\^/api/campaign-volunteers/confirm\$" "http://127.0.0.1:8091' "$reviewed"; then
  volunteer_confirm_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/api/campaign-volunteers/confirm || true) == 405 ]]
  }
  if ! retry 5 2 volunteer_confirm_ready; then
    log "Go volunteer confirmation is not enabled/ready; keeping the current routing"
    exit 1
  fi
fi
if grep -q '^RewriteRule "\^/api/account/confirm-email\$" "http://127.0.0.1:8091' "$reviewed"; then
  email_confirm_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/api/account/confirm-email || true) == 405 ]]
  }
  if ! retry 5 2 email_confirm_ready; then
    log "Go e-mail confirmation is not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Organization invitations: with the flag and both team ids Go answers a GET to
# the accept path with 405 (Allow: POST) before the session or any database work;
# without them the path is unknown (404).
if grep -q '^RewriteRule "\^/api/organizations/\[0-9a-f\]{24}/invitation(/accept)?\$" "http://127.0.0.1:8091' "$reviewed"; then
  org_invite_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/api/organizations/000000000000000000000000/invitation/accept || true) == 405 ]]
  }
  if ! retry 5 2 org_invite_ready; then
    log "Go organization invitations are not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Organization account requests: with the flag Go answers a GET to the submit
# path with 405 (Allow: POST) before the session or any database work; without
# it the path is unknown (404).
if grep -q '^RewriteRule "\^/organisaatiot/hae\$" "http://127.0.0.1:8091' "$reviewed"; then
  org_requests_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/api/organization-requests || true) == 405 ]]
  }
  if ! retry 5 2 org_requests_ready; then
    log "Go organization requests are not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

# Organization access recovery: same 405 on GET when the flag is on.
if grep -q '^RewriteRule "\^/organisaatiot/palautus\$" "http://127.0.0.1:8091' "$reviewed"; then
  org_recovery_ready() {
    [[ $(curl --silent --max-time 5 --output /dev/null --write-out '%{http_code}' \
      http://127.0.0.1:8091/api/organization-requests/recovery || true) == 405 ]]
  }
  if ! retry 5 2 org_recovery_ready; then
    log "Go organization recovery is not enabled/ready; keeping the current routing"
    exit 1
  fi
fi

install -d -m 0700 "$backup_root"
backup="$backup_root/mielenosoitukset-react-ssr.conf.$(date -u +%Y%m%dT%H%M%SZ)"
cp -a "$include" "$backup"
log "saved the active include to ${backup}"

restore() {
  set +e
  cp -a "$backup" "$include"
  if apache2ctl configtest; then
    systemctl reload apache2 || log "warning: reloading Apache after the restore failed"
    log "restored the previous routing include"
  else
    log "warning: the restored include does not pass configtest; inspect Apache before continuing"
  fi
}
trap 'status=$?; if [[ $status -ne 0 ]]; then restore; fi; exit $status' EXIT

install -m 0644 "$reviewed" "$include"
apache2ctl configtest
# Fingerprint the config that configtest just accepted, before the reload and the probes.
config_fp=$("$known_good" hash) || {
  config_fp=
  log "warning: could not fingerprint the Apache config; it will not be recorded"
}
systemctl reload apache2

# The vhost restricts the origin to Cloudflare peer addresses, so a loopback TLS
# request always answers 403. Verify the app host directly, then verify the
# public URL; a Cloudflare challenge is reported instead of rolling back a
# correct include, but a public page without the app host's markup is a real
# routing failure and does roll back.
probe_origin() {
  local path=$1 body
  body=$(mktemp "$probe_tmp/moso-routing-probe.XXXXXX")
  if ! curl --fail --silent --show-error --max-time 10 \
      --output "$body" "${host_http}${path}"; then
    rm -f -- "$body"
    log "the app host did not answer ${path}"
    return 1
  fi
  if ! grep -q -- "$host_marker" "$body"; then
    rm -f -- "$body"
    log "the app host answered ${path} without its own assets"
    return 1
  fi
  rm -f -- "$body"
  return 0
}

probe_public() {
  local path=$1 body status
  body=$(mktemp "$probe_tmp/moso-routing-probe.XXXXXX")
  status=$(curl --silent --show-error --max-time 20 \
    --dump-header "${body}.headers" --output "$body" --write-out '%{http_code}' \
    "https://${probe_host}${path}" 2>/dev/null) || true
  [[ $status =~ ^[0-9]{3}$ ]] || status=000
  if [[ $status == 000 ]]; then
    rm -f -- "$body" "${body}.headers"
    log "warning: the public page ${path} was unreachable; routing is verified on the app host only"
    return 0
  fi
  if [[ $status == 403 ]] && grep -qi 'cf-mitigated: *challenge' "${body}.headers"; then
    rm -f -- "$body" "${body}.headers"
    log "warning: Cloudflare challenged the public probe for ${path}; routing is verified on the app host only"
    return 0
  fi
  if [[ $status != 200 ]] || ! grep -q -- "$host_marker" "$body"; then
    rm -f -- "$body" "${body}.headers"
    log "the public page ${path} answered ${status} without the app host markup"
    return 1
  fi
  rm -f -- "$body" "${body}.headers"
  return 0
}

probe_all() {
  local path
  for path in "${routed_paths[@]}"; do
    retry 3 2 probe_origin "$path" || return 1
    retry 3 2 probe_public "$path" || return 1
  done
}

# Record fingerprint $2 as known good for commit $1, only ever called after every probe passed.
record_known_good() {
  if [[ -z $2 ]]; then
    log "warning: no config fingerprint to record; known-good record not updated"
  elif ! "$known_good" write "$1" "$2"; then
    log "warning: could not record the known-good Apache config fingerprint"
  fi
}

probe_all

trap - EXIT
log "routing include is active; previous version saved at ${backup}"
# Every probe passed: record the fingerprint taken after configtest, before the reload, as known
# good, so a later graceful reload can confirm the config on disk is the one verified.
record_known_good "$expected_sha" "$config_fp"
