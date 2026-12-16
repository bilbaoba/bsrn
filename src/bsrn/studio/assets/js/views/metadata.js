// Metadata — edit the header records LR0001–LR0009 of the active file. Each saved
// record is one reversible journal entry; the source file is never modified.
import { h, clear, icon, toast, modal, confirmAction } from '../core/dom.js';
import { store } from '../core/store.js';
import * as api from '../core/api.js';
import { saveMetadata, undoRevision, writable } from '../core/actions.js';

// Field groups per record: [title, fields, prefix of the change date, collapsed].
const person = who => ['Name', 'Tel', 'Fax', 'Mail', 'Tcpip', 'Address'].map(x => who + x);
const period = n => ['startOfCalibPeriod', 'endOfCalibPeriod', 'numOfComp', 'meanCalibCoeff', 'stdErrorCalibCoeff'].map(x => x + n);
const band = n => ['wavelenghBand' + n, 'bandwidthBand' + n];
const GROUPS = {
  '0002': [['Station scientist', person('scientist'), 'scientistChange'], ['Deputy', person('deputy'), 'deputyChange']],
  '0004': [['Station description', ['surfaceType', 'topographyType', 'address', 'latitude', 'longitude', 'altitude', 'synop', 'telephone', 'fax', 'mail', 'tcpip'], 'stationDescChange'],
    ['Horizon', 'horizon', 'horizonChange']],
  '0005': [['Radiosonde equipment', ['operating', 'manufacturer', 'identification', 'location', 'distanceFromSite', 'time1stLaunch', 'time2ndLaunch', 'time3rdLaunch', 'time4thLaunch', 'remarks'], 'change']],
  '0006': [['Ozone equipment', ['operating', 'manufacturer', 'identification', 'location', 'distanceFromSite', 'remarks'], 'change']],
  '0007': [['Estimation methods', ['cloudAmount', 'cloudBaseHeight', 'cloudLiquid', 'cloudAerosol', 'waterVapour'], 'change'],
    ['Measured at the station', ['measuresSynop', 'measuresCloudAmount', 'measuresCloudBaseHeight', 'measuresCloudLiquid', 'measuresCloudAerosol', 'measuresWaterVapour']]],
  '0008': [['Instrument', ['operating', 'manufacturer', 'model', 'serialNumber', 'identification', 'dateOfPurchase', 'remarks'], 'change'],
    ['Calibration', ['location', 'person', ...period(1), 'remarksOnCalib1', 'remarksOnCalib2']],
    ['Pyrgeometer compensation', ['pyrgeometerBody', 'pyrgeometerDome']],
    ['Spectral and direct instruments', [...band(1), ...band(2), ...band(3), 'maxZenithAngle', 'minSpectral', ...period(2), ...period(3)], null, true]],
};
const LABELS = {
  latitude: 'Latitude (0–180)', longitude: 'Longitude (0–360)', altitude: 'Altitude (m)', synop: 'SYNOP station id.',
  telephone: 'Telephone', fax: 'Fax', tcpip: 'TCP/IP no.', mail: 'E-mail', operating: 'Operating during this month', identification: 'Identification no.',
  distanceFromSite: 'Distance from site (km)', dateOfPurchase: 'Date of purchase', remarks: 'Remarks', location: 'Location', person: 'Calibrated by',
  pyrgeometerBody: 'Body compensation', pyrgeometerDome: 'Dome compensation', maxZenithAngle: 'Max. zenith angle (°)', minSpectral: 'Min. zenith angle (°)',
  remarksOnCalib1: 'Calibration remarks (units…)', remarksOnCalib2: 'Calibration remarks (continued)',
  ...Object.fromEntries([1, 2, 3].flatMap(n => [['startOfCalibPeriod', 'Start'], ['endOfCalibPeriod', 'End'], ['numOfComp', 'Comparisons'], ['meanCalibCoeff', 'Mean coefficient'], ['stdErrorCalibCoeff', 'Standard error']]
    .map(([k, t]) => [k + n, n === 1 ? t : `Band ${n} · ${t.toLowerCase()}`]))),
  ...Object.fromEntries([1, 2, 3].flatMap(n => [['wavelenghBand' + n, `Band ${n} · wavelength (µm)`], ['bandwidthBand' + n, `Band ${n} · bandwidth (µm)`]])),
};
const DATES = /^(dateOfPurchase|(start|end)OfCalibPeriod\d)$/;

// Unsaved input survives navigation between records, views and months.
const drafts = new Map();
let selected = '0002', instrument = 0, specs = null;

const copy = x => JSON.parse(JSON.stringify(x));
// The archive counts from the South Pole and from 180° W; show the usual coordinates.
const COORDINATES = { latitude: [90, 'N', 'S'], longitude: [180, 'E', 'W'] };
function coordinate(name, value) {
  const [origin, positive, negative] = COORDINATES[name], x = Number(value) - origin;
  return value === null || value === undefined || value === '' || !Number.isFinite(x) ? '' : `${Math.abs(x).toFixed(3)}° ${x < 0 ? negative : positive}`;
}
const text = v => (v === null || v === undefined ? '' : String(v));
const version = v => (v === 0 ? 'Raw data (v0)' : 'v' + v);

export function mount(root) {
  let data = null, result = null, generation = 0, previewTimer = null;
  const inputs = new Map(); // path -> {wrap, message}
  const list = h('section.card.metaList'), main = h('section.card.metaForm'), side = h('div.metaSide');
  root.append(h('div.metaGrid', list, main, side));

  const key = code => `${store.session.manifest.dataset_id}:${code}`;
  const row = () => data.records.find(r => r.code === selected);
  const draft = () => drafts.get(key(selected));
  const fields = () => draft()?.fields || row().fields;
  const locked = () => !writable();

  async function load() {
    const g = ++generation;
    try {
      specs ||= await api.get('/api/metadata/specs');
      const fresh = await api.get('/api/metadata?revision=' + store.session.revision);
      if (g !== generation) return;
      data = fresh; result = null;
      render();
      if (draft()) preview();
    } catch (e) {
      if (g !== generation) return;
      data = null;
      clear(list); clear(side);
      clear(main, h('div.emptyState', icon('file', 'big'), h('h2', 'Metadata unavailable'), h('p', e.message)));
    }
  }

  function render() { renderList(); renderForm(); renderSide(); }

  /* ---------- record list ---------- */
  function status(r) {
    if (drafts.has(key(r.code))) return ['draft', 'note', 'Unsaved changes'];
    if (!r.present) return ['absent', 'info', 'Absent from the file'];
    if (r.error || r.notices.length || data.checks.some(c => c.record === r.code)) return ['warning', 'alert', 'To check'];
    return r.edited ? ['edited', 'check', 'Edited'] : ['valid', 'check', 'As in the source file'];
  }
  function renderList() {
    clear(list, h('h2', icon('file'), 'Logical records'), h('ul', data.records.map(r => {
      const [cls, ic, label] = status(r);
      return h('li', h('button.metaItem', { class: `${cls}${r.code === selected ? ' active' : ''}`, 'aria-current': r.code === selected ? 'true' : undefined, title: label, onclick: () => select(r.code) },
        h('code', 'LR' + r.code), h('span', h('strong', r.title), h('small', r.edited && cls !== 'edited' ? label + ' · edited' : label)), icon(ic)));
    })));
  }
  function select(code) {
    selected = code; instrument = 0; result = null;
    render();
    if (draft()) preview();
  }

  /* ---------- form ---------- */
  function edit(change) {
    const d = draft() || { fields: copy(row().fields || row().blank), comment: '' };
    drafts.set(key(selected), d);  // before the change, which looks the draft up
    change(d.fields);
    renderList(); renderFoot();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(preview, 250);
  }

  async function preview() {
    const d = draft(), code = selected, g = generation;
    if (!d || locked()) return;
    try {
      const r = await api.post('/api/metadata/preview', { record: code, fields: d.fields });
      if (g !== generation || code !== selected || d !== draft()) return;
      result = r;
    } catch (e) { return toast(e.message, 'error'); }
    showProblems(); renderFoot(); renderSide();
  }

  function showProblems() {
    const problems = new Map((result ? [...result.notices.map(p => [p.path, p.message, 'notice']), ...result.errors.map(p => [p.path, p.message, 'error'])]
      : row().notices.map(p => [p.path, p.message, 'notice'])).map(([path, message, kind]) => [path, { message, kind }]));
    for (const [path, { wrap, message }] of inputs) {
      const p = problems.get(path);
      wrap.classList.toggle('error', p?.kind === 'error');
      wrap.classList.toggle('notice', p?.kind === 'notice');
      message.textContent = p ? p.message : '';
    }
  }

  function field(spec, values, path, { label = LABELS[spec.name] || spec.label, cls = '' } = {}) {
    const name = spec.name, value = values[name], full = path + name;
    const update = v => edit(() => { target(full)[name] = v; });
    const message = h('small.problem'), hint = COORDINATES[name] ? h('small.muted', coordinate(name, value)) : null;
    let control;
    if (spec.type === 'bool') {
      control = h('input', { type: 'checkbox', checked: !!value, disabled: locked(), onchange: e => update(e.target.checked) });
      const wrap = h('label.check.metaField', { class: cls }, control, h('span', label), message);
      inputs.set(full, { wrap, message });
      return wrap;
    }
    if (spec.options) {
      const known = spec.options.some(([v]) => v === value);
      control = h('select', { disabled: locked(), onchange: e => update(e.target.value === '' ? null : Number(e.target.value)) },
        h('option', { value: '' }, spec.required ? 'Choose…' : 'Not specified'),
        value !== null && value !== undefined && !known ? h('option', { value, selected: true }, `${value} · unknown code`) : null,
        spec.options.map(([v, t]) => h('option', { value: String(v), selected: v === value }, `${v} · ${t}`)));
    } else {
      control = h('input', { type: 'text', value: text(value), disabled: locked(), maxlength: spec.width ? String(spec.width) : undefined,
        inputmode: spec.type === 'str' ? undefined : 'decimal', placeholder: DATES.test(name) ? 'MM/DD/YY' : undefined, spellcheck: 'false',
        oninput: e => { if (hint) hint.textContent = coordinate(name, e.target.value); update(e.target.value.trim() === '' ? null : e.target.value); } });
    }
    const wide = spec.width >= 38 ? 'wide' : spec.width >= 15 || spec.options ? 'half' : '';
    const wrap = h('label.field.metaField', { class: `${wide} ${cls}` }, h('span', label, spec.required ? h('em', { title: 'Required' }, ' *') : null), control, hint, message);
    inputs.set(full, { wrap, message });
    return wrap;
  }

  // The object of the draft that holds a path such as "instruments.0.model".
  function target(path) {
    return path.split('.').slice(0, -1).reduce((o, k) => o[k], draft()?.fields || fields());
  }

  function changeDate(code, prefix, values, path) {
    const spec = n => specs[code].find(s => s.name === n);
    const toggle = h('label.check', h('input', { type: 'checkbox', checked: !!values[prefix], disabled: locked(), onchange: e => {
      edit(() => { target(path + prefix)[prefix] = e.target.checked; });
      renderForm(); preview();
    } }), 'Changed during this month');
    return h('div.changeDate', toggle, values[prefix]
      ? ['Day', 'Hour', 'Minute'].map(p => field(spec(prefix + p), values, path, { label: p === 'Day' ? 'Day' : p + ' (UTC)', cls: 'tiny' })) : null);
  }

  function groups(code, values, path) {
    const byName = new Map(specs[code].map(s => [s.name, s]));
    return GROUPS[code].map(([title, names, change, collapsed]) => {
      const content = [change ? changeDate(code, change, values, path) : null,
        names === 'horizon' ? horizon(values) : h('div.metaFields', names.map(n => field(byName.get(n), values, path)))];
      if (!collapsed) return h('fieldset', h('legend', title), content);
      const used = names.some(n => values[n] !== null && values[n] !== undefined);
      return h('details.metaMore', { open: used }, h('summary', icon('down', 'chev'), title, h('span.muted', used ? '' : ' — not used')), content);
    });
  }

  function horizon(values) {
    const split = v => text(v).split(',').filter(x => x !== '');
    const az = split(values.azimuth), el = split(values.elevation);
    const save = redraw => {
      edit(f => { f.azimuth = az.join(',') || null; f.elevation = el.join(',') || null; });
      profile();
      if (redraw) renderForm();
    };
    const cell = (array, i, label) => h('input', { type: 'text', inputmode: 'numeric', maxlength: '3', value: array[i], 'aria-label': `${label} ${i + 1}`, disabled: locked(),
      oninput: e => { array[i] = e.target.value.trim(); save(false); } });
    const svg = h('div.horizonPlot');
    function profile() {
      const points = az.map((a, i) => [Number(a), Number(el[i])]).filter(p => p.every(Number.isFinite)).sort((a, b) => a[0] - b[0]);
      const top = Math.max(15, ...points.map(p => p[1]));
      const path = points.map(([a, e]) => `${a},${(60 - e / top * 54).toFixed(1)}`).join(' ');
      svg.innerHTML = points.length ? `<svg viewBox="0 0 360 60" preserveAspectRatio="none" role="img" aria-label="Horizon profile"><polygon points="${points[0][0]},60 ${path} ${points.at(-1)[0]},60"/></svg>` : '';
    }
    profile();
    const messages = ['azimuth', 'elevation'].map(n => {
      const message = h('small.problem'), wrap = h('div.metaField', message);
      inputs.set(n, { wrap, message });
      return wrap;
    });
    return h('div.horizon', svg, h('p.muted.small', 'Pairs of azimuth (degrees from north, clockwise) and elevation of the horizon (degrees).'), h('div.horizonPairs', az.map((_, i) => h('div.horizonPair', cell(az, i, 'Azimuth'), cell(el, i, 'Elevation'),
        h('button.iconButton.small', { title: 'Remove this point', 'aria-label': `Remove point ${i + 1}`, disabled: locked(), onclick: () => { az.splice(i, 1); el.splice(i, 1); save(true); } }, icon('x'))))),
    messages, h('button.small', { disabled: locked(), onclick: () => { az.push(az.length ? String(Math.min(359, Number(az.at(-1)) + 15)) : '0'); el.push('0'); save(true); } }, 'Add a point'));
  }

  function identity(values) {
    const measured = new Set(values.quantities);
    const quantities = specs['0009'].find(s => s.name === 'radiationQuantityMeasured').options;
    const message = h('small.problem'), wrap = h('div.metaField', message);
    inputs.set('quantities', { wrap, message });
    return [h('dl.details', [['Station number', values.stationNumber], ['Month', `${values.year}-${String(values.month).padStart(2, '0')}`], ['Data version', version(values.version)]].flatMap(([k, v]) => [h('dt', k), h('dd', v)])),
      h('p.muted.small', 'The station and the month identify the file. The version is chosen when a new version is created, in Finalize & Export.'),
      h('fieldset', h('legend', 'Quantities in the file'), h('div.quantityList', quantities.map(([id, label]) => h('label.check', h('input', { type: 'checkbox', checked: measured.has(id), disabled: locked(),
        onchange: e => edit(f => { f.quantities = e.target.checked ? [...f.quantities, id] : f.quantities.filter(q => q !== id); }) }), `${id} · ${label}`))), wrap)];
  }

  function entries(name, make) {
    return { add: () => { edit(f => f[name].push(make(f[name]))); renderForm(); preview(); }, remove: i => { edit(f => f[name].splice(i, 1)); renderForm(); preview(); } };
  }
  const blankOf = list => Object.fromEntries(list.map(s => [s.name, s.type === 'bool' ? false : null]));

  function messages(values) {
    const constant = entries('constants', () => blankOf(specs.constants));
    const message = h('small.problem');
    const area = h('textarea.mono80', { rows: Math.max(3, text(values.message).split('\n').length + 1), value: text(values.message), disabled: locked(), spellcheck: 'false', oninput: e => edit(f => { f.message = e.target.value; }) });
    const wrap = h('label.field.metaField', h('span', 'Message (lines of 80 characters, not inserted in the BSRN database)'), area, message);
    inputs.set('message', { wrap, message });
    return [wrap, h('fieldset', h('legend', 'Pyrgeometer constants (@LR4000CONST)'),
      h('p.muted.small', 'One entry per pyrgeometer with raw data in LR4000. An empty coefficient is written ND.'),
      values.constants.map((c, i) => h('div.entryCard', h('div.entryHead', h('strong', `Pyrgeometer ${i + 1}`), h('span.spacer'),
        h('button.small.dangerGhost', { disabled: locked(), onclick: () => constant.remove(i) }, icon('trash'), 'Remove')),
      h('div.metaFields', specs.constants.map(s => field(s, c, `constants.${i}.`, { label: s.label, cls: s.required ? 'half' : 'tiny' }))))),
      h('button.small', { disabled: locked(), onclick: constant.add }, 'Add a pyrgeometer'))];
  }

  const quantityName = id => specs['0009'].find(s => s.name === 'radiationQuantityMeasured').options.find(([v]) => v === id)?.[1];
  const current = code => drafts.get(key(code))?.fields || data.records.find(r => r.code === code)?.fields;

  function instruments(values) {
    const items = values.instruments;
    instrument = Math.min(instrument, Math.max(0, items.length - 1));
    const measured = id => (current('0009')?.assignments || []).filter(a => a.identification === id).map(a => quantityName(a.radiationQuantityMeasured)).filter(Boolean).join(', ');
    const go = i => { instrument = i; renderForm(); };
    const push = item => { edit(f => f.instruments.push(item)); go(fields().instruments.length - 1); preview(); };
    return [h('div.entryTabs', { role: 'tablist' }, items.map((x, i) => h('button', { class: i === instrument ? 'active' : '', role: 'tab', 'aria-selected': String(i === instrument), onclick: () => go(i) },
      h('strong', text(x.identification) || 'New'), h('small', measured(x.identification) || x.model || 'not assigned'))),
    locked() ? null : h('button', { title: 'Add an instrument', onclick: () => push(blankOf(specs['0008'])) }, '+ Add')),
    items.length ? [h('div.entryHead', h('span.spacer'),
      h('button.small', { disabled: locked(), onclick: () => push({ ...copy(items[instrument]), identification: null, serialNumber: null }) }, icon('copy'), 'Duplicate'),
      h('button.small.dangerGhost', { disabled: locked(), onclick: () => { edit(f => f.instruments.splice(instrument, 1)); go(Math.max(0, instrument - 1)); preview(); } }, icon('trash'), 'Remove')),
    groups('0008', items[instrument], `instruments.${instrument}.`)] : h('p.empty', 'No instrument described.')];
  }

  function assignments(values) {
    const line = entries('assignments', () => blankOf(specs['0009']));
    const spec = n => specs['0009'].find(s => s.name === n);
    const known = (current('0008')?.instruments || []).filter(i => i.identification !== null);
    const named = { ...spec('identification'), options: known.map(i => [Number(i.identification), `${text(i.model)} ${text(i.serialNumber)}`]) };
    return [h('p.muted.small', 'The instrument that measures each quantity. After a replacement during the month, add a line with the same quantity and the change date.'),
      values.assignments.map((a, i) => h('div.entryCard.assignment',
        h('div.metaFields', field(spec('radiationQuantityMeasured'), a, `assignments.${i}.`, { label: 'Quantity' }),
          field(named, a, `assignments.${i}.`, { label: 'Instrument (LR0008)' }), field(spec('numOfBand'), a, `assignments.${i}.`, { label: 'Band', cls: 'tiny' })),
        h('div.entryHead', changeDate('0009', 'change', a, `assignments.${i}.`), h('span.spacer'),
          h('button.small.dangerGhost', { disabled: locked(), onclick: () => line.remove(i) }, icon('trash'), 'Remove')))),
      h('button.small', { disabled: locked(), onclick: line.add }, 'Add a line')];
  }

  const foot = h('div.metaFoot');
  function renderForm() {
    const r = row(), values = fields(), top = main.querySelector('.metaBody')?.scrollTop || 0;
    inputs.clear();
    const head = h('div.cardHead', h('h2', `LR${r.code} · ${r.title}`), r.edited ? h('span.chip.teal', 'Edited') : null, h('span.spacer'),
      !locked() && others().length && (r.code !== '0001' || values) ? h('button.small', { onclick: copyDialog }, icon('copy'), 'Copy from another month…') : null,
      !locked() && r.optional && r.present ? h('button.small.dangerGhost', { onclick: removeRecord }, icon('trash'), 'Remove record') : null);
    let content;
    if (!values) {
      content = h('div.emptyState', icon(r.error ? 'alert' : 'file', 'big'), h('h2', r.error ? 'This record cannot be read' : 'Absent from the file'),
        h('p', r.error || (r.optional ? 'Add it only if the station has this equipment.' : 'GCOS-174 requires this record.')),
        locked() || r.code === '0001' || /more than once/.test(r.error || '') ? null
          : h('button.primary', { onclick: () => { edit(() => {}); render(); preview(); } }, r.error ? 'Replace it with a new record' : 'Add this record'));
    } else if (r.code === '0001') content = identity(values);
    else if (r.code === '0003') content = messages(values);
    else if (r.code === '0008') content = instruments(values);
    else if (r.code === '0009') content = assignments(values);
    else content = groups(r.code, values, '');
    const body = h('div.metaBody', content);
    clear(main, head, body, foot);
    body.scrollTop = top;
    showProblems(); renderFoot();
  }

  function renderFoot() {
    const r = row(), d = draft();
    foot.hidden = locked() || (!d && !r.edited);
    if (foot.hidden) return;
    if (!d) {
      return clear(foot, h('span.muted', 'Saved changes are applied to every export of this revision.'), h('span.spacer'),
        // An unreadable source record has no fields to go back to: Undo restores it.
        r.source_text && !r.source_fields ? null : h('button', { onclick: revert }, icon('undo'), 'Revert to the source file'));
    }
    const errors = result?.errors.length || 0;
    // Keep the comment input in place (and focused) while the form is edited.
    if (!foot.querySelector('.metaComment')) {
      clear(foot, h('input.metaComment', { type: 'text', maxlength: '4000', placeholder: 'Reason for the change (optional, kept in the journal)', value: d.comment, oninput: e => { const x = draft(); if (x) x.comment = e.target.value; } }),
        h('span.errorText.small'), h('button.discard', { onclick: discard }, 'Discard'), h('button.primary.save', { onclick: save }, icon('check'), 'Save record'));
    }
    foot.querySelector('.metaComment').value = d.comment;
    foot.querySelector('.errorText').textContent = errors ? `${errors} value${errors > 1 ? 's' : ''} to correct` : '';
    foot.querySelector('.save').disabled = !!errors || store.busy;
  }

  function discard() { drafts.delete(key(selected)); result = null; clear(foot); render(); }

  async function send(value, comment) {
    const id = key(selected);
    if (await saveMetadata(selected, value, comment)) { drafts.delete(id); clear(foot); result = null; render(); }
  }
  const save = () => send(draft().fields, draft().comment);
  const revert = () => send(row().source_fields, 'Reverted to the source file');
  async function removeRecord() {
    const r = row();
    if (await confirmAction({ title: `Remove LR${r.code}?`, body: h('p', 'The record is left out of the exported files. This can be undone.'), confirm: 'Remove record', kind: 'danger' })) send(null, 'Record removed');
  }

  const others = () => (store.catalogue?.workspaces || []).filter(w => w.station === store.session.manifest.station && w.archive && w.id !== store.workspaceId);
  function copyDialog() {
    const month = store.session.manifest.start.slice(0, 7);
    const distance = w => Math.abs(Date.parse(w.month) - Date.parse(month));
    const choice = h('select', { 'aria-label': 'Source file' }, others().sort((a, b) => distance(a) - distance(b) || b.source_version - a.source_version)
      .map(w => h('option', { value: w.id }, `${w.month} · ${w.filename} · v${w.source_version}`)));
    modal({
      title: `Copy LR${selected} from another month`, subtitle: 'The form is filled in with its current values, saved edits included. Nothing is saved yet.',
      body: h('div', h('label.field', h('span', 'File of the same station'), choice), h('p.muted.small', 'Change dates are not copied: they belong to the month they were declared in.')),
      actions: [{ label: 'Cancel' }, { label: 'Fill in the form', kind: 'primary', onclick: async close => {
        try {
          const r = await api.get(`/api/metadata/from?source=${encodeURIComponent(choice.value)}&record=${selected}`);
          const reset = o => { for (const k of Object.keys(o)) { if (/change$/i.test(k)) o[k] = false; else if (/change(Day|Hour|Minute)$/i.test(k)) o[k] = null; } };
          const values = r.fields;
          [values, ...(values.instruments || []), ...(values.assignments || [])].forEach(reset);
          edit(f => { if (selected === '0001') f.quantities = values.quantities; else Object.assign(f, values); });
          close(true); render(); preview();
        } catch (e) { toast(e.message, 'error'); }
      } }],
    });
  }

  /* ---------- side panel ---------- */
  function renderSide() {
    const r = row(), d = draft();
    const checks = result && !result.errors.length ? result.checks : data.checks;
    const shown = d && result ? result.text : r.text;
    clear(side,
      h('section.card', h('div.cardHead', h('h2', icon('shield'), 'Consistency'), h('span.muted', checks.length ? `${checks.length} to check` : 'No inconsistency found')),
        checks.length ? h('ul.metaChecks', checks.map(c => h('li', h('button', { onclick: () => select(c.record) }, icon('alert'), h('span', h('strong', 'LR' + c.record), ' ', c.message))))) : null),
      h('section.card.metaPreview', h('div.cardHead', h('h2', icon('file'), 'Archive text'),
        h('span.muted', d && !result ? 'checking…' : d && !shown ? 'values to correct' : shown !== r.source_text ? 'compared with the source file' : 'as in the source file')),
      h('pre.archiveText', diff(r.source_text, d && !shown ? r.text : shown).map(([kind, line]) => h('span', { class: kind }, (kind === 'add' ? '+' : kind === 'del' ? '−' : ' ') + line + '\n')))),
      r.last_edit ? h('section.card', h('div.cardHead', h('h2', icon('history'), 'Last change'), h('span.spacer'),
        locked() ? null : h('button.small', { onclick: () => undoRevision(r.last_edit.revision) }, icon('undo'), 'Undo')),
      h('p.small', `r${r.last_edit.revision} · ${r.last_edit.operator} · ${r.last_edit.created_at.slice(0, 16).replace('T', ' ')} UTC`, r.last_edit.comment ? ` — ${r.last_edit.comment}` : '')) : null);
  }

  load();
  return {
    update: changed => {
      if (!store.session) return;
      if (changed.has('session') && data?.revision !== store.session.revision || changed.has('workspaceId')) load();
      else if (changed.has('catalogue') && data) renderForm();
    },
    unmount: () => { generation++; clearTimeout(previewTimer); },
  };
}

/** Line diff (longest common subsequence); the records are short. */
function diff(before, after) {
  const a = before ? before.split('\n') : [], b = after ? after.split('\n') : [];
  const n = a.length, m = b.length, length = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) length[i][j] = a[i] === b[j] ? length[i + 1][j + 1] + 1 : Math.max(length[i + 1][j], length[i][j + 1]);
  const out = [];
  let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) { out.push(['same', a[i]]); i++; j++; }
    else if (i < n && (j === m || length[i + 1][j] >= length[i][j + 1])) out.push(['del', a[i++]]);
    else out.push(['add', b[j++]]);
  }
  return out;
}
