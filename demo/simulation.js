'use strict';

function createSimulation({ now, schedule, cancel, onChange }) {
  const machines = new Set(['desktop', 'server']);
  let state = { items: [], notification: null, running: false };
  let timers = [];
  let generation = 0;

  function snapshot() {
    return {
      items: state.items.map(item => ({ ...item })),
      notification: state.notification,
      running: state.running
    };
  }

  function emit() {
    onChange(snapshot());
  }

  function reset() {
    generation++;
    timers.forEach(cancel);
    timers = [];
    state = { items: [], notification: null, running: false };
    emit();
  }

  function start(machine, outcome) {
    if (!machines.has(machine) || !['ready', 'timeout'].includes(outcome)) {
      throw new Error('Invalid synthetic scenario');
    }
    reset();
    const run = generation;
    const timestamp = () => now() / 1000;
    state.items = [{
      machine, received_at: timestamp(), wol_sent_at: null, wol_skipped: false,
      reachable_at: null, ready_at: null, failed_at: null, failure: null
    }];
    state.running = true;
    emit();

    function after(delay, update) {
      timers.push(schedule(() => {
        if (run !== generation) return;
        update(state.items[0]);
        emit();
      }, delay));
    }

    after(900, item => { item.wol_sent_at = timestamp(); });
    if (outcome === 'ready') {
      after(1800, item => { item.reachable_at = timestamp(); });
      after(3600, item => {
        item.ready_at = timestamp();
        state.running = false;
        state.notification = `${machine} pronto em ${Math.round(item.ready_at - item.received_at)} s`;
      });
    } else {
      after(3600, item => {
        item.failed_at = timestamp();
        item.failure = 'timeout';
        state.running = false;
        state.notification = `${machine} não ficou pronto: tempo limite simulado`;
      });
    }
  }

  return { start, reset, snapshot };
}

if (typeof module !== 'undefined') module.exports = { createSimulation };
