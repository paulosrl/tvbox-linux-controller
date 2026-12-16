'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const { createSimulation } = require('./simulation.js');

function fixture() {
  let time = 1000000;
  let nextId = 0;
  const timers = new Map();
  const changes = [];
  const simulation = createSimulation({
    now: () => time,
    schedule: (callback, delay) => {
      const id = ++nextId;
      timers.set(id, { callback, at: time + delay });
      return id;
    },
    cancel: id => timers.delete(id),
    onChange: state => changes.push(state)
  });
  function advance(ms) {
    const until = time + ms;
    for (const [id, timer] of [...timers].sort((a, b) => a[1].at - b[1].at)) {
      if (timer.at > until || !timers.has(id)) continue;
      timers.delete(id);
      time = timer.at;
      timer.callback();
    }
    time = until;
  }
  return { simulation, advance, changes, timers };
}

test('success advances each stage in order and previews the notification', () => {
  const { simulation, advance } = fixture();
  simulation.start('desktop', 'ready');
  let state = simulation.snapshot();
  assert.equal(state.items[0].received_at, 1000);
  assert.equal(state.items[0].wol_sent_at, null);
  assert.equal(state.notification, null);
  advance(900);
  state = simulation.snapshot();
  assert.equal(state.items[0].wol_sent_at, 1000.9);
  assert.equal(state.items[0].reachable_at, null);
  advance(900);
  state = simulation.snapshot();
  assert.equal(state.items[0].reachable_at, 1001.8);
  assert.equal(state.items[0].ready_at, null);
  advance(1800);
  state = simulation.snapshot();
  assert.equal(state.items[0].ready_at, 1003.6);
  assert.equal(state.items[0].failure, null);
  assert.equal(state.running, false);
  assert.equal(state.notification, 'desktop pronto em 4 s');
});

test('timeout stops before reachability and previews failure', () => {
  const { simulation, advance } = fixture();
  simulation.start('server', 'timeout');
  advance(3600);
  const state = simulation.snapshot();
  assert.equal(state.items[0].wol_sent_at, 1000.9);
  assert.equal(state.items[0].reachable_at, null);
  assert.equal(state.items[0].ready_at, null);
  assert.equal(state.items[0].failure, 'timeout');
  assert.equal(state.items[0].failed_at, 1003.6);
  assert.match(state.notification, /^server.*tempo limite simulado$/);
});

test('reset and replacement cancel pending events and notifications', () => {
  const { simulation, advance, timers } = fixture();
  simulation.start('desktop', 'ready');
  advance(900);
  simulation.reset();
  assert.equal(timers.size, 0);
  advance(10000);
  assert.deepEqual(simulation.snapshot(), { items: [], notification: null, running: false });
  simulation.start('desktop', 'ready');
  simulation.start('server', 'timeout');
  advance(3600);
  assert.equal(simulation.snapshot().items[0].machine, 'server');
  assert.equal(simulation.snapshot().items[0].failure, 'timeout');
});

test('only synthetic machines and known scenarios are accepted', () => {
  const { simulation } = fixture();
  assert.throws(() => simulation.start('other', 'ready'), /Invalid synthetic scenario/);
  assert.throws(() => simulation.start('desktop', 'unknown'), /Invalid synthetic scenario/);
  assert.deepEqual(simulation.snapshot(), { items: [], notification: null, running: false });
});

test('existing timeline and controls render synthetic outcomes without network access', async () => {
  const panel = fs.readFileSync(path.join(__dirname, '..', 'src', 'admin-panel', 'index.html'), 'utf8');
  const slice = (start, end) => panel.slice(panel.indexOf(start), panel.indexOf(end, panel.indexOf(start)));
  const timeline = slice('function esc(s) {', 'function drawAreaChart') +
    slice('async function loadBoots() {', 'async function loadCommands()');
  const elements = {};
  for (const id of ['bootTimeline', 'notification', 'theme', 'success', 'timeout', 'reset', 'machine']) {
    elements[id] = {
      value: id === 'machine' ? 'desktop' : '',
      innerHTML: '', textContent: '', handlers: {},
      classList: { toggle() {} },
      addEventListener(type, handler) { this.handlers[type] = handler; },
      click() { this.handlers.click(); }
    };
  }
  let time = 1000000;
  const timers = new Map();
  let nextId = 0;
  class Clock extends Date { static now() { return time; } }
  const context = vm.createContext({
    document: { getElementById: id => elements[id], documentElement: { dataset: { theme: 'matrix' } } },
    Date: Clock,
    setTimeout: (callback, delay) => { const id = ++nextId; timers.set(id, { callback, at: time + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    fetch: () => { throw new Error('network access forbidden'); },
    XMLHttpRequest: () => { throw new Error('network access forbidden'); }
  });
  vm.runInContext(timeline + '\n' + fs.readFileSync(path.join(__dirname, 'simulation.js'), 'utf8') +
    '\n' + fs.readFileSync(path.join(__dirname, 'demo.js'), 'utf8'), context);
  const flush = async () => { await Promise.resolve(); await Promise.resolve(); };
  async function advance(ms) {
    const until = time + ms;
    for (const [id, timer] of [...timers].sort((a, b) => a[1].at - b[1].at)) {
      if (timer.at > until || !timers.has(id)) continue;
      timers.delete(id);
      time = timer.at;
      timer.callback();
      await flush();
    }
    time = until;
  }
  await flush();
  elements.success.click();
  await advance(3600);
  assert.match(elements.bootTimeline.innerHTML, /desktop/);
  assert.match(elements.bootTimeline.innerHTML, /PRONTO/);
  assert.equal(elements.notification.textContent, 'desktop pronto em 4 s');
  elements.timeout.click();
  await advance(3600);
  assert.match(elements.bootTimeline.innerHTML, /FALHOU/);
  assert.match(elements.notification.textContent, /tempo limite simulado/);
  for (const expected of ['dark', 'light', 'matrix']) {
    elements.theme.click();
    assert.equal(context.document.documentElement.dataset.theme, expected);
  }
  elements.reset.click();
  await flush();
  assert.match(elements.bootTimeline.innerHTML, /Nenhuma inicialização registrada/);
  assert.match(elements.notification.textContent, /aparecerá aqui/);
});
