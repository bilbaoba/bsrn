// Monthly Overview — month-scale results only: availability, aggregated test
// results, temporal distribution of flags, days needing attention, review progress.
// Read-only: every element drills down to the corresponding day in Daily QC.
import { h, clear, icon } from '../core/dom.js';
import { store, set } from '../core/store.js';
import * as api from '../core/api.js';
import { go, openEvent } from '../core/actions.js';
import { calendar, dayStatus } from '../components/calendar.js';
import { varLabel, testLabel, families, pct, fmt, eventTitle, familyOf, SHORTWAVE } from '../core/qc.js';

let cache = null; // {key, overview}

export function mount(root) {
  let showTests = false, expanded = { missing: false, manual: false };

  async function overview() {
    const key = store.session.manifest.dataset_id + ':' + store.session.revision;
    if (cache?.key !== key) cache = { key, overview: await api.get('/api/monthly-overview?revision=' + store.session.revision) };
    return cache.overview;
  }

  async function render() {
    const s = store.session;
    if (!s) return;
    let o;
    try { o = await overview(); } catch (e) { clear(root, h('p.errorText', e.message)); return; }
    if (s !== store.session) return; // superseded while loading
    clear(root, h('div.monthGrid',
      kpis(s, o),
      h('section.card.calCard', h('h2', icon('calendar'), monthName(s)), calendar(s, { current: store.day, onPick: openDay })),
      matrixCard(s),
      attentionCard(s),
      componentsCard(o)));
  }

  function openDay(day, patch = {}) {
    set({ mode: 'auto', ...patch });
    go('daily', day);
  }

  function kpis(s, o) {
    const validated = o.validated_days, total = o.total_days;
    const open = s.queue.filter(e => e.priority !== 'missing' && e.status !== 'REVIEWED');
    const next = s.days.find(d => dayStatus(d, s.queue) === 'critical') || s.days.find(d => d.pending) || s.days.find(d => !d.validated);
    const flaggedCells = o.present - o.auto_retained;
    const fam = families().map(f => ({ name: f.name, minutes: s.monthly_quality.rows.find(r => r.kind === 'flag' && r.name === f.name)?.counts.reduce((a, b) => a + b, 0) || 0 }))
      .filter(f => f.minutes).sort((a, b) => b.minutes - a.minutes);
    const maxFam = Math.max(1, ...fam.map(f => f.minutes));
    return h('div.kpiStrip',
      h('section.card.kpiHero',
        h('h2', icon('check'), 'Review progress'),
        h('div.heroValue', h('strong', pct(validated, total, 0)), h('span', `${validated} / ${total} days validated`)),
        h('progress', { max: total || 1, value: validated })),
      h('section.card',
        h('h2', icon('chart'), 'Data availability'),
        h('div.bigValue', h('strong', pct(o.present, o.expected)), h('span', 'source completeness')),
        h('div.miniBars', o.components.filter(c => SHORTWAVE.includes(c.variable) || c.variable === 'lwd').map(c =>
          h('div.miniBar', { title: `${varLabel(c.variable)}: ${fmt(c.present)} / ${fmt(c.expected)} minutes present` },
            h('span', varLabel(c.variable)), h('i', h('b', { style: { width: pct(c.present, c.expected) } })), h('small', pct(c.present, c.expected)))))),
      h('section.card',
        h('h2', icon('flag'), 'Automatic QC'),
        h('div.bigValue', h('strong', pct(flaggedCells, o.present)), h('span', `of present cells flagged · ${fmt(flaggedCells)} cells`)),
        h('div.miniBars', fam.slice(0, 4).map(f => h('div.miniBar.auto', { title: `${f.name}: ${fmt(f.minutes)} failed minutes` },
          h('span', f.name), h('i', h('b', { style: { width: (100 * f.minutes / maxFam) + '%' } })), h('small', fmt(f.minutes) + ' min'))))),
      h('section.card', { class: open.length ? 'attention' : '' },
        h('h2', icon('alert'), 'Anomalies to review'),
        h('div.bigValue', h('strong', String(open.length)), h('span', `${open.filter(e => e.priority === 'critical').length} high priority · ${new Set(open.map(e => e.day)).size} days`)),
        next ? h('button.primary.block', { onclick: () => review(s, next.day) }, `Continue with ${next.day.slice(5)}`, icon('right'))
          : h('button.primary.block', { onclick: () => go('finalize') }, 'Finalize & export', icon('right'))));
  }

  function monthName(s) {
    return new Date(s.manifest.start).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });
  }

  // Day × category matrix. Families by default (tests on demand); missing data
  // and manual QC are condensed groups that expand per variable / decision.
  function matrixCard(s) {
    const q = s.monthly_quality, minutes = q.minutes;
    const rows = [];
    const famRows = q.rows.filter(r => r.kind === 'flag');
    rows.push({ head: 'Automatic tests', toggle: h('button.linkButton', { onclick: () => { showTests = !showTests; render(); } }, showTests ? 'Families' : 'Show tests') });
    for (const r of showTests ? q.tests : famRows) {
      rows.push({ label: showTests ? testLabel(r.name) : r.name, kind: 'auto', counts: r.counts, available: r.available,
        drill: i => openFlag(s, q.days[i], showTests ? [r.name] : s.flags.filter(f => familyOf(f) === r.name)) });
    }
    const missingRows = q.rows.filter(r => r.kind === 'missing' && r.counts.some(Boolean));
    const partialRows = q.rows.filter(r => r.kind === 'partial');
    rows.push({ label: 'Missing data', kind: 'missing', counts: q.groups.missing, group: 'missing', expandable: missingRows.length + partialRows.length > 0,
      drill: i => openDay(q.days[i]) });
    if (expanded.missing) {
      for (const r of missingRows) rows.push({ label: varLabel(r.name), kind: 'missing', counts: r.counts, sub: true, drill: i => openDay(q.days[i]) });
      for (const r of partialRows) rows.push({ label: `${varLabel(r.name)} statistics`, kind: 'missing', counts: r.counts, sub: true, drill: i => openDay(q.days[i]) });
    }
    rows.push({ label: 'Manual QC', kind: 'manual', counts: q.groups.manual, group: 'manual', expandable: true, drill: i => openDay(q.days[i], { mode: 'manual' }) });
    if (expanded.manual) {
      for (const [kind, label] of [['reject', 'Rejected'], ['suspect', 'Suspect'], ['accept', 'Overrides']]) {
        const r = q.rows.find(x => x.kind === kind);
        if (r) rows.push({ label, kind, counts: r.counts, sub: true, drill: i => openDay(q.days[i], { mode: kind === 'accept' ? 'auto' : 'manual' }) });
      }
    }
    const table = h('table.matrix', h('thead', h('tr', h('th'), q.days.map(d => {
      const st = dayStatus(s.days.find(x => x.day === d), s.queue);
      return h('th', { class: (d === store.day ? 'current ' : '') + st, title: d },
        h('button.matrixDay', { onclick: () => openDay(d) }, String(+d.slice(-2))));
    }))), h('tbody', rows.map(r => r.head
      ? h('tr.groupHead', h('th', r.head, ' ', r.toggle), h('td', { colSpan: q.days.length }))
      : h('tr', { class: r.sub ? 'sub' : '' },
        h('th', r.expandable ? h('button.linkButton', { 'aria-expanded': String(expanded[r.group]), onclick: () => { expanded[r.group] = !expanded[r.group]; render(); } },
          icon(expanded[r.group] ? 'down' : 'right'), r.label) : r.label),
        r.counts.map((n, i) => {
          const share = n / minutes[i];
          const level = r.available && r.available[i] === 0 ? 'na' : !n ? '0' : share < .01 ? '1' : share < .05 ? '2' : share < .25 ? '3' : '4';
          const title = `${q.days[i]} · ${r.label}: ${n} / ${minutes[i]} min (${pct(n, minutes[i], 2)})` + (r.available ? ` · evaluable ${r.available[i]} min` : '');
          return h('td', h('button.cell', { class: r.kind, dataset: { level }, title, 'aria-label': title, onclick: () => r.drill(i) }));
        })))));
    return h('section.card.matrixCard',
      h('div.cardHead', h('h2', icon('layers'), 'Flag distribution'), h('span.muted', 'Affected UTC minutes per day · click a cell to open the day'),
        h('span.spacer'), legend()),
      h('div.matrixScroll', table));
  }

  function legend() {
    return h('div.matrixLegend', [['auto', 'Automatic'], ['missing', 'Missing'], ['manual', 'Manual QC']].map(([k, t]) => h('span', h('i', { class: 'cell ' + k, dataset: { level: '3' } }), t)),
      h('span', h('i.cell', { dataset: { level: 'na' } }), 'Not evaluable'), h('span.muted', 'darker = more minutes'));
  }

  function firstOpen(s, day) {
    const open = s.queue.filter(x => x.day === day && x.priority !== 'missing' && x.status !== 'REVIEWED');
    return open.find(x => x.priority === 'critical') || open[0];
  }

  /** Resume the review of a day on its first open anomaly (critical first). */
  function review(s, day) {
    const ev = firstOpen(s, day);
    return ev ? openEvent(ev) : openDay(day);
  }

  function openFlag(s, day, flags) {
    const e = s.queue.find(x => x.day === day && x.priority !== 'missing' && x.flags.some(f => flags.includes(f)));
    if (e) openEvent(e, { testFocus: flags.length === 1 ? flags[0] : null });
    else openDay(day);
  }

  function attentionCard(s) {
    const items = s.days.filter(d => !d.validated).map(d => {
      const open = s.queue.filter(e => e.day === d.day && e.priority !== 'missing' && e.status !== 'REVIEWED');
      return { d, open, critical: open.filter(e => e.priority === 'critical').length };
    }).sort((a, b) => b.critical - a.critical || b.open.length - a.open.length || a.d.availability - b.d.availability);
    return h('section.card.attentionCard',
      h('div.cardHead', h('h2', icon('alert'), 'Days needing attention'), h('span.muted', `${items.length} not validated`)),
      items.length ? h('ul.attentionList', items.map(({ d, open, critical }) => h('li', h('button', { onclick: () => review(s, d.day) },
        h('span.date', d.day.slice(5)),
        h('span.what', open.length ? [...new Set(open.map(eventTitle))].slice(0, 2).join(', ') : 'No anomaly left · ready to validate'),
        critical ? h('span.chip.red', `${critical} critical`) : null,
        open.length ? h('span.chip.amber', `${open.length} to review`) : h('span.chip.green', 'Validate'),
        d.availability < .99 ? h('span.chip.blue', `${pct(d.availability, 1, 0)} avail.`) : null,
        icon('right'))))) : h('p.empty', 'All days validated. Continue with the final check.'));
  }

  function componentsCard(o) {
    return h('section.card.componentsCard',
      h('div.cardHead', h('h2', icon('chart'), 'Availability by component'), h('span.muted', 'share of expected one-minute cells')),
      h('table.compTable',
        h('thead', h('tr', ['', 'Source', 'After automatic QC', 'Final', 'Manual rejects', 'Overrides'].map(t => h('th', t)))),
        h('tbody', o.components.map(c => h('tr',
          h('th', varLabel(c.variable)),
          [c.present, c.auto_retained, c.retained].map((n, i) => h('td', h('div.barCell', { class: ['src', 'auto', 'final'][i] },
            h('i', h('b', { style: { width: pct(n, c.expected) } })), h('span', pct(n, c.expected))))),
          h('td', fmt(c.manual_rejected)), h('td', fmt(c.manual_accepted)))))));
  }

  render();
  return { update: changed => { if (changed.has('session') || changed.has('day')) render(); } };
}
