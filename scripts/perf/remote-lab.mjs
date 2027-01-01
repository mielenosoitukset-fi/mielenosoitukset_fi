#!/usr/bin/env node
// Runs a fixture A/B on a dedicated timing runner and brings the result files back.
//
//   VELOCITY_LAB_REMOTE='<command that runs bash -s as the runner's bench user>' \
//   node scripts/perf/remote-lab.mjs --harness <ref> --target base=<ref> --target candidate=<ref> \
//     --out-dir <dir> -- <bench.mjs options>
//
// A ref is a branch, a tag or a full commit id of the public repository, and
// the runner builds a commit only when one of the repository's own origin
// branches holds it. Pull request refs are refused: a fork's commits would run
// on the runner's network (npm install scripts, the build). On the runner, a
// separate build user unpacks each target commit and builds it once (`npm ci`,
// `npm run app:build`), and each target's host runs as that user too while it
// is timed (bench.mjs --target-user). The builds and every timing chunk go through the
// runner's own lab queue and lock (lab-queue.mjs, bench.mjs --lock), so the
// runner times one thing at a time. The harness runs from the --harness
// commit, which must contain the fixture safety nets and match its commit
// exactly. No name of the live site may resolve on the runner; the generated
// script checks that before the builds and before timing (README, "Running an
// A/B on the dedicated runner").
// Progress goes to stderr; the result files arrive on stdout as a tar stream
// and are unpacked into --out-dir. Stopping this command does not stop a run
// already started on the runner; it ends at its own caps.
//
// How to reach the runner is in the maintainer's infrastructure map, not here.
// The runner fetches only from the public repository and holds no credentials.
import { spawn, spawnSync } from 'node:child_process';
import { lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, renameSync, rmSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { insideWorkTree } from './lib/records.mjs';

const separator = process.argv.indexOf('--');
const own = separator === -1 ? process.argv.slice(2) : process.argv.slice(2, separator);
const benchArgs = separator === -1 ? [] : process.argv.slice(separator + 1);
const { values: args } = parseArgs({ args: own, options: {
  remote: { type: 'string', default: process.env.VELOCITY_LAB_REMOTE },
  harness: { type: 'string' },
  target: { type: 'string', multiple: true, default: [] },
  'out-dir': { type: 'string' },
  lane: { type: 'string', default: 'velocity_bench' },
  repo: { type: 'string', default: '~/mielenosoitukset_fi' },
  'build-minutes': { type: 'string', default: '30' },
  location: { type: 'string', default: 'Finland (home lab runner)' },
} });

const fail = message => { console.error(`remote-lab: ${message}`); process.exit(2); };
if (!args.remote) fail('give --remote or VELOCITY_LAB_REMOTE (from the infrastructure map)');
if (!args.harness) fail('give --harness <ref>: the commit whose bench.mjs runs on the runner');
if (!args['out-dir']) fail('give --out-dir');
if (!args.target.length) fail('give at least one --target name=<ref>');
for (const option of ['--target', '--target-user', '--lock', '--lane', '--out-dir', '--prod', '--prod-gate', '--also-live-domains']) {
  if (benchArgs.some(arg => arg === option || arg.startsWith(`${option}=`))) fail(`${option} is set by remote-lab, not passed to bench.mjs`);
}
const REF = /^[A-Za-z0-9][A-Za-z0-9._\/-]{0,200}$/;
const checkRef = ref => {
  if (!REF.test(ref) || ref.includes('..')) fail(`"${ref}" is not a plain git ref or commit id`);
  if (/^(refs\/)?pull\//.test(ref)) fail(`"${ref}" is a pull request ref, which can carry a fork's code: give the branch name`);
};
const targets = args.target.map(spec => {
  const [name, ref] = [spec.split('=')[0], spec.split('=').slice(1).join('=')];
  if (!/^[A-Za-z0-9_.-]{1,40}$/.test(name)) fail(`target name "${name}" must be letters, digits, _, . or -`);
  checkRef(ref);
  return { name, ref };
});
checkRef(args.harness);
if (!/^[A-Za-z0-9_.]+$/.test(args.lane)) fail('--lane must be letters, digits, _ or .');
const buildMinutes = Number(args['build-minutes']);
if (!Number.isInteger(buildMinutes) || buildMinutes < 1 || buildMinutes > 45) fail('--build-minutes must be 1-45');
if (!/^~?[A-Za-z0-9_./-]+$/.test(args.repo)) fail('--repo must be a plain path');

// The runner's disk: the build cache stays under 5 GB with room for one more
// build, and no build starts while less than 20 % of the disk is free.
const CACHE_CAP_KIB = 5 * 1024 * 1024;
const MIN_FREE_PCT = 20;
// The last harness commit that changed the fixture safety nets (the cdn2
// mirror, the loopback-only fixture host, voiding a run that reaches for the
// site, the browser's resolver rules and Fetch net). An older harness lacks
// some of them, so a fixture run with it could load the site from the runner.
const HARNESS_FLOOR = '25097de24fdc24532c2c20cc23ef96c3773c441d';
// Target commits are unpacked and built by this user in this directory, and
// their hosts run as it, apart from the harness, which the runner's own user
// keeps (README, "Second lab").
const BUILD_USER = 'labbuild';
const BUILDS_ROOT = '/srv/lab-builds';
// No name of the live site may resolve on the runner: the site's own, one
// made up for each run, and a canary that is not the site, so that checking
// the block never contacts the site. A direct query to a public resolver must
// fail too, so nothing on the runner can go around its own resolver.
const config = JSON.parse(readFileSync(new URL('./bench.config.json', import.meta.url), 'utf8'));
const domains = config.live_site.domains;
if (!domains.length || !domains.every(domain => /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(domain))) fail('bench.config.json live_site.domains must be plain host names');
const siteNames = domains.flatMap(domain => [domain, `www.${domain}`, `cdn2.${domain}`, `api.${domain}`]);
const CANARY = 'example.com';
const PUBLIC_RESOLVER = '1.1.1.1';
const resolverCheck = 'const r = new (require("node:dns").promises.Resolver)({ timeout: 3000, tries: 1 }); r.setServers([process.argv[1]]); '
  + 'r.resolve4(process.argv[2]).then(() => process.exit(3), e => process.exit(["ECONNREFUSED", "ETIMEOUT"].includes(e.code) ? 0 : 4));';

/** One shell word, single-quoted. */
const quote = value => `'${String(value).replace(/'/g, `'\\''`)}'`;

// Everything sits in one function that bash parses whole before it runs, and
// it reads /dev/null, so nothing it starts can read the rest of this script.
const script = `set -u
lab_main() {
  set -o pipefail
  local repo=${args.repo.startsWith('~/') ? `"$HOME"/${quote(args.repo.slice(2))}` : quote(args.repo)}
  local root="$HOME/lab"
  local builds=${quote(BUILDS_ROOT)}
  mkdir -p "$root/harness" "$root/out" || return 2
  site_probe() {  # fails unless no name of the live site resolves on the runner
    if ! getent ahosts github.com >/dev/null 2>&1; then
      echo "refused: names do not resolve on the runner at all (github.com), so the site check would prove nothing" >&2
      return 2
    fi
    local name
    for name in ${siteNames.map(quote).join(' ')} "lab-probe-$RANDOM$RANDOM".${quote(domains[0])} ${quote(CANARY)}; do
      if getent ahosts "$name" >/dev/null 2>&1; then
        echo "refused: $name resolves on the runner; no name of the live site, nor the canary ${CANARY}, may resolve there" >&2
        return 2
      fi
    done
    if ! node -e ${quote(resolverCheck)} ${quote(PUBLIC_RESOLVER)} ${quote(CANARY)}; then
      echo "refused: a direct query to ${PUBLIC_RESOLVER} was answered or could not be checked; the runner must resolve names through its own resolver only" >&2
      return 2
    fi
  }
  site_probe || return 2
  [ -d "$builds" ] || { echo "refused: $builds, where the build user builds targets, is missing" >&2; return 2; }
  cd "$repo" || return 2
  # The branch check below needs every branch and its whole history, whatever
  # the clone was made with (a shallow or single-branch clone has neither).
  [ "$(git rev-parse --is-shallow-repository)" = false ] || git fetch -q --unshallow origin >&2 || return 2
  git fetch -q --prune origin '+refs/heads/*:refs/remotes/origin/*' >&2 || return 2
  commit_of() {  # ref -> prints its commit, only when a branch of the repository holds it
    git fetch -q origin "$1" >&2 || return 2
    local sha; sha=$(git rev-parse --verify -q 'FETCH_HEAD^{commit}') || return 2
    # Only the origin branches count, which the fetch above keeps exact; a
    # second remote or pull refs mapped elsewhere must not vouch for a commit.
    if [ -z "$(git for-each-ref --contains "$sha" --count=1 --format='%(refname)' refs/remotes/origin/)" ]; then
      echo "refused: $1 ($sha) is on no branch of the repository; only commits pushed to its own branches are built" >&2
      return 2
    fi
    printf '%s\\n' "$sha"
  }
  as_builder() { sudo -n -H -u ${BUILD_USER} "$@"; }
  free_pct() { df -Pk "$builds" | awk 'NR == 2 { printf "%d", $4 * 100 / $2 }'; }
  is_build() {  # path -> succeeds for a directory named by a full commit id
    local name=\${1##*/}
    [ "\${#name}" -eq 40 ] && [ -d "$1" ] && [ ! -L "$1" ] || return 1
    case "$name" in *[!0123456789abcdef]*) return 1 ;; esac
  }
  build_dirs() { local dir; for dir in "$builds"/*; do if is_build "$dir"; then printf '%s\\n' "$dir"; fi; done; }
  size_kib() {  # directory -> prints its size, or fails when du gives no whole number
    local size; size=$(du -sk "$1" 2>/dev/null | cut -f1)
    case "$size" in ''|*[!0123456789]*) echo "could not measure $1" >&2; return 2 ;; esac
    printf '%s\\n' "$size"
  }
  cache_kib() { size_kib "$builds"; }
  largest_kib() {
    local dir size largest=0
    while IFS= read -r dir; do
      size=$(size_kib "$dir") || { [ -e "$dir" ] || continue; return 2; }
      if [ "$size" -gt "$largest" ]; then largest=$size; fi
    done < <(build_dirs)
    printf '%s\\n' "$largest"
  }
  # The cache keeps room for one more build as large as the largest it holds,
  # so a new build never takes it past the cap.
  needed_kib() {
    local cache largest
    cache=$(cache_kib) || return 2
    largest=$(largest_kib) || return 2
    echo $((cache + largest))
  }
  room_for() {  # what -> fails unless the runner has room for one more build
    local free needed cache; free=$(free_pct)
    needed=$(needed_kib) && cache=$(cache_kib) || { echo "refused: $1 needs the size of the build cache" >&2; return 2; }
    if [ "$free" -lt ${MIN_FREE_PCT} ] || [ "$needed" -gt ${CACHE_CAP_KIB} ]; then
      echo "refused: $1 needs ${MIN_FREE_PCT}% free disk and room for one more build under the ${CACHE_CAP_KIB / 1024 / 1024} GB build cache cap; the runner has $free% free and $((cache / 1024)) MiB of builds" >&2
      return 2
    fi
  }
  build_target() {  # dir sha ref -> unpacks the commit and builds it as the build user
    room_for "building $3" || return 2
    as_builder rm -rf "$1" || return 2
    as_builder mkdir "$1" || return 2
    git -C "$repo" archive "$2" | as_builder tar -x -C "$1" || return 2
    # .lab-commit names the commit for the results (the unpacked tree has no
    # history); it is written after the target's own scripts have finished.
    as_builder bash -c 'cd "$1" && npm ci --no-audit --no-fund --loglevel=error && npm run app:build && printf "%s\\n" "$2" > .lab-commit && touch .lab-built' build "$1" "$2"
  }
  # Builds run one at a time through the lab queue, and each checks the room
  # again once it is its turn, after the builds before it.
  export repo builds
  export -f as_builder free_pct is_build build_dirs size_kib cache_kib largest_kib needed_kib room_for build_target
  # Harness copies and builds unused for three days are removed.
  find "$root/harness" -mindepth 1 -maxdepth 1 -type d -mmin +4320 | while read -r old; do
    git worktree remove --force "$old" >&2 2>/dev/null || rm -rf "$old"
  done
  # Nothing but builds, each named by its commit, is kept in the build directory.
  local entry
  find "$builds" -mindepth 1 -maxdepth 1 -print0 | while IFS= read -r -d '' entry; do
    if ! is_build "$entry" || [ -n "$(find "$entry" -maxdepth 0 -mmin +4320)" ]; then as_builder rm -rf "$entry" </dev/null >&2; fi
  done
  # The cache is capped, with room for one more build: the least recently
  # used builds go first, but never one used in the last hour (another run
  # may be using it).
  local old needed candidate dirs
  while :; do
    needed=$(needed_kib) || { echo "refused: the size of the build cache is unknown" >&2; return 2; }
    [ "$needed" -gt ${CACHE_CAP_KIB} ] || break
    old=""
    dirs=()
    while IFS= read -r candidate; do dirs+=("$candidate"); done < <(build_dirs)
    [ "\${#dirs[@]}" -gt 0 ] || break
    for candidate in $(ls -1dtr "\${dirs[@]}" 2>/dev/null); do
      if [ -n "$(find "$candidate" -maxdepth 0 -mmin +60)" ]; then old=$candidate; break; fi
    done
    [ -n "$old" ] || break
    as_builder rm -rf "$old" >&2
    if [ -e "$old" ]; then echo "could not remove $old" >&2; break; fi
  done
  git worktree prune >&2
  local cache; cache=$(cache_kib) || return 2
  printf '%s build_cache_mib=%s free_pct=%s\\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$((cache / 1024))" "$(free_pct)" >> "$root/disk.log"
  echo "runner disk: build cache $((cache / 1024)) MiB, $(free_pct)% free" >&2
  local hsha; hsha=$(commit_of ${quote(args.harness)}) || return 2
  if ! git merge-base --is-ancestor ${HARNESS_FLOOR} "$hsha"; then
    echo "refused: harness $hsha does not contain ${HARNESS_FLOOR.slice(0, 12)}, the last harness change to the fixture safety nets; give a newer --harness" >&2
    return 2
  fi
  local harness="$root/harness/$hsha"
  [ -d "$harness" ] || git worktree add -q --detach "$harness" "$hsha" >&2 || return 2
  touch "$harness"
  hgit() { git -c core.hooksPath=/dev/null -c core.fsmonitor= -C "$harness" "$@"; }
  harness_clean() {  # fails unless the harness worktree is exactly its commit, plus its own modules
    if [ "$(hgit rev-parse HEAD)" != "$hsha" ]; then
      echo "refused: the harness worktree is not at $hsha" >&2
      return 2
    fi
    local changed
    changed=$( { hgit status --porcelain --untracked-files=all; hgit status --porcelain --ignored --untracked-files=normal | grep '^!!' | grep -v -x -F '!! scripts/perf/node_modules/'; } )
    if [ -n "$changed" ]; then
      echo "refused: the harness worktree has changes: $(printf '%s\\n' "$changed" | head -n 3 | tr '\\n' ' ')" >&2
      return 2
    fi
  }
  harness_clean || return 2
  if [ ! -f "$harness/scripts/perf/lab-queue.mjs" ]; then
    echo "refused: harness $hsha has no lab-queue.mjs, so it cannot queue builds on the runner; give a newer --harness" >&2
    return 2
  fi
  if ! grep -q -F "'target-user'" "$harness/scripts/perf/bench.mjs"; then
    echo "refused: the bench.mjs of harness $hsha cannot run targets as ${BUILD_USER}; give a newer --harness" >&2
    return 2
  fi
  local targets=()
  checkout() {  # ref -> prints the build of that commit, made by the build user
    local sha; sha=$(commit_of "$1") || return 2
    local dir="$builds/$sha"
    if [ ! -f "$dir/.lab-built" ]; then
      echo "building $1 ($sha) as ${BUILD_USER}" >&2
      node "$harness/scripts/perf/lab-queue.mjs" build ${buildMinutes} -- bash -c 'build_target "$1" "$2" "$3"' build "$dir" "$sha" "$1" >&2 || return 2
      [ -f "$dir/.lab-built" ] || return 2
    fi
    as_builder touch "$dir"
    printf '%s\\n' "$dir"
  }
${targets.map(target => `  local dir; dir=$(checkout ${quote(target.ref)}) || return 2
  targets+=(--target ${quote(`${target.name}=local:`)}"$dir")`).join('\n')}
  # The harness gets fresh modules (target code ran on this runner since the
  # last run), must be exactly its commit, and the site must still not resolve.
  node "$harness/scripts/perf/lab-queue.mjs" setup 10 -- bash -c 'rm -rf "$1/scripts/perf/node_modules" && npm ci --prefix "$1/scripts/perf" --ignore-scripts --no-audit --no-fund --loglevel=error' setup "$harness" >&2 || return 2
  harness_clean || return 2
  site_probe || return 2
  local out; out=$(mktemp -d "$root/out/run-XXXXXX") || return 2
  PERF_LOCATION=${quote(args.location)} node "$harness/scripts/perf/bench.mjs" --lock /tmp/moso-velocity-bench.lock --lane ${quote(args.lane)} \\
    --out-dir "$out" --target-user ${BUILD_USER} "\${targets[@]}" ${benchArgs.map(quote).join(' ')} >&2
  local code=$?
  tar -C "$out" -cf - . || code=2
  rm -rf "$out"
  return $code
}
lab_main </dev/null
exit $?
`;

// The results arrive as a tar stream. They are unpacked into a fresh
// directory first, and only regular files and directories are kept: a link
// in the archive could otherwise point anywhere on this machine.
const outDir = resolve(args['out-dir']);
mkdirSync(outDir, { recursive: true });
const incoming = mkdtempSync(join(outDir, '.incoming-'));
const remote = spawn('/bin/sh', ['-c', args.remote], { stdio: ['pipe', 'pipe', 'inherit'] });
const untar = spawn('tar', ['-x', '-C', incoming, '-f', '-'], { stdio: ['pipe', 'inherit', 'inherit'] });
remote.stdout.pipe(untar.stdin);
remote.stdin.end(script);
const [remoteCode, untarCode] = await Promise.all([
  new Promise(done => remote.on('exit', code => done(code ?? 1))),
  new Promise(done => untar.on('exit', code => done(code ?? 1))),
]);
const odd = [];
const jsonFiles = [];
const walk = dir => {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    const stat = lstatSync(path);
    if (stat.isDirectory()) walk(path);
    else if (!stat.isFile()) odd.push(relative(incoming, path));
    else if (name.endsWith('.json')) jsonFiles.push(path);
  }
};
walk(incoming);
let unpacked = untarCode === 0 && odd.length === 0;
if (odd.length) console.error(`remote-lab: refused the results: ${odd.slice(0, 5).join(', ')} ${odd.length > 1 ? 'are' : 'is'} not a regular file`);
else if (untarCode !== 0) console.error(`remote-lab: could not unpack the results (tar exit ${untarCode})`);
// Inside a checkout the results are a copy that could be committed: each run
// is rewritten without host detail (bench.mjs --summarize, lib/records.mjs)
// before it lands there, or nothing lands.
if (unpacked && insideWorkTree(outDir)) {
  const bench = new URL('./bench.mjs', import.meta.url).pathname;
  for (const path of jsonFiles) {
    let schema = null;
    try { schema = JSON.parse(readFileSync(path, 'utf8')).schema; } catch {}
    if (schema !== 'moso-perf-bench/2') continue;
    const rewrite = spawnSync(process.execPath, [bench, '--summarize', path], { encoding: 'utf8' });
    if (rewrite.status !== 0 && rewrite.status !== 3) {
      console.error(`remote-lab: could not leave the host detail out of ${relative(incoming, path)}: ${(rewrite.stderr || rewrite.error?.message || '').trim().split('\n')[0]}; give an --out-dir outside the checkout`);
      unpacked = false;
      break;
    }
  }
}
if (unpacked) {
  for (const name of readdirSync(incoming)) renameSync(join(incoming, name), join(outDir, name));
}
rmSync(incoming, { recursive: true, force: true });
console.error(`remote-lab: runner exit ${remoteCode}; results in ${outDir}`);
process.exit(remoteCode === 0 && !unpacked ? 2 : remoteCode);
