// Application shell: navigation rail, compact page header with the active
// context, hash routing and view lifecycle. One view, one purpose.
import { $, h, clear, icon, modal, toast, copyButton, isTyping, promptText } from './core/dom.js';
import { store, set, subscribe, prefs } from './core/store.js';
import { loadCatalogue, openWorkspace, loadDay, go, operator } from './core/actions.js';
import { pct, versionLabel } from './core/qc.js';
import * as library from './views/library.js';
import * as monthly from './views/monthly.js';
import * as daily from './views/daily.js';
import * as metadata from './views/metadata.js';
import * as finalize from './views/finalize.js';
import * as analysis from './views/analysis.js';
import * as versions from './views/versions.js';

const VIEWS = {
  library: { module: library, icon: 'library', label: 'Station Library', title: 'Station Library', step: 'Step 1 of 5 · Import, browse and manage monthly station files.' },
  monthly: { module: monthly, icon: 'calendar', label: 'Monthly Overview', title: 'Monthly Overview', step: 'Step 2 of 5 · Assess the month and choose the days to inspect.', workspace: true },
  daily: { module: daily, icon: 'pulse', label: 'Daily QC', title: 'Daily Quality Control', step: 'Step 3 of 5 · Review automatic results by exception, declare manual flags.', workspace: true },
  metadata: { module: metadata, icon: 'note', label: 'Metadata', title: 'Metadata', step: 'Step 4 of 5 · Check and edit the logical records LR0001–LR0009 of the file.', workspace: true },
  finalize: { module: finalize, icon: 'report', label: 'Finalize & Export', title: 'Finalize & Export', step: 'Step 5 of 5 · Check publication readiness and export the reviewed revision.', workspace: true },
  analysis: { module: analysis, icon: 'chart', label: 'Analysis', title: 'Analysis', step: 'Read-only scientific diagnostics for the active month.', workspace: true, secondary: true },
  versions: { module: versions, icon: 'layers', label: 'Versions', title: 'File Versions', step: 'Compare source versions of the same station-month and transfer compatible decisions.', workspace: true, secondary: true },
};

let current = null; // {name, instance}

function renderRail() {
  const rail = clear($('#rail'));
  for (const [name, v] of Object.entries(VIEWS)) {
    if (v.secondary && !rail.querySelector('.railDivider')) rail.append(h('hr.railDivider'));
    rail.append(h('a.railItem', {
      href: name === 'daily' && store.day ? `#/daily/${store.day}` : `#/${name}`,
      class: store.view === name ? 'active' : '', 'aria-current': store.view === name ? 'page' : undefined,
      'aria-disabled': v.workspace && !store.session ? 'true' : undefined,
    }, icon(v.icon), h('span', v.label)));
  }
  rail.append(h('div.railArt'));
}

const QC_MODES = { upstream: 'Computed at import by bsrn', provided: 'Flags supplied with the data', demo: 'Synthetic demo', none: 'No automatic QC' };

/** The ⓘ button and the panel it opens: origin of the displayed file, for traceability. */
function fileInfo(file, active, m) {
  const hash = value => [h('code.hash', value.slice(0, 16) + '…'), copyButton(value, 'Copy the full SHA-256')];
  const rows = [['Source version', active?.archive && versionLabel(active.source_version)], ['Automatic QC', QC_MODES[m.qc_mode] || m.qc_mode],
    ['bsrn version', m.bsrn_version], ['Resolution', '1 minute · UTC'],
    ['Source SHA-256', active?.content_sha256 && hash(active.content_sha256)], ['Snapshot SHA-256', hash(m.snapshot_sha256)]];
  const button = h('button.iconButton.small.infoDot', { popovertarget: 'fileInfo', title: 'File details', 'aria-label': 'File details' }, icon('info'));
  const panel = h('div.infoPanel', { id: 'fileInfo', popover: 'auto', onbeforetoggle: e => {
    panel.classList.toggle('open', e.newState === 'open');
    const at = button.getBoundingClientRect();
    panel.style.left = Math.max(8, Math.min(at.left, innerWidth - 400)) + 'px';
    panel.style.top = at.bottom + 6 + 'px';
  } }, h('h3', file), h('dl.details', rows.filter(([, value]) => value).flatMap(([k, value]) => [h('dt', k), h('dd', value)])));
  return [button, panel];
}

function contextBar() {
  const c = store.catalogue, s = store.session;
  if (!s) return null;
  const m = s.manifest;
  const bar = h('div.contextBar');
  const workspaces = c?.workspaces || [];
  const active = workspaces.find(w => w.id === store.workspaceId);
  if (workspaces.length) {
    const stations = [...new Set(workspaces.map(w => w.station))].sort();
    const station = h('select', { 'aria-label': 'Station', onchange: e => {
      const w = workspaces.filter(x => x.station === e.target.value).sort((a, b) => b.month.localeCompare(a.month))[0];
      if (w) switchWorkspace(w.id);
    } }, stations.map(st => h('option', { value: st, selected: st === m.station },
      `${st} – ${workspaces.find(w => w.station === st).station_name}`)));
    const months = h('select', { 'aria-label': 'Month and source file', onchange: e => switchWorkspace(e.target.value) },
      workspaces.filter(w => w.station === m.station).sort((a, b) => b.month.localeCompare(a.month)).map(w =>
        h('option', { value: w.id, selected: w.id === store.workspaceId },
          w.month + (workspaces.filter(x => x.station === w.station && x.month === w.month).length > 1 ? ` · ${versionLabel(w.source_version)} · ${(w.content_sha256 || w.id).slice(0, 8)}` : ''))));
    bar.append(h('label.ctx', icon('pin'), h('span.ctxLabel', 'Station'), station),
      h('label.ctx', icon('calendar'), h('span.ctxLabel', 'Month'), months));
  } else {
    bar.append(h('span.ctx', icon('pin'), h('strong', m.station), ' · ', m.start.slice(0, 7)));
  }
  const file = active?.filename || (m.qc_mode === 'demo' ? 'Synthetic demo' : 'Standalone workspace');
  bar.append(h('span.ctx', icon('file'), h('span.ctxLabel', 'Source file'),
    h('span.chip.teal', file + (active?.archive ? ` (${versionLabel(active.source_version)})` : '')),
    ...fileInfo(file, active, m)));
  bar.append(h('span.ctx', icon('layers'), h('span.ctxLabel.keep', 'Revision'), h('strong', 'r' + s.revision)));
  const validated = s.days.filter(d => d.validated).length;
  bar.append(h('span.ctx.progressCtx', { title: `${validated} of ${s.days.length} days validated` },
    h('span.ctxLabel.keep', 'Validated'), h('strong', pct(validated, s.days.length, 0))));
  const saved = { saving: ['busy', 'Saving…'], error: ['error', 'Not saved'], idle: ['ok', 'All actions saved'], saved: ['ok', 'All actions saved'] }[store.saving];
  bar.append(h('span.savedState', { class: saved[0], role: 'status' }, icon(saved[0] === 'error' ? 'alert' : 'check'), saved[1]));
  if (s.writable === false) bar.append(h('span.chip.grey', 'Read-only profile'));
  return bar;
}

function renderHead() {
  const v = VIEWS[store.view];
  clear($('#pageHead'),
    h('div.pageTitle', h('h1', v.title), h('p', v.step)),
    v.workspace ? contextBar() : null);
}

async function switchWorkspace(id) {
  try {
    await openWorkspace(id);
    if (!VIEWS[store.view].workspace) go('monthly');
  } catch (e) { toast(e.message, 'error'); }
}

function mountView() {
  const name = store.view;
  if (current?.name === name) return;
  current?.instance?.unmount?.();
  const container = clear($('#view'));
  container.className = 'view view-' + name;
  current = { name, instance: VIEWS[name].module.mount(container) };
}

function route() {
  const [, view = 'library', day] = location.hash.replace(/^#\/?/, '#/').split('/');
  let target = VIEWS[view] ? view : 'library';
  if (VIEWS[target].workspace && !store.session) target = 'library';
  set({ view: target });
  if (target === 'daily' && day && store.session?.days.some(d => d.day === day) && day !== store.day) {
    loadDay(day).catch(e => toast(e.message, 'error'));
  }
}

function helpDialog() {
  const keys = [['N / P', 'Next / previous anomaly'], ['Enter', 'Mark the focused anomaly reviewed and go to the next'],
    ['O', 'Override the selection (keep data flagged by the test)'], ['R', 'Reject (manual mode) / restore automatic result (automatic mode)'],
    ['S', 'Suspect (manual mode)'], ['M', 'Switch Automatic QC / Manual QC'], ['Z / B / X', 'Zoom / interval / exact points (manual mode) tool'], ['← / →', 'Previous / next day'],
    ['Esc', 'Clear selection'], ['V', 'Validate day'], ['Ctrl+Z / Ctrl+Shift+Z', 'Undo / redo the last journal action'], ['?', 'This help']];
  modal({
    title: 'Studio help', subtitle: 'One-minute BSRN quality review · keyboard shortcuts and conventions', className: 'wide',
    body: h('div.help',
      h('section', h('h3', 'Workflow'), h('ol',
        h('li', h('strong', 'Station Library'), ' — import monthly station-to-archive files (.dat / .dat.gz) or whole folders; identical content reopens its saved review.'),
        h('li', h('strong', 'Monthly Overview'), ' — availability, aggregated test results, flag distribution and the days that need attention.'),
        h('li', h('strong', 'Daily QC'), ' — automatic results stand by default. Review each anomaly (one click), override a test only when the data are valid, and declare manual flags from expertise.'),
        h('li', h('strong', 'Metadata'), ' — contacts, station, instruments and other header records, checked against each other.'),
        h('li', h('strong', 'Finalize & Export'), ' — final check, reports, the cleaned BSRN archive for the exact revision and the next data version.'))),
      h('section', h('h3', 'Reading flags'), h('ul.legendList',
        h('li', h('i.sw.auto'), 'Automatic test failure (excluded by default)'),
        h('li', h('i.sw.override'), 'Operator override — data kept despite the test'),
        h('li', h('i.sw.reject'), 'Manual reject'), h('li', h('i.sw.suspect'), 'Manual suspect'),
        h('li', h('i.sw.missing'), 'Source missing — never restorable'),
        h('li', h('i.sw.clean'), 'Test evaluated and passed'))),
      h('section', h('h3', 'Keyboard'), h('dl.keys', keys.flatMap(([k, d]) => [h('dt', h('kbd', k)), h('dd', d)]))),
      h('p.muted', 'Every decision is an append-only journal entry with operator, time, reason and exact cells; source files and automatic flags are never modified. Undo and redo add new entries.')),
    actions: [{ label: 'Close', kind: 'primary' }],
  });
}

function renderChrome() {
  clear($('#helpButton'), icon('help'));
  clear($('#operatorChip'), icon('user'), h('span', operator()), store.catalogue?.role === 'executive' ? h('small', ' · read-only') : null);
  $('#versionPill').textContent = 'v' + (store.session?.version || prefs.get('version', '1.3.0'));
}

subscribe(changed => {
  if (changed.has('view')) mountView();
  if (['view', 'session', 'catalogue', 'workspaceId', 'saving', 'day'].some(k => changed.has(k))) { renderRail(); renderHead(); renderChrome(); }
  current?.instance?.update?.(changed);
});

document.addEventListener('keydown', e => {
  if (document.querySelector('dialog[open], .infoPanel.open') || isTyping(e.target)) return;
  if (e.key === '?') { e.preventDefault(); helpDialog(); return; }
  current?.instance?.keydown?.(e);
});

async function start() {
  $('#helpButton').onclick = helpDialog;
  $('#operatorChip').onclick = async () => {
    if (store.catalogue?.operator) return toast('Operator identity is fixed by this profile.');
    const name = await promptText({ title: 'Operator name', label: 'Recorded with every journal action', required: true, confirm: 'Save' });
    if (name) { prefs.set('operator', name.slice(0, 100)); renderChrome(); }
  };
  renderChrome();
  try {
    const catalogue = await loadCatalogue();
    const remembered = prefs.get('workspace');
    const id = catalogue.legacy ? null : catalogue.workspaces.find(w => w.id === remembered)?.id || catalogue.workspaces[0]?.id;
    if (catalogue.legacy || id) await openWorkspace(id ?? null);
    if (store.session) prefs.set('version', store.session.version);
  } catch (e) {
    toast(e.message, 'error');
  }
  window.addEventListener('hashchange', route);
  if (!location.hash && store.session) location.hash = store.catalogue?.legacy ? '#/monthly' : '#/library';
  route();
  renderRail(); renderHead(); renderChrome();
  if (!current) mountView();
}

start();
