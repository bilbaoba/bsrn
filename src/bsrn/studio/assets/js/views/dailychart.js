// Context-driven figure for Daily QC: the panels, curves, references, limits and
// flag rows depend on the mode, the focused anomaly/test, the selection and the
// variables needed to interpret them. Nothing here changes data.
import { store } from '../core/store.js';
import { SERIES_COLORS, MEANING, SHORTWAVE, varLabel, varUnit, testLabel, testInfo, familyOf, cellLayers, plusMinute, selectionIndices, drawnExtent } from '../core/qc.js';
import { toPlot, discreteScale } from '../components/timechart.js';

const PANEL_OF = { ghi: 'sw', bni: 'sw', dhi: 'sw', swu: 'sw', lwd: 'lw', lwu: 'lw', net: 'lw', temp: 'temp', rh: 'rh', pressure: 'pressure' };
const PANEL_TITLE = { sw: 'Shortwave (W m⁻²)', lw: 'Longwave (W m⁻²)' };

/** What the operator is looking at, shared by the chart and the inspector. */
export function context() {
  const s = store.session, present = s.variables;
  const ev = s.queue.find(e => e.id === store.eventId && e.day === store.day) || null;
  const auto = store.mode === 'auto';
  const tests = auto && ev && ev.priority !== 'missing'
    ? (store.testFocus && ev.flags.includes(store.testFocus) ? [store.testFocus] : ev.flags) : [];
  let vars;
  if (auto && ev && tests.length) vars = [...new Set(tests.flatMap(f => [...testInfo(f).targets, ...testInfo(f).inputs]))];
  else if (auto && ev) vars = [...new Set([...ev.variables, ...SHORTWAVE])];
  else vars = [...SHORTWAVE];
  if (!auto) vars = [...new Set([...vars, ...store.variables])];
  vars = vars.filter(v => present.includes(v));
  if (!vars.length) vars = present.slice(0, 3);
  for (const x of store.extras) if (present.includes(x) && !vars.includes(x)) vars.push(x);
  return { ev, tests, vars, auto, targets: [...new Set(tests.flatMap(f => testInfo(f).targets))] };
}

const values = (data, v) => (store.layer === 'auto' ? data.automatic : store.layer === 'final' ? data.effective : data.raw)[v];

function line(name, y, color, extra = {}) {
  const { line: style = {}, ...rest } = extra;
  return { type: 'scatter', mode: 'lines', name, y, connectgaps: false, ...rest, line: { color, width: 1.4, ...style } };
}

const MARKERS = {
  auto: { symbol: 'x-thin', size: 7, color: MEANING.auto, line: { width: 1.6, color: MEANING.auto }, label: 'Automatic failure' },
  override: { symbol: 'circle-open', size: 8, color: MEANING.override, line: { width: 1.8, color: MEANING.override }, label: 'Operator override' },
  confirm: { symbol: 'x-thin', size: 7, color: MEANING.confirm, line: { width: 1.8, color: MEANING.confirm }, label: 'Confirmed failure' },
  reject: { symbol: 'square', size: 5, color: MEANING.reject, label: 'Manual reject' },
  suspect: { symbol: 'diamond', size: 6, color: MEANING.suspect, label: 'Manual suspect' },
};

/** Marker traces showing, on the measured values, the cells that carry a flag. */
function flagMarkers(data, v, focusTests, auto) {
  const raw = data.raw[v], groups = {};
  for (let i = 0; i < raw.length; i++) {
    if (raw[i] === null) continue;
    const cell = cellLayers(data, v, i);
    let kind = cell.kind;
    if (kind === 'auto' && focusTests.length && !focusTests.some(f => testInfo(f).targets.includes(v) && data.qc_flags[f]?.[i] === 1)) continue;
    if (!MARKERS[kind]) continue;
    (groups[kind] ??= { x: [], y: [] });
    groups[kind].x.push(toPlot(data.time[i])); groups[kind].y.push(raw[i]);
  }
  return Object.entries(groups).map(([kind, g]) => ({
    type: 'scatter', mode: 'markers', name: `${varLabel(v)} · ${MARKERS[kind].label}`, x: g.x, y: g.y, hoverinfo: 'skip',
    marker: { ...MARKERS[kind], opacity: auto || kind !== 'auto' ? 1 : .5 },
  }));
}

// Flag strip codes → colour.
const CODE_COLORS = ['#eef2f5', '#cfe9df', MEANING.auto, MEANING.override, MEANING.confirm, MEANING.reject, MEANING.suspect, MEANING.missing, '#9fd8cf'];
const KIND_CODE = { missing: 7, auto: 2, override: 3, confirm: 4, reject: 5, suspect: 6, accepted: 8 };
const KIND_TEXT = { missing: 'Source missing', auto: 'Automatic failure (excluded)', override: 'Operator override (kept)', confirm: 'Failure confirmed by operator',
  reject: 'Manual reject', suspect: 'Manual suspect', accepted: 'Accepted by operator', clean: 'Valid', notTested: 'Not tested' };

function testRow(data, f) {
  const fl = data.qc_flags[f] || [];
  return { label: testLabel(f), z: fl.map(x => x === 1 ? 2 : x === 0 ? 1 : 0),
    text: fl.map(x => x === 1 ? `${testLabel(f)}: failed` : x === 0 ? `${testLabel(f)}: passed / not applicable` : `${testLabel(f)}: not evaluable (missing input)`) };
}

function strip(data, ctx) {
  const rows = [], n = data.time.length, s = store.session;
  if (ctx.auto && ctx.tests.length) {
    for (const f of ctx.tests) rows.push(testRow(data, f));
    for (const v of ctx.targets) {
      const cells = data.time.map((_, i) => cellLayers(data, v, i));
      rows.push({ label: `Final ${varLabel(v)}`, z: cells.map(c => KIND_CODE[c.kind] ?? (c.final === 'GOOD' ? 1 : 0)),
        text: cells.map(c => `${varLabel(v)} · automatic ${c.automatic.toLowerCase()} · decision ${c.decision || 'none'} · final ${KIND_TEXT[c.kind] || c.final}`) });
    }
  } else {
    const groups = ctx.auto ? (s.registry.families) : [{ name: 'Automatic', tests: s.flags }];
    for (const fam of groups) {
      const fs = fam.tests;
      rows.push({ label: fam.name, z: data.time.map((_, i) => fs.some(f => data.qc_flags[f]?.[i] === 1) ? 2 : fs.some(f => data.qc_flags[f]?.[i] !== null && data.qc_flags[f]?.[i] !== undefined) ? 1 : 0),
        text: data.time.map((_, i) => { const failed = fs.filter(f => data.qc_flags[f]?.[i] === 1).map(testLabel); return `${fam.name}: ${failed.length ? 'failed ' + failed.join(', ') : 'no failure'}`; }) });
    }
    const vars = ctx.auto ? s.variables : ctx.vars;
    rows.push({ label: 'Missing', z: data.time.map((_, i) => vars.some(v => data.states[v][i] === 'MISSING') ? 7 : 0),
      text: data.time.map((_, i) => { const m = vars.filter(v => data.states[v][i] === 'MISSING').map(varLabel); return m.length ? 'Source missing: ' + m.join(', ') : 'No missing value'; }) });
    if (ctx.auto) {
      const order = ['reject', 'suspect', 'override', 'confirm', 'accepted'];
      rows.push({ label: 'Operator', z: data.time.map((_, i) => { const k = s.variables.map(v => cellLayers(data, v, i).kind).filter(k => order.includes(k)).sort((a, b) => order.indexOf(a) - order.indexOf(b))[0]; return k ? KIND_CODE[k] : 0; }),
        text: data.time.map((_, i) => { const d = s.variables.filter(v => data.manual[v][i]).map(v => `${varLabel(v)} ${KIND_TEXT[cellLayers(data, v, i).kind].toLowerCase()}`); return d.length ? d.join(' · ') : 'No operator decision'; }) });
    } else {
      for (const v of ctx.vars) {
        const cells = data.time.map((_, i) => cellLayers(data, v, i));
        rows.push({ label: `Manual ${varLabel(v)}`, z: cells.map(c => c.kind === 'auto' || c.kind === 'clean' ? 0 : KIND_CODE[c.kind] ?? 0),
          text: cells.map(c => `${varLabel(v)}: ${KIND_TEXT[c.kind] || c.final}`) });
      }
    }
  }
  rows.reverse(); // first row on top
  return {
    px: rows.length * 13 + 4, title: '', axis: { showgrid: false, tickfont: { size: 10 }, ticklen: 0 },
    traces: [{ type: 'heatmap', y: rows.map(r => r.label), z: rows.map(r => r.z), text: rows.map(r => r.text), zmin: -.5, zmax: CODE_COLORS.length - .5,
      colorscale: discreteScale(CODE_COLORS), showscale: false, xgap: 0, ygap: 2, hovertemplate: '%{text}<extra></extra>' }],
    n,
  };
}

// Short axis titles: the full definition of each quantity is in its hover label.
const INDEX_TITLE = { Closure: 'Closure ratio', 'Diffuse ratio': 'Diffuse ratio', 'K-index': 'K indices', Tracker: 'Tracker' };

function indexPanels(data, ctx) {
  const panels = [];
  const byFamily = {};
  for (const f of ctx.tests) {
    const d = data.diagnostics?.[f];
    if (d?.indices.length) (byFamily[familyOf(f)] ??= []).push([f, d]);
  }
  const palette = ['#3a4f66', '#b5651d', '#0f8a7e', '#7c5cc4'];
  for (const [family, entries] of Object.entries(byFamily).slice(0, 2)) {
    const traces = [], seen = new Set();
    entries.forEach(([f, d], j) => d.indices.forEach((ix, k) => {
      const label = entries.length > 1 ? `${ix.label} · ${testLabel(f)}` : ix.label;
      if (!seen.has(label)) { seen.add(label); traces.push(line(label, ix.values, palette[(j + k) % palette.length])); }
      ix.limits.forEach(lim => traces.push(line(`${testLabel(f)} limit`, Array.isArray(lim) ? lim : data.time.map(() => lim), '#b45309',
        { line: { dash: 'dash', width: 1.1 }, hovertemplate: `%{y:.3~g}<extra>${testLabel(f)} limit</extra>` })));
    }));
    panels.push({ key: 'index-' + family, title: INDEX_TITLE[family] || family, weight: .6, traces });
  }
  if (!panels.length && ctx.tests.some(f => familyOf(f) === 'Closure') && data.raw.zenith && data.raw.ghi && data.raw.bni && data.raw.dhi) {
    const r = data.raw.ghi.map((g, i) => [g, data.raw.bni[i], data.raw.dhi[i], data.raw.zenith[i]].some(x => x === null) ? null
      : g - (data.raw.bni[i] * Math.cos(data.raw.zenith[i] * Math.PI / 180) + data.raw.dhi[i]));
    panels.push({ key: 'residual', title: 'Closure residual', weight: .6, traces: [line('Closure residual', r, '#3a4f66'),
      line('zero', data.time.map(() => 0), '#94a3b8', { line: { dash: 'dot', width: 1 }, hoverinfo: 'skip' })] });
  }
  return panels;
}

/** Full figure specification for the TimeChart component. */
export function buildSpec(tool) {
  const data = store.dayData, ctx = context();
  const time = data.time, plotTime = time.map(toPlot);
  const panels = [];
  const byPanel = {};
  for (const v of ctx.vars) (byPanel[PANEL_OF[v] || v] ??= []).push(v);
  const focusVars = ctx.auto ? ctx.targets : store.variables;
  for (const [key, vars] of Object.entries(byPanel)) {
    const traces = [];
    for (const v of vars) {
      const dim = focusVars.length && !focusVars.includes(v) && !ctx.auto;
      if (store.layer === 'compare') {
        traces.push(line(`${varLabel(v)} raw`, data.raw[v], '#a7b4c2', { line: { width: 1 } }));
        traces.push(line(`${varLabel(v)} final`, data.effective[v], SERIES_COLORS[v] || '#334155', { meta: v }));
      } else {
        // Box selection only picks traces with markers: show the samples when picking points.
        const pickable = tool === 'points' && !ctx.auto ? { mode: 'lines+markers', marker: { size: 3, color: SERIES_COLORS[v] || '#334155' } } : {};
        traces.push(line(varLabel(v), values(data, v), SERIES_COLORS[v] || '#334155', { opacity: dim ? .35 : 1, meta: v, ...pickable }));
      }
      if (!dim) traces.push(...flagMarkers(data, v, ctx.tests, ctx.auto));
      const sel = store.selection;
      if (!ctx.auto && sel?.points && store.variables.includes(v)) {
        const picked = selectionIndices(data, sel), y = values(data, v);
        traces.push({ type: 'scatter', mode: 'markers', name: `${varLabel(v)} selected`, x: picked.map(i => plotTime[i]), y: picked.map(i => y[i]),
          marker: { symbol: 'circle-open', size: 10, color: MEANING.selection, line: { width: 2 } }, hovertemplate: `%{y:.4~g}<extra>${varLabel(v)} · selected</extra>` });
      }
    }
    // References and limits: those of the focused tests, otherwise the clear-sky GHI.
    for (const f of ctx.tests) for (const ref of data.diagnostics?.[f]?.references || []) {
      if (vars.includes(ref.variable)) traces.push(line(ref.label, ref.values, ref.kind === 'limit' ? '#b45309' : '#64748b',
        { line: { dash: ref.kind === 'limit' ? 'dash' : 'dot', width: 1.1 } }));
    }
    if (!ctx.tests.length && vars.includes('ghi') && data.raw.ghi_clear) traces.push(line('Clear-sky GHI', data.raw.ghi_clear, '#94a3b8', { line: { dash: 'dash', width: 1 } }));
    panels.push({ key, title: PANEL_TITLE[key] || `${varLabel(vars[0])} (${varUnit(vars[0])})`, weight: key === 'sw' ? 2 : .6, traces });
  }
  panels.push(...indexPanels(data, ctx));
  const flagPanel = strip(data, ctx);
  panels.push({ key: 'flags', ...flagPanel });

  const shapes = [];
  const band = (start, end, color, opacity, edge) => {
    const [x0, x1] = drawnExtent(start, end);
    shapes.push({ type: 'rect', xref: 'x', yref: 'paper', x0, x1, y0: 0, y1: 1, fillcolor: color, opacity, line: { width: 0 }, layer: 'below' });
    if (edge) for (const x of [x0, x1]) shapes.push({ type: 'line', xref: 'x', yref: 'paper', x0: x, x1: x, y0: 0, y1: 1, line: { color: edge, width: 1.2 } });
  };
  if (ctx.ev) band(ctx.ev.start, ctx.ev.end, ctx.ev.priority === 'missing' ? MEANING.missing : MEANING.auto, .13, ctx.ev.priority === 'missing' ? MEANING.missing : '#d08a1e');
  if (!ctx.auto) for (const entry of data.ledger) {
    if (entry.action === 'ANNOTATE' || entry.revision === store.ledgerRev) continue;
    band(entry.start, entry.end, entry.action === 'SUSPECT' ? MEANING.suspect : entry.action === 'ACCEPT' ? MEANING.override : MEANING.reject, .06);
  }
  if (store.selection) band(store.selection.start, store.selection.end, MEANING.selection, store.selection.points ? .05 : .13, store.selection.points ? null : MEANING.selection);

  return {
    plotTime, panels, shapes, dragmode: tool === 'zoom' ? 'zoom' : 'select', selectDirection: tool === 'points' ? 'any' : 'h',
    range: store.range, fullRange: [time[0], plusMinute(time.at(-1))],
  };
}

/** Compact 24-hour navigator: GHI (or first variable), anomalies and the zoom window. */
export function navigatorSpec() {
  const data = store.dayData, s = store.session;
  const v = s.variables.includes('ghi') ? 'ghi' : s.variables[0];
  const time = data.time;
  const shapes = [];
  for (const e of s.queue.filter(e => e.day === store.day)) {
    const color = e.priority === 'missing' ? MEANING.missing : e.status === 'REVIEWED' ? '#93c5b8' : e.priority === 'critical' ? MEANING.reject : MEANING.auto;
    const [x0, x1] = drawnExtent(e.start, e.end);
    shapes.push({ type: 'rect', xref: 'x', yref: 'paper', x0, x1, y0: 0, y1: 1, fillcolor: color, opacity: e.id === store.eventId ? .75 : .4, line: { width: 0 } });
  }
  if (store.range) shapes.push({ type: 'rect', xref: 'x', yref: 'paper', x0: store.range[0], x1: store.range[1], y0: 0, y1: 1,
    fillcolor: '#0f8a7e', opacity: .12, line: { color: '#0f8a7e', width: 1.5 } });
  return {
    plotTime: time.map(toPlot), dragmode: 'select', range: null, minHeight: 40, marginLeft: 34, // 96 px minus the 62 px label: x axes aligned with the main chart
    fullRange: [time[0], plusMinute(time.at(-1))], shapes,
    panels: [{ key: 'nav', title: '', weight: 1, axis: { showticklabels: false, showgrid: false }, traces: [line(varLabel(v), data.raw[v], '#8a9aad', { line: { width: 1 }, hoverinfo: 'skip' })] }],
  };
}
