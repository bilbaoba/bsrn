// Finalize & Export — publication readiness and revision-pinned exports.
import { h, clear, icon, toast, promptText } from '../core/dom.js';
import { store, set } from '../core/store.js';
import * as api from '../core/api.js';
import { go, refreshSession, loadDay, operator, writable } from '../core/actions.js';
import { simpleChart } from '../components/timechart.js';
import { varLabel, pct, fmt, MEANING } from '../core/qc.js';

const MARK = { pass: 'check', block: 'x', warning: 'alert', na: 'info' };
const STATE = { pass: 'Passed', block: 'Blocked', warning: 'Warning', na: 'Not applicable' };

export function mount(root) {
  let check = null, overview = null, checking = false, draftOk = false, generation = 0;
  const left = h('section.card.checkCard'), middle = h('div.finalMiddle'), right = h('div.finalRight');
  root.append(h('div.finalGrid', left, middle, right));

  async function load() {
    const g = ++generation, rev = store.session.revision;
    checking = true; check = null; renderLeft(); renderRight();
    try {
      [overview, check] = await Promise.all([api.get('/api/monthly-overview?revision=' + rev), api.get('/api/final-check?revision=' + rev)]);
    } catch (e) { if (g === generation) toast(e.message, 'error'); }
    if (g !== generation) return;
    checking = false;
    renderLeft(); renderMiddle(); renderRight();
  }

  function renderLeft() {
    const head = h('div.cardHead', h('h2', icon('shield'), 'Final quality check'), h('span.spacer'),
      h('button.small', { disabled: checking, onclick: load }, icon('undo'), 'Re-run'));
    if (checking || !check) return clear(left, head, h('p.muted', 'Checking source integrity, review completion and retained data for r' + store.session.revision + '…'));
    const summary = check.blocked ? ['block', 'Blocked', 'Resolve the blocking checks listed below.']
      : check.archive_ready ? ['pass', 'Ready for publication', 'The cleaned archive can be exported for this revision.']
      : check.ready ? ['pass', 'Review complete', 'No original BSRN archive attached: reports and CSV only.']
      : ['warning', 'Scientific warnings', 'Acknowledge the warnings with a justification to publish.'];
    clear(left, head,
      h('p.muted.small', `Revision r${check.revision} · checks are pinned to this revision.`),
      h('div.readiness', { class: summary[0] }, icon(MARK[summary[0]], 'big'), h('div', h('strong', summary[1]), h('small', summary[2]))),
      h('ul.checkList', check.checks.map(c => h('li', { class: c.status },
        icon(MARK[c.status], 'mark'), h('div', h('strong', c.name), h('small', c.detail)), h('span.state', STATE[c.status])))),
      check.acknowledged ? h('p.ackDone', icon('check'), `Acknowledged by ${check.acknowledgement.operator}: ${check.acknowledgement.comment}`) : null,
      !check.blocked && check.warnings && !check.acknowledged && writable()
        ? h('button', { onclick: acknowledge }, icon('note'), `Acknowledge ${check.warnings} warning${check.warnings > 1 ? 's' : ''}…`) : null);
  }

  async function acknowledge() {
    const comment = await promptText({ title: 'Acknowledge scientific warnings', subtitle: `Recorded in the journal for r${check.revision}; any later action makes it stale.`,
      label: 'Scientific justification (required)', placeholder: 'Why the retained measurements or verification limits are acceptable…', confirm: 'Acknowledge & save' });
    if (!comment) return;
    try {
      await api.post('/api/final-ack', { expected_revision: check.revision, check_digest: check.check_digest, comment, operator: operator() });
      await refreshSession(); await loadDay(store.day, { force: true });
      toast('Acknowledgement saved', 'success');
    } catch (e) { toast(e.message, 'error'); }
  }

  function renderMiddle() {
    if (!overview) return clear(middle);
    const s = store.session;
    const open = s.queue.filter(e => e.priority !== 'missing' && e.status !== 'REVIEWED');
    const remaining = s.days.filter(d => !d.validated);
    const energy = h('div.miniChart');
    const card = h('section.card',
      h('div.cardHead', h('h2', icon('layers'), 'QC comparison'), h('span.muted', 'source → automatic QC → final review')),
      h('table.compTable', h('thead', h('tr', ['', 'Source', 'Automatic QC', 'Final', 'Rejected', 'Suspect', 'Overrides'].map(t => h('th', t)))),
        h('tbody', overview.components.map(c => h('tr', h('th', varLabel(c.variable)),
          [c.present, c.auto_retained, c.retained].map((n, i) => h('td', h('div.barCell', { class: ['src', 'auto', 'final'][i] }, h('i', h('b', { style: { width: pct(n, c.expected) } })), h('span', pct(n, c.expected))))),
          h('td', fmt(c.manual_rejected)), h('td', fmt(c.suspect)), h('td', fmt(c.manual_accepted)))))),
      overview.daily.some(d => d.raw_ghi_wh_m2 != null) ? [h('h3.sub', 'Daily observed GHI (Wh m⁻², partial sums, no gap filling)'), energy] : null);
    const work = h('section.card',
      h('div.cardHead', h('h2', icon('alert'), 'Remaining work'), h('span.muted', `${open.length} anomalies · ${remaining.length} days not validated`)),
      remaining.length ? h('ul.attentionList.compact', remaining.slice(0, 12).map(d => h('li', h('button', { onclick: () => { set({ mode: 'auto' }); go('daily', d.day); } },
        h('span.date', d.day.slice(5)), h('span.what', d.pending ? `${d.pending} anomalies to review` : 'Ready to validate'), icon('right')))))
        : h('p.empty', 'All days are validated.'));
    clear(middle, card, work);
    if (energy.isConnected) {
      const days = overview.daily.map(d => d.day);
      simpleChart(energy, [
        { type: 'bar', name: 'Source', x: days, y: overview.daily.map(d => d.raw_ghi_wh_m2), marker: { color: '#b9c5d1' } },
        { type: 'bar', name: 'Final', x: days, y: overview.daily.map(d => d.effective_ghi_wh_m2), marker: { color: MEANING.override } },
      ], { barmode: 'group', height: 190, margin: { l: 50, r: 10, t: 24, b: 30 }, yaxis: { title: { text: 'Wh m⁻²' } } });
    }
  }

  function renderRight() {
    const s = store.session, rev = s.revision;
    const w = store.catalogue?.workspaces.find(x => x.id === store.workspaceId);
    const complete = s.days.every(d => d.validated);
    const ready = check?.archive_ready;
    const dl = async (button, url) => {
      button.disabled = true;
      try { toast('Downloaded ' + await api.download(api.workspaceUrl(url)), 'success'); } catch (e) { toast(e.message, 'error'); } finally { button.disabled = false; }
    };
    const item = (ic, title, detail, url, { disabled = false, draft = false } = {}) => {
      const b = h('button.exportItem', { disabled: disabled || (draft && !draftOk), onclick: () => dl(b, url) },
        icon(ic, 'big'), h('span', h('strong', title), h('small', detail)), icon('download'));
      return b;
    };
    const name = w?.filename?.replace(/\.gz$/i, '') || 'archive.dat';
    const archives = w?.archive ? [
      ready ? item('library', 'Cleaned BSRN archive (.dat.gz)', `${name}.gz · final · r${rev}`, `/api/archive?format=gz&revision=${rev}`)
        : item('library', 'Cleaned BSRN archive — draft', `${name}.gz · not publication-ready · r${rev}`, `/api/archive?format=gz&revision=${rev}&draft=true`, { draft: true }),
      ready ? item('file', 'Cleaned BSRN archive (.dat)', `${name} · uncompressed`, `/api/archive?format=dat&revision=${rev}`)
        : item('file', 'Cleaned BSRN archive (.dat) — draft', `${name} · uncompressed`, `/api/archive?format=dat&revision=${rev}&draft=true`, { draft: true }),
      item('file', 'Original archive', `${w.filename} · unchanged source`, `/api/archive?format=original&revision=${rev}`),
    ] : [h('p.muted.small', 'No original BSRN archive attached to this workspace: archive export unavailable.')];
    const draftNeeded = !ready || !complete;
    clear(right,
      h('section.card',
        h('div.cardHead', h('h2', icon('upload'), 'Export & publication'), h('span.muted', `revision r${rev}`)),
        item('report', 'HTML quality report', 'Standalone, revision-pinned', `/api/report?format=html&revision=${rev}`),
        item('report', 'PDF quality report', 'Printable, revision-pinned', `/api/report?format=pdf&revision=${rev}`),
        ...archives,
        complete ? item('chart', 'Reviewed data (CSV)', 'Values, final states and manual decisions', `/api/export.csv?revision=${rev}`)
          : item('chart', 'Reviewed data (CSV) — draft', 'Not all days validated', `/api/export.csv?revision=${rev}&draft=true`, { draft: true }),
        item('history', 'Review journal (JSON)', 'Complete append-only history', '/api/history.json'),
        draftNeeded ? h('label.check.draftConfirm', h('input', { type: 'checkbox', checked: draftOk, onchange: e => { draftOk = e.target.checked; renderRight(); } }),
          'I understand that drafts are not publication-ready.') : null,
        h('p.muted.small', 'Rejected measurements are written with BSRN missing codes; metadata and unrelated logical records are preserved. No certification by BSRN is implied.')),
      batchCard());
  }

  function batchCard() {
    const all = store.catalogue?.workspaces || [];
    if (store.catalogue?.legacy || all.length < 2) return null;
    const selected = new Set([store.workspaceId]);
    const format = h('select', { 'aria-label': 'Report format' }, h('option', { value: 'html' }, 'HTML'), h('option', { value: 'pdf' }, 'PDF'));
    const button = h('button.primary', { onclick: async () => {
      button.disabled = true;
      try {
        await api.download('/api/batch/reports', { method: 'POST', body: { format: format.value, items: all.filter(w => selected.has(w.id)).map(w => ({ id: w.id, revision: w.revision })) } });
        toast('Batch reports ready', 'success');
      } catch (e) { toast(e.message, 'error'); } finally { button.disabled = !selected.size; }
    } }, icon('download'), 'Download reports (ZIP)');
    return h('section.card',
      h('div.cardHead', h('h2', icon('layers'), 'Batch reports'), h('span.muted', 'up to 24 files')),
      h('ul.batchList', all.map(w => h('li', h('label.check', h('input', { type: 'checkbox', checked: selected.has(w.id), onchange: e => {
        if (e.target.checked && selected.size >= 24) { e.target.checked = false; return toast('At most 24 reports', 'error'); }
        e.target.checked ? selected.add(w.id) : selected.delete(w.id); button.disabled = !selected.size;
      } }), h('span', h('strong', `${w.station} · ${w.month}`), h('small', ` r${w.revision} · ${pct(w.validated, w.days, 0)} validated`)))))),
      h('div.buttonRow', format, button));
  }

  load();
  return { update: changed => { if (changed.has('session') && store.session && check && check.revision !== store.session.revision) load(); } };
}
