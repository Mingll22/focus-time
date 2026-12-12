'use strict';

const focusDesktop = typeof window !== 'undefined' && Boolean(window.__TAURI__?.core);
if (focusDesktop) document.documentElement.dataset.desktop = '';
function focusWindowReady() {
  if (!focusDesktop || window.focusStartupFailed) return;
  const dark = document.documentElement.dataset.theme === 'dark';
  void window.__TAURI__.core.invoke('desktop_ready', {dark}).catch(error => {
    console.error(focusText("显示 Focus Time 窗口失败"), error);
  });
}
function focusImageUrl(path) {
  return focusDesktop && path?.startsWith('/api/draft/images/')
    ? 'http://focus-image.localhost' + path
    : path;
}
function focusBlobBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error);
    reader.onload = () => resolve(reader.result.split(',', 2)[1]);
    reader.readAsDataURL(blob);
  });
}
async function focusFetch(path, options = {}) {
  if (!focusDesktop) return fetch(path, options);
  options.signal?.throwIfAborted();
  const headers = new Headers(options.headers);
  const binary = options.body instanceof Blob;
  let body = options.body ?? null;
  if (binary) {
    body = await focusBlobBase64(options.body);
  }
  options.signal?.throwIfAborted();
  const request = window.__TAURI__.core.invoke('desktop_request', {request:{
    url:path, method:options.method || 'GET', mime:headers.get('Content-Type'),
    body, binary,
  }});
  let abort;
  try {
    const operation = options.signal ? Promise.race([request, new Promise((resolve, reject) => {
      abort = () => reject(options.signal.reason);
      options.signal.addEventListener('abort', abort, {once:true});
    })]) : request;
    const reply = await operation;
    return new Response(reply.binary ? Uint8Array.from(atob(reply.body), character => character.charCodeAt(0)) : reply.body, {
      status:reply.status, headers:{'Content-Type':reply.mime},
    });
  } finally {
    if (abort) options.signal.removeEventListener('abort', abort);
  }
}
