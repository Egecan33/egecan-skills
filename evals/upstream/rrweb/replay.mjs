// Replay a recorded rrweb event file in headless Chromium with the rrweb Replayer
// and read back what the replayed DOM shows. All non-file requests are aborted.
//
// Usage: node replay.mjs EVENTS_JSON RRWEB_UMD_BUNDLE   (same cwd rules as record.mjs)
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

const require = createRequire(join(process.cwd(), 'noop.js'));
const { chromium } = require('playwright');

const events = JSON.parse(readFileSync(resolve(process.argv[2]), 'utf8'));
const bundle = readFileSync(resolve(process.argv[3]), 'utf8');

const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
});
const context = await browser.newContext();
let aborted = 0;
await context.route('**/*', (route) => {
  if (route.request().url().startsWith('file:') || route.request().url().startsWith('about:')) return route.continue();
  aborted += 1;
  return route.abort();
});
const page = await context.newPage();
await page.goto('about:blank');
await page.addScriptTag({ content: bundle });
const result = await page.evaluate(async (recorded) => {
  const replayer = new window.rrweb.Replayer(recorded, { root: document.body, mouseTail: false });
  const total = recorded[recorded.length - 1].timestamp - recorded[0].timestamp;
  const finished = new Promise((done) => replayer.on('finish', done));
  replayer.play();
  await Promise.race([finished, new Promise((done) => setTimeout(done, 5000))]);
  const doc = replayer.iframe.contentDocument;
  return {
    total_ms: total,
    iframe_sandbox: replayer.iframe.getAttribute('sandbox'),
    status_text: doc.querySelector('#status') && doc.querySelector('#status').textContent,
    draft_value: doc.querySelector('#draft') && doc.querySelector('#draft').value,
    preview_text: doc.querySelector('#preview') && doc.querySelector('#preview').textContent,
    blocked_panel_text: doc.querySelector('#account-panel') && doc.querySelector('#account-panel').textContent,
    scripts_in_replay: doc.querySelectorAll('script').length,
  };
}, events);
await browser.close();
console.log(JSON.stringify({ browser_requests_aborted: aborted, ...result }, null, 2));
