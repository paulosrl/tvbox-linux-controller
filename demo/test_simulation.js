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

function uiFixture(prefersDark = false) {
  const elements = {};
  for (const id of ['computer-name', 'device-description', 'status', 'status-text', 'toast',
    'notification', 'theme', 'success', 'timeout', 'reset', 'machine',
    ...['command', 'wol', 'connecting', 'ready'].flatMap(id => ['step-' + id, 'detail-' + id])]) {
    elements[id] = {
      value: id === 'machine' ? 'desktop' : '',
      textContent: '', handlers: {}, dataset: {}, attributes: {}, marker: { textContent: '' },
      addEventListener(type, handler) { this.handlers[type] = handler; },
      click() { this.handlers.click(); },
      change() { this.handlers.change(); },
      querySelector() { return this.marker; },
      setAttribute(name, value) { this.attributes[name] = value; }
    };
  }
  let time = 1000000;
  const timers = new Map();
  let nextId = 0;
  const media = {
    matches: prefersDark,
    addEventListener(type, handler) { this.handler = handler; },
    change(matches) { this.matches = matches; this.handler({ matches }); }
  };
  class Clock extends Date { static now() { return time; } }
  const context = vm.createContext({
    document: {
      getElementById: id => elements[id],
      documentElement: { dataset: { theme: 'light' } }
    },
    window: { matchMedia: () => media },
    Date: Clock,
    setTimeout: (callback, delay) => { const id = ++nextId; timers.set(id, { callback, at: time + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    fetch: () => { throw new Error('network access forbidden'); },
    XMLHttpRequest: () => { throw new Error('network access forbidden'); }
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, 'simulation.js'), 'utf8') +
    '\n' + fs.readFileSync(path.join(__dirname, 'demo.js'), 'utf8'), context);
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
  return { elements, context, media, advance };
}

test('controls render each synthetic outcome without network access', () => {
  const { elements, advance } = uiFixture();
  elements.success.click();
  assert.equal(elements['step-command'].dataset.status, 'done');
  assert.equal(elements['step-wol'].dataset.status, 'active');
  advance(900);
  assert.equal(elements['step-wol'].dataset.status, 'done');
  assert.equal(elements['step-connecting'].dataset.status, 'active');
  advance(900);
  assert.equal(elements['step-connecting'].dataset.status, 'done');
  assert.equal(elements['step-ready'].dataset.status, 'active');
  advance(1800);
  assert.equal(elements['step-ready'].dataset.status, 'done');
  assert.equal(elements['status-text'].textContent, 'Pronto');
  assert.equal(elements.toast.dataset.visible, 'true');
  assert.equal(elements.notification.textContent, 'desktop pronto em 4 s');
  elements.timeout.click();
  advance(3600);
  assert.equal(elements['status-text'].textContent, 'Tempo esgotado');
  assert.equal(elements['step-connecting'].dataset.status, 'failed');
  assert.match(elements.notification.textContent, /tempo limite simulado/);
  elements.reset.click();
  assert.equal(elements['step-command'].dataset.status, 'waiting');
  assert.equal(elements.toast.dataset.visible, 'false');
  assert.equal(elements.notification.textContent, '');
  elements.machine.value = 'server';
  elements.machine.change();
  assert.equal(elements['computer-name'].textContent, 'Server');
});

test('theme follows system preference until the user chooses a theme', () => {
  const light = uiFixture();
  assert.equal(light.context.document.documentElement.dataset.theme, 'light');
  light.media.change(true);
  assert.equal(light.context.document.documentElement.dataset.theme, 'dark');
  light.elements.theme.value = 'matrix';
  light.elements.theme.change();
  light.media.change(false);
  assert.equal(light.context.document.documentElement.dataset.theme, 'matrix');
  const dark = uiFixture(true);
  assert.equal(dark.context.document.documentElement.dataset.theme, 'dark');
  dark.elements.theme.value = 'light';
  dark.elements.theme.change();
  assert.equal(dark.context.document.documentElement.dataset.theme, 'light');
});
