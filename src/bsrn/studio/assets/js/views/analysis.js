// Analysis — read-only scientific diagnostics of the active month. Nothing here
// changes a flag; points link back to Daily QC.
import { h, clear, toast } from '../core/dom.js';
import { store, set } from '../core/store.js';
import * as api from '../core/api.js';
import { go } from '../core/actions.js';
import { simpleChart, toPlot } from '../components/timechart.js';
import { varLabel, SERIES_COLORS, MEANING, isoMinute } from '../core/qc.js';

const TABS = [['closure', 'Closure scatter'], ['days', 'Compare days'], ['solar', 'Solar geometry'], ['health', 'Instrument health']];

export function mount(root) {
  let tab = 'closure', generation = 0;
  const tabs = h('div.tabBar'), body = h('div.analysisBody');
  root.append(h('section.card.flush', tabs, body));

  const select = (options, value, label) => h('select', { 'aria-label': label }, options.map(([v, t]) => h('option', { value: v, selected: v === value }, t)));
  const field = (label, input) => h('label.field.inline', h('span', label), input);
  const layerSelect = () => select([['raw', 'Raw'], ['effective', 'Final (reviewed)']], 'raw', 'Data layer');
  const varSelect = () => select(store.session.variables.map(v => [v, varLabel(v)]), store.session.variables[0], 'Component');
  const openMinute = t => { set({ mode: 'auto', selection: { start: t, end: isoMinute(Date.parse(t) + 60000) } }); go('daily', t.slice(0, 10)); };

  function render() {
    clear(tabs, TABS.map(([k, t]) => h('button.tab', { class: k === tab ? 'active' : '', onclick: () => { tab = k; render(); } }, t)));
    clear(body);
    ({ closure, days, solar, health })[tab]();
  }

  function closure() {
    const d = store.dayData;
    const plot = h('div.analysisChart');
    clear(body, h('p.muted', `Measured GHI against DNI·cos Z + DHI for ${store.day} (change the day in Daily QC). Orange: minutes with an automatic failure. Click a point to inspect it.`), plot);
    if (!d?.raw.zenith || !d.raw.ghi || !d.raw.bni || !d.raw.dhi) return clear(plot, h('p.empty', 'Solar zenith and the three shortwave components are required.'));
    const ix = d.time.map((_, i) => i).filter(i => [d.raw.ghi[i], d.raw.bni[i], d.raw.dhi[i], d.raw.zenith[i]].every(v => v !== null) && d.raw.zenith[i] < 90);
    const calc = i => d.raw.bni[i] * Math.cos(d.raw.zenith[i] * Math.PI / 180) + d.raw.dhi[i];
    const failed = i => Object.values(d.qc_flags).some(f => f[i] === 1);
    simpleChart(plot, [
      { type: 'scatter', mode: 'markers', name: 'Minutes', x: ix.map(calc), y: ix.map(i => d.raw.ghi[i]), customdata: ix.map(i => d.time[i]),
        marker: { size: 5, opacity: .7, color: ix.map(i => failed(i) ? MEANING.auto : '#0f8a7e') }, hovertemplate: '%{customdata}<br>Σ %{x:.1f}<br>GHI %{y:.1f}<extra></extra>' },
      { type: 'scatter', mode: 'lines', name: '1:1', x: [0, 1500], y: [0, 1500], line: { dash: 'dash', color: '#94a3b8' } },
      { type: 'scatter', mode: 'lines', name: '±8 %', x: [0, 1500, null, 0, 1500], y: [0, 1620, null, 0, 1380], line: { dash: 'dot', color: '#cbd5e1' } },
    ], { xaxis: { title: { text: 'DNI·cos Z + DHI (W m⁻²)' } }, yaxis: { title: { text: 'GHI (W m⁻²)' } } })
      .then(() => plot.on('plotly_click', e => e.points[0]?.customdata && openMinute(e.points[0].customdata)));
  }

  function days() {
    const s = store.session, chosen = new Set(s.days.filter(d => Math.abs(Date.parse(d.day) - Date.parse(store.day)) <= 86400000).map(d => d.day));
    const v = varSelect(), layer = layerSelect(), picker = h('div.dayChips'), plot = h('div.analysisChart'), note = h('p.muted.small');
    const g = ++generation;
    const draw = () => clear(picker, s.days.map(d => h('button.dayChip', { class: chosen.has(d.day) ? 'on' : '', title: d.day, onclick: () => {
      if (chosen.has(d.day)) chosen.delete(d.day); else if (chosen.size < 7) chosen.add(d.day); else return toast('Select at most seven days', 'error');
      draw(); run();
    } }, d.day.slice(-2))));
    async function run() {
      if (!chosen.size) return Plotly.purge(plot);
      try {
        const r = await api.get(`/api/neighbouring?revision=${s.revision}&days=${[...chosen].sort().join(',')}&variable=${v.value}&layer=${layer.value}`);
        if (g !== generation) return;
        const clock = Array.from({ length: 1440 }, (_, i) => i / 60), palette = ['#0f8a7e', '#e3841b', '#2f6fd6', '#7c5cc4', '#64748b', '#b75b68', '#408c60'];
        simpleChart(plot, r.days.map((d, i) => ({ type: 'scatter', mode: 'lines', name: d.day, x: clock, y: d.values, connectgaps: false,
          line: { color: palette[i], width: d.day === store.day ? 2.4 : 1.3 } })), { xaxis: { title: { text: 'UTC hour' }, range: [0, 24], dtick: 3 }, yaxis: { title: { text: varLabel(r.variable) } } });
        note.textContent = r.days.map(d => `${d.day}: ${d.present}/1440 present`).join(' · ');
      } catch (e) { note.textContent = e.message; }
    }
    v.onchange = layer.onchange = run;
    clear(body, h('div.controls', field('Component', v), field('Layer', layer), h('span.muted.small', 'Up to seven days on a common UTC clock.')), picker, plot, note);
    draw(); run();
  }

  function solar() {
    const s = store.session, v = varSelect(), layer = layerSelect();
    const scope = select([['day', 'One day'], ['month', 'Entire month']], 'day', 'Scope');
    const metric = select([['value', 'Measured component'], ['failed', 'Applicable flags'], ['clear_ratio', 'Measured / clear sky']], 'value', 'Colour');
    const status = h('p.muted.small'), grid = h('div.twoCharts'), g = ++generation;
    async function run() {
      status.textContent = 'Loading solar position…';
      try {
        const r = await api.get(`/api/solar?revision=${s.revision}&day=${store.day}&scope=${scope.value}&variable=${v.value}&layer=${layer.value}`);
        if (g !== generation) return;
        clear(grid);
        if (!r.available) { status.textContent = r.reason; return; }
        if (!r[metric.value]) { status.textContent = 'Clear-sky reference unavailable for this component.'; return; }
        status.textContent = 'Elevation = 90° − zenith. Recurring patterns are diagnostic, not proof of shading. Click a point to inspect the minute.';
        const a = h('div.analysisChart'), b = h('div.analysisChart');
        grid.append(a, b);
        const ix = r.elevation.map((x, i) => x !== null && x > 0 && r[metric.value][i] !== null ? i : -1).filter(i => i >= 0);
        await simpleChart(a, [{ type: 'scatter', mode: 'markers', x: ix.map(i => r.azimuth[i]), y: ix.map(i => r.elevation[i]), customdata: ix.map(i => r.time[i]),
          marker: { size: 4, opacity: .75, color: ix.map(i => r[metric.value][i]), colorscale: metric.value === 'failed' ? [[0, '#cfe9df'], [1, MEANING.reject]] : 'Viridis', showscale: true },
          hovertemplate: '%{customdata}<br>Azimuth %{x:.1f}°<br>Elevation %{y:.1f}°<extra></extra>' }],
        { xaxis: { title: { text: 'Azimuth (°)' }, range: [0, 360] }, yaxis: { title: { text: 'Elevation (°)' }, range: [0, 90] }, showlegend: false });
        a.on('plotly_click', e => e.points[0]?.customdata && openMinute(e.points[0].customdata));
        simpleChart(b, [{ type: 'scatter', mode: scope.value === 'month' ? 'markers' : 'lines', name: 'Elevation (°)', x: r.time.map(toPlot), y: r.elevation, line: { color: '#64748b' }, marker: { size: 3 } },
          { type: 'scatter', mode: scope.value === 'month' ? 'markers' : 'lines', name: varLabel(v.value), x: r.time.map(toPlot), y: r.value, yaxis: 'y2', line: { color: SERIES_COLORS[v.value] }, marker: { size: 3 } }],
        { yaxis: { title: { text: 'Elevation (°)' } }, yaxis2: { title: { text: varLabel(v.value) }, overlaying: 'y', side: 'right' }, margin: { l: 55, r: 55, t: 24, b: 40 } });
      } catch (e) { status.textContent = e.message; }
    }
    for (const x of [v, layer, scope, metric]) x.onchange = run;
    clear(body, h('div.controls', field('Component', v), field('Layer', layer), field('Scope', scope), field('Colour', metric), h('span.muted.small', `Day: ${store.day}`)), status, grid);
    run();
  }

  async function health() {
    const g = ++generation;
    clear(body, h('p.muted', 'Loading monthly diagnostics…'));
    let r;
    try { r = await api.get('/api/instrument-health'); } catch (e) { return clear(body, h('p.errorText', e.message)); }
    if (g !== generation) return;
    const v = varSelect(), grid = h('div.healthGrid');
    const months = r.months.map(m => m.month);
    function draw() {
      clear(grid);
      const rows = r.months.map(m => m.components.find(c => c.variable === v.value));
      const defs = [['Retained availability (%)', rows.map(c => c ? 100 * c.retained / c.expected : null), '#0f8a7e'],
        ['Daytime P99', rows.map(c => c?.daytime_p99 ?? null), '#e3841b'], ['Night offset (W m⁻²)', rows.map(c => c?.night_offset ?? null), '#2f6fd6'],
        ['Closure residual median (W m⁻²)', r.months.map(m => m.closure_median), '#64748b'],
        ['Automatic failed minutes', rows.map(c => c?.failed_minutes ?? null), MEANING.auto], ['Constant daytime runs (min)', rows.map(c => c?.constant_minutes ?? null), MEANING.suspect]];
      for (const [title, y, color] of defs) {
        const p = h('div.analysisChart.small');
        grid.append(h('div.healthCell', h('h3.sub', title), p));
        simpleChart(p, [{ type: 'scatter', mode: 'lines+markers', x: months, y, line: { color }, connectgaps: false }], { xaxis: { type: 'category' }, showlegend: false, height: 200, margin: { l: 50, r: 10, t: 8, b: 36 } });
      }
    }
    v.onchange = draw;
    clear(body, h('div.controls', field('Component', v), h('span.muted.small', `${r.months.length} months · one source version per month · retained data · diagnostic indicators only`)), grid);
    draw();
  }

  render();
  return { update: changed => { if (changed.has('session') || changed.has('dayData')) render(); }, unmount: () => { generation++; } };
}
