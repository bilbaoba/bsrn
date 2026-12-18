// Station Library — import, browse and manage monthly station files. One purpose:
// choosing the file to work on. No quality analysis is shown here.
import { h, clear, icon, modal, toast, copyButton } from '../core/dom.js';
import { store, prefs } from '../core/store.js';
import { loadCatalogue, openWorkspace, deleteWorkspace, deleteStation, go, writable } from '../core/actions.js';
import { pct, fmt, versionLabel } from '../core/qc.js';
import { importDialog } from './importdialog.js';

// Groups opened or closed by the operator, kept while Studio stays open in the browser.
const folds = new Map();

export function mount(root) {
  const ui = { station: 'all', month: 'all', search: '', grouped: true, sort: prefs.get('librarySort', 'recent') };
  const body = h('div.libraryBody');
  root.append(body);

  function render() {
    const c = store.catalogue;
    if (!c) return clear(body, h('p.empty', 'Loading library…'));
    if (c.legacy) {
      return clear(body, h('section.card.emptyState', icon('file', 'big'), h('h2', 'Standalone workspace'),
        h('p', 'Studio was started on a single review workspace. Start it with --library to manage several station files.'),
        h('button.primary', { onclick: () => go('monthly') }, 'Open Monthly Overview', icon('right'))));
    }
    const all = c.workspaces;
    if (!all.length) {
      return clear(body, h('section.card.emptyState', icon('upload', 'big'), h('h2', 'Your BSRN station library is empty'),
        h('p', 'Import monthly station-to-archive files (.dat or .dat.gz), one by one or a whole folder. Validation and automatic QC run before a review is created.'),
        writable() ? h('button.primary', { onclick: () => importDialog({ open }) }, icon('upload'), 'Import files') : null));
    }
    const stations = [...new Set(all.map(w => w.station))].sort();
    const months = [...new Set(all.map(w => w.month))].sort().reverse();
    const toolbar = h('div.toolbar.card',
      h('label.field.inline', h('span', 'Station'), h('select', { onchange: e => { ui.station = e.target.value; render(); } },
        h('option', { value: 'all' }, 'All stations'),
        stations.map(s => h('option', { value: s, selected: ui.station === s }, `${s} – ${all.find(w => w.station === s).station_name}`)))),
      h('label.field.inline', h('span', 'Month'), h('select', { onchange: e => { ui.month = e.target.value; render(); } },
        h('option', { value: 'all' }, 'All months'), months.map(m => h('option', { value: m, selected: ui.month === m }, m)))),
      h('label.search', icon('search'), h('input', { type: 'search', placeholder: 'Search by filename, station or hash…', value: ui.search,
        oninput: e => { ui.search = e.target.value; drawList(); } })),
      h('span.spacer'),
      writable() ? h('button.primary', { onclick: () => importDialog({ open }) }, icon('upload'), 'Import files') : null);
    const days = all.reduce((a, w) => a + w.days, 0), validated = all.reduce((a, w) => a + w.validated, 0);
    const pending = all.reduce((a, w) => a + w.pending, 0);
    const kpis = h('div.kpiRow',
      kpi('library', fmt(all.length), 'Station files'), kpi('pin', fmt(stations.length), 'Stations'),
      kpi('calendar', fmt(months.length), 'Months with data'),
      kpi('check', pct(validated, days, 0), 'Days validated', h('progress', { max: days || 1, value: validated })),
      kpi('alert', fmt(pending), 'Pending anomalies', null, pending ? 'warn' : ''));
    const tabs = h('div.tabBar',
      h('button.tab', { class: ui.grouped ? 'active' : '', onclick: () => { ui.grouped = true; render(); } }, icon('library'), `Station archives (${stations.length})`),
      h('button.tab', { class: ui.grouped ? '' : 'active', onclick: () => { ui.grouped = false; render(); } }, icon('file'), `All files (${all.length})`),
      h('span.spacer'),
      h('label.field.inline', h('span', 'Sort by'), h('select', { onchange: e => { ui.sort = e.target.value; prefs.set('librarySort', ui.sort); drawList(); } },
        [['recent', 'Station ↑, Month ↓'], ['oldest', 'Station ↑, Month ↑'], ['pending', 'Most pending anomalies'], ['progress', 'Least validated']]
          .map(([v, t]) => h('option', { value: v, selected: ui.sort === v }, t)))));
    const list = h('div.libraryList');
    clear(body, toolbar, kpis, h('section.card.flush', tabs, list));
    function drawList() { clear(list, ...listing(all, ui)); }
    drawList();
  }

  function kpi(ic, value, label, extra = null, cls = '') {
    return h('div.kpi.card', { class: cls }, icon(ic), h('div', h('strong', value), h('span', label), extra));
  }

  function listing(all, ui) {
    const q = ui.search.toLowerCase();
    const rows = all.filter(w => (ui.station === 'all' || w.station === ui.station) && (ui.month === 'all' || w.month === ui.month)
      && [w.station, w.station_name, w.month, w.filename, w.content_sha256, w.id].join(' ').toLowerCase().includes(q));
    rows.sort((a, b) => ui.sort === 'pending' ? b.pending - a.pending || b.month.localeCompare(a.month)
      : ui.sort === 'progress' ? a.validated / (a.days || 1) - b.validated / (b.days || 1)
      : ui.sort === 'oldest' ? a.station.localeCompare(b.station) || a.month.localeCompare(b.month)
      : a.station.localeCompare(b.station) || b.month.localeCompare(a.month) || b.imported_at.localeCompare(a.imported_at));
    if (!rows.length) return [h('p.empty', 'No file matches these filters.')];
    if (!ui.grouped) return [table(rows)];
    return [...new Set(rows.map(w => w.station))].map((st, i) => {
      const items = rows.filter(w => w.station === st);
      return fold(st, [icon('pin'), h('strong', `${st} – ${items[0].station_name}`)], items,
        i === 0 || items.some(w => w.id === store.workspaceId),
        [years(st, items), writable() ? h('div.stationFoot',
          h('button.linkButton.small', { onclick: () => confirmDeleteStation(st, items[0].station_name) }, 'Delete station…')) : null]);
    });
  }

  /** One group per year when there are several; only the most recent one starts open. */
  function years(st, items) {
    const list = [...new Set(items.map(w => w.month.slice(0, 4)))].sort().reverse();
    if (list.length < 2) return table(items);
    const latest = list[0];
    if (ui.sort === 'oldest') list.reverse();
    return list.map(y => {
      const files = items.filter(w => w.month.startsWith(y));
      return fold(`${st} ${y}`, [icon('calendar'), h('strong', y)], files, y === latest, table(files), 'yearGroup');
    });
  }

  /** Collapsible group with its review progress. A search opens every group. */
  function fold(key, label, items, open, content, cls = '') {
    const days = items.reduce((a, w) => a + w.days, 0), done = items.reduce((a, w) => a + w.validated, 0);
    const pending = items.reduce((a, w) => a + w.pending, 0);
    const el = h('details.stationGroup', { class: cls, open: !!ui.search || (folds.get(key) ?? open) },
      h('summary', { onclick: () => { if (!ui.search) folds.set(key, !el.open); } },
        icon('down', 'chev'), label, h('span.chip.teal', `${items.length} file${items.length > 1 ? 's' : ''}`),
        h('span.spacer'), h('progress', { max: days || 1, value: done }), h('span.muted', `${pct(done, days, 0)} validated`),
        h('span.sep'), h('span', { class: pending ? 'warnText' : 'muted' }, `${pending} pending anomalies`)),
      content);
    return el;
  }

  function table(rows) {
    return h('div.tableScroll', h('table.dataTable',
      h('thead', h('tr', ['Station', 'Month', 'Filename', 'Hash (short)', 'Source ver.', 'Review rev.', 'Validation progress', 'Pending anomalies', ''].map(t => h('th', t)))),
      h('tbody', rows.map(w => {
        const hash = w.content_sha256 || w.id;
        return h('tr', { class: w.id === store.workspaceId ? 'current' : '' },
          h('td', w.station), h('td', w.month), h('td', icon('file'), ' ', w.filename),
          h('td', h('code.hash', { title: hash }, hash.slice(0, 10)),
            copyButton(hash, 'Copy full hash')),
          h('td', h('span.chip', { class: w.source_version === 0 ? 'amber' : 'blue' }, versionLabel(w.source_version)),
            w.parent ? h('small.muted', { title: `Created by Studio from revision r${w.parent.revision}` }, ` from v${w.parent.version}`) : null), h('td', h('span.chip.teal', 'r' + w.revision)),
          h('td', h('div.progressCell', h('span', pct(w.validated, w.days, 0)), h('progress', { max: w.days || 1, value: w.validated }))),
          h('td', w.pending ? h('span.chip.amber', icon('alert'), String(w.pending)) : h('span.chip.green', icon('check'), '0')),
          h('td.actions',
            h('button.small', { onclick: () => open(w) }, icon('open'), 'Open'),
            writable() ? h('button.small.dangerGhost', { onclick: () => confirmDelete(w) }, icon('trash'), 'Delete') : null));
      }))));
  }

  async function open(w) {
    try { await openWorkspace(w.id); go('monthly'); } catch (e) { toast(e.message, 'error'); }
  }

  function confirmDelete(w) {
    const details = h('dl.details', [['Station', `${w.station} – ${w.station_name}`], ['Month', w.month], ['Filename', w.filename],
      ['Source SHA-256', (w.content_sha256 || w.id).slice(0, 16) + '…'], ['Source version', versionLabel(w.source_version)], ['Review revision', 'r' + w.revision]]
      .flatMap(([k, v]) => [h('dt', k), h('dd', v)]));
    modal({
      title: 'Delete file and QC workspace?', className: 'danger',
      subtitle: 'The source file and its saved review are removed from the Station Library.',
      body: h('div', details, h('p.muted', 'A complete recovery copy (archive, snapshot and journal) is kept in the library .trash folder. Other versions are untouched.')),
      actions: [{ label: 'Cancel' }, { label: 'Delete (file + QC)', kind: 'danger', icon: 'trash', onclick: async close => {
        try { await deleteWorkspace(w); close(true); toast('Workspace removed · recovery copy retained', 'success'); render(); }
        catch (e) { toast(e.message, 'error'); close(false); await loadCatalogue(); render(); }
      } }],
    });
  }

  /** Uncommon and far-reaching: the name must be typed, and all files go, shown by the filters or not. */
  function confirmDeleteStation(station, name) {
    const files = store.catalogue.workspaces.filter(w => w.station === station);
    const months = files.map(w => w.month).sort();
    const plain = text => text.trim().normalize('NFD').replace(/\p{M}/gu, '').toLowerCase(); // Izana = Izaña
    const matches = () => plain(input.value) === plain(name);
    const input = h('input', { type: 'text', autocomplete: 'off', spellcheck: 'false', oninput: () => { button.disabled = !matches(); } });
    const details = h('dl.details', [['Station', `${station} – ${name}`], ['Files', `${files.length}, with their reviews`],
      ['Period', months[0] === months.at(-1) ? months[0] : `${months[0]} to ${months.at(-1)}`],
      ['Days validated', `${fmt(files.reduce((a, w) => a + w.validated, 0))} of ${fmt(files.reduce((a, w) => a + w.days, 0))}`]]
      .flatMap(([k, v]) => [h('dt', k), h('dd', v)]));
    const m = modal({
      title: 'Delete the whole station?', className: 'danger',
      subtitle: 'Every file of this station and its saved review are removed from the Station Library, including those hidden by the filters.',
      body: h('div', details, h('p.muted', 'A complete recovery copy of each file is kept in the library .trash folder.'),
        h('label.field', h('span', 'Type ', h('strong.typed', name), ' to confirm'), input)),
      actions: [{ label: 'Cancel' }, { label: 'Delete the station', kind: 'danger', icon: 'trash', disabled: true, onclick: async close => {
        button.disabled = input.disabled = true;
        try {
          await deleteStation(station, files);
          close(true); toast(`Station ${station} removed · recovery copies retained`, 'success'); render();
        } catch (e) { toast(e.message, 'error'); close(false); await loadCatalogue(); render(); }
      } }],
    });
    const button = m.el.querySelector('.modalFoot .danger');
    input.addEventListener('keydown', e => { if (e.key === 'Enter' && matches()) button.click(); });
    input.focus();
  }

  render();
  return { update: changed => { if (changed.has('catalogue') || changed.has('workspaceId')) render(); } };
}
