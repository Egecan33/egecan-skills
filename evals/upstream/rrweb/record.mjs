// Record a synthetic session of page.html with rrweb in headless Chromium, then
// check masking and derive an event-cited step list. Nothing leaves the machine:
// every request that is not a file: URL is aborted.
//
// Usage: node record.mjs WORKDIR RRWEB_UMD_BUNDLE
//   Run from a directory where `playwright` resolves. Set CHROMIUM_PATH to reuse
//   an already installed Chromium instead of the one playwright expects.
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const require = createRequire(join(process.cwd(), 'noop.js'));
const { chromium } = require('playwright');

const here = dirname(fileURLToPath(import.meta.url));
const workdir = resolve(process.argv[2]);
const bundle = readFileSync(resolve(process.argv[3]), 'utf8');
mkdirSync(workdir, { recursive: true });

const DRAFT = 'synthetic draft body 4711';
const CODE = 'synthetic-code-9931';

const VARIANTS = {
  no_masking: { maskAllInputs: false },
  inputs_only: { maskAllInputs: true },
  inputs_and_preview_text: { maskAllInputs: true, maskTextSelector: '.preview' },
};

async function record(browser, options) {
  const context = await browser.newContext();
  const blocked = [];
  await context.route('**/*', (route) => {
    const url = route.request().url();
    if (url.startsWith('file:')) return route.continue();
    blocked.push(url);
    return route.abort();
  });
  const page = await context.newPage();
  await page.goto(pathToFileURL(join(here, 'page.html')).href);
  await page.addScriptTag({ content: bundle });
  await page.evaluate((opts) => {
    window.__events = [];
    window.__stop = window.rrweb.record({ emit: (event) => window.__events.push(event), ...opts });
  }, options);
  await page.click('#open-drafts');
  await page.locator('#draft').pressSequentially(DRAFT, { delay: 5 });
  await page.locator('#code').pressSequentially(CODE, { delay: 5 });
  await page.click('#save');
  await page.waitForFunction(() => document.getElementById('status').textContent === 'Draft saved');
  await page.waitForTimeout(100);
  const events = await page.evaluate(() => { window.__stop(); return window.__events; });
  await context.close();
  return { events, blocked };
}

// Find where a string survives in the stream: returns event indexes and the data path kind.
function leaks(events, needle) {
  const hits = [];
  events.forEach((event, index) => {
    if (!JSON.stringify(event).includes(needle)) return;
    const source = event.type === 3 ? event.data.source : null;
    hits.push({ index, type: event.type, source });
  });
  return hits;
}

function indexNodes(events) {
  const nodes = new Map();
  const walk = (node) => {
    nodes.set(node.id, node);
    (node.childNodes || []).forEach(walk);
  };
  for (const event of events) {
    if (event.type === 2) walk(event.data.node);
    if (event.type === 3 && event.data.source === 0) (event.data.adds || []).forEach((add) => walk(add.node));
  }
  return nodes;
}

function label(nodes, id) {
  const node = nodes.get(id);
  if (!node) return `node ${id}`;
  const text = (node.childNodes || []).filter((c) => c.type === 3).map((c) => c.textContent.trim()).join(' ');
  const testid = node.attributes && node.attributes['data-testid'];
  return [node.tagName, testid ? `[data-testid=${testid}]` : '', text ? `"${text}"` : ''].filter(Boolean).join(' ');
}

function deriveSteps(events) {
  const nodes = indexNodes(events);
  const t0 = events[0].timestamp;
  const steps = [];
  events.forEach((event, index) => {
    if (event.type !== 3) return;
    const data = event.data;
    const at = { index, ms: event.timestamp - t0 };
    if (data.source === 2 && data.type === 2) {
      steps.push({ action: 'click', target: label(nodes, data.id), evidence: [at] });
    } else if (data.source === 5) {
      const last = steps[steps.length - 1];
      if (last && last.action === 'input' && last.node === data.id) {
        last.evidence[1] = at;
        last.final_recorded_value = data.text;
      } else {
        steps.push({ action: 'input', node: data.id, target: label(nodes, data.id),
          evidence: [at], final_recorded_value: data.text });
      }
    } else if (data.source === 0) {
      const text = JSON.stringify([data.adds, data.texts]);
      if (text.includes('Draft saved')) steps.push({ action: 'confirmation', text: 'Draft saved', evidence: [at] });
    }
  });
  return steps.map(({ node, ...rest }) => rest);
}

const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
});
const report = { browser: browser.version(), variants: {} };
let stepSource = null;
for (const [name, options] of Object.entries(VARIANTS)) {
  const { events, blocked } = await record(browser, options);
  writeFileSync(join(workdir, `events-${name}.json`), JSON.stringify(events));
  const types = {};
  for (const e of events) types[e.type] = (types[e.type] || 0) + 1;
  report.variants[name] = {
    options,
    event_count: events.length,
    events_by_type: types,
    event_keys: [...new Set(events.flatMap((e) => Object.keys(e)))].sort(),
    first_event_types: events.slice(0, 3).map((e) => e.type),
    timestamps_non_decreasing: events.every((e, i) => i === 0 || e.timestamp >= events[i - 1].timestamp),
    draft_leaks: leaks(events, DRAFT),
    draft_prefix_leaks: leaks(events, DRAFT.slice(0, 12)).length,
    code_leaks: leaks(events, CODE),
    blocked_panel_text_present: JSON.stringify(events).includes('Synthetic account panel'),
    non_file_requests_aborted: blocked.length,
  };
  if (name === 'inputs_and_preview_text') stepSource = events;
}
await browser.close();

report.steps_from_fully_masked_variant = deriveSteps(stepSource);
const v = report.variants;
report.checks = {
  unmasked_control_contains_secrets: v.no_masking.draft_leaks.length > 0 && v.no_masking.code_leaks.length > 0,
  input_masking_hides_input_events: v.inputs_only.code_leaks.length === 0
    && v.inputs_only.draft_leaks.every((hit) => hit.source !== 5),
  planted_dom_echo_leak_caught: v.inputs_only.draft_leaks.length > 0
    && v.inputs_only.draft_leaks.every((hit) => hit.source === 0),
  text_masking_closes_the_leak: v.inputs_and_preview_text.draft_prefix_leaks === 0
    && v.inputs_and_preview_text.code_leaks.length === 0,
  blocked_subtree_omitted: !v.inputs_and_preview_text.blocked_panel_text_present,
  steps_derived: report.steps_from_fully_masked_variant.map((s) => s.action).join(',')
    === 'click,input,input,click,confirmation',
};
console.log(JSON.stringify(report, null, 2));
process.exit(Object.values(report.checks).every(Boolean) ? 0 : 1);
