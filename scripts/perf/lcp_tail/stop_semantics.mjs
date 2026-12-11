// Do new LCP candidates that appear AFTER an input still emit entries?
// Usage: node stop_semantics.mjs [out.json]
// Chromium and WebKit (Playwright builds). Noise PNGs avoid low-entropy filtering.
import http from 'node:http';
import zlib from 'node:zlib';
import crypto from 'node:crypto';
import { chromium, webkit } from 'playwright-core';

function png(w, h) {
  const t = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
  const crc = b => { let c = 0xffffffff; for (const x of b) c = t[(c ^ x) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const chunk = (ty, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(ty), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([l, td, c]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  const raw = Buffer.concat(Array.from({ length: h }, () => Buffer.concat([Buffer.from([0]), crypto.randomBytes(w * 3)])));
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
const SMALL = png(200, 120), BIG = png(380, 300);
const html = `<!doctype html><meta name=viewport content="width=device-width"><style>body{margin:0;font:16px sans-serif}</style>
<h1 id=t>Listing heading</h1><img id=a src="/img?s=small" alt="" width=200 height=120>
<div style="height:1400px"></div>
<img id=below src="/img?s=big&k=below" loading=lazy alt="" width=380 height=300>
<div style="height:1400px"></div>
<script>
window.__lcp=[];new PerformanceObserver(l=>{for(const e of l.getEntries())__lcp.push({t:Math.round(e.startTime),size:e.size,el:e.element?e.element.id:null})}).observe({type:'largest-contentful-paint',buffered:true});
window.__append=()=>{const i=new Image();i.id='appended';i.src='/img?s=big&k=app'+Math.random();i.width=380;i.height=300;i.style.cssText='position:fixed;top:0;left:0';document.body.append(i)};
</script>`;
// The big image is in the first viewport but its response takes 3 s: laid out before the input, painted after it.
const pendingHtml = `<!doctype html><meta name=viewport content="width=device-width"><style>body{margin:0;font:16px sans-serif}</style>
<h1 id=t>Listing heading</h1><img id=pending src="/img?s=big&d=3000" alt="" width=380 height=300><div style="height:3000px"></div>
<script>window.__lcp=[];new PerformanceObserver(l=>{for(const e of l.getEntries())__lcp.push({t:Math.round(e.startTime),size:e.size,el:e.element?e.element.id:null})}).observe({type:'largest-contentful-paint',buffered:true});</script>`;
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  if (u.pathname === '/img') {
    const send = () => { res.writeHead(200, { 'content-type': 'image/png', 'cache-control': 'no-store' }); res.end(u.searchParams.get('s') === 'big' ? BIG : SMALL); };
    // The page asks for at most a few seconds of delay; clamp it so a request cannot hold the server.
    setTimeout(send, Math.min(Math.max(Number(u.searchParams.get('d')) || 0, 0), 10000)); return;
  }
  if (u.pathname === '/pending') { res.writeHead(200, { 'content-type': 'text/html' }); res.end(pendingHtml); return; }
  res.writeHead(200, { 'content-type': 'text/html' }); res.end(html);
});
// Loopback only; wait for the bind, because address() is null until then.
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const port = server.address().port;
const inputs = {
  none: async p => {},
  wheel: async p => { await p.mouse.move(100, 300); await p.mouse.wheel(0, 200); await p.waitForTimeout(300); await p.mouse.wheel(0, -200); },
  programmatic: async p => { await p.evaluate(() => { scrollTo(0, 200); scrollTo(0, 0); }); },
  click: async p => { await p.mouse.click(300, 700); },
  keydown: async p => { await p.keyboard.press('Shift'); },
};
const results = [];
for (const [engine, bt] of [['chromium', chromium], ['webkit', webkit]]) {
  const b = await bt.launch();
  for (const scenario of ['append-after-input', 'scroll-to-lazy', 'pending-before-input']) {
    for (const [name, act] of Object.entries(inputs)) {
      if (scenario === 'scroll-to-lazy' && name !== 'wheel' && name !== 'programmatic') continue;
      if (scenario === 'pending-before-input' && name === 'programmatic') continue;
      const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
      const p = await ctx.newPage();
      if (scenario === 'pending-before-input') {
        await p.goto(`http://127.0.0.1:${port}/pending`, { waitUntil: 'commit' });
        await p.waitForTimeout(1000);
        await act(p);
        await p.waitForTimeout(3500);
        const lcp = await p.evaluate(() => window.__lcp);
        const last = lcp[lcp.length - 1];
        results.push({ engine, scenario, input: name, entries: lcp });
        console.log(engine.padEnd(9), scenario.padEnd(21), name.padEnd(13), 'final=' + (last ? `${last.el}@${last.t}` : '-'), JSON.stringify(lcp));
        await ctx.close();
        continue;
      }
      await p.goto(`http://127.0.0.1:${port}/`, { waitUntil: 'load' });
      await p.waitForTimeout(800);
      if (scenario === 'append-after-input') {
        await act(p); await p.waitForTimeout(500);
        await p.evaluate(() => window.__append());
      } else if (name === 'wheel') {
        await p.mouse.move(100, 300);
        for (let i = 0; i < 8; i++) { await p.mouse.wheel(0, 250); await p.waitForTimeout(120); }
      } else {
        await p.evaluate(() => document.getElementById('below').scrollIntoView());
      }
      await p.waitForTimeout(1500);
      const lcp = await p.evaluate(() => window.__lcp);
      const last = lcp[lcp.length - 1];
      results.push({ engine, scenario, input: name, entries: lcp });
      console.log(engine.padEnd(9), scenario.padEnd(19), name.padEnd(13), 'final=' + (last ? `${last.el}@${last.t}` : '-'), JSON.stringify(lcp));
      await ctx.close();
    }
  }
  await b.close();
}
server.close();
const fs = await import('node:fs');
fs.writeFileSync(process.argv[2] || 'stop-semantics.json', JSON.stringify(results, null, 1));
