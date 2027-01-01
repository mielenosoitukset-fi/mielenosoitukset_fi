#!/usr/bin/env bash

set -euo pipefail

repo_dir="${PRODUCTION_REPO_DIR:-/var/www/mielenosoitukset_fi}"
service_name="${PRODUCTION_SERVICE_NAME:-mielenosoitukset_fi}"
health_url="${PRODUCTION_HEALTH_URL:-http://mielenosoitukset.fi/health}"
health_socket="${PRODUCTION_HEALTH_SOCKET:-${repo_dir}/mielenosoitus.sock}"
build_sha_file="${PRODUCTION_BUILD_SHA_FILE:-${repo_dir}/.deploy-build-sha}"
deploy_env="${PRODUCTION_DEPLOY_ENV:-/etc/mielenosoitukset-fi/deploy.env}"

# load_deploy_env FILE: optional root-owned settings for this host, such as the
# application virtual environment. The file is parsed, never sourced, and only
# PRODUCTION_PYTHON and PRODUCTION_DEPENDENCY_RECEIPT are accepted. Variables
# already set in the environment win. Prints the two values, one per line.
load_deploy_env() {
  local file=$1 python=${PRODUCTION_PYTHON:-} receipt=${PRODUCTION_DEPENDENCY_RECEIPT:-} key value line
  local file_python="" file_receipt=""
  if [[ -e $file ]]; then
    if [[ ! -f $file || -L $file || ! -O $file ]]; then
      echo "production_deploy.sh: $file must be a regular file owned by the deploying user" >&2
      return 2
    fi
    if [[ -n $(find "$file" -maxdepth 0 \( -perm -020 -o -perm -002 \)) ]]; then
      echo "production_deploy.sh: $file must not be group- or world-writable" >&2
      return 2
    fi
    while IFS= read -r line || [[ -n $line ]]; do
      [[ $line =~ ^[[:space:]]*(#|$) ]] && continue
      if [[ ! $line =~ ^([A-Z_]+)=(/[A-Za-z0-9._/-]+)$ ]]; then
        echo "production_deploy.sh: unsupported line in $file" >&2
        return 2
      fi
      key=${BASH_REMATCH[1]} value=${BASH_REMATCH[2]}
      case $key in
        PRODUCTION_PYTHON) file_python=$value ;;
        PRODUCTION_DEPENDENCY_RECEIPT) file_receipt=$value ;;
        *) echo "production_deploy.sh: unsupported setting $key in $file" >&2; return 2 ;;
      esac
    done < "$file"
    if [[ -n $file_python && ! -x $file_python ]]; then
      echo "production_deploy.sh: PRODUCTION_PYTHON in $file is not executable" >&2
      return 2
    fi
  fi
  printf '%s\n%s\n' "${python:-${file_python:-python3}}" \
    "${receipt:-${file_receipt:-/var/lib/mielenosoitukset-fi-deploy/dependencies.json}}"
}

routing=false
skip_public=false
rollback=false
expected_sha=""

for argument in "$@"; do
  case "$argument" in
    --routing) routing=true ;;
    --skip-public) skip_public=true ;;
    --rollback) rollback=true ;;
    *)
      if [[ -n "$expected_sha" ]]; then
        echo "production_deploy.sh: unexpected argument: $argument" >&2
        exit 2
      fi
      expected_sha="$argument"
      ;;
  esac
done

if [[ "$rollback" == true && "$skip_public" == true ]]; then
  echo "production_deploy.sh: --rollback cannot skip the public host" >&2
  exit 2
fi
if [[ ! "$expected_sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "production_deploy.sh: expected a full 40-character commit SHA" >&2
  exit 2
fi

exec 9>"${PRODUCTION_LOCK_FILE:-/run/lock/mielenosoitukset-fi-deploy.lock}"
flock -w 300 9 || {
  echo "production_deploy.sh: another deployment still holds the lock" >&2
  exit 1
}

# Read host settings only while holding the lock, so a deploy queued behind a
# migration that changes deploy.env uses the settings the migration left.
{ read -r production_python && read -r dependency_receipt; } < <(load_deploy_env "$deploy_env") || exit 2
[[ -n ${production_python:-} && -n ${dependency_receipt:-} ]] || exit 2

cd "$repo_dir"
git config --global --add safe.directory "$repo_dir" >/dev/null 2>&1 || true

state_dir=${PRODUCTION_STATE_DIR:-/var/lib/mielenosoitukset-fi-deploy}
receipt=$state_dir/last-successful.json
hold_file=${PRODUCTION_HOLD_FILE:-$state_dir/hold}
managed_file=${PRODUCTION_MIGRATIONS_MANAGED_FILE:-/etc/mielenosoitukset-fi/migrations-managed}
if [[ -e $hold_file ]]; then
  echo "production_deploy.sh: deployment admission is held; inspect $hold_file" >&2
  exit 1
fi

git fetch --prune origin main
main_sha="$(git rev-parse origin/main)"
if [[ "$rollback" == true ]]; then
  # Automatic rollback of the failed release $expected_sha (maintainer decision
  # 2026-12-01), only to the revision the receipt verified before it.
  failed_sha=$expected_sha
  read -r expected_sha rollback_mode rollback_routing < <("$production_python" <(git show "${main_sha}:deploy/release_state.py") \
    --receipt "$receipt" --repo "$repo_dir" --rollback-target "$failed_sha") || true
  [[ ${expected_sha:-} =~ ^[0-9a-f]{40}$ ]] || {
    echo "production_deploy.sh: no verified revision before ${failed_sha}; refusing the rollback" >&2
    exit 1
  }
  # A release refused before any effect (stale, held, locked) left production
  # on the receipt's revision: nothing to undo.
  if [[ $rollback_mode == unrecorded && $(git rev-parse HEAD) != "$failed_sha" &&
        $(cat "$build_sha_file" 2>/dev/null) != "$failed_sha" ]]; then
    echo "Nothing from ${failed_sha} reached production; it still serves ${expected_sha}."
    echo "rollback_sha=${expected_sha}"
    exit 0
  fi
  previous_sha=$expected_sha
  if [[ ${rollback_routing:-} == routing ]]; then routing=true; fi
  echo "production_deploy.sh: rolling back ${failed_sha} to ${expected_sha}" >&2
else
  if [[ "$main_sha" != "$expected_sha" ]]; then
    echo "production_deploy.sh: requested ${expected_sha}, but origin/main is ${main_sha}; refusing a stale deployment" >&2
    # Exit 3 plus this marker: a neutral skip for the workflow, nothing was touched.
    # CONTRACT with deploy/classify_deploy_result.py: print this line only
    # immediately before a pre-effect stale exit, never on any failure path.
    echo "deploy_skipped=stale ${expected_sha}" >&2
    exit 3
  fi

  # All admission checks precede tracked overlays, dependency changes or reloads.
  previous_sha=$("$production_python" <(git show "${expected_sha}:deploy/release_state.py") \
    --receipt "$receipt" --fallback-file "$build_sha_file" --repo "$repo_dir" \
    --check "$expected_sha") || exit 1
fi
[[ $previous_sha =~ ^[0-9a-f]{40}$ ]] || {
  echo "production_deploy.sh: missing verified serving baseline" >&2
  exit 1
}

# A duplicate successful revision verifies readiness without repeating reloads.
if [[ $rollback == false && -f $receipt && $previous_sha == "$expected_sha" &&
      $(git rev-parse HEAD) == "$expected_sha" &&
      $(cat "$build_sha_file") == "$expected_sha" ]]; then
  if "$production_python" deploy/run_migrations.py --check --baseline "$previous_sha" &&
     "$production_python" deploy/verify_health_sha.py "$expected_sha" "$health_url" \
       --unix-socket "$health_socket" --attempts 1 --timeout 5 &&
     "$production_python" deploy/verify_health_sha.py "$expected_sha" http://127.0.0.1:8091/health --attempts 1 --timeout 5 &&
     "$production_python" deploy/verify_health_sha.py "$expected_sha" http://127.0.0.1:8090/health --attempts 1 --timeout 5 &&
     { [[ $routing == false ]] || cmp -s deploy/apache/react-ssr-routing.conf /etc/apache2/mielenosoitukset-react-ssr.conf; }; then
    echo "Already verified ${expected_sha}; no repeated deployment effects."
    exit 0
  fi
fi

# Protect worker respawns before exposing any new source or dependencies.
install -d -m 0755 "$(dirname "$managed_file")"
install -m 0644 /dev/null "$managed_file"

stash_ref=""

restore_local_changes() {
  if [[ -n "$stash_ref" ]] && git rev-parse --verify "$stash_ref" >/dev/null 2>&1; then
    if ! git stash pop "$stash_ref"; then
      echo "production_deploy.sh: deployed successfully, but server-local tracked changes need manual conflict resolution" >&2
      return 1
    fi
  fi
}
trap restore_local_changes EXIT

# Compiled translation catalogs (.mo) are build output now. Before they were
# untracked, a UI translation approval could modify them on this host; drop such
# edits so the stash cannot conflict with their removal. The .po files hold the
# real content and the .mo files are rebuilt from them below.
git ls-files -m -- 'mielenosoitukset_fi/translations/*/LC_MESSAGES/messages.mo' | xargs -r git checkout --

if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  git stash push -m "automatic production deploy before ${expected_sha}"
  stash_ref="stash@{0}"
fi

if [[ "$rollback" == true ]]; then
  # Detached, so local main keeps its position and the next deployment still
  # fast-forwards from it.
  git switch --detach "$expected_sha"
else
  git switch main
  git merge --ff-only "$expected_sha"
fi

"$production_python" "$repo_dir/deploy/install_dependencies.py" \
  --repo "$repo_dir" --receipt "$dependency_receipt" --baseline-sha-file "$build_sha_file"

if ! restore_local_changes; then
  trap - EXIT
  exit 1
fi
trap - EXIT

# The .mo catalogs are not in git. Build them from the merged .po files before
# the reload; a catalog that does not compile aborts the release.
"$production_python" "$repo_dir/scripts/compile_translations.py"

chown -R www-data:www-data "$repo_dir"

# Pending data changes require an explicitly approved phase under this lock.
"$production_python" deploy/run_migrations.py --check --baseline "$previous_sha"

# Index builds are synchronous even with background=True. Finish the
# idempotent provisioning step while old workers still serve traffic. A
# rollback skips it: index changes are never reverted automatically.
if [[ "$rollback" == false ]]; then
  "$production_python" -m mielenosoitukset_fi.scripts.provision_public_indexes
fi

# Backup timers and alerts (OPS-01) follow the repository. They never touch a
# public service, so a failure here is reported loudly but does not block the
# release. They run before the reload so that any host directory they create or
# tighten is in place when the config check below and the new workers run.
if ! "$repo_dir/deploy/backup/install_units.sh"; then
  echo "::warning::backup units were not updated for ${expected_sha}; see the deploy log and docs/backups.md"
  echo "production_deploy.sh: backup unit install failed; the release continues" >&2
fi

# Every new worker opens the unit's *_CONFIG_FILE secrets while booting. If the
# service user cannot read one, gunicorn halts after the reload and takes the
# old workers down with it (21 November 2026 outage). Stop here instead, while
# the old workers still serve.
if ! "$production_python" "$repo_dir/deploy/check_service_config_files.py" "$service_name"; then
  echo "production_deploy.sh: refusing to reload ${service_name}; old workers keep serving" >&2
  exit 1
fi

# New workers capture this value while creating their Flask application. Write
# it atomically so an existing worker can never observe a partial SHA. Existing
# workers retain the value they captured at their own startup.
build_sha_tmp="${build_sha_file}.tmp.$$"
printf '%s\n' "$expected_sha" >"$build_sha_tmp"
chmod 0644 "$build_sha_tmp"
mv -f "$build_sha_tmp" "$build_sha_file"

# Gunicorn's HUP reload starts replacement workers before retiring the old
# workers, avoiding the hard outage caused by systemctl restart.
systemctl reload "$service_name"

if ! systemctl is-active --quiet "$service_name" || \
   ! "$production_python" "$repo_dir/deploy/verify_health_sha.py" \
     "$expected_sha" "$health_url" --unix-socket "$health_socket" \
     --attempts 30 --delay 2 --timeout 5; then
  echo "production_deploy.sh: no replacement worker served ${expected_sha}" >&2
  exit 1
fi

echo "Deployed ${expected_sha} to Flask with a verified graceful worker reload."

# Read only the feature switches and scheduler registration, as the service user.
# A missing diagnostic must never interrupt a healthy release or rollback.
if [[ "$repo_dir" == /var/www/mielenosoitukset_fi && "$rollback" == false ]]; then
  if ! timeout 15s runuser -u www-data -- "$production_python" scripts/access_review.py status 2>/dev/null |
    "$production_python" -I -c '
import json, sys
data = json.load(sys.stdin)
fields = "enforced mail reminders scheduler reminder_job mail_job enrolled".split()
print("Access review readiness: " + " ".join(f"{key}={data.get(key) is True}" for key in fields))
' 2>/dev/null; then
    echo "Access review readiness unavailable" >&2
  fi
fi

if [[ "$skip_public" == true ]]; then
  echo "production_deploy.sh: skipping the public host and API (--skip-public)" >&2
elif [[ -x "$repo_dir/deploy/release_public.sh" ]]; then
  "$repo_dir/deploy/release_public.sh" "$expected_sha"
else
  echo "production_deploy.sh: deploy/release_public.sh is missing; refusing an incomplete release" >&2
  exit 1
fi

if [[ "$routing" == true ]]; then
  if [[ ! -x "$repo_dir/deploy/release_routing.sh" ]]; then
    echo "production_deploy.sh: deploy/release_routing.sh is missing; refusing to claim routing was activated" >&2
    exit 1
  fi
  "$repo_dir/deploy/release_routing.sh" "$expected_sha"
elif [[ -f /etc/apache2/mielenosoitukset-react-ssr.conf ]] && \
     ! cmp -s "$repo_dir/deploy/apache/react-ssr-routing.conf" /etc/apache2/mielenosoitukset-react-ssr.conf; then
  # Routing stays a separate, explicit step; say so instead of letting the
  # release look fully activated when a route set is still handled by Flask.
  echo "production_deploy.sh: the active Apache routing include differs from ${expected_sha}; run 'deploy-routing ${expected_sha}' to activate it" >&2
fi

if [[ "$skip_public" == false ]]; then
  routing_receipt=(--receipt "$receipt" --record "$expected_sha" --previous "$previous_sha")
  if [[ "$routing" == true ]]; then routing_receipt+=(--routing); fi
  "$production_python" deploy/release_state.py "${routing_receipt[@]}"
fi

if [[ "$rollback" == true ]]; then
  echo "Rolled back to ${expected_sha}: Flask, the React public host and the Go API (routing: ${routing})."
  echo "rollback_sha=${expected_sha}"
elif [[ "$skip_public" == true ]]; then
  echo "Deployed ${expected_sha} to Flask; the public host and API were skipped."
else
  echo "Deployed ${expected_sha} to Flask, the React public host and the Go API."
fi
exit 0

