#!/usr/bin/env bash
# Record or check a fingerprint of the active Apache configuration.
#
#   apache_known_good.sh hash                    print the fingerprint of the active config
#   apache_known_good.sh write <sha> [<fp>]      record a fingerprint as known good for commit <sha> (root);
#                                                <fp> is a fingerprint taken earlier, default: take it now
#   apache_known_good.sh check                   exit 0 only if the active config matches the record
#   apache_known_good.sh paths                   print the resolved config dir, record path and owner uid
#
# The fingerprint is the sha256 of the output of
#   (cd CONF_DIR && find -L . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum)
# so it covers exactly the relative path and the content of every regular file under the Apache
# config directory, reached through symlinks. A file added, removed, renamed or changed, or a
# symlink to a regular file enabled (added) or disabled (removed), changes it; so does
# retargeting a symlink to a file with different content or moving a link. It does NOT cover:
# file permissions or ownership, empty directories, dangling symlinks and symlinks to
# directories themselves (only the regular files reached through them count), a symlink's target
# name when the content is identical, or anything outside the directory. A config-syntax test
# only checks syntax; this tells a later operator that the file contents on disk are the ones a
# release verified.
#
# Any failure while fingerprinting (missing or unreadable directory, a file that cannot be
# read or vanishes mid-run, a symlink loop, no files at all) is an error: nothing is
# printed, recorded or accepted.
#
# The record is written only after a release's health checks pass (release_routing.sh).
# Format: one line "<fingerprint> <UTC time> <commit sha>". Its directory must be owned by
# root and not writable by group or others, and so must every parent directory up to /,
# otherwise the record is neither written nor trusted. Nothing in this repository calls
# "check" yet; a separate consumer recomputes the fingerprint and compares it.
#
# TEST-ONLY: when APACHE_KNOWN_GOOD_TEST_MODE=1 (never set in production) the variables
# APACHE_CONF_DIR, APACHE_KNOWN_GOOD_FILE and APACHE_KNOWN_GOOD_OWNER_UID (an extra uid
# accepted as owner) are honoured, and sticky directories such as /tmp are accepted as
# parents. Without the flag those variables are ignored and the paths and uid 0 are fixed.
set -euo pipefail

conf_dir=/etc/apache2
record=/var/lib/mielenosoitukset/apache-known-good
test_uid=
test_mode=0
if [[ ${APACHE_KNOWN_GOOD_TEST_MODE:-} == 1 ]]; then
  test_mode=1
  conf_dir=${APACHE_CONF_DIR:-$conf_dir}
  record=${APACHE_KNOWN_GOOD_FILE:-$record}
  test_uid=${APACHE_KNOWN_GOOD_OWNER_UID:-}
fi

die() { echo "apache_known_good.sh: $*" >&2; exit 1; }

# Every step is checked by hand: this runs inside $(...) on a path where errexit is off.
fingerprint() {
  local work
  [[ -d $conf_dir && -r $conf_dir && -x $conf_dir ]] || { echo "apache_known_good.sh: cannot read $conf_dir" >&2; return 1; }
  work=$(mktemp -d) || return 1
  if ! _fingerprint_into "$work"; then
    rm -rf -- "$work"
    return 1
  fi
  rm -rf -- "$work"
}

_fingerprint_into() {
  local work=$1
  (cd "$conf_dir" && find -L . -type f -print0 > "$work/files") || { echo "apache_known_good.sh: listing $conf_dir failed" >&2; return 1; }
  LC_ALL=C sort -z "$work/files" > "$work/sorted" || return 1
  [[ -s $work/sorted ]] || { echo "apache_known_good.sh: no files under $conf_dir" >&2; return 1; }
  (cd "$conf_dir" && xargs -0 sha256sum < "$work/sorted" > "$work/sums") || { echo "apache_known_good.sh: hashing files under $conf_dir failed" >&2; return 1; }
  [[ -s $work/sums ]] || return 1
  sha256sum < "$work/sums" | cut -d' ' -f1
}

# One directory: owned by root (or the test uid in test mode) and closed to group/others.
# Test mode also accepts a sticky directory (such as /tmp) as a parent if its owner passes;
# the record directory itself never gets that exemption.
trusted_dir() {
  local dir=$1 is_parent=${2:-} owner mode
  read -r owner mode < <(stat -c '%u %a' "$dir" 2>/dev/null || stat -f '%u %p' "$dir") || return 1
  (( ${#mode} <= 4 )) || mode=${mode: -4} # BSD prints the file type bits too; keep the permission bits with sticky
  [[ $mode =~ ^[0-7]+$ ]] || return 1
  [[ $owner == 0 || ( $test_mode == 1 && -n $test_uid && $owner == "$test_uid" ) ]] || return 1
  if [[ $test_mode == 1 && $is_parent == parent ]] && (( (8#$mode & 8#1000) != 0 )); then return 0; fi
  (( (8#$mode & 8#022) == 0 ))
}

# The record directory must be a real directory, and it and every parent up to / must be trusted.
safe_record_dir() {
  local dir=$1 real
  [[ -d $dir && ! -L $dir ]] || return 1
  real=$(cd "$dir" && pwd -P) || return 1
  trusted_dir "$real" || return 1
  while [[ $real != / ]]; do
    real=$(dirname "$real")
    trusted_dir "$real" parent || return 1
  done
}

case "${1:-}" in
  paths) printf 'conf_dir=%s\nrecord=%s\nowner_uid=%s\n' "$conf_dir" "$record" "0${test_uid:+ or $test_uid}" ;;
  hash)
    fp=$(fingerprint) || exit 1
    printf '%s\n' "$fp"
    ;;
  write)
    sha=${2:?commit sha required}
    [[ $sha =~ ^[0-9a-f]{40}$ ]] || { echo "apache_known_good.sh: expected a full 40-character commit SHA" >&2; exit 2; }
    if [[ -n ${3:-} ]]; then
      fp=$3
      [[ $fp =~ ^[0-9a-f]{64}$ ]] || { echo "apache_known_good.sh: expected a 64-character hex fingerprint" >&2; exit 2; }
    else
      fp=$(fingerprint) || exit 1
    fi
    dir=$(dirname "$record")
    # Create only when missing; an existing directory is never adjusted, only verified.
    [[ -d $dir ]] || install -d -m 0755 "$dir" || die "cannot create $dir"
    safe_record_dir "$dir" || die "$dir must be a directory and its parents must be owned by root and not writable by group or others"
    tmp=$(mktemp "${record}.XXXXXX") || die "cannot create a temporary record"
    now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    if ! { printf '%s %s %s\n' "$fp" "$now" "$sha" > "$tmp" && chmod 0644 "$tmp" && mv -f "$tmp" "$record"; }; then
      rm -f -- "$tmp"
      die "cannot write $record"
    fi
    ;;
  check)
    safe_record_dir "$(dirname "$record")" || die "the record directory is missing or not trusted"
    [[ -f $record && ! -L $record ]] || die "no known-good record"
    want=$(cut -d' ' -f1 "$record") || die "cannot read the record"
    [[ $want =~ ^[0-9a-f]{64}$ ]] || die "the known-good record is malformed"
    have=$(fingerprint) || exit 1
    [[ $want == "$have" ]] || die "the active config differs from the known-good record"
    ;;
  *) echo "usage: apache_known_good.sh hash | write <sha> [<fingerprint>] | check | paths" >&2; exit 2 ;;
esac
