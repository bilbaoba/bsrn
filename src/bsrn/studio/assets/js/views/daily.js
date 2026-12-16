// Daily Quality Control — the operator's workspace. Two modes share one day,
// one time axis, one zoom and one selection: Automatic QC (review by exception)
// and Manual QC (flags from human expertise).
import { h, clear, icon, toast } from '../core/dom.js';
import { store, set, prefs } from '../core/store.js';
import { commit, go, openEvent, stepDay, undo, redo, undoTarget, redoTarget, undoRevision, redoRevision, writable } from '../core/actions.js';
import { TimeChart } from '../components/timechart.js';
import { calendar } from '../components/calendar.js';
import { buildSpec, navigatorSpec, context } from './dailychart.js';
import { renderInspector, editLedger, ledgerSelection } from './inspector.js';
import { varLabel, eventTitle, time, duration, STATUS_TEXT, isoMinute, plusMinute, reasonLabel, SHORTWAVE, fmt, minutes, eventRange, span } from '../core/qc.js';

const OPTIONAL = ['lwd', 'swu', 'lwu', 'net', 'temp', 'rh', 'pressure'];
const ACTION_TEXT = { REJECT: 'Reject', SUSPECT: 'Suspect', ANNOTATE: 'Note', ACCEPT: 'Override', TRANSFER: 'Transfer' };

export function mount(root) {
  const ui = {
    tool: store.mode === 'manual' ? 'select' : 'zoom',
    queueFilter: prefs.get('queueFilter', 'open'),   // open | all
    queueScope: prefs.get('queueScope', 'day'),      // day | month
    side: prefs.get('dailySide', true),
    inspector: prefs.get('dailyInspector', true),
    history: false,
  };
  if (!store.extras.length) store.extras = prefs.get('extras', []);

  const side = h('aside.daySide');
  const toolbar = h('div.dayToolbar');
  const chartEl = h('div.chart', { 'aria-label': 'Daily time series, flags and test diagnostics' });
  const navEl = h('div.navigator', { 'aria-label': '24-hour navigator' });
  const inspectorBody = h('div.inspectorBody');
  const inspectorHead = h('button.panelHead', { 'aria-expanded': String(ui.inspector), onclick: () => { ui.inspector = !ui.inspector; prefs.set('dailyInspector', ui.inspector); layout(); } });
  const inspectorCard = h('section.card.inspectorCard', inspectorHead, inspectorBody);
  // Splitter: drag to share the height between the charts and the inspector (remembered).
  const setInspectorHeight = px => inspectorBody.style.setProperty('max-height', px ? `${Math.round(px)}px` : '');
  setInspectorHeight(prefs.get('inspectorHeight', 0));
  const splitter = h('div.splitter', { role: 'separator', 'aria-orientation': 'horizontal', title: 'Drag to resize the inspector · double-click to reset',
    ondblclick: () => { prefs.set('inspectorHeight', 0); setInspectorHeight(0); },
    onpointerdown: e => {
      if (!ui.inspector) return;
      e.preventDefault(); splitter.setPointerCapture(e.pointerId);
      const y0 = e.clientY, h0 = inspectorBody.getBoundingClientRect().height;
      const move = ev => setInspectorHeight(Math.max(90, Math.min(window.innerHeight * .65, h0 - (ev.clientY - y0))));
      const up = () => { splitter.removeEventListener('pointermove', move); prefs.set('inspectorHeight', inspectorBody.getBoundingClientRect().height); };
      splitter.addEventListener('pointermove', move);
      splitter.addEventListener('pointerup', up, { once: true });
    } });
  const historyEl = h('section.card.historyCard');
  const main = h('div.dayMain', toolbar, h('section.card.chartCard', chartEl, h('div.navRow', h('span.navLabel', icon('history'), 'Day'), navEl)), splitter, inspectorCard);
  const shell = h('div.daily', side, main);
  root.append(shell, historyEl);

  const nav = { next: (o = {}) => step(1, o), prev: (o = {}) => step(-1, o) };

  const chart = new TimeChart(chartEl, {
    onRange: range => set({ range }),
    onDoubleClick: () => set({ range: null }),
    onSelect: ({ start, end, points }) => {
      if (store.mode === 'manual' && ui.tool === 'points') return pickPoints(points);
      const sel = samplesIn(start, end);
      if (!sel) return;
      const patch = { selection: sel };
      if (store.mode === 'auto') {
        const ev = eventAt(sel.start, sel.end);
        if (ev && ev.id !== store.eventId) Object.assign(patch, focusPatch(ev, false));
      } else if (!store.variables.length) patch.variables = SHORTWAVE.filter(v => store.session.variables.includes(v));
      set(patch);
    },
    onClick: ({ time: t, trace }) => {
      const minute = isoMinute(Date.parse(t)) /* samples and flag cells are centred on their minute */;
      if (store.mode === 'auto') {
        const ev = eventAt(minute, plusMinute(minute));
        if (ev) set(focusPatch(ev, false));
      } else if (ui.tool === 'points' && trace?.meta) {
        pickPoints([{ time: minute, variable: trace.meta }]);
      } else if (ui.tool === 'select') {
        set({ selection: { start: minute, end: plusMinute(minute) }, ledgerRev: null });
      }
    },
  });
  const navigator = new TimeChart(navEl, {
    onSelect: ({ start, end }) => { const s = clampToDay(start, end); if (s) set({ range: [s.start, s.end] }); },
    onClick: ({ time: t }) => centerOn(Date.parse(t), 60),
    onDoubleClick: () => set({ range: null }),
  });

  /* ---------- helpers ---------- */
  /** Exact-points selection (manual mode): the measured samples picked in a box, with their variables. */
  function pickPoints(points) {
    const t0 = Date.parse(store.day + 'T00:00:00Z');
    const picked = (points || []).filter(p => { const x = Date.parse(p.time); return x >= t0 && x < t0 + 86400000; });
    if (!picked.length) return toast('No measured sample in the box. Draw it around the points to flag.', 'info');
    const minutes = [...new Set(picked.map(p => isoMinute(Date.parse(p.time))))].sort();
    const vars = store.session.variables.filter(v => picked.some(p => p.variable === v));
    set({ selection: { points: minutes, start: minutes[0], end: plusMinute(minutes.at(-1)) }, variables: vars, ledgerRev: null });
  }
  /** Minutes whose sample lies inside a drawn box; the nearest one when the box holds none. */
  function samplesIn(start, end) {
    const t0 = Date.parse(store.day + 'T00:00:00Z'), a = Date.parse(start), b = Date.parse(end);
    let first = Math.ceil(a / 60000) * 60000, last = Math.floor(b / 60000) * 60000;
    if (last < first) first = last = Math.round((a + b) / 120000) * 60000;
    first = Math.max(t0, first); last = Math.min(t0 + 86340000, last);
    return last >= first ? { start: isoMinute(first), end: plusMinute(isoMinute(last)) } : null;
  }
  /** Zoom window: whole minutes around a drawn box. */
  function clampToDay(start, end) {
    const t0 = Date.parse(store.day + 'T00:00:00Z'), t1 = t0 + 86400000;
    const a = Math.max(t0, Math.floor(Date.parse(start) / 60000) * 60000);
    const b = Math.min(t1, Math.ceil(Date.parse(end) / 60000) * 60000);
    return b > a ? { start: isoMinute(a), end: isoMinute(b) } : null;
  }
  function eventAt(start, end) {
    const a = Date.parse(start), b = Date.parse(end);
    const hits = store.session.queue.filter(e => e.day === store.day && Date.parse(e.start) < b && Date.parse(e.end) > a);
    return hits.find(e => e.priority !== 'missing') || hits[0];
  }
  function focusPatch(ev, zoom = true) {
    const patch = { eventId: ev.id, testFocus: null, variables: ev.variables, ledgerRev: null };
    if (zoom) Object.assign(patch, { range: eventRange(ev), selection: null });
    return patch;
  }
  function focus(ev) {
    if (ev.day !== store.day) return openEvent(ev);
    set(focusPatch(ev));
  }
  function centerOn(ms, minutesSpan) {
    const t0 = Date.parse(store.day + 'T00:00:00Z'), span = minutesSpan * 60000;
    const a = Math.max(t0, Math.min(t0 + 86400000 - span, ms - span / 2));
    set({ range: [isoMinute(a), isoMinute(a + span)] });
  }
  function zoom(minutesSpan) {
    if (!minutesSpan) return set({ range: null });
    const ref = store.selection || (context().ev) || (store.range && { start: store.range[0], end: store.range[1] });
    const mid = ref ? (Date.parse(ref.start) + Date.parse(ref.end)) / 2 : Date.parse(store.day + 'T12:00:00Z');
    centerOn(mid, minutesSpan);
  }
  function orderedQueue() {
    return store.session.queue.filter(e => e.priority !== 'missing' || ui.queueFilter === 'all')
      .sort((a, b) => a.start.localeCompare(b.start));
  }
  /** Move between anomalies. pendingOnly skips reviewed ones; sameDay keeps the
   *  operator on the current day so it can be validated once nothing is left. */
  function step(direction, { after = null, pendingOnly = false, sameDay = false } = {}) {
    const current = after || context().ev;
    const all = orderedQueue();
    let target;
    if (pendingOnly) {
      const pivot = current ? current.start : store.day + 'T00:00:00Z';
      const pending = all.filter(e => e.status !== 'REVIEWED' && e.priority !== 'missing' && e.id !== current?.id && (!sameDay || e.day === store.day));
      target = direction > 0 ? pending.find(e => e.start > pivot) || (sameDay ? pending[0] : null)
        : [...pending].reverse().find(e => e.start < pivot) || (sameDay ? pending.at(-1) : null);
    } else {
      const today = all.filter(e => e.day === store.day);
      const i = current ? today.findIndex(e => e.id === current.id) : -1;
      target = today[i + direction] || (direction > 0 ? all.find(e => e.day > store.day && e.status !== 'REVIEWED') : [...all].reverse().find(e => e.day < store.day && e.status !== 'REVIEWED'));
    }
    if (target) return focus(target);
    if (sameDay) {
      set({ eventId: null, testFocus: null, range: null, selection: null });
      toast(`All anomalies of ${store.day} reviewed. Validate the day (V) or continue.`, 'success');
    } else {
      set({ eventId: null, testFocus: null });
      toast(pendingOnly ? 'No anomaly left to review this month.' : 'No further anomaly.', 'info');
    }
  }
  function setMode(mode) {
    if (mode === store.mode) return;
    ui.tool = mode === 'manual' ? 'select' : 'zoom';
    const patch = { mode, ledgerRev: null };
    if (mode === 'manual' && !store.variables.length) patch.variables = SHORTWAVE.filter(v => store.session.variables.includes(v));
    set(patch); // day, selection and zoom are preserved
  }

  /* ---------- rendering ---------- */
  function renderToolbar() {
    const s = store.session, d = s.days.find(x => x.day === store.day);
    if (!d) return clear(toolbar);
    const open = s.queue.filter(e => e.day === store.day && e.priority !== 'missing' && e.status !== 'REVIEWED').length;
    const ro = !writable() || store.busy;
    const seg = (items, value, onpick, label) => h('div.segmented', { role: 'group', 'aria-label': label },
      items.map(([v, text, ic, title]) => h('button', { class: v === value ? 'active' : '', 'aria-pressed': String(v === value), title, onclick: () => onpick(v) }, ic ? icon(ic) : null, text)));
    const extras = h('details.menu', h('summary', { title: 'Series and plotted layer' }, icon('layers'), h('span.more', 'Series')),
      h('div.menuBody', h('p.muted.small', 'Additional panels (shortwave is always shown):'),
        OPTIONAL.filter(v => s.variables.includes(v)).map(v => h('label.check', h('input', { type: 'checkbox', checked: store.extras.includes(v),
          onchange: e => { const extras = e.target.checked ? [...store.extras, v] : store.extras.filter(x => x !== v); prefs.set('extras', extras); set({ extras }); } }), varLabel(v))),
        h('label.field', h('span', 'Plotted layer'), h('select', { onchange: e => set({ layer: e.target.value }) },
          [['raw', 'Raw measurements'], ['auto', 'After automatic QC'], ['final', 'Final (reviewed)'], ['compare', 'Raw vs final']].map(([v, t]) => h('option', { value: v, selected: store.layer === v }, t))))));
    clear(toolbar,
      h('button.iconButton', { title: ui.side ? 'Hide side panel' : 'Show side panel', 'aria-label': 'Toggle side panel', onclick: () => { ui.side = !ui.side; prefs.set('dailySide', ui.side); layout(); } }, icon('menu')),
      h('div.dayPicker',
        h('button.iconButton', { title: 'Previous day (←)', 'aria-label': 'Previous day', onclick: () => stepDay(-1) }, icon('left')),
        h('input', { type: 'date', value: store.day, min: s.days[0].day, max: s.days.at(-1).day, 'aria-label': 'UTC day', onchange: e => e.target.value && go('daily', e.target.value) }),
        h('button.iconButton', { title: 'Next day (→)', 'aria-label': 'Next day', onclick: () => stepDay(1) }, icon('right'))),
      d.validated
        ? h('span.dayState.validated', icon('check'), 'Validated', h('button.linkButton', { disabled: ro, onclick: () => commit('REOPEN_DAY', { day: store.day }) }, 'Reopen'))
        : h('button.validate', { disabled: ro || open > 0, title: open ? `${open} anomalies still to review` : 'Validate this day (V)', onclick: () => commit('VALIDATE_DAY', { day: store.day }) },
          icon('check'), 'Validate day', open ? h('span.more', ` · ${open} to review`) : null),
      h('span.spacer'),
      seg([['auto', 'Automatic QC', 'flag', 'Review automatic results (M)'], ['manual', 'Manual QC', 'note', 'Declare manual flags (M)']], store.mode, setMode, 'QC mode'),
      h('span.spacer'),
      seg([['zoom', '', 'zoom', 'Zoom tool (Z)'], ['select', '', 'select', 'Select an interval (B)'],
        ...(store.mode === 'manual' ? [['points', '', 'target', 'Select exact points in a box (X)']] : [])], ui.tool, t => { ui.tool = t; renderChart(); renderToolbar(); }, 'Chart tool'),
      seg([[60, '1 h'], [180, '3 h'], [360, '6 h'], [0, 'Day']], store.range ? minutes(...store.range) : 0, zoom, 'Zoom'),
      extras,
      h('button.iconButton', { title: 'Undo last action (Ctrl+Z)', 'aria-label': 'Undo', disabled: ro || !undoTarget(), onclick: undo }, icon('undo')),
      h('button.iconButton', { title: 'Redo (Ctrl+Shift+Z)', 'aria-label': 'Redo', disabled: ro || !redoTarget(), onclick: redo }, icon('redo')));
  }

  function renderSide() {
    const s = store.session;
    const cal = h('section.card.sideCal', calendar(s, { current: store.day, onPick: d => go('daily', d) }));
    clear(side, cal, store.mode === 'auto' ? queueCard() : ledgerCard());
  }

  function queueCard() {
    const s = store.session;
    const items = s.queue.filter(e => (ui.queueScope === 'month' || e.day === store.day)
      && (ui.queueFilter === 'all' || (e.status !== 'REVIEWED' && e.priority !== 'missing'))).sort((a, b) => a.start.localeCompare(b.start));
    const pick = (key, value) => { ui[key] = value; prefs.set(key, value); renderSide(); };
    return h('section.card.queueCard',
      h('div.cardHead', h('h2', icon('alert'), 'Anomaly queue', h('span.count', `(${items.length})`)),
        h('span.spacer'),
        h('select.compact', { 'aria-label': 'Queue filter', onchange: e => pick('queueFilter', e.target.value) },
          h('option', { value: 'open', selected: ui.queueFilter === 'open' }, 'To review'), h('option', { value: 'all', selected: ui.queueFilter === 'all' }, 'All incl. gaps')),
        h('select.compact', { 'aria-label': 'Queue scope', onchange: e => pick('queueScope', e.target.value) },
          h('option', { value: 'day', selected: ui.queueScope === 'day' }, 'Day'), h('option', { value: 'month', selected: ui.queueScope === 'month' }, 'Month'))),
      items.length ? h('ul.queue', items.map(e => h('li', h('button.queueItem', {
        class: [e.priority, e.status.toLowerCase(), e.id === store.eventId ? 'active' : ''].join(' '), onclick: () => focus(e),
        title: e.observed_ghi_wh_m2 == null ? '' : `Observed GHI in interval: ${fmt(e.observed_ghi_wh_m2, 1)} Wh m⁻² (prioritisation proxy)`,
      }, icon(e.status === 'REVIEWED' ? 'check' : e.priority === 'missing' ? 'info' : e.priority === 'critical' ? 'x' : 'alert', 'state'),
        h('span.qText', h('strong', eventTitle(e)), h('small', `${ui.queueScope === 'month' ? e.day.slice(5) + ' · ' : ''}${span(e.start, e.end)} UTC · ${duration(e.minutes)}`)),
        e.status !== 'PENDING' ? h('span.chip.small', { class: e.status === 'REVIEWED' ? 'green' : 'grey' }, STATUS_TEXT[e.status]) : null,
        icon('right', 'chev'))))) : h('p.empty', ui.queueFilter === 'open' ? 'Nothing left to review here.' : 'No anomaly.'));
  }

  function ledgerCard() {
    const ledger = store.dayData?.ledger || [], s = store.session;
    return h('section.card.queueCard',
      h('div.cardHead', h('h2', icon('note'), 'Manual flags', h('span.count', `(${ledger.length})`)), h('span.spacer'),
        h('button.small', { onclick: () => set({ ledgerRev: null, selection: null }) }, '+ New')),
      ledger.length ? h('ul.queue', ledger.map(x => {
        const editable = ['REJECT', 'SUSPECT', 'ANNOTATE'].includes(x.action) && x.origin !== 'automatic';
        const label = x.action === 'ACCEPT' ? (x.origin === 'automatic' ? 'Override' : 'Accepted') : x.action === 'REJECT' && x.origin === 'automatic' ? 'Confirmed failure' : ACTION_TEXT[x.action];
        return h('li', h('button.queueItem.ledger', { class: [x.action.toLowerCase(), x.revision === store.ledgerRev ? 'active' : ''].join(' '),
          onclick: () => editable ? editLedger(x) : set({ selection: ledgerSelection(x), variables: x.variables, ledgerRev: null }) },
          h('i.sw', { class: { REJECT: 'reject', SUSPECT: 'suspect', ACCEPT: 'override', ANNOTATE: 'note', TRANSFER: 'override' }[x.action] }),
          h('span.qText', h('strong', `${label} · ${s.variables.filter(v => x.variables.includes(v)).map(varLabel).join(', ')}`),
            h('small', `${x.selection?.points ? `${x.selection.points.length} points · ` : ''}${span(x.start, x.end)} UTC${x.cells ? ` · ${x.cells} cells` : ''} · r${x.revision} · ${x.operator}`),
            x.reason || x.comment ? h('small.note', [reasonLabel(x.reason), x.comment].filter(Boolean).join(' — ')) : null),
          !editable && writable() ? h('span.linkButton', { role: 'button', tabindex: 0, title: 'Remove this decision (undo)',
            onclick: ev => { ev.stopPropagation(); undoRevision(x.revision); } }, icon('trash')) : icon('right', 'chev')));
      })) : h('p.empty', 'No manual flag on this day. Drag on the chart to select an interval, choose variables and a flag.'));
  }

  function renderInspectorCard() {
    const ctx = context();
    const what = store.mode === 'auto'
      ? (ctx.ev ? `${eventTitle(ctx.ev)} · ${span(ctx.ev.start, ctx.ev.end)} UTC` : `${store.day} · no anomaly selected`)
      : (store.selection ? `${span(store.selection.start, store.selection.end)} UTC` : 'no interval selected');
    clear(inspectorHead, icon('search'), h('strong', 'Selection inspector'), h('span.muted', ' — ' + what), h('span.spacer'), icon(ui.inspector ? 'down' : 'up'));
    inspectorHead.setAttribute('aria-expanded', String(ui.inspector));
    renderInspector(inspectorBody, nav);
  }

  function renderHistory() {
    const s = store.session;
    const entries = s.history.slice().reverse();
    const redoable = new Set(entries.filter(e => e.active === false).map(e => e.revision));
    clear(historyEl,
      h('button.panelHead', { 'aria-expanded': String(ui.history), onclick: () => { ui.history = !ui.history; renderHistory(); layout(); } },
        icon('history'), h('strong', `Action history (${entries.length})`), h('span.muted', ' — append-only review journal'), h('span.spacer'), icon(ui.history ? 'down' : 'up')),
      ui.history ? h('div.tableScroll.historyScroll', entries.length ? h('table.dataTable.compact',
        h('thead', h('tr', ['Rev.', 'Time UTC', 'Operator', 'Action', 'Scope', 'Reason / note', 'State', ''].map(t => h('th', t)))),
        h('tbody', entries.map(e => h('tr', { class: e.active === false ? 'inactive' : '' },
          h('td', 'r' + e.revision), h('td', e.created_at.slice(0, 16).replace('T', ' ')), h('td', e.operator),
          h('td', e.action.replaceAll('_', ' ').toLowerCase() + (e.review_origin ? ` (${e.review_origin})` : '') + (e.replaces ? ` · edits r${e.replaces}` : '')),
          h('td', e.selection ? `${(e.selection.points?.[0] || e.selection.start).slice(5, 10)} ${e.selection.points ? `${time(e.selection.points[0])} · ${e.selection.points.length} points` : span(e.selection.start, e.selection.end)} ${e.selection.variables.map(varLabel).join(',')}`
            : e.day || (e.record ? 'LR' + e.record : '') || (e.target ? 'r' + e.target : '') || (e.event_ids ? `${e.event_ids.length} anomalies` : e.event_id || '')),
          h('td', [reasonLabel(e.reason), e.comment].filter(Boolean).join(' — ')),
          h('td', e.active === undefined ? '' : e.active ? 'active' : 'undone'),
          h('td', !writable() || e.active === undefined || ['UNDO', 'REDO'].includes(e.action) ? null
            : e.active ? h('button.small', { onclick: () => undoRevision(e.revision) }, 'Undo')
              : redoable.has(e.revision) ? h('button.small', { onclick: () => redoRevision(e.revision) }, 'Redo') : null))))) : h('p.empty', 'No action yet.')) : null);
  }

  function renderChart() {
    if (!store.dayData) return;
    chart.render(buildSpec(ui.tool));
    navigator.render(navigatorSpec());
  }

  function layout() {
    shell.classList.toggle('noSide', !ui.side);
    inspectorCard.classList.toggle('collapsed', !ui.inspector);
    root.classList.toggle('historyOpen', ui.history);
    renderInspectorCard();
  }

  function renderAll() {
    if (!store.session || !store.dayData) return clear(toolbar, h('p.muted', 'Loading day…'));
    renderToolbar(); renderSide(); layout(); renderHistory(); renderChart();
  }

  /* ---------- keyboard ---------- */
  function keydown(e) {
    if (!store.dayData) return;
    const k = e.key.toLowerCase(), ctx = context();
    if ((e.ctrlKey || e.metaKey) && k === 'z') { e.preventDefault(); return e.shiftKey ? redo() : undo(); }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const auto = store.mode === 'auto';
    const map = {
      arrowleft: () => stepDay(-1), arrowright: () => stepDay(1),
      n: () => nav.next(), p: () => nav.prev(), m: () => setMode(auto ? 'manual' : 'auto'),
      z: () => { ui.tool = 'zoom'; renderToolbar(); renderChart(); }, b: () => { ui.tool = 'select'; renderToolbar(); renderChart(); },
      x: () => { if (!auto) { ui.tool = 'points'; renderToolbar(); renderChart(); } },
      escape: () => set({ selection: null, ledgerRev: null }),
      v: () => { const b = toolbar.querySelector('button.validate'); if (b && !b.disabled) b.click(); },
      enter: () => { const b = inspectorBody.querySelector('button.primary'); if (b && !b.disabled) b.click(); },
      o: () => { if (auto) inspectorBody.querySelector('button.override:not([disabled])')?.click(); },
      r: () => auto ? (ctx.ev && ctx.ev.priority !== 'missing' && [...inspectorBody.querySelectorAll('button')].find(b => b.textContent.includes('Restore') && !b.disabled)?.click())
        : set({ draft: { ...store.draft, action: 'REJECT' } }),
      s: () => { if (!auto) set({ draft: { ...store.draft, action: 'SUSPECT' } }); },
    };
    if (map[k]) { e.preventDefault(); map[k](); }
  }

  const chartKeys = ['dayData', 'session', 'mode', 'eventId', 'testFocus', 'layer', 'extras', 'selection', 'variables', 'ledgerRev', 'range', 'day'];
  const inspectorKeys = ['dayData', 'session', 'mode', 'eventId', 'testFocus', 'selection', 'variables', 'ledgerRev', 'draft', 'busy'];
  function update(changed) {
    if (!store.session) return;
    if (changed.has('dayData') || changed.has('session')) return renderAll();
    if (['day', 'mode', 'busy', 'range', 'layer', 'extras'].some(k => changed.has(k))) renderToolbar();
    if (['day', 'mode', 'eventId', 'ledgerRev'].some(k => changed.has(k))) renderSide();
    if (inspectorKeys.some(k => changed.has(k))) renderInspectorCard();
    if (chartKeys.some(k => changed.has(k))) renderChart();
  }

  renderAll();
  return { update, keydown, unmount: () => { window.Plotly?.purge(chartEl); window.Plotly?.purge(navEl); } };
}
