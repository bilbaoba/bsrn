// Small DOM helpers shared by every view: element factory, icons, toast, dialogs.

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

/** h('button.primary', {onclick, title}, 'Text', child) — class shorthand after the tag. */
export function h(spec, props, ...children) {
  if (props === null || typeof props !== 'object' || props instanceof Node || Array.isArray(props)) {
    children.unshift(props);
    props = {};
  }
  const [tag, ...classes] = spec.split('.');
  const el = document.createElement(tag || 'div');
  if (classes.length) el.className = classes.join(' ');
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === 'class') el.className = [el.className, value].filter(Boolean).join(' ');
    else if (key === 'dataset') Object.assign(el.dataset, value);
    else if (key === 'style' && typeof value === 'object') Object.assign(el.style, value);
    else if (key === 'html') el.innerHTML = value;
    else if (key.startsWith('on') && typeof value === 'function') el.addEventListener(key.slice(2), value);
    else if (key in el && typeof value !== 'string') el[key] = value;
    else el.setAttribute(key, value === true ? '' : value);
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === undefined || child === null || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

export function clear(el, ...children) {
  el.replaceChildren();
  append(el, children);
  return el;
}

// Stroke icons (24×24). Kept minimal and local: no external icon font or CDN.
const PATHS = {
  library: 'M4 6c0-2 16-2 16 0v12c0 2-16 2-16 0zM4 6c0 2 16 2 16 0M4 12c0 2 16 2 16 0',
  calendar: 'M4 6h16v14H4zM4 10h16M8 3v5M16 3v5',
  pulse: 'M2 12h4l3-8 4 16 3-8h6',
  chart: 'M4 20V12M10 20V7M16 20V3M2 22h20',
  layers: 'M12 3 2 8l10 5 10-5zM2 13l10 5 10-5M2 17.5l10 5 10-5',
  report: 'M6 2h9l5 5v15H6zM15 2v5h5M9 13h8M9 17h8',
  settings: 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19 12l2-1-1-3-2 .2-1.3-1.3L17 5l-3-1-1 2h-2L10 4 7 5l.3 1.9L6 8.2 4 8l-1 3 2 1-.1 1.8L3 15l1 3 2-.2 1.3 1.3L7 21l3 1 1-2h2l1 2 3-1-.3-1.9 1.3-1.3 2 .2 1-3-2-1z',
  help: 'M12 22a10 10 0 1 1 0-20 10 10 0 0 1 0 20zM9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17h.01',
  check: 'M4 12.5 9.5 18 20 6',
  x: 'M6 6l12 12M18 6 6 18',
  alert: 'M12 3 2 20h20zM12 10v4M12 17h.01',
  info: 'M12 22a10 10 0 1 1 0-20 10 10 0 0 1 0 20zM12 11v6M12 7h.01',
  left: 'M15 5l-7 7 7 7',
  right: 'M9 5l7 7-7 7',
  down: 'M5 9l7 7 7-7',
  up: 'M5 15l7-7 7 7',
  undo: 'M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3',
  redo: 'M15 14l5-5-5-5M20 9H10a6 6 0 0 0 0 12h3',
  download: 'M12 3v12M7 10l5 5 5-5M4 20h16',
  upload: 'M12 16V4M7 9l5-5 5 5M4 20h16',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14',
  open: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
  search: 'M11 18a7 7 0 1 1 0-14 7 7 0 0 1 0 14zM16 16l5 5',
  pin: 'M12 22s7-7 7-12a7 7 0 0 0-14 0c0 5 7 12 7 12zM12 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
  file: 'M6 2h9l5 5v15H6zM15 2v5h5',
  folder: 'M3 5h6l2 3h10v12H3z',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0',
  flag: 'M5 21V4M5 4h11l-2 4 2 4H5',
  note: 'M5 4h14v12l-4 4H5zM15 20v-4h4',
  zoom: 'M11 18a7 7 0 1 1 0-14 7 7 0 0 1 0 14zM16 16l5 5M8 11h6M11 8v6',
  select: 'M4 5v14M20 5v14M4 12h16M8 8l-4 4 4 4M16 8l4 4-4 4',
  target: 'M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18zM12 16a4 4 0 1 1 0-8 4 4 0 0 1 0 8zM12 12h.01',
  expand: 'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5',
  history: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 3',
  eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  shield: 'M12 2 4 5v6c0 5 3.5 9.5 8 11 4.5-1.5 8-6 8-11V5z',
  play: 'M7 4l13 8-13 8z',
  menu: 'M4 6h16M4 12h16M4 18h16',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
};

export function icon(name, cls = '') {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('class', 'icon ' + cls);
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', PATHS[name] || '');
  svg.append(path);
  return svg;
}

let toastTimer;
export function toast(message, kind = 'info') {
  const el = $('#toast');
  el.hidden = false;
  el.className = 'toast ' + kind;
  el.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, kind === 'error' ? 7000 : 3500);
}

/** Small button copying a text that is displayed shortened. */
export function copyButton(text, label) {
  return h('button.iconButton.small', { title: label, 'aria-label': label, onclick: async () => {
    try { await navigator.clipboard.writeText(text); toast('Copied'); } catch { toast('The browser refused to copy', 'error'); }
  } }, icon('copy'));
}

/** Modal dialog. Resolves with the value passed to close(), or null on cancel.
 *  `beforeClose` may return false to keep it open when the operator cancels. */
export function modal({ title, subtitle, body, actions = [], className = '', beforeClose = () => true }) {
  const dlg = h('dialog.modal', { class: className });
  let resolve;
  const done = new Promise(r => { resolve = r; });
  const close = value => { if (dlg.open) dlg.close(); dlg.remove(); resolve(value ?? null); };
  const cancel = () => { if (beforeClose()) close(null); };
  const head = h('header.modalHead',
    h('div', h('h2', title), subtitle ? h('p.muted', subtitle) : null),
    h('button.iconButton', { title: 'Close', 'aria-label': 'Close', onclick: cancel }, icon('x')));
  const foot = actions.length ? h('footer.modalFoot', actions.map(a => h('button', {
    class: a.kind || '', disabled: a.disabled, onclick: () => (a.onclick ? a.onclick(close) : close(a.value)),
  }, a.icon ? icon(a.icon) : null, a.label))) : null;
  dlg.append(head, h('div.modalBody', body), foot || '');
  dlg.addEventListener('cancel', e => { e.preventDefault(); cancel(); });
  dlg.addEventListener('close', () => close(null)); // browsers close it on a repeated Esc, whatever the page asks
  document.body.append(dlg);
  dlg.showModal();
  return { el: dlg, close, done };
}

/** Ask for a required or optional text (e.g. a scientific justification). */
export function promptText({ title, subtitle, label, placeholder = '', required = true, confirm = 'Confirm', kind = 'primary' }) {
  const area = h('textarea', { rows: 3, maxlength: 4000, placeholder });
  const m = modal({
    title, subtitle,
    body: h('label.field', h('span', label), area),
    actions: [
      { label: 'Cancel', value: null },
      { label: confirm, kind, onclick: close => {
        if (required && !area.value.trim()) { area.focus(); area.classList.add('invalid'); return; }
        close(area.value.trim());
      } },
    ],
  });
  setTimeout(() => area.focus(), 0);
  return m.done;
}

export function confirmAction({ title, subtitle, body, confirm = 'Confirm', kind = 'primary', icon: ic }) {
  return modal({ title, subtitle, body, actions: [
    { label: 'Cancel', value: false }, { label: confirm, kind, icon: ic, value: true },
  ] }).done;
}

export function isTyping(target) {
  return ['INPUT', 'SELECT', 'TEXTAREA'].includes(target?.tagName) || target?.isContentEditable;
}
