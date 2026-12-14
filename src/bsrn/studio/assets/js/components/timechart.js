// Shared Plotly time-series component: stacked panels on one UTC time axis,
// x-only zoom, horizontal interval selection and click, synchronised through the store.
/* global Plotly */

// Plotly date strings are naive; Studio is UTC throughout.
export const toPlot = iso => iso.replace('T', ' ').replace('Z', '');
export const fromPlot = value => {
  const s = String(value).replace(' ', 'T');
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + 'Z');
  return d.toISOString().replace('.000Z', 'Z');
};

const FONT = { family: 'Inter, "Segoe UI", system-ui, sans-serif', size: 11, color: '#33475b' };
const CONFIG = { displaylogo: false, responsive: false, scrollZoom: false, doubleClick: false,
  modeBarButtonsToRemove: ['select2d', 'lasso2d', 'zoom2d', 'pan2d', 'zoomIn2d', 'zoomOut2d', 'autoScale2d', 'resetScale2d', 'toImage'] };

export function discreteScale(colors) {
  const n = colors.length, scale = [];
  colors.forEach((c, i) => { scale.push([i / n, c], [(i + 1) / n, c]); });
  return scale;
}

export class TimeChart {
  /**
   * @param el container
   * @param handlers {onRange([a,b]|null), onSelect({start,end}), onClick({time, trace}), onDoubleClick()}
   */
  constructor(el, handlers = {}) {
    this.el = el;
    this.handlers = handlers;
    this.bound = false;
    this.spec = null;
    new ResizeObserver(() => { if (this.el._fullLayout && this.el.clientHeight) this.draw(); }).observe(el);
  }

  render(spec) {
    this.spec = spec;
    return this.draw();
  }

  draw() {
    const spec = this.spec;
    if (!spec || !this.el.clientWidth) return;
    const height = Math.max(this.el.clientHeight, spec.minHeight ?? 160);
    const margin = { l: spec.marginLeft ?? 96, r: 16, t: 6, b: spec.xTitle ? 38 : 24 };
    const plotHeight = height - margin.t - margin.b;
    const gap = 14;
    const fixed = spec.panels.reduce((a, p) => a + (p.px || 0), 0);
    const flexible = spec.panels.filter(p => !p.px).reduce((a, p) => a + (p.weight || 1), 0);
    const free = Math.max(40, plotHeight - fixed - gap * (spec.panels.length - 1));
    const layout = {
      height, margin, font: FONT, showlegend: false, hovermode: 'x unified', hoverdistance: 30,
      dragmode: spec.dragmode || 'zoom', selectdirection: spec.selectDirection || 'h', paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: '#fff',
      hoverlabel: { bgcolor: '#fff', bordercolor: '#cbd6e0', font: { size: 11 } },
      xaxis: { type: 'date', showgrid: true, gridcolor: '#edf1f5', linecolor: '#c7d2dc', tickformat: '%H:%M', hoverformat: '%H:%M UTC',
        range: spec.range ? spec.range.map(toPlot) : spec.fullRange.map(toPlot), fixedrange: false, showspikes: true,
        spikemode: 'across', spikethickness: 1, spikecolor: '#94a3b8', spikedash: 'solid',
        title: spec.xTitle ? { text: spec.xTitle, font: { size: 11 } } : undefined },
      shapes: (spec.shapes || []).map(s => ({ ...s, x0: s.x0 && toPlot(s.x0), x1: s.x1 && toPlot(s.x1) })),
      annotations: spec.annotations || [],
      selections: [],
    };
    let top = 1;
    const traces = [];
    spec.panels.forEach((panel, i) => {
      const h = (panel.px || free * (panel.weight || 1) / flexible) / plotHeight;
      const g = i ? gap / plotHeight : 0;
      const key = i ? 'yaxis' + (i + 1) : 'yaxis';
      const ref = i ? 'y' + (i + 1) : 'y';
      top -= g;
      layout[key] = {
        domain: [Math.max(0, top - h), top], fixedrange: true, zeroline: false, gridcolor: '#edf1f5', linecolor: '#c7d2dc',
        title: { text: panel.title || '', font: { size: 10.5, color: '#4a5e72' }, standoff: 4 },
        automargin: false, ...(panel.axis || {}),
      };
      top -= h;
      for (const t of panel.traces) traces.push({ ...t, x: t.x || spec.plotTime, xaxis: 'x', yaxis: ref });
      if (i === spec.panels.length - 1) layout.xaxis.anchor = ref;
    });
    for (const t of traces) if (t.type !== 'heatmap' && t.x === spec.plotTime) t.hovertemplate ??= `%{y:.4~g}<extra>${t.name || ''}</extra>`;
    const promise = Plotly.react(this.el, traces, layout, CONFIG);
    if (!this.bound) this.bind();
    return promise;
  }

  bind() {
    this.bound = true;
    const { el, handlers } = this;
    el.on('plotly_relayout', ev => {
      if (!handlers.onRange) return;
      if (ev['xaxis.autorange']) handlers.onRange(null);
      else if (ev['xaxis.range[0]'] !== undefined) handlers.onRange([fromPlot(ev['xaxis.range[0]']), fromPlot(ev['xaxis.range[1]'])]);
      else if (Array.isArray(ev['xaxis.range'])) handlers.onRange(ev['xaxis.range'].map(fromPlot));
    });
    el.on('plotly_selected', ev => {
      const x = ev?.range?.x;
      // points: the measured samples inside the box (traces tagged with meta = variable).
      const points = (ev?.points || []).filter(p => p.data?.meta).map(p => ({ time: fromPlot(p.x), variable: p.data.meta }));
      this.selectedAt = Date.now();
      if (x && handlers.onSelect) handlers.onSelect({ start: fromPlot(x[0]), end: fromPlot(x[1]), points });
    });
    el.on('plotly_click', ev => {
      if (Date.now() - (this.selectedAt || 0) < 500) return; // the mouseup ending a box drag is not a click
      const p = ev?.points?.[0];
      if (p && handlers.onClick) handlers.onClick({ time: fromPlot(p.x), trace: p.data, y: p.y });
    });
    el.addEventListener('dblclick', () => handlers.onDoubleClick?.());
  }
}

/** Simple standalone chart for analysis views (one panel, any x type). */
export function simpleChart(el, traces, layout = {}) {
  return Plotly.react(el, traces, {
    font: FONT, margin: { l: 58, r: 20, t: 10, b: 42 }, paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: '#fff',
    legend: { orientation: 'h', y: 1.12, x: 0 }, hovermode: 'closest',
    xaxis: { gridcolor: '#edf1f5', linecolor: '#c7d2dc', ...(layout.xaxis || {}) },
    yaxis: { gridcolor: '#edf1f5', linecolor: '#c7d2dc', ...(layout.yaxis || {}) },
    ...Object.fromEntries(Object.entries(layout).filter(([k]) => !['xaxis', 'yaxis'].includes(k))),
  }, { displaylogo: false, responsive: true });
}
