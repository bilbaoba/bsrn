// The only module that changes server state. Every journal write goes through
// commit(): optimistic revision check, busy state, refresh, feedback.
import { store, set, prefs } from './store.js';
import * as api from './api.js';
import { toast } from './dom.js';
import { eventRange } from './qc.js';

let dayGeneration = 0;

export const operator = () => store.catalogue?.operator || prefs.get('operator', 'operator');
export const writable = () => store.session?.writable !== false && store.catalogue?.writable !== false;

export function go(view, day = store.day) {
  const hash = view === 'daily' && day ? `#/daily/${day}` : `#/${view}`;
  if (location.hash !== hash) location.hash = hash;
  else set({ view });
}

/** Open an automatic anomaly in Daily QC: zoom on it, pre-select its variables. */
export function openEvent(ev, { testFocus = null } = {}) {
  set({ mode: 'auto', eventId: ev.id, testFocus, variables: ev.variables, range: eventRange(ev), selection: null, ledgerRev: null });
  go('daily', ev.day);
}

export async function loadCatalogue() {
  const catalogue = await api.get('/api/library');
  api.setToken(catalogue.token);
  set({ catalogue });
  return catalogue;
}

export async function openWorkspace(id, { day = null } = {}) {
  set({ workspaceId: id, session: null, dayData: null, selection: null, eventId: null, testFocus: null, ledgerRev: null, range: null });
  if (id) prefs.set('workspace', id);
  const session = await api.get('/api/state');
  api.setToken(session.token);
  const remembered = prefs.get('day:' + session.manifest.dataset_id);
  const first = session.days.find(d => d.pending) || session.days[0];
  const chosen = [day, remembered, first?.day].find(d => d && session.days.some(x => x.day === d));
  set({ session, day: chosen });
  await loadDay(chosen);
  return session;
}

export async function refreshSession() {
  const session = await api.get('/api/state');
  set({ session });
  return session;
}

/** Load one UTC day. Selection and zoom are kept when the day does not change. */
export async function loadDay(day, { force = false } = {}) {
  if (!day || !store.session) return;
  if (!force && store.dayData?.day === day && store.dayData.revision === store.session.revision) {
    set({ day });
    return;
  }
  const g = ++dayGeneration;
  const sameDay = store.day === day && store.dayData?.day === day;
  const dayData = await api.get(`/api/day/${day}`);
  if (g !== dayGeneration) return; // a newer request superseded this one
  prefs.set('day:' + store.session.manifest.dataset_id, day);
  const patch = { day, dayData };
  if (!sameDay) {
    // Arriving on a day with an anomaly designated (drill-down, Continue, next day):
    // zoom on it and pre-select its variables, as when it is picked from the queue.
    const focused = store.session.queue.find(e => e.id === store.eventId && e.day === day);
    Object.assign(patch, { selection: null, range: focused && store.mode === 'auto' ? eventRange(focused) : null, ledgerRev: null,
      eventId: focused?.id || null, testFocus: focused ? store.testFocus : null });
  }
  if (store.ledgerRev && !dayData.ledger.some(x => x.revision === store.ledgerRev)) patch.ledgerRev = null;
  set(patch);
}

export function stepDay(offset) {
  const days = store.session?.days || [];
  const i = days.findIndex(d => d.day === store.day);
  const next = days[i + offset];
  if (next) go('daily', next.day);
}

/**
 * Append one journal command. Returns the saved event, or null when nothing changed.
 * NO_CHANGE and revision conflicts are reported, never retried silently.
 */
export const commit = (action, payload = {}, options = {}) => write('/api/action', { action, ...payload }, options);

/** Save one metadata record (null removes it) as a journal entry. */
export const saveMetadata = (record, fields, comment = '') => write('/api/metadata', { record, fields, comment });

async function write(url, payload, { quiet = false } = {}) {
  if (store.busy || !store.session) return null;
  if (!writable()) { toast('This profile is read-only.', 'error'); return null; }
  set({ busy: true, saving: 'saving' });
  try {
    const event = await api.post(url, { operator: operator(), expected_revision: store.session.revision, ...payload });
    await refreshSession();
    await loadDay(store.day, { force: true });
    set({ saving: 'saved' });
    if (!quiet) toast(describe(event), 'success');
    return event;
  } catch (e) {
    set({ saving: 'error' });
    if (e.status === 409) { await refreshSession(); await loadDay(store.day, { force: true }); }
    toast(e.message, e.code === 'NO_CHANGE' ? 'info' : 'error');
    return null;
  } finally {
    set({ busy: false });
  }
}

const VERBS = {
  ACCEPT: 'Override saved', REJECT: 'Reject saved', SUSPECT: 'Suspect flag saved', RESET: 'Automatic result restored',
  ANNOTATE: 'Note saved', UNDO: 'Undone', REDO: 'Redone', VALIDATE_DAY: 'Day validated', REOPEN_DAY: 'Day reopened',
  REVIEW_EVENT: 'Anomaly marked reviewed', REVIEW_EVENTS: 'Anomalies marked reviewed', DEFER: 'Anomaly deferred',
  METADATA: 'Metadata record saved', INVESTIGATE_EVENT: 'Anomaly under investigation', REOPEN_EVENT: 'Anomaly reopened',
};
function describe(e) {
  const verb = e.replaces ? 'Flag updated' : VERBS[e.action] || e.action;
  return `${verb} · r${e.revision}` + (e.affected_cells ? ` · ${e.affected_cells} cells` : '');
}

// Undo/redo operate on the journal: the last active entry, the last undone entry.
// Metadata entries are left out: they are undone from the Metadata view or the journal.
export function undoTarget() {
  return [...(store.session?.history || [])].reverse()
    .find(e => e.active === true && !['UNDO', 'REDO', 'ACK_FINAL_CHECK', 'METADATA'].includes(e.action))?.revision;
}
export function redoTarget() {
  let stack = [];
  const events = store.session?.history || [];
  for (const e of events) {
    if ((e.target ? events[e.target - 1] : e).action === 'METADATA') continue;
    if (e.action === 'UNDO') stack.push(e.target);
    else if (e.action === 'REDO') stack = stack.filter(x => x !== e.target);
    else stack = [];
  }
  return stack.at(-1);
}
export const undo = () => { const t = undoTarget(); return t ? commit('UNDO', { target: t }) : null; };
export const redo = () => { const t = redoTarget(); return t ? commit('REDO', { target: t }) : null; };
export const undoRevision = revision => commit('UNDO', { target: revision });
export const redoRevision = revision => commit('REDO', { target: revision });

/** Write the reviewed file as a new data version and open it. */
export async function createVersion(version) {
  const r = await api.post('/api/versions/create', { version, operator: operator(), expected_revision: store.session.revision });
  await loadCatalogue();
  await openWorkspace(r.id);
  return r;
}

export async function deleteWorkspace(w) {
  await api.remove(`/api/library/${encodeURIComponent(w.id)}?revision=${w.revision}&dataset_id=${encodeURIComponent(w.dataset_id)}`);
  await afterDeletion([w]);
}

/** Remove all the files of a station. The server refuses if they are not exactly `files`. */
export async function deleteStation(station, files) {
  await api.post('/api/library/delete-station', { station, workspaces: Object.fromEntries(files.map(w => [w.id, w.revision])) });
  await afterDeletion(files);
}

async function afterDeletion(files) {
  if (files.some(w => w.id === store.workspaceId)) {
    prefs.set('workspace', null);
    set({ workspaceId: null, session: null, dayData: null, day: null });
  }
  await loadCatalogue();
}
