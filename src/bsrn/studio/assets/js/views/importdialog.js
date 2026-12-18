// Import dialog — choose files or folders, then import them one request at a time:
// the progress is the real one, and an interruption keeps what is already imported.
import { h, clear, icon, modal, toast } from '../core/dom.js';
import * as api from '../core/api.js';
import { loadCatalogue } from '../core/actions.js';
import { fmt } from '../core/qc.js';

const NAME = /^([a-z]{3})(0[1-9]|1[0-2])(\d{2})\.dat(\.gz)?$/i;
const DETAILED = 6; // up to this many accepted files, their details are shown unfolded
const UNFOLDED = 36; // up to this many chosen files, every year is shown unfolded

const plural = (n, word) => `${fmt(n)} ${word}${n > 1 ? 's' : ''}`;

const size = list => `${(list.reduce((a, x) => a + x.file.size, 0) / 1048576).toFixed(1)} MiB`;
const RECENT = 8; // files whose duration gives the remaining time

/** Remaining time from the durations (ms) of the files already processed, in words.
 *  Only recent files count: those already in the library go much faster than new ones. */
export function remainingTime(durations, left) {
  if (durations.length < 2 || !left) return '';
  const recent = durations.slice(-RECENT);
  const seconds = recent.reduce((a, b) => a + b, 0) / recent.length * left / 1000;
  if (seconds <= 55) return `about ${Math.max(5, Math.ceil(seconds / 5) * 5)} s left`;
  const minutes = Math.max(1, Math.round(seconds / 60));
  return `about ${minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`} left`;
}

const groupBy = (list, key) => [...new Set(list.map(key))].map(k => [k, list.filter(x => key(x) === k)]);

/** A chosen file. Its name gives the station and the month; it is imported if `selected`. */
function chosenFile(file, path) {
  const [, station, month, yy] = file.name.match(NAME);
  return { file, path, selected: true, station: station.toUpperCase(), year: `${+yy >= 91 ? 19 : 20}${yy}`, month };
}
const sortKey = x => `${x.station}${x.year}${x.month} ${x.path}`;

/** Every file of the dropped files and folders, subfolders included. */
async function droppedFiles(dataTransfer) {
  // Entries must be read before the first await: the browser then empties the list.
  const entries = [...dataTransfer.items].map(i => i.webkitGetAsEntry?.()).filter(Boolean);
  const found = [];
  async function walk(entry) {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      found.push({ file, path: entry.fullPath.replace(/^\//, '') });
      return;
    }
    const reader = entry.createReader();
    for (;;) { // a folder is returned in batches, until an empty one
      const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) return;
      for (const child of batch) await walk(child);
    }
  }
  for (const entry of entries) await walk(entry);
  return found;
}

/** Open the dialog. `open` receives the imported workspace the operator wants to review. */
export function importDialog({ open }) {
  let items = [], results = [], failure = null;
  let running = false, stopping = false;
  const ignored = new Set();

  const picker = props => h('input', { type: 'file', multiple: true, hidden: true, ...props, onchange: e => {
    const chosen = [...e.target.files].map(file => ({ file, path: file.webkitRelativePath || file.name }));
    e.target.value = ''; // the same choice can be made again
    add(chosen);
  } });
  const files = picker({ accept: '.dat,.gz', 'aria-label': 'Files' });
  const folder = picker({ webkitdirectory: true, 'aria-label': 'Folder' });
  const zone = h('div.dropZone', {
    ondragover: e => { e.preventDefault(); zone.classList.add('over'); }, ondragleave: () => zone.classList.remove('over'),
    ondrop: async e => {
      e.preventDefault(); zone.classList.remove('over');
      try { add(await droppedFiles(e.dataTransfer)); } catch (error) { clear(report, h('p.errorText', `This folder cannot be read: ${error.message}`)); }
    },
  }, files, folder, icon('upload', 'big'), h('strong', 'Drop files or folders here'),
  h('div.dropChoices', h('button', { onclick: () => files.click() }, icon('file'), 'Choose files'),
    h('button', { onclick: () => folder.click() }, icon('folder'), 'Choose a folder')));
  const selected = () => items.filter(x => x.selected);
  const selection = h('div'), report = h('div.importResults', { role: 'status' });
  const submitLabel = h('span'), submit = h('button.primary', { onclick: run }, icon('upload'), submitLabel);
  const chooser = h('div', zone, selection, submit);

  const count = h('strong'), eta = h('span.muted'), current = h('span.muted'), bar = h('progress', { 'aria-label': 'Import progress' });
  const stop = h('button', { onclick: requestStop }, 'Stop');
  const progress = h('div.importProgress', { hidden: true }, h('div', count, eta, h('span.spacer'), stop), bar, current);

  function add(chosen) {
    const id = item => [item.path, item.file.size, item.file.lastModified].join('|');
    const known = new Set(items.map(id));
    for (const item of chosen) {
      if (!NAME.test(item.file.name)) ignored.add(item.path);
      else if (!known.has(id(item))) { known.add(id(item)); items.push(chosenFile(item.file, item.path)); }
    }
    items.sort((a, b) => sortKey(a).localeCompare(sortKey(b)));
    results = []; failure = null;
    clear(report);
    renderSelection();
  }

  /** The chosen files by station and year. A box applies to its file, its year or its station. */
  function renderSelection() {
    const refreshers = [];
    const total = h('strong'), detail = h('span.muted');
    const refresh = () => {
      const chosen = selected(), stations = new Set(chosen.map(x => x.station));
      total.textContent = chosen.length === items.length ? plural(items.length, 'file') : `${fmt(chosen.length)} of ${plural(items.length, 'file')} selected`;
      detail.textContent = chosen.length ? ` · ${plural(stations.size, 'station')} · ${size(chosen)}` : '';
      submit.disabled = !chosen.length;
      submitLabel.textContent = 'Validate & import' + (chosen.length ? ` ${plural(chosen.length, 'file')}` : '');
      refreshers.forEach(f => f());
    };
    const box = (list, label) => {
      const input = h('input', { type: 'checkbox', 'aria-label': label, onchange: () => { list.forEach(x => { x.selected = input.checked; }); refresh(); } });
      refreshers.push(() => {
        const n = list.filter(x => x.selected).length;
        input.checked = n === list.length;
        input.indeterminate = n > 0 && n < list.length;
      });
      return input;
    };
    const group = (cls, name, list, open, content) => {
      const count = h('span.muted');
      refreshers.push(() => {
        const chosen = list.filter(x => x.selected);
        count.textContent = (chosen.length < list.length ? `${fmt(chosen.length)} of ` : '') + plural(list.length, 'file')
          + (chosen.length ? ` · ${size(chosen)}` : '');
      });
      return h('details.' + cls, { open }, h('summary', icon('down', 'chev'), box(list, `Import ${name}`), h('strong', name.split(' ').at(-1)), count), content);
    };
    const fileRow = (x, siblings) => {
      const same = siblings.filter(y => y.month === x.month).length > 1; // the folder tells them apart
      const row = h('li', h('label', { title: x.path }, box([x], `Import ${x.path}`), h('span.fileName', x.file.name), h('small', size([x])),
        same ? h('small.samePath', `Same month twice · ${x.path}`) : null));
      refreshers.push(() => row.classList.toggle('off', !x.selected));
      return row;
    };
    zone.classList.toggle('compact', items.length > 0);
    clear(selection,
      items.length ? h('div.selectionHead', total, detail, h('span.spacer'),
        h('button.small', { onclick: () => { items = []; ignored.clear(); renderSelection(); } }, 'Clear')) : null,
      items.length ? h('div.selectionList', groupBy(items, x => x.station).map(([station, files]) =>
        group('pickStation', station, files, true, groupBy(files, x => x.year).map(([year, list]) =>
          group('pickYear', `${station} ${year}`, list, items.length <= UNFOLDED, h('ul.fileList', list.map(x => fileRow(x, list)))))))) : null,
      ignored.size ? h('p.muted', { title: [...ignored].slice(0, 20).join('\n') },
        `${plural(ignored.size, 'other file')} ignored: the name is not XXXMMYY.dat or XXXMMYY.dat.gz.`) : null);
    refresh();
  }

  function requestStop() {
    stopping = true;
    stop.disabled = true;
    stop.textContent = 'Stopping after this file…';
    eta.textContent = '';
  }

  async function run() {
    running = true; stopping = false;
    chooser.hidden = true; progress.hidden = false;
    stop.disabled = false; stop.textContent = 'Stop';
    clear(report);
    const total = selected().length;
    const durations = [];
    let done = 0;
    bar.max = total; bar.value = 0;
    try {
      if (failure) await loadCatalogue(); // Studio may have restarted, with another session token
      failure = null;
      for (const item of selected()) {
        if (stopping) break;
        const { file, path } = item, started = performance.now();
        const time = remainingTime(durations, total - done);
        eta.textContent = time && ` · ${time}`;
        count.textContent = `Importing file ${fmt(done + 1)} of ${fmt(total)}`;
        current.textContent = `${path} · validation and automatic QC`;
        try {
          results.push(await api.upload(file));
        } catch (e) {
          // Only a refusal of this file lets the others go on: no answer, or no access, stops the import.
          if (!e.status || e.status === 401 || e.status === 403) throw e;
          results.push({ filename: file.name, status: 'rejected', error: e.message });
        }
        items.splice(items.indexOf(item), 1);
        durations.push(performance.now() - started);
        bar.value = ++done;
      }
      stop.disabled = true;
      count.textContent = 'Updating the library';
      eta.textContent = '';
      current.textContent = '';
      await loadCatalogue();
    } catch (e) {
      failure = e;
    }
    running = false;
    progress.hidden = true; chooser.hidden = false;
    ignored.clear();
    if (!selected().length) items = []; // finished: the files left out are forgotten
    renderSelection();
    renderReport();
    if (!m.el.isConnected) toast(`Import ${items.length ? 'stopped' : 'finished'} · ${summary()}`, failure ? 'error' : 'info');
  }

  function summary() {
    const n = status => results.filter(x => x.status === status).length;
    return [[n('imported'), 'imported'], [n('existing'), 'already in the library'], [n('rejected'), 'rejected'], [selected().length, 'not processed']]
      .filter(([value]) => value).map(([value, label]) => `${fmt(value)} ${label}`).join(' · ');
  }

  function renderReport() {
    const rejected = results.filter(x => x.status === 'rejected'), accepted = results.filter(x => x.status !== 'rejected');
    clear(report,
      failure ? h('p.errorText', failure.status ? failure.message : 'Studio does not answer. Check that it is still running, then import the remaining files.') : null,
      h('strong', summary()),
      rejected.map(resultRow),
      accepted.length ? h('details', { open: accepted.length <= DETAILED },
        h('summary', `Details of ${plural(accepted.length, 'accepted file')}`), h('div.importResults', accepted.map(resultRow))) : null);
  }

  function resultRow(x) {
    return h('div.importResult', { class: x.status },
      h('strong', `${x.filename} · ${x.status}`),
      h('small', x.error || (x.status === 'existing' ? `Identical content; existing review preserved · SHA-256 ${x.content_sha256.slice(0, 12)}`
        : `${x.distinct_version ? 'New independent version · ' : ''}${x.validation.station} · ${fmt(x.validation.minutes)} minutes · LR${x.validation.records.join(', LR')}`
          + (x.validation.station_number_verified === false ? ' · station number not cross-checked' : ''))),
      x.id ? h('button.small', { onclick: async () => { m.close(); await open({ id: x.id }); } }, 'Open', icon('right')) : null);
  }

  renderSelection();
  const m = modal({
    title: 'Import station-to-archive files',
    className: 'wide',
    subtitle: 'Standard names XXXMMYY.dat[.gz] · complete 1-minute grid · 64 MiB per file. Folders are read with their subfolders.',
    body: h('div', chooser, progress, report),
    // Closing while importing only asks to stop: the remaining files stay listed.
    beforeClose: () => { if (running) requestStop(); return !running; },
  });
}
