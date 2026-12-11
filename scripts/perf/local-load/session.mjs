import { createServer } from 'node:http';
createServer((req, res) => {
  res.writeHead(200, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify({ authenticated: false, name: null, locale: 'fi', locales: [{ code: 'fi', name: 'Suomi' }],
    role: 'guest', site_analytics_enabled: true, matomo_enabled: true }));
}).listen(8192, '127.0.0.1');
