// Versions — compare independent source files of the same station-month and
// transfer compatible human decisions as one reversible journal action.
import { h, clear, icon, toast, confirmAction } from '../core/dom.js';
import { store } from '../core/store.js';
import * as api from '../core/api.js';
import { loadCatalogue, refreshSession, loadDay, operator, writable } from '../core/actions.js';
import { simpleChart } from '../components/timechart.js';
import { varLabel, fmt, versionLabel } from '../core/qc.js';

export function mount(root) {
  let generation = 0;
  const body = h('div.versionsBody');
  root.append(body);

  async function render() {
    const s = store.session, c = store.catalogue;
    if (!c || c.legacy) return clear(body, h('section.card', h('p.empty', 'Start Studio in library mode to compare source versions.')));
    const choices = c.workspaces.filter(w => w.id !== store.workspaceId && w.station === s.manifest.station && w.month === s.manifest.start.slice(0, 7));
    if (!choices.length) {
      return clear(body, h('section.card.emptyState', icon('layers', 'big'), h('h2', 'No other version of this station-month'),
        h('p', 'Import a different source file for the same station and month to compare it with the active review.')));
    }
    const source = h('select', { 'aria-label': 'Source version' }, choices.map(w => h('option', { value: w.id }, `${w.filename} · ${versionLabel(w.source_version)} · ${(w.content_sha256 || w.id).slice(0, 12)} · r${w.revision}`)));
    const results = h('div.versionResults');
    source.onchange = () => compare(source.value, results);
    clear(body, h('section.card', h('div.controls', h('label.field.inline', h('span', 'Compare with (transfer from)'), source),
      h('span.muted.small', `Target: active review r${s.revision}`)), results));
    compare(source.value, results);
  }

  async function compare(id, results) {
    const g = ++generation, s = store.session;
    clear(results, h('p.muted', 'Comparing immutable snapshots and scientific context…'));
    try {
      const fresh = await loadCatalogue();
      const w = fresh.workspaces.find(x => x.id === id);
      if (!w) throw new Error('Source version not accessible');
      const r = await api.get(`/api/versions?source=${encodeURIComponent(w.id)}&source_revision=${w.revision}&revision=${s.revision}`);
      if (g !== generation) return;
      const transfer = h('button.primary', { disabled: !r.eligible || !writable(), onclick: async () => {
        if (!await confirmAction({ title: 'Transfer compatible decisions', body: h('p', `Transfer ${fmt(r.eligible)} cells as one reversible journal action?`), confirm: 'Transfer' })) return;
        transfer.disabled = true;
        try {
          await api.post('/api/versions/transfer', { source: r.source_id, source_revision: r.source_revision, revision: r.target_revision, digest: r.digest, operator: operator() });
          await refreshSession(); await loadDay(store.day, { force: true });
          toast('Transfer saved · undo it from the action history', 'success');
        } catch (e) { toast(e.message, 'error'); transfer.disabled = false; }
      } }, icon('layers'), `Transfer ${fmt(r.eligible)} compatible cells`);
      const daySel = h('select', { 'aria-label': 'UTC day' }, r.days.map(d => h('option', { value: d.day, selected: d.day === (r.days.find(x => x.changed)?.day || store.day) }, `${d.day} · ${d.changed} changed`)));
      const varSel = h('select', { 'aria-label': 'Component' }, r.components.filter(c => c.source_present || c.target_present).map(c => h('option', { value: c.variable }, varLabel(c.variable))));
      const daily = h('div.analysisChart.small'), detail = h('div.analysisChart'), note = h('p.muted.small');
      clear(results,
        h('div.kpiRow', [['Changed minutes', fmt(r.changed_minutes)], ['Transferable cells', fmt(r.eligible)], ['To review again', fmt(r.manual_cells - r.eligible)],
          ['Scientific context', r.context_match ? 'Match' : 'Different / unavailable']].map(([t, v]) => h('div.kpi.card', h('div', h('strong', v), h('span', t))))),
        h('div.buttonRow', transfer, h('span.muted.small', 'Only effective accept / reject / suspect cells with identical minute context and no target decision transfer. Day approvals, anomaly reviews and notes are never copied.')),
        h('table.dataTable.compact', h('thead', h('tr', ['Component', 'Source present', 'Target present', 'Changed', 'Recovered', 'Lost', 'Manual cells', 'Eligible'].map(t => h('th', t)))),
          h('tbody', r.components.map(c => h('tr', h('td', varLabel(c.variable)), [c.source_present, c.target_present, c.changed, c.recovered, c.lost, c.manual_cells, c.eligible].map(x => h('td', fmt(x))))))),
        h('h3.sub', 'Changed minutes per day'), daily,
        h('div.controls', h('label.field.inline', h('span', 'Day'), daySel), h('label.field.inline', h('span', 'Component'), varSel)), detail, note);
      simpleChart(daily, [{ type: 'bar', x: r.days.map(d => d.day), y: r.days.map(d => d.changed), marker: { color: '#0f8a7e' } }], { height: 180, showlegend: false, margin: { l: 50, r: 10, t: 8, b: 36 } })
        .then(() => daily.on('plotly_click', e => { daySel.value = e.points[0].x.slice(0, 10); drill(); }));
      async function drill() {
        try {
          const z = await api.get(`/api/versions/day?source=${r.source_id}&source_revision=${r.source_revision}&revision=${r.target_revision}&day=${daySel.value}&variable=${varSel.value}`);
          const clock = Array.from({ length: 1440 }, (_, i) => i / 60);
          simpleChart(detail, [{ type: 'scatter', mode: 'lines', name: 'Source', x: clock, y: z.source, line: { color: '#64748b' } },
            { type: 'scatter', mode: 'lines', name: 'Target', x: clock, y: z.target, line: { color: '#0f8a7e' } },
            { type: 'scatter', mode: 'lines', name: 'Target − source', x: clock, y: z.delta, yaxis: 'y2', line: { color: '#e3841b' } }],
          { xaxis: { title: { text: 'UTC hour' }, range: [0, 24] }, yaxis: { title: { text: varLabel(z.variable) } }, yaxis2: { title: { text: 'Difference' }, overlaying: 'y', side: 'right' }, margin: { l: 58, r: 58, t: 24, b: 40 } });
          note.textContent = 'Differences are blank where either mean is missing. Neither review is changed.';
        } catch (e) { note.textContent = e.message; }
      }
      daySel.onchange = varSel.onchange = drill;
      drill();
    } catch (e) { if (g === generation) clear(results, h('p.errorText', e.message)); }
  }

  render();
  return { update: changed => { if (changed.has('workspaceId')) render(); }, unmount: () => { generation++; } };
}
