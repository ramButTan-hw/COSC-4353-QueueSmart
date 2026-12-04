'use strict';
// Admin Reports tab (js/reports.js): requests, filter rules, escaping and downloads, with a minimal fake DOM.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '..', 'js', 'reports.js'), 'utf8');

function element() {
  const handlers = {};
  return { handlers, value: '', hidden: false, disabled: false, textContent: '', innerHTML: '', validity: '',
    addEventListener(type, fn) { (handlers[type] ||= []).push(fn); },
    async fire(type, event = {}) { for (const fn of handlers[type] || []) await fn({ preventDefault() {}, ...event }); },
    setCustomValidity(message) { this.validity = message; }, reportValidity() { return !this.validity; } };
}

function setup({ get, download, zone = 'America/Chicago' } = {}) {
  const elements = new Map(), calls = { get: [], download: [] }, messages = [], clicks = [], revoked = [];
  const main = {
    set innerHTML(html) { elements.clear(); for (const m of html.matchAll(/\bid="([^"]+)"/g)) elements.set(m[1], element()); },
    querySelector: selector => elements.get(selector.slice(1)) || null
  };
  const ctx = {
    console, URLSearchParams, setTimeout: fn => revoked.push(fn),
    // The viewer's time zone, fixed so results do not depend on the machine running the tests.
    Intl: { DateTimeFormat: () => ({ resolvedOptions: () => { if (zone instanceof Error) throw zone; return { timeZone: zone }; } }) },
    URL: { createObjectURL: blob => 'blob:' + blob.name, revokeObjectURL() {} },
    document: { body: { appendChild() {} }, createElement: () => ({ click() { clicks.push(this); }, remove() {} }) },
    Api: {
      get: async p => { calls.get.push(p); return get ? get(p) : { title: 'T', filters: {}, generated_at: 'now', summary: [], columns: [], rows: [] }; },
      download: async p => { calls.download.push(p); return download ? download(p) : { blob: { name: 'b' }, filename: 'queuesmart-x.csv' }; }
    }
  };
  ctx.window = ctx;
  vm.createContext(ctx); vm.runInContext(source, ctx);
  ctx.ReportsView.mount(main, [{ id: 2, name: 'Printing' }, { id: 5, name: '<b>Evil</b>' }], m => messages.push(m));
  elements.get('report-kind').value = 'statistics';
  return { el: id => elements.get(id), calls, messages, clicks, html: () => elements.get('report-output').innerHTML,
    submit: () => elements.get('report-form').fire('submit'), tick: () => new Promise(r => setImmediate(r)) };
}

test('generating with no filters asks for the selected report only', async () => {
  const t = setup();
  await t.submit(); await t.tick();
  assert.deepEqual(t.calls.get, ['/api/reports/statistics?tz=America%2FChicago']);
});

test('date range and service become query parameters', async () => {
  const t = setup();
  t.el('report-from').value = '2026-03-01'; t.el('report-to').value = '2026-03-31'; t.el('report-service').value = '2';
  await t.submit(); await t.tick();
  assert.deepEqual(t.calls.get, ['/api/reports/statistics?from=2026-03-01&to=2026-03-31&service_id=2&tz=America%2FChicago']);
});

test('the outcome filter is only sent for the participation report', async () => {
  const t = setup();
  t.el('report-outcome').value = 'Left queue';
  await t.submit(); await t.tick();
  t.el('report-kind').value = 'participation';
  await t.el('report-kind').fire('change');
  assert.equal(t.el('report-outcome-field').hidden, false);
  await t.submit(); await t.tick();
  assert.deepEqual(t.calls.get, ['/api/reports/statistics?tz=America%2FChicago', '/api/reports/participation?outcome=Left+queue&tz=America%2FChicago']);
  t.el('report-kind').value = 'users';
  await t.el('report-kind').fire('change');
  assert.equal(t.el('report-outcome-field').hidden, true);
});

test('an end date before the start date is stopped before any request', async () => {
  const t = setup();
  t.el('report-from').value = '2026-03-10'; t.el('report-to').value = '2026-03-01';
  await t.submit(); await t.tick();
  assert.equal(t.calls.get.length, 0);
  assert.match(t.el('report-to').validity, /cannot be before/);
  await t.el('report-csv').fire('click'); await t.tick();
  assert.equal(t.calls.download.length, 0);
});

test('the preview shows summary, table and escapes user-controlled text', async () => {
  const t = setup({ get: () => ({
    title: 'User participation history', generated_at: '2026-03-01 10:00:00', filters: { service: '<b>Evil</b>' },
    summary: [{ label: 'Visits listed', value: 1 }, { label: 'Average wait (min)', value: null }],
    columns: [{ key: 'user', label: 'User' }, { key: 'wait', label: 'Wait' }],
    rows: [{ user: '<img src=x onerror=alert(1)>', wait: 0 }] }) });
  await t.submit(); await t.tick();
  const html = t.html();
  assert.ok(!html.includes('<img') && !html.includes('<b>Evil'));
  assert.ok(html.includes('&lt;img src=x onerror=alert(1)&gt;'));
  assert.ok(html.includes('Visits listed') && html.includes('1 row'));
  assert.ok(html.includes('<td>0</td>'), 'zero is shown, not hidden');
  assert.ok(html.includes('<strong>–</strong>'), 'missing values show a dash');
});

test('empty reports say so, and long reports are truncated in the preview only', async () => {
  const base = { title: 'T', generated_at: 'x', filters: {}, summary: [], columns: [{ key: 'n', label: 'N' }] };
  let rows = [];
  const t = setup({ get: () => ({ ...base, rows }) });
  await t.submit(); await t.tick();
  assert.ok(t.html().includes('No records match these filters.'));
  rows = Array.from({ length: 250 }, (_, n) => ({ n }));
  await t.submit(); await t.tick();
  assert.equal(t.html().split('<tr>').length - 1, 201);  // header + 200 rows
  assert.ok(t.html().includes('Showing the first 200 of 250 rows'));
});

test('download buttons request the file with the same filters and save it under the server name', async () => {
  const t = setup({ download: () => ({ blob: { name: 'data' }, filename: 'queuesmart-users-20260301.pdf' }) });
  t.el('report-kind').value = 'users'; t.el('report-service').value = '5';
  await t.el('report-pdf').fire('click'); await t.tick();
  assert.deepEqual(t.calls.download, ['/api/reports/users?service_id=5&tz=America%2FChicago&format=pdf']);
  assert.equal(t.clicks.length, 1);
  assert.equal(t.clicks[0].download, 'queuesmart-users-20260301.pdf');
  assert.equal(t.clicks[0].href, 'blob:data');
  assert.deepEqual(t.messages, ['PDF downloaded.']);
});

test('a download without a server filename falls back to a sensible one', async () => {
  const t = setup({ download: () => ({ blob: { name: 'data' }, filename: 'download' }) });
  await t.el('report-csv').fire('click'); await t.tick();
  assert.equal(t.clicks[0].download, 'queuesmart-statistics.csv');
});

test('server errors are shown and the buttons are usable again', async () => {
  const t = setup({ get: () => { throw Object.assign(Error('Staff access is required.'), { status: 403 }); } });
  await t.submit(); await t.tick();
  assert.deepEqual(t.messages, ['Staff access is required.']);
  for (const id of ['report-generate', 'report-csv', 'report-pdf']) assert.equal(t.el(id).disabled, false);
});

test('requests carry the viewer\'s time zone, and the page and preview name it', async () => {
  const t = setup({ get: () => ({ title: 'T', generated_at: '2026-03-01 21:00:00', timezone: 'America/Chicago',
    filters: {}, summary: [], columns: [], rows: [] }) });
  await t.submit(); await t.tick();
  assert.ok(t.html().includes('generated 2026-03-01 21:00:00 America/Chicago'));
});

test('without a usable browser time zone no tz is sent and the server default applies', async () => {
  for (const zone of ['', new Error('no Intl')]) {
    const t = setup({ zone });
    await t.submit(); await t.tick();
    assert.deepEqual(t.calls.get, ['/api/reports/statistics']);
    assert.ok(t.html().includes('generated now UTC'), 'falls back to UTC when the report names no zone');
  }
});
