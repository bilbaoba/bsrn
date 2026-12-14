// Selection Inspector — the operational panel of Daily QC. Its content and its
// actions depend on the active mode; it never duplicates month-level dashboards.
import { h, clear, icon, promptText, confirmAction, toast } from '../core/dom.js';
import { store, set } from '../core/store.js';
import { commit, writable } from '../core/actions.js';
import { context } from './dailychart.js';
import { varLabel, testLabel, testInfo, familyOf, reasonLabel, REASONS, time, minutes, duration, indicesIn, cellLayers,
  STATUS_TEXT, eventTitle, fmt, plusMinute, selectionIndices } from '../core/qc.js';

const reasonSelect = (value, onchange, required) => h('select', { 'aria-label': 'Reason', onchange: e => onchange(e.target.value), class: required && !value ? 'needsValue' : '' },
  h('option', { value: '' }, 'Choose a reason…'), REASONS().map(r => h('option', { value: r, selected: r === value }, reasonLabel(r))));

export function renderInspector(el, nav) {
  if (!store.dayData || !store.session) return clear(el);
  const ctx = context();
  clear(el, store.mode === 'auto' ? automatic(ctx, nav) : manual(ctx));
}

/* ---------------- Automatic QC ---------------- */

function scopeOf(ev) {
  // Selection restricted to the anomaly, otherwise the whole anomaly.
  const sel = store.selection;
  if (sel && Date.parse(sel.start) < Date.parse(ev.end) && Date.parse(sel.end) > Date.parse(ev.start)) {
    const start = Date.parse(sel.start) > Date.parse(ev.start) ? sel.start : ev.start;
    const end = Date.parse(sel.end) < Date.parse(ev.end) ? sel.end : ev.end;
    return { start, end, partial: start !== ev.start || end !== ev.end };
  }
  return { start: ev.start, end: ev.end, partial: false };
}

function automatic(ctx, nav) {
  const s = store.session, data = store.dayData, ev = ctx.ev;
  const dayEvents = s.queue.filter(e => e.day === store.day && e.priority !== 'missing');
  const open = dayEvents.filter(e => e.status !== 'REVIEWED');
  const day = s.days.find(x => x.day === store.day);
  if (!ev) {
    return h('div.inspector.empty',
      h('section', h('h3', icon('info'), 'Automatic QC'),
        h('p', open.length ? `${open.length} of ${dayEvents.length} anomalies of ${store.day} remain to review.` : dayEvents.length ? 'Every anomaly of this day has been reviewed.' : 'No automatic anomaly on this day.'),
        h('p.muted', 'Automatic results stand by default. Select an anomaly in the queue, press N, or click a flagged interval on the chart.')),
      h('section.actionsCol',
        open.length ? h('button.primary', { onclick: () => nav.next() }, 'Review first anomaly', icon('right')) : null,
        open.length > 1 && writable() ? h('button', { onclick: () => reviewAll(open) }, icon('check'), `Mark all ${open.length} reviewed…`) : null,
        !open.length && day && !day.validated && writable()
          ? h('button.primary', { disabled: store.busy, title: 'Validate this day (V)', onclick: () => commit('VALIDATE_DAY', { day: store.day }) }, icon('check'), 'Validate day') : null,
        !open.length ? h('button', { onclick: () => nav.next({ pendingOnly: true }) }, 'Next anomaly to review', icon('right')) : null));
  }
  if (ev.priority === 'missing') return missingEvent(ev, nav);
  const scope = scopeOf(ev);
  const idx = indicesIn(data, scope.start, scope.end);
  const position = dayEvents.findIndex(e => e.id === ev.id);

  // Column 1 — the anomaly.
  const head = h('section.anomaly',
    h('h3', icon('alert', ev.priority), eventTitle(ev)),
    h('p.mono', `${time(ev.start)} – ${time(ev.end)} UTC · ${duration(ev.minutes)}`),
    h('div.chips', h('span.chip', { class: ev.priority === 'critical' ? 'red' : 'amber' }, ev.priority === 'critical' ? 'High priority' : 'Warning'),
      h('span.chip', { class: ev.status === 'REVIEWED' ? 'green' : 'grey' }, STATUS_TEXT[ev.status])),
    h('div.chips', ev.variables.map(v => h('span.chip.var', varLabel(v)))),
    h('div.stepper', h('button.iconButton', { title: 'Previous anomaly (P)', 'aria-label': 'Previous anomaly', onclick: () => nav.prev() }, icon('left')),
      h('span', `${position + 1} / ${dayEvents.length} today`),
      h('button.iconButton', { title: 'Next anomaly (N)', 'aria-label': 'Next anomaly', onclick: () => nav.next() }, icon('right'))));

  // Column 2 — the tests and why they fired.
  const tests = h('section.tests', h('h3', icon('flag'), 'Tests in this anomaly'),
    h('div.testList', ev.flags.map(f => {
      const failed = idx.filter(i => data.qc_flags[f]?.[i] === 1).length;
      const active = store.testFocus === f;
      return h('button.testRow', { class: active ? 'active' : '', 'aria-pressed': String(active),
        onclick: () => set({ testFocus: active ? null : f }), title: testInfo(f).condition },
        h('span.testName', h('strong', testLabel(f)), h('small', familyOf(f))),
        h('span.testCount', `${failed} min`),
        h('small.condition', testInfo(f).condition));
    })),
    ctx.tests.length && !s.diagnostics ? h('p.muted.small', 'Test quantities and limits are shown only for workspaces flagged by the installed upstream version.') : null);

  // Column 3 — the three layers per target variable within the scope.
  const targets = ctx.targets.length ? ctx.targets : ev.variables;
  const chosen = targets.filter(v => store.variables.includes(v));
  const rows = targets.map(v => {
    let flagged = 0, overridden = 0, confirmed = 0, excluded = 0, kept = 0, missing = 0;
    for (const i of idx) {
      const c = cellLayers(data, v, i);
      if (c.kind === 'missing') { missing++; continue; }
      const byTests = ctx.tests.some(f => testInfo(f).targets.includes(v) && data.qc_flags[f]?.[i] === 1);
      if (byTests) flagged++;
      if (byTests && c.kind === 'override') overridden++;
      if (byTests && c.kind === 'confirm') confirmed++;
      if (byTests) (c.final === 'INVALID' ? excluded++ : kept++);
    }
    return { v, flagged, overridden, confirmed, excluded, kept, missing };
  });
  const layers = h('section.layers', h('h3', icon('layers'), 'Result per variable'),
    h('table.layerTable', h('thead', h('tr', h('th', ''), h('th', 'Automatic'), h('th', 'Operator'), h('th', 'Final'))),
      h('tbody', rows.map(r => h('tr',
        h('th', h('label.check', h('input', { type: 'checkbox', checked: chosen.includes(r.v), onchange: e => set({ variables: e.target.checked ? [...new Set([...store.variables, r.v])] : store.variables.filter(x => x !== r.v) }) }), varLabel(r.v))),
        h('td', r.flagged ? h('span.tag.auto', `${r.flagged} flagged`) : h('span.muted', 'passed'), r.missing ? h('span.tag.missing', `${r.missing} missing`) : null),
        h('td', r.overridden ? h('span.tag.override', `${r.overridden} overridden`) : null, r.confirmed ? h('span.tag.confirm', `${r.confirmed} confirmed`) : null,
          !r.overridden && !r.confirmed ? h('span.muted', '—') : null),
        h('td', r.excluded ? h('span.tag.excluded', `${r.excluded} excluded`) : null, r.kept ? h('span.tag.kept', `${r.kept} kept`) : null,
          !r.excluded && !r.kept ? h('span.muted', '—') : null))))),
    h('p.muted.small', scope.partial ? `Within selection ${time(scope.start)}–${time(scope.end)} UTC.` : 'Whole anomaly. Drag on the chart (select tool) to restrict the scope.'));

  // Column 4 — decisions. Accepting the automatic result needs no action.
  const canOverride = rows.some(r => chosen.includes(r.v) && r.flagged > r.overridden);
  const canRestore = rows.some(r => chosen.includes(r.v) && (r.overridden || r.confirmed));
  const draft = store.draft;
  const ro = !writable() || store.busy;
  const decide = h('section.actionsCol',
    h('h3', icon('check'), 'Decision'),
    h('p.muted.small', 'The automatic result is accepted by default. Override only cells you judge valid.'),
    reasonSelect(draft.reason, reason => set({ draft: { ...store.draft, reason } }), canOverride),
    h('div.buttonRow',
      h('button.override', { disabled: ro || !canOverride || !chosen.length, title: 'Keep the selected flagged cells (O)', onclick: () => override(ev, scope, chosen) }, icon('check'), 'Override'),
      h('button', { disabled: ro || !canRestore, title: 'Restore the automatic result (R)', onclick: () => restore(ev, scope, chosen) }, icon('undo'), 'Restore')),
    h('hr'),
    ev.status === 'REVIEWED'
      ? h('button', { disabled: ro, onclick: () => commit('REOPEN_EVENT', { event_id: ev.id }) }, icon('undo'), 'Reopen anomaly')
      : h('button.primary', { disabled: ro, title: 'Mark reviewed and go to the next anomaly (Enter)', onclick: () => markReviewed(ev, nav) }, icon('check'), 'Mark reviewed & next'),
    h('div.buttonRow.small',
      h('button.small', { disabled: ro || ['INVESTIGATING', 'REVIEWED'].includes(ev.status), onclick: () => commit('INVESTIGATE_EVENT', { event_id: ev.id }) }, 'Investigate'),
      h('button.small', { disabled: ro || ['DEFERRED', 'REVIEWED'].includes(ev.status), onclick: () => commit('DEFER', { event_id: ev.id }) }, 'Defer'),
      open.length > 1 ? h('button.small', { disabled: ro, onclick: () => reviewAll(open) }, `All ${open.length}…`) : null));
  return h('div.inspector', head, tests, layers, decide);
}

function missingEvent(ev, nav) {
  const ro = !writable() || store.busy;
  return h('div.inspector',
    h('section.anomaly', h('h3', icon('info', 'missing'), eventTitle(ev)), h('p.mono', `${time(ev.start)} – ${time(ev.end)} UTC · ${duration(ev.minutes)}`),
      h('div.chips', h('span.chip.blue', 'Informational'), h('span.chip.grey', STATUS_TEXT[ev.status]))),
    h('section.wide', h('h3', 'Source gap'), h('p', 'The original file contains missing values here. They are not QC rejections, cannot be restored or overridden, and do not block day validation.')),
    h('section.actionsCol',
      ev.status === 'REVIEWED' ? h('button', { disabled: ro, onclick: () => commit('REOPEN_EVENT', { event_id: ev.id }) }, 'Reopen')
        : h('button.primary', { disabled: ro, onclick: () => markReviewed(ev, nav) }, icon('check'), 'Mark seen & next'),
      h('button', { onclick: () => nav.next() }, 'Next anomaly', icon('right'))));
}

async function override(ev, scope, variables) {
  if (!store.draft.reason) return toast('Choose a reason for the override.', 'error');
  return commit('ACCEPT', { review_origin: 'automatic', event_id: ev.id, automatic_test: store.testFocus || undefined,
    selection: { start: scope.start, end: scope.end, variables }, reason: store.draft.reason, comment: store.draft.comment || '' });
}

function restore(ev, scope, variables) {
  return commit('RESET', { review_origin: 'automatic', event_id: ev.id, automatic_test: store.testFocus || undefined,
    selection: { start: scope.start, end: scope.end, variables }, reason: '', comment: '' });
}

async function markReviewed(ev, nav) {
  const saved = await commit('REVIEW_EVENT', { event_id: ev.id }, { quiet: true });
  if (saved) nav.next({ after: ev, pendingOnly: true, sameDay: true });
}

async function reviewAll(events) {
  const note = await promptText({ title: `Mark ${events.length} anomalies reviewed`, subtitle: `${store.day} · measurements are not changed; automatic results stand.`,
    label: 'Scientific review note (required)', confirm: 'Mark reviewed' });
  if (note) await commit('REVIEW_EVENTS', { event_ids: events.map(e => e.id), comment: note });
}

/* ---------------- Manual QC ---------------- */

const FLAGS = [['REJECT', 'Reject', 'reject'], ['SUSPECT', 'Suspect', 'suspect'], ['ANNOTATE', 'Note', 'note']];

function manual(ctx) {
  const s = store.session, data = store.dayData, sel = store.selection, draft = store.draft;
  const editing = data.ledger.find(x => x.revision === store.ledgerRev) || null;
  const ro = !writable() || store.busy;
  const idx = selectionIndices(data, sel);
  const vars = s.variables.filter(v => store.variables.includes(v)); // canonical order

  const startInput = h('input', { type: 'time', step: 60, value: sel ? time(sel.start) : '', 'aria-label': 'Start (UTC)' });
  const endInput = h('input', { type: 'time', step: 60, value: sel ? time(sel.end) : '', 'aria-label': 'End, exclusive (UTC)' });
  const applyInterval = () => {
    if (!startInput.value || !endInput.value) return;
    const start = `${store.day}T${startInput.value}:00Z`;
    const end = endInput.value === '00:00' || endInput.value === '24:00' ? plusMinute(`${store.day}T23:59:00Z`) : `${store.day}T${endInput.value}:00Z`;
    if (Date.parse(end) > Date.parse(start)) set({ selection: { start, end } });
  };
  startInput.onchange = endInput.onchange = applyInterval;
  const interval = h('section.interval',
    h('h3', icon(sel?.points ? 'target' : 'select'), editing ? `Editing r${editing.revision}` : sel?.points ? 'Exact points (UTC)' : 'Interval (UTC)'),
    h('div.timeRow', startInput, h('span', '→'), endInput),
    h('p.mono', sel ? `${sel.points ? `${idx.length} minute${idx.length === 1 ? "" : "s"} picked` : duration(minutes(sel.start, sel.end))} · ${idx.length * vars.length} cells` : 'Drag on the chart to select an interval.'),
    h('div.buttonRow.small',
      h('button.small', { onclick: () => set({ selection: { start: `${store.day}T00:00:00Z`, end: plusMinute(`${store.day}T23:59:00Z`) } }) }, 'Whole day'),
      h('button.small', { disabled: !sel && !editing, onclick: () => set({ selection: null, ledgerRev: null }) }, 'Clear')));

  const varCol = h('section.vars', h('h3', icon('layers'), 'Variables'),
    h('div.varChips', s.variables.map(v => {
      const on = vars.includes(v);
      let autoN = 0, missN = 0;
      for (const i of idx) { const k = cellLayers(data, v, i).kind; if (k === 'missing') missN++; else if (data.states[v][i] === 'INVALID' && !data.manual[v][i]) autoN++; }
      return h('button.varChip', { class: on ? 'on' : '', 'aria-pressed': String(on), title: idx.length ? `${autoN} excluded by automatic QC · ${missN} missing` : '',
        onclick: () => set({ variables: on ? store.variables.filter(x => x !== v) : [...store.variables, v] }) },
        varLabel(v), idx.length && (autoN || missN) ? h('small', [autoN ? `${autoN}⚑` : '', missN ? ` ${missN}∅` : ''].join('')) : null);
    })));

  const flagCol = h('section.flagForm', h('h3', icon('flag'), 'Flag'),
    h('div.segmented', FLAGS.map(([a, label, cls]) => h('button', { class: (draft.action === a ? 'active ' : '') + cls, 'aria-pressed': String(draft.action === a),
      onclick: () => set({ draft: { ...store.draft, action: a } }) }, label))),
    draft.action !== 'ANNOTATE' ? reasonSelect(draft.reason, reason => set({ draft: { ...store.draft, reason } }), true) : null,
    h('textarea', { rows: 2, maxlength: 4000, placeholder: draft.action === 'ANNOTATE' ? 'Note (required)…' : 'Justification (optional)…', value: draft.comment,
      // Typing must not re-render the inspector (focus); only the primary button reacts.
      oninput: e => { store.draft = { ...store.draft, comment: e.target.value }; primary.disabled = !enabled(); } }));

  // Client-side preview; the server decides eligibility.
  let eligible = 0, blocked = 0;
  for (const v of vars) for (const i of idx) {
    const st = data.states[v][i], m = data.manual[v][i];
    if (st === 'MISSING') continue;
    if (draft.action === 'REJECT' && m !== 'REJECT') eligible++;
    if (draft.action === 'SUSPECT') { if (st === 'INVALID' && (!editing || m !== 'REJECT')) blocked++; else if (m !== 'SUSPECT') eligible++; }
  }
  const ready = () => !!(sel && vars.length && (store.draft.action === 'ANNOTATE' ? store.draft.comment.trim() : store.draft.reason));
  const enabled = () => !ro && ready() && (editing || store.draft.action === 'ANNOTATE' || eligible > 0);
  const payload = () => ({ review_origin: 'manual', selection: sel.points ? { points: sel.points, variables: vars } : { start: sel.start, end: sel.end, variables: vars },
    reason: store.draft.action === 'ANNOTATE' ? '' : store.draft.reason, comment: store.draft.comment.trim() });
  const primary = editing
    ? h('button.primary', { onclick: async () => { if (await commit(store.draft.action, { ...payload(), replaces: editing.revision })) set({ ledgerRev: null }); } }, icon('check'), 'Save changes')
    : h('button.primary', { title: 'Apply (Enter)', onclick: () => commit(store.draft.action, payload()) }, icon('flag'), FLAGS.find(f => f[0] === draft.action)[1]);
  primary.disabled = !enabled();
  const apply = h('section.actionsCol',
    h('h3', icon('check'), editing ? 'Update flag' : 'Apply'),
    h('p.small', !sel ? 'Select an interval first.' : draft.action === 'ANNOTATE' ? 'Adds a note; data are unchanged.'
      : `${fmt(eligible)} cells will be flagged ${draft.action === 'REJECT' ? 'rejected' : 'suspect'}.` + (blocked ? ` ${blocked} cells already excluded cannot be marked suspect.` : '')),
    primary,
    editing
      ? h('div.buttonRow.small',
          h('button.small.dangerGhost', { disabled: ro, onclick: () => deleteFlag(editing) }, icon('trash'), 'Delete flag'),
          h('button.small', { onclick: () => set({ ledgerRev: null }) }, 'Cancel'))
      : null);
  return h('div.inspector', interval, varCol, flagCol, apply);
}

/** Delete a manual flag. An edited flag is undone version by version (newest
 *  first), otherwise undoing the edit would bring the previous version back. */
async function deleteFlag(entry) {
  const byRev = new Map(store.session.history.map(e => [e.revision, e]));
  const chain = [entry.revision];
  for (let r = byRev.get(entry.revision)?.replaces; r; r = byRev.get(r)?.replaces) chain.push(r);
  if (chain.length > 1 && !await confirmAction({ title: 'Delete edited flag', kind: 'danger', confirm: 'Delete flag',
    subtitle: `This flag has ${chain.length} journaled versions (r${chain.join(', r')}). Each is undone, newest first; the journal keeps them all.` })) return;
  for (const target of chain) if (!await commit('UNDO', { target }, { quiet: true })) return;
  set({ ledgerRev: null, selection: null });
  toast(`Manual flag r${entry.revision} deleted · r${store.session.revision}`, 'success');
}

/** The exact selection of a journal entry: its points when it was a point selection. */
export function ledgerSelection(entry) {
  return entry.selection?.points ? { points: entry.selection.points, start: entry.start, end: entry.end } : { start: entry.start, end: entry.end };
}

/** Load a manual flag into the form for editing. */
export function editLedger(entry) {
  set({
    ledgerRev: entry.revision, selection: ledgerSelection(entry), variables: entry.variables,
    draft: { action: entry.action === 'ACCEPT' ? 'REJECT' : entry.action, reason: entry.reason || '', comment: entry.comment || '' },
  });
}
