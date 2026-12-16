// Central application state. Every view reads from here and subscribes to the
// keys it renders; only core/actions.js performs server writes.

export const store = {
  catalogue: null,      // GET /api/library
  workspaceId: null,    // active station-month (null in standalone mode)
  session: null,        // GET /api/state for the active workspace
  view: 'library',      // library | monthly | daily | metadata | finalize | analysis | versions
  day: null,            // active UTC day (YYYY-MM-DD), shared by every view
  dayData: null,        // GET /api/day/{day}
  mode: 'auto',         // daily QC mode: auto | manual
  range: null,          // shared zoom [startISO, endISO] or null for the whole day
  selection: null,      // {start, end} half-open minute interval (ISO UTC)
  variables: [],        // variables targeted by the selection
  eventId: null,        // focused automatic anomaly
  testFocus: null,      // focused flag within the anomaly (null = all its tests)
  ledgerRev: null,      // manual flag (journal revision) being edited
  draft: { action: 'REJECT', reason: '', comment: '' }, // manual flag form
  layer: 'raw',         // daily plotted layer: raw | auto | final | compare
  extras: [],           // optional extra panels requested by the operator
  busy: false,
  saving: 'idle',       // idle | saving | saved | error
};

const listeners = new Set();

/** Shallow update; listeners receive the set of keys that actually changed. */
export function set(patch) {
  const changed = new Set();
  for (const [key, value] of Object.entries(patch)) {
    if (store[key] !== value) { store[key] = value; changed.add(key); }
  }
  if (changed.size) for (const fn of [...listeners]) fn(changed);
  return changed;
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

const PREFIX = 'bsrn-studio-';
export const prefs = {
  get(key, fallback = null) {
    try { const v = localStorage.getItem(PREFIX + key); return v === null ? fallback : JSON.parse(v); }
    catch { return fallback; }
  },
  set(key, value) { try { localStorage.setItem(PREFIX + key, JSON.stringify(value)); } catch { /* private mode */ } },
};
