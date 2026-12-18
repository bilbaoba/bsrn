// HTTP access to the local Studio API. Requests are scoped to the active workspace.
import { store } from './store.js';

let token = null;
export const setToken = t => { token = t; };

function scoped(url) {
  if (!store.workspaceId || url.startsWith('/api/library') || url.startsWith('/api/import')) return url;
  return url + (url.includes('?') ? '&' : '?') + 'workspace=' + encodeURIComponent(store.workspaceId);
}

async function request(url, options = {}) {
  const response = await fetch(scoped(url), options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const error = new Error(body.error || response.statusText);
    error.status = response.status;
    error.code = body.code;
    throw error;
  }
  return response;
}

export const get = async url => (await request(url)).json();

export const post = async (url, body) => (await request(url, {
  method: 'POST', headers: { 'Content-Type': 'application/json', 'x-studio-token': token }, body: JSON.stringify(body),
})).json();

export const remove = async url => (await request(url, { method: 'DELETE', headers: { 'x-studio-token': token } })).json();

/** Import one archive and return its result: imported, existing or rejected. */
export async function upload(file) {
  let content;
  // Read first: a file moved since it was chosen would otherwise look like a server failure.
  try { content = await file.arrayBuffer(); }
  catch { return { filename: file.name, status: 'rejected', error: 'This file can no longer be read' }; }
  const form = new FormData();
  form.append('files', new Blob([content]), file.name);
  const body = await (await request('/api/import', { method: 'POST', headers: { 'x-studio-token': token }, body: form })).json();
  return body.results[0];
}

/** Download a server-generated file (report, archive, export) under its server name. */
export async function download(url, { method = 'GET', body } = {}) {
  const options = method === 'POST'
    ? { method, headers: { 'Content-Type': 'application/json', 'x-studio-token': token }, body: JSON.stringify(body) }
    : {};
  const response = await request(url, options);
  const blob = await response.blob();
  const name = (response.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'bsrn-export';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  return name;
}

export const workspaceUrl = url => scoped(url);
