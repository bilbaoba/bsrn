// Client view of the QC registry served by /api/state, plus formatting and the
// per-cell distinction between automatic result, operator decision and final flag.
import { store } from './store.js';

export const SERIES_COLORS = {
  ghi: '#e3841b', bni: '#14935f', dhi: '#2f6fd6', lwd: '#8a63b8', temp: '#b75b68',
  rh: '#408c60', pressure: '#6b7280', swu: '#ba8b33', lwu: '#9553a6', net: '#435c70',
};

// One colour per meaning, used identically in charts, chips, matrices and legends.
export const MEANING = {
  auto: '#e29a2e',      // automatic test failure
  override: '#0f8a7e',  // operator kept data flagged by a test
  confirm: '#b5651d',   // operator confirmed an automatic failure
  reject: '#d1343f',    // manual reject
  suspect: '#7c5cc4',   // manual suspect
  missing: '#5b8fd1',   // source missing (not restorable)
  note: '#64748b',
  selection: '#0f8a7e',
};

export const SHORTWAVE = ['ghi', 'bni', 'dhi'];

const reg = () => store.session?.registry || { tests: {}, families: [], variables: {} };

export const varLabel = v => reg().variables[v]?.label || v.toUpperCase();
export const varUnit = v => reg().variables[v]?.unit || '';
export const testInfo = f => reg().tests[f];
export const testLabel = f => reg().tests[f]?.label || f;
export const familyOf = f => reg().tests[f]?.family || f;
export const families = () => reg().families;
export const testsTargeting = v => Object.keys(reg().tests).filter(f => reg().tests[f].targets.includes(v));

export const REASONS = () => store.session?.reasons || [];
export const reasonLabel = r => r ? r.replaceAll('_', ' ').toLowerCase().replace(/^./, c => c.toUpperCase()) : '';

export const time = iso => iso ? iso.slice(11, 16) : '';
export const plusMinute = iso => new Date(Date.parse(iso) + 60000).toISOString().replace('.000Z', 'Z');
export const isoMinute = ms => new Date(Math.round(ms / 60000) * 60000).toISOString().replace('.000Z', 'Z');
// Intervals are stored half-open [start, end) but always shown with their last minute
// included, like the QC flags: a flag at 12:35 alone is "12:35", not "12:35–12:36".
export const lastMinute = end => isoMinute(Date.parse(end) - 60000);
export const span = (start, end) => minutes(start, end) === 1 ? time(start) : `${time(start)}–${time(lastMinute(end))}`;
/** Drawn extent of a half-open interval: samples and flag cells are centred on their minute. */
export const drawnExtent = (start, end) => [start, end].map(t => new Date(Date.parse(t) - 30000).toISOString());
/** Zoom window around an anomaly, padded by its duration (≥ 20 min), clamped to its UTC day. */
export function eventRange(ev) {
  const pad = Math.max(20, ev.minutes) * 60000, t0 = Date.parse(ev.day + 'T00:00:00Z');
  return [isoMinute(Math.max(t0, Date.parse(ev.start) - pad)), isoMinute(Math.min(t0 + 86400000, Date.parse(ev.end) + pad))];
}
export const minutes = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 60000);
export const fmt = (n, digits = 0) => n === null || n === undefined || Number.isNaN(n) ? '—'
  : Number(n).toLocaleString('en-GB', { maximumFractionDigits: digits, minimumFractionDigits: digits });
/** Data version of a source file; v0 marks raw data that were never submitted. */
export const versionLabel = v => (v === 0 ? 'RAW · v0' : 'v' + (v ?? '—'));
export const pct = (n, d, digits = 1) => d ? `${(100 * n / d).toFixed(digits)}%` : '—';
export const duration = m => m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`;

export function eventTitle(e) {
  if (e.priority === 'missing') return `Missing ${e.variables.map(varLabel).join(', ')}`;
  const fams = [...new Set(e.flags.map(familyOf))];
  return fams.join(' · ') + (fams.length === 1 && e.flags.length > 1 ? ` (${e.flags.length} tests)` : '');
}

export const STATUS_TEXT = { PENDING: 'To review', INVESTIGATING: 'Investigating', DEFERRED: 'Deferred', REVIEWED: 'Reviewed' };

/** Indices of the day's minutes in a half-open [start, end) interval. */
export function indicesIn(data, start, end) {
  const a = Date.parse(start), b = Date.parse(end), out = [];
  data.time.forEach((t, i) => { const x = Date.parse(t); if (x >= a && x < b) out.push(i); });
  return out;
}

/** Minute indices of a selection: exact points, or a half-open interval. */
export function selectionIndices(data, sel) {
  if (!sel) return [];
  if (!sel.points) return indicesIn(data, sel.start, sel.end);
  const wanted = new Set(sel.points.map(t => Date.parse(t)));
  return data.time.flatMap((t, i) => wanted.has(Date.parse(t)) ? [i] : []);
}

/** Automatic failure of variable v at minute i (applicable flags only), optionally for given tests. */
export function autoFailed(data, v, i, tests = null) {
  for (const f of tests || Object.keys(data.qc_flags)) {
    const info = testInfo(f);
    if (info && info.targets.includes(v) && data.qc_flags[f]?.[i] === 1) return true;
  }
  return false;
}

/**
 * Three explicit layers for one cell: automatic result, operator decision, final flag.
 * kind: missing | auto | override | confirm | reject | suspect | accepted | clean
 */
export function cellLayers(data, v, i) {
  const final = data.states[v]?.[i];
  const manual = data.manual[v]?.[i] || '';
  const failed = autoFailed(data, v, i);
  let kind;
  if (final === 'MISSING') kind = 'missing';
  else if (!manual) kind = failed ? 'auto' : 'clean';
  else if (manual === 'ACCEPT') kind = failed ? 'override' : 'accepted';
  else if (manual === 'REJECT') kind = failed ? 'confirm' : 'reject';
  else kind = 'suspect';
  return { automatic: final === 'MISSING' ? 'MISSING' : failed ? 'FLAGGED' : 'PASSED', decision: manual, final, kind };
}

export const FINAL_TEXT = { GOOD: 'Valid', INVALID: 'Excluded', SUSPECT: 'Suspect', MISSING: 'Missing', NOT_TESTED: 'Not tested' };
