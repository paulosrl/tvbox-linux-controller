'use strict';

const $ = id => document.getElementById(id);
const steps = [
  { id: 'command', field: 'received_at', label: 'Comando recebido' },
  { id: 'wol', field: 'wol_sent_at', label: 'Wake-on-LAN' },
  { id: 'connecting', field: 'reachable_at', label: 'Conectando' },
  { id: 'ready', field: 'ready_at', label: 'Pronto' }
];

function render(state) {
  const item = state.items[0];
  const machine = item ? item.machine : $('machine').value;
  $('computer-name').textContent = machine === 'server' ? 'Server' : 'Desktop';

  const status = !item ? 'idle' : item.ready_at ? 'ready' : item.failed_at ? 'failed' : 'running';
  const messages = {
    idle: ['Aguardando', 'Pronto para iniciar uma simulação.'],
    running: ['Preparando', 'Acompanhando as etapas simuladas.'],
    ready: ['Pronto', 'Inicialização simulada concluída.'],
    failed: ['Tempo esgotado', 'A conexão simulada não foi concluída.']
  };
  $('status').dataset.state = status;
  $('status-text').textContent = messages[status][0];
  $('device-description').textContent = messages[status][1];

  const next = item ? steps.findIndex(step => !item[step.field]) : -1;
  steps.forEach((step, index) => {
    const element = $('step-' + step.id);
    const timestamp = item && item[step.field];
    const stepStatus = timestamp ? 'done' : index === next ? (item.failed_at ? 'failed' : 'active') : 'waiting';
    const detail = timestamp
      ? new Date(timestamp * 1000).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
      : stepStatus === 'active' ? 'Em andamento' : stepStatus === 'failed' ? 'Tempo esgotado' : 'Aguardando';
    element.dataset.status = stepStatus;
    element.querySelector('.step-marker').textContent = stepStatus === 'done' ? '✓' : stepStatus === 'failed' ? '!' : String(index + 1);
    element.setAttribute('aria-label', step.label + ': ' + detail);
    $('detail-' + step.id).textContent = detail;
  });

  $('toast').dataset.visible = String(Boolean(state.notification));
  $('notification').textContent = state.notification || '';
}

const simulation = createSimulation({
  now: () => Date.now(),
  schedule: (callback, delay) => setTimeout(callback, delay),
  cancel: id => clearTimeout(id),
  onChange: render
});

const preference = typeof window.matchMedia === 'function'
  ? window.matchMedia('(prefers-color-scheme: dark)') : null;
let themeChosen = false;
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $('theme').value = theme;
}
applyTheme(preference && preference.matches ? 'dark' : 'light');
if (preference) {
  preference.addEventListener('change', event => {
    if (!themeChosen) applyTheme(event.matches ? 'dark' : 'light');
  });
}
$('theme').addEventListener('change', () => {
  themeChosen = true;
  applyTheme($('theme').value);
});
$('machine').addEventListener('change', () => render(simulation.snapshot()));
$('success').addEventListener('click', () => simulation.start($('machine').value, 'ready'));
$('timeout').addEventListener('click', () => simulation.start($('machine').value, 'timeout'));
$('reset').addEventListener('click', () => simulation.reset());
simulation.reset();
