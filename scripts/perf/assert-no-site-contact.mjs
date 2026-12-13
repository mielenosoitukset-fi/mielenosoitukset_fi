#!/usr/bin/env node
// Fails unless every given bench.mjs result file is a run that never reached
// for the live site:
//   node scripts/perf/assert-no-site-contact.mjs perf-calibration/*.json
// For fixture and loopback runs only (a run against the live site is refused
// here). CI's A/A calibration and runs on the dedicated runner use it.
import { readFileSync } from 'node:fs';

const files = process.argv.slice(2).filter(file => file.endsWith('.json'));
if (!files.length) {
  console.error('assert-no-site-contact: give the result .json files of the run');
  process.exit(2);
}
let failed = false;
for (const file of files) {
  const { meta = {}, samples = [] } = JSON.parse(readFileSync(file, 'utf8'));
  const loaded = samples.filter(sample => !sample.error);
  const sent = loaded.reduce((sum, sample) => sum + (sample.site_requests ?? 0), 0);
  const blocked = loaded.reduce((sum, sample) => sum + (sample.site_blocked?.length ?? 0), 0);
  const problems = [
    meta.live_site || meta.targets?.some(target => target.live) ? 'it is a run against the live site' : null,
    meta.site_hosts_blocked || meta.site_mirror ? null : 'the browser did not block the site\'s hosts',
    loaded.length ? null : 'no load completed',
    sent ? `${sent} request(s) reached the site's hosts` : null,
    blocked ? `the safety net failed ${blocked} request(s) to the site` : null,
    meta.site_contact ? `${meta.site_contact} load(s) were marked as reaching for the live site` : null,
    meta.host_contact || meta.targets?.some(target => target.refused_connections?.length)
      ? 'a fixture host tried to connect to an address that is not loopback' : null,
  ].filter(Boolean);
  if (problems.length) {
    failed = true;
    console.error(`${file}: ${problems.join('; ')}`);
  } else {
    console.log(`${file}: ${loaded.length} loads, 0 requests to the site's hosts, 0 failed by the safety net`);
  }
}
process.exit(failed ? 1 : 0);
