'use strict';

const $ = id => document.getElementById(id);
let current = { items: [], notification: null, running: false };

async function fetchJSON(url) {
  if (url !== '/api/boots') throw new Error('Demo data source not available');
  return { ok: true, itens: current.items };
}

const simulation = createSimulation({
  now: () => Date.now(),
  schedule: (callback, delay) => setTimeout(callback, delay),
  cancel: id => clearTimeout(id),
  onChange: state => {
    current = state;
    $('notification').textContent = state.notification || 'A notificação simulada aparecerá aqui.';
    $('notification').classList.toggle('has-message', Boolean(state.notification));
    loadBoots();
  }
});

const themes = [
  { value: 'matrix', label: 'Matrix' },
  { value: 'dark', label: 'Escuro' },
  { value: 'light', label: 'Claro' }
];
$('theme').addEventListener('click', () => {
  const index = themes.findIndex(theme => theme.value === document.documentElement.dataset.theme);
  const next = themes[(index + 1) % themes.length];
  document.documentElement.dataset.theme = next.value;
  $('theme').textContent = `Tema: ${next.label}`;
});
$('success').addEventListener('click', () => simulation.start($('machine').value, 'ready'));
$('timeout').addEventListener('click', () => simulation.start($('machine').value, 'timeout'));
$('reset').addEventListener('click', () => simulation.reset());
simulation.reset();
