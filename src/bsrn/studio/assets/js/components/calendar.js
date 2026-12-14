// Month calendar with the review status of each UTC day (shared by Monthly and Daily).
import { h } from '../core/dom.js';
import { pct } from '../core/qc.js';

export function dayStatus(day, queue) {
  if (day.validated) return 'validated';
  const open = queue.filter(e => e.day === day.day && e.priority !== 'missing' && e.status !== 'REVIEWED');
  if (open.some(e => e.priority === 'critical')) return 'critical';
  if (open.length) return 'pending';
  return 'open';
}

export const STATUS_LABEL = { validated: 'Validated', critical: 'High-priority anomalies', pending: 'Anomalies to review', open: 'Not validated' };

export function calendar(session, { current, onPick }) {
  const days = session.days;
  const first = new Date(days[0].day + 'T00:00:00Z');
  const grid = h('div.calendarGrid', { role: 'grid' },
    ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => h('span.weekday', d)));
  for (let i = 0; i < (first.getUTCDay() + 6) % 7; i++) grid.append(h('span'));
  for (const d of days) {
    const status = dayStatus(d, session.queue);
    const title = `${d.day} · ${STATUS_LABEL[status]} · ${d.pending} to review · source availability ${pct(d.availability, 1)}`;
    grid.append(h('button.calDay', {
      class: status + (d.day === current ? ' current' : ''), title, 'aria-label': title,
      'aria-current': d.day === current ? 'date' : undefined, onclick: () => onPick(d.day),
    }, String(+d.day.slice(-2)), h('i.calDot')));
  }
  const counts = { validated: 0, pending: 0, critical: 0, open: 0 };
  for (const d of days) counts[dayStatus(d, session.queue)]++;
  const legend = h('div.calLegend', ['validated', 'pending', 'critical', 'open'].map(s =>
    h('span', h('i.dot', { class: s }), `${STATUS_LABEL[s].replace('High-priority anomalies', 'Critical').replace('Anomalies to review', 'To review')} (${counts[s]})`)));
  return h('div.calendar', grid, legend);
}
