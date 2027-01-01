// node --test 'scripts/perf/test/*.test.mjs'
// remote-lab.mjs against stand-in remotes: nothing here reaches a runner.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, utimesSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';

const cli = new URL('../remote-lab.mjs', import.meta.url).pathname;
const env = { ...process.env };
delete env.VELOCITY_LAB_REMOTE;
function run(t, args, { workTree = false } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'remote-lab-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  if (workTree) mkdirSync(join(dir, '.git'));
  const result = spawnSync(process.execPath, [cli, '--out-dir', join(dir, 'out'), ...args.map(arg => arg.replaceAll('@DIR', dir))],
    { env, encoding: 'utf8', timeout: 30000 });
  return { dir, code: result.status, output: `${result.stdout}${result.stderr}` };
}
const valid = ['--harness', 'claude/velocity-ct-lab', '--target', 'base=main', '--target', 'candidate=claude/velocity-bench'];

test('the generated runner script parses, and bench options arrive as literal words', t => {
  // The stand-in remote keeps the script, checks its syntax and sends an empty result archive.
  const { dir, code, output } = run(t, ['--remote', 'cat > @DIR/script.sh && bash -n @DIR/script.sh && tar -cf - -T /dev/null',
    ...valid, '--', '--routes', 'fixture', '--label', "x'; touch /tmp/pwned; '$(id)"]);
  assert.equal(code, 0, output);
  const script = readFileSync(join(dir, 'script.sh'), 'utf8');
  assert.match(script, /'x'\\''; touch \/tmp\/pwned; '\\''\$\(id\)'/);
  assert.ok(script.includes("dir=$(checkout 'claude/velocity-bench')"));
  assert.match(script, /--lock \/tmp\/moso-velocity-bench\.lock --lane 'velocity_bench'/);
  assert.match(script, /^lab_main <\/dev\/null$/m);
});

test('the runner exit code comes back', t => {
  const { code } = run(t, ['--remote', 'cat >/dev/null; tar -cf - -T /dev/null; exit 3', ...valid]);
  assert.equal(code, 3);
});

test('options that remote-lab sets, live-site options and odd refs are refused', t => {
  const cases = [
    [[...valid], /give --remote/],
    [['--remote', 'true', '--target', 'a=main'], /give --harness/],
    [['--remote', 'true', '--harness', 'main'], /give at least one --target/],
    [['--remote', 'true', ...valid, '--', '--prod'], /--prod is set by remote-lab/],
    [['--remote', 'true', ...valid, '--', '--target', 'x=https://mielenosoitukset.fi'], /--target is set by remote-lab/],
    [['--remote', 'true', ...valid, '--', '--target-user', 'root'], /--target-user is set by remote-lab/],
    [['--remote', 'true', ...valid, '--', '--target-user=root'], /--target-user is set by remote-lab/],
    [['--remote', 'true', ...valid, '--', '--lock=/tmp/x'], /--lock is set by remote-lab/],
    [['--remote', 'true', '--harness', 'main', '--target', 'a=main;id'], /not a plain git ref/],
    [['--remote', 'true', '--harness', 'main', '--target', 'a=../x'], /not a plain git ref/],
    [['--remote', 'true', '--harness', '$(id)', '--target', 'a=main'], /not a plain git ref/],
    [['--remote', 'true', '--harness', 'main', '--target', 'a b=main'], /target name/],
    [['--remote', 'true', '--harness', 'main', '--target', 'a=pull/1632/head'], /pull request ref/],
    [['--remote', 'true', '--harness', 'refs/pull/1/merge', '--target', 'a=main'], /pull request ref/],
  ];
  for (const [args, message] of cases) {
    const { code, output } = run(t, args);
    assert.equal(code, 2, `${args.join(' ')}: ${output}`);
    assert.match(output, message);
  }
});

// A stand-in runner: a repository with a floor commit (standing in for the
// first harness with the safety nets), a feature branch whose commit carries
// lab-queue.mjs, a commit that was pushed and then lost its branch (as a
// fork's commit looks when fetched through the parent repository) and an old
// branch without the floor. The runner's clone is shallow and has main only.
// Stand-ins replace sudo (it logs and runs the command as the same user) and
// getent (only github.com and the names in FAKE_RESOLVES, glob patterns,
// resolve). The script is used as remote-lab writes it, except that sed points
// its floor, build directory and public resolver at the stand-ins.
const FLOOR = readFileSync(cli, 'utf8').match(/const HARNESS_FLOOR = '([0-9a-f]{40})'/)[1];
const perf = new URL('..', import.meta.url).pathname;
function standIn(t) {
  const dir = mkdtempSync(join(tmpdir(), 'remote-lab-git-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const git = (cwd, ...args) => {
    const result = spawnSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'init.defaultBranch=main', ...args],
      { cwd, encoding: 'utf8' });
    assert.equal(result.status, 0, `git ${args.join(' ')}: ${result.stderr}`);
    return result.stdout.trim();
  };
  const origin = join(dir, 'origin.git');
  git(dir, 'init', '-q', '--bare', origin);
  git(origin, 'config', 'uploadpack.allowAnySHA1InWant', 'true');
  const work = join(dir, 'work');
  git(dir, 'init', '-q', work);
  git(work, 'commit', '-q', '--allow-empty', '-m', 'the floor');
  const floor = git(work, 'rev-parse', 'HEAD');
  mkdirSync(join(work, 'scripts', 'perf', 'lib'), { recursive: true });
  writeFileSync(join(work, 'scripts', 'perf', 'lab-queue.mjs'), readFileSync(join(perf, 'lab-queue.mjs')));
  writeFileSync(join(work, 'scripts', 'perf', 'lib', 'lock.mjs'), readFileSync(join(perf, 'lib', 'lock.mjs')));
  // Stands in for a bench.mjs from before --target-user, on a branch of its own.
  writeFileSync(join(work, 'scripts', 'perf', 'bench.mjs'), '// no such option\n');
  git(work, 'add', '.');
  git(work, 'commit', '-q', '-m', 'a harness without --target-user');
  git(work, 'push', '-q', origin, 'HEAD:refs/heads/no-target-user');
  // Stands in for bench.mjs: it leaves its own arguments as the result.
  writeFileSync(join(work, 'scripts', 'perf', 'bench.mjs'), `// 'target-user'
import { writeFileSync } from 'node:fs';
const args = process.argv.slice(2);
writeFileSync(args[args.indexOf('--out-dir') + 1] + '/args.json', JSON.stringify(args));
`);
  git(work, 'add', '.');
  git(work, 'commit', '-q', '-m', 'on main');
  git(work, 'push', '-q', origin, 'HEAD:refs/heads/main');
  const main = git(work, 'rev-parse', 'HEAD');
  git(work, 'commit', '-q', '--allow-empty', '-m', 'on a feature branch');
  git(work, 'push', '-q', origin, 'HEAD:refs/heads/feature');
  const onFeature = git(work, 'rev-parse', 'HEAD');
  git(work, 'checkout', '-q', '--detach', 'HEAD~1');
  git(work, 'commit', '-q', '--allow-empty', '-m', 'on no branch');
  const loose = git(work, 'rev-parse', 'HEAD');
  git(work, 'push', '-q', origin, 'HEAD:refs/heads/gone');
  git(work, 'push', '-q', origin, ':refs/heads/gone');
  git(work, 'checkout', '-q', '--orphan', 'old');
  git(work, 'commit', '-q', '-m', 'an old harness, from before the floor');
  git(work, 'push', '-q', origin, 'HEAD:refs/heads/old');
  const tooOld = git(work, 'rev-parse', 'HEAD');
  mkdirSync(join(dir, 'home'));
  const clone = join(dir, 'home', 'mielenosoitukset_fi');
  git(dir, 'clone', '-q', '--depth', '1', '--single-branch', '--branch', 'main', `file://${origin}`, clone);
  const bin = join(dir, 'bin');
  mkdirSync(bin);
  writeFileSync(join(bin, 'sudo'), `#!/bin/sh\necho "$*" >> ${dir}/sudo.log\nwhile [ $# -gt 0 ]; do case "$1" in -n|-H) shift ;; -u) shift 2 ;; *) break ;; esac; done\nexec "$@"\n`, { mode: 0o755 });
  writeFileSync(join(bin, 'getent'), '#!/bin/sh\n[ "$1" = ahosts ] || exit 2\n[ -z "$FAKE_NO_NAMES" ] || exit 2\nfor pattern in github.com $FAKE_RESOLVES; do\n  case "$2" in $pattern) echo "192.0.2.10 STREAM $2"; exit 0 ;; esac\ndone\nexit 2\n', { mode: 0o755 });
  writeFileSync(join(dir, 'runner.sh'), `#!/bin/sh\nsed -e "s/${FLOOR}/${floor}/g" -e "s#'/srv/lab-builds'#'${dir}/lab-builds'#" -e "s/'1\\.1\\.1\\.1'/'\${RESOLVER:-127.0.0.1:9}'/" | bash -s\n`);
  mkdirSync(join(dir, 'lab-builds'));
  const remote = (env = '') => `${env} PATH=${bin}:$PATH VELOCITY_LAB_QUEUE=${dir}/queue VELOCITY_LAB_LOCK=${dir}/lab.lock HOME=${dir}/home sh ${dir}/runner.sh`;
  return { dir, git, clone, origin, bin, main, onFeature, loose, tooOld, builds: join(dir, 'lab-builds'), harnessDir: sha => join(dir, 'home', 'lab', 'harness', sha), remote };
}

test('the runner builds only commits that an origin branch holds, as the build user', t => {
  const { dir, git, clone, origin, main, onFeature, loose, builds, harnessDir, remote } = standIn(t);
  const refused = run(t, ['--remote', remote(), '--harness', loose, '--target', 'a=main']);
  assert.equal(refused.code, 2, refused.output);
  assert.match(refused.output, new RegExp(`refused: ${loose} \\(${loose}\\) is on no branch`));

  // A second remote that holds the commit does not vouch for it: only origin's branches count.
  git(clone, 'remote', 'add', 'fork', `file://${origin}`);
  git(clone, 'fetch', '-q', 'fork', `${loose}:refs/remotes/fork/pr`);
  const forked = run(t, ['--remote', remote(), '--harness', loose, '--target', 'a=main']);
  assert.equal(forked.code, 2, forked.output);
  assert.match(forked.output, /is on no branch/);

  // A commit on a branch the clone did not have is accepted as the harness.
  // The target is unpacked into the build directory without its history and
  // built as labbuild; the stand-in has nothing to install, so the build fails there.
  const accepted = run(t, ['--remote', remote(), '--harness', onFeature, '--target', 'a=main']);
  assert.equal(accepted.code, 2, accepted.output);
  assert.doesNotMatch(accepted.output, /is on no branch|refused/);
  assert.match(accepted.output, new RegExp(`building main \\(${main}\\) as labbuild`));
  assert.ok(existsSync(harnessDir(onFeature)));
  assert.ok(existsSync(join(builds, main, 'scripts', 'perf', 'lab-queue.mjs')));
  assert.ok(!existsSync(join(builds, main, '.git')));
  const sudo = readFileSync(join(dir, 'sudo.log'), 'utf8');
  for (const step of ['rm -rf', 'mkdir', 'tar -x -C', 'bash -c']) assert.match(sudo, new RegExp(`^-n -H -u labbuild ${step}`, 'm'));
});

test('targets are timed as the build user, by a harness that can do so', t => {
  const { bin, main, builds, remote } = standIn(t);
  const old = run(t, ['--remote', remote(), '--harness', 'no-target-user', '--target', 'a=main']);
  assert.equal(old.code, 2, old.output);
  assert.match(old.output, /refused: the bench\.mjs of harness [0-9a-f]{40} cannot run targets as labbuild/);
  assert.deepEqual(readdirSync(builds), [], 'nothing is built for it');

  writeFileSync(join(bin, 'npm'), '#!/bin/sh\nexit 0\n', { mode: 0o755 });
  // Room to build, whatever this machine's disk holds.
  writeFileSync(join(bin, 'df'), '#!/bin/sh\necho "Filesystem 1024-blocks Used Available Capacity Mounted"\necho "fake 1000 100 900 x /"\n', { mode: 0o755 });
  const timed = run(t, ['--remote', remote(), '--harness', 'feature', '--target', 'a=main', '--', '--runs', '1']);
  assert.equal(timed.code, 0, timed.output);
  const args = JSON.parse(readFileSync(join(timed.dir, 'out', 'args.json'), 'utf8'));
  assert.deepEqual(args.filter((_, index) => args[index - 1] === '--target-user'), ['labbuild']);
  assert.ok(args.includes(`a=local:${join(builds, main)}`));
});

test('the runner refuses a harness from before the safety nets, or one with changes', t => {
  const { onFeature, tooOld, harnessDir, remote } = standIn(t);
  const old = run(t, ['--remote', remote(), '--harness', tooOld, '--target', 'a=main']);
  assert.equal(old.code, 2, old.output);
  assert.match(old.output, new RegExp(`refused: harness ${tooOld} does not contain ${FLOOR.slice(0, 12)}`));

  const first = run(t, ['--remote', remote(), '--harness', onFeature, '--target', 'a=main']);
  assert.doesNotMatch(first.output, /refused/);
  writeFileSync(join(harnessDir(onFeature), 'scripts', 'perf', 'planted.mjs'), 'export {};\n');
  const planted = run(t, ['--remote', remote(), '--harness', onFeature, '--target', 'a=main']);
  assert.equal(planted.code, 2, planted.output);
  assert.match(planted.output, /refused: the harness worktree has changes: \?\? scripts\/perf\/planted\.mjs/);
  rmSync(join(harnessDir(onFeature), 'scripts', 'perf', 'planted.mjs'));
  writeFileSync(join(harnessDir(onFeature), 'scripts', 'perf', 'lab-queue.mjs'), '// edited\n');
  const edited = run(t, ['--remote', remote(), '--harness', onFeature, '--target', 'a=main']);
  assert.equal(edited.code, 2, edited.output);
  assert.match(edited.output, /refused: the harness worktree has changes: +M scripts\/perf\/lab-queue\.mjs/);
});

test('the runner refuses to run while a name of the site or the canary resolves, or names cannot be checked', async t => {
  const { remote } = standIn(t);
  const args = ['--harness', 'feature', '--target', 'a=main'];
  for (const [env, message] of [
    ['FAKE_RESOLVES=cdn2.mielenosoitukset.fi', /refused: cdn2\.mielenosoitukset\.fi resolves on the runner/],
    ["FAKE_RESOLVES='lab-probe-*'", /refused: lab-probe-\d+\.mielenosoitukset\.fi resolves on the runner/],
    ['FAKE_RESOLVES=example.com', /refused: example\.com resolves on the runner; no name of the live site, nor the canary example\.com/],
    ['FAKE_NO_NAMES=1', /refused: names do not resolve on the runner at all/],
  ]) {
    const result = run(t, ['--remote', remote(env), ...args]);
    assert.equal(result.code, 2, `${env}: ${result.output}`);
    assert.match(result.output, message);
  }
  // A public resolver that answers anything but a refusal fails the check closed.
  const server = spawn(process.execPath, ['-e', "const s = require('node:dgram').createSocket('udp4'); s.on('message', (m, r) => s.send(Buffer.from('not dns'), r.port, r.address)); s.bind(0, '127.0.0.1', () => console.log(s.address().port));"]);
  t.after(() => server.kill());
  const port = await new Promise(resolve => server.stdout.once('data', chunk => resolve(String(chunk).trim())));
  const answered = run(t, ['--remote', remote(`RESOLVER=127.0.0.1:${port}`), ...args]);
  assert.equal(answered.code, 2, answered.output);
  assert.match(answered.output, /refused: a direct query to \S+ was answered or could not be checked/);
});

test('the runner keeps its build cache under 5 GB with room for one more build, logs its disk and refuses builds without room', t => {
  const { dir, bin, main, onFeature, builds, remote } = standIn(t);
  // Stand-ins for df and du: the free share comes from FAKE_FREE_PCT, and
  // every entry in the build directory counts as 1 GiB.
  writeFileSync(join(bin, 'df'), '#!/bin/sh\necho "Filesystem 1024-blocks Used Available Capacity Mounted"\necho "fake 1000 $((1000 - FAKE_FREE_PCT * 10)) $((FAKE_FREE_PCT * 10)) x /"\n', { mode: 0o755 });
  writeFileSync(join(bin, 'du'), '#!/bin/sh\nshift\nfor d in "$@"; do\n  case "$d" in\n    */lab-builds) printf "%s\\t%s\\n" "$(( $(ls "$d" | wc -l) * 1048576 ))" "$d" ;;\n    *) printf "%s\\t%s\\n" 1048576 "$d" ;;\n  esac\ndone\n', { mode: 0o755 });
  const id = Object.fromEntries(['ancient', 'twoDays', 'recent', 'old', 'recent2', 'recent3', 'recent4'].map((name, index) => [name, String(index + 1).repeat(40)]));
  const build = (name, hoursAgo) => {
    mkdirSync(join(builds, name), { recursive: true });
    const when = new Date(Date.now() - hoursAgo * 3600000);
    utimesSync(join(builds, name), when, when);
  };
  const shell = free => remote(`FAKE_FREE_PCT=${free}`);
  const args = ['--harness', onFeature, '--target', 'a=main'];
  const log = () => readFileSync(join(dir, 'home', 'lab', 'disk.log'), 'utf8');

  // With room to spare, only age counts: a build unused for 80 hours goes
  // (three days, not four), one unused for 50 hours stays. The target is then
  // unpacked (its build fails in the stand-in), which adds an entry.
  build(id.ancient, 80);
  build(id.twoDays, 50);
  build(id.recent, 0);
  const aged = run(t, ['--remote', shell(90), ...args]);
  assert.equal(aged.code, 2, aged.output);
  assert.deepEqual(readdirSync(builds).sort(), [main, id.recent, id.twoDays].sort());
  assert.match(aged.output, /runner disk: build cache 2048 MiB, 90% free/);

  // Five entries leave no room for a sixth under 5 GB, so the least recently
  // used build unused for an hour goes.
  build(id.old, 2);
  build(id.recent2, 0);
  const pruned = run(t, ['--remote', shell(90), ...args]);
  assert.equal(pruned.code, 2, pruned.output);
  assert.deepEqual(readdirSync(builds).sort(), [main, id.old, id.recent, id.recent2].sort());
  assert.match(pruned.output, /runner disk: build cache 4096 MiB, 90% free/);
  assert.match(log(), /^\S+Z build_cache_mib=2048 free_pct=90\n\S+Z build_cache_mib=4096 free_pct=90\n$/);
  assert.doesNotMatch(pruned.output, /refused/);

  // Too little free disk: no build.
  const low = run(t, ['--remote', shell(10), ...args]);
  assert.equal(low.code, 2);
  assert.match(low.output, /refused: building main needs 20% free disk and room for one more build under the 5 GB build cache cap; the runner has 10% free/);

  // A cache full of builds used in the last hour: they stay, and nothing is built.
  build(id.recent3, 0);
  build(id.recent4, 0);
  const full = run(t, ['--remote', shell(90), ...args]);
  assert.equal(full.code, 2);
  assert.deepEqual(readdirSync(builds).sort(), [main, id.recent, id.recent2, id.recent3, id.recent4].sort());
  assert.match(full.output, /refused: building main needs 20% free disk and room for one more build under the 5 GB build cache cap; the runner has 90% free and 5120 MiB of builds/);
});

test('only builds named by their commit are measured and kept', t => {
  const { bin, main, onFeature, builds, remote } = standIn(t);
  writeFileSync(join(bin, 'df'), '#!/bin/sh\necho "Filesystem 1024-blocks Used Available Capacity Mounted"\necho "fake 1000 100 900 x /"\n', { mode: 0o755 });
  // A stand-in for du: the build directory and each build count as 1 GiB, anything else as 5 GiB.
  writeFileSync(join(bin, 'du'), `#!/bin/sh
shift
for d in "$@"; do
  name=\${d%/}; name=\${name##*/}
  case "$name" in
    lab-builds|${'[0-9a-f]'.repeat(40)}) printf "%s\\t%s\\n" 1048576 "$d" ;;
    *) printf "%s\\t%s\\n" 5242880 "$d" ;;
  esac
done
`, { mode: 0o755 });
  const kept = 'a'.repeat(40);
  mkdirSync(join(builds, kept));
  // Other entries: directories with other names, a link and a file.
  const others = ['notes', 'D'.repeat(40), 'two words', 'two\nlines'];
  for (const name of others) mkdirSync(join(builds, name));
  symlinkSync(join(builds, kept), join(builds, 'b'.repeat(40)));
  writeFileSync(join(builds, 'c'.repeat(40)), '');
  const args = ['--harness', onFeature, '--target', 'a=main'];
  const cleaned = run(t, ['--remote', remote(), ...args]);
  assert.deepEqual(readdirSync(builds).sort(), [kept, main].sort(), cleaned.output);
  assert.match(cleaned.output, /runner disk: build cache 1024 MiB, 90% free/);

  // Entries that appear after the clean-up are not measured either.
  rmSync(join(builds, main), { recursive: true, force: true });
  writeFileSync(join(bin, 'date'), `#!/bin/sh\nmkdir -p '${builds}/notes' '${builds}/two\nlines'\nexec /bin/date "$@"\n`, { mode: 0o755 });
  const late = run(t, ['--remote', remote(), ...args]);
  assert.ok(existsSync(join(builds, 'two\nlines')), 'the late entry was there');
  assert.match(late.output, /building main/);
  assert.doesNotMatch(late.output, /refused/);

  // Without a size, the run stops.
  writeFileSync(join(bin, 'du'), '#!/bin/sh\necho "unknown\t$2"\n', { mode: 0o755 });
  const unknown = run(t, ['--remote', remote(), ...args]);
  assert.equal(unknown.code, 2);
  assert.match(unknown.output, /refused: the size of the build cache is unknown/);
});

test('results are unpacked only when every member is a regular file or a directory', t => {
  const dir = mkdtempSync(join(tmpdir(), 'remote-lab-tar-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const payload = join(dir, 'payload');
  mkdirSync(join(payload, 'sub'), { recursive: true });
  writeFileSync(join(payload, 'result.json'), '{}\n');
  writeFileSync(join(payload, 'sub', 'run.md'), '# run\n');
  spawnSync('tar', ['-cf', join(dir, 'clean.tar'), '-C', payload, '.']);
  symlinkSync('/etc/hosts', join(payload, 'evil'));
  spawnSync('tar', ['-cf', join(dir, 'linked.tar'), '-C', payload, '.']);

  const clean = run(t, ['--remote', `cat >/dev/null; cat ${dir}/clean.tar`, '--harness', 'main', '--target', 'a=main']);
  assert.equal(clean.code, 0, clean.output);
  assert.deepEqual(readdirSync(join(clean.dir, 'out')).sort(), ['result.json', 'sub']);

  const linked = run(t, ['--remote', `cat >/dev/null; cat ${dir}/linked.tar`, '--harness', 'main', '--target', 'a=main']);
  assert.equal(linked.code, 2, linked.output);
  assert.match(linked.output, /refused the results: evil is not a regular file/);
  assert.deepEqual(readdirSync(join(linked.dir, 'out')), []);
});

test('results unpacked into a checkout leave out the host detail; elsewhere they keep it', t => {
  // Made-up host values.
  const PROCESSORS = 7;
  const LOAD = 7.77;
  const dir = mkdtempSync(join(tmpdir(), 'remote-lab-records-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const payload = join(dir, 'payload');
  mkdirSync(payload);
  const meta = {
    label: 'fx', started_at: '2026-12-11T10:00:00.000Z', finished_at: '2026-12-11T10:01:00.000Z', interrupted: false,
    browser: 'Chromium 145', playwright: '1.58.0', web_vitals: '6.2.2', os: 'Linux 9.9.9-madeup x64', cpu_count: PROCESSORS,
    cpu_index_ms: 120, location: 'Finland', harness_commit: 'a'.repeat(40), harness_dirty: false, config_sha: 'b'.repeat(12),
    targets: [{ name: 'base', kind: 'local-fixture-stack', commit: 'c'.repeat(40) }], runs: 1, warmup_runs: 0,
    profiles: ['desktop'], cache_states: ['cold'], min_n_for_ci: 15, refused_urls: {}, aborted_targets: {},
  };
  writeFileSync(join(payload, 'run.json'), `${JSON.stringify({ schema: 'moso-perf-bench/2', meta, samples: [] })}\n`);
  writeFileSync(join(payload, 'run.ndjson'), `${JSON.stringify({ target: 'base', profile: 'desktop', cache: 'cold', path: '/cities', route: '/cities', label: 'Kaupungit', host_load1: LOAD, lcp: 900 })}\n`);
  writeFileSync(join(payload, 'run.md'), `# raw\n- Linux 9.9.9-madeup x64, ${PROCESSORS} CPUs\n`);
  spawnSync('tar', ['-cf', join(dir, 'run.tar'), '-C', payload, '.']);
  const remote = ['--remote', `cat >/dev/null; cat ${dir}/run.tar`, '--harness', 'main', '--target', 'a=main'];
  const read = out => ['run.json', 'run.ndjson', 'run.md'].map(name => readFileSync(join(out, name), 'utf8')).join('\n');

  const checkout = run(t, remote, { workTree: true });
  assert.equal(checkout.code, 0, checkout.output);
  const copy = read(join(checkout.dir, 'out'));
  for (const detail of ['9.9.9', 'madeup', 'cpu_count', `${PROCESSORS} CPUs`, 'host_load1', String(LOAD)]) assert.ok(!copy.includes(detail), detail);
  assert.match(copy, /Linux x64/);
  assert.match(copy, /Kaupungit/);
  assert.deepEqual(readdirSync(join(checkout.dir, 'out')).sort(), ['run.json', 'run.md', 'run.ndjson']);

  const elsewhere = run(t, remote);
  assert.equal(elsewhere.code, 0, elsewhere.output);
  assert.ok(read(join(elsewhere.dir, 'out')).includes('9.9.9-madeup'));
});
