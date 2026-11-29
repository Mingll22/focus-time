'use strict';

const draftImageTypes = {
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', bmp: 'image/bmp',
};

function draftPath(line) {
  const candidate = line.trim().replace(/^"([^"]+)"$/, '$1');
  let filename = candidate;
  if (/^file:\/\/\//i.test(candidate)) {
    try { filename = decodeURIComponent(candidate.slice(7)); }
    catch { return null; }
  }
  if (!(/^[A-Za-z]:[\\/]/.test(filename) || /^\/(?!\/)/.test(filename))) return null;
  return Object.hasOwn(draftImageTypes, filename.split('.').pop().toLowerCase()) ? candidate : null;
}

const screenshotDay = new Intl.DateTimeFormat('en-CA', {
  timeZone:'Asia/Shanghai', year:'numeric', month:'2-digit', day:'2-digit',
});

function mergeScreenshotPage(records, page, {more, retainOlder}) {
  if (more) return new Map([...records, ...page.items.map(item => [item.id, item])]);
  const items = new Map(page.items.map(item => [item.id, item]));
  if (retainOlder && page.next_before != null && page.items.length) {
    const cutoff = page.items.at(-1).created_at;
    for (const [id, item] of records) {
      if (!items.has(id) && item.created_at <= cutoff) items.set(id, item);
    }
  }
  return items;
}

function mountScreenshotTimeline(root, {request, notify, escapeHTML, emptyState, timeText}) {
  const elements = new Map([...root.querySelectorAll('[id^=screenshot-]')].map(element => [element.id, element]));
  const get = id => elements.get('screenshot-' + id);
  const list = get('list');
  const note = get('note');
  const edits = new Map();
  const picked = new Set();
  const saving = new Set();
  let records = new Map();
  let active = null;
  let nextBefore = null;
  let loadedExtra = false;
  let pendingPage;
  let mutation = 0;
  let importBusy = false;
  let selectionBusy = false;
  let deleting = false;
  let native = {};
  let renderedList;

  const post = (operation, body) => request('/api/draft/timeline/' + operation, {
    method:'POST', body:JSON.stringify(body),
  });
  const dayName = item => screenshotDay.format(item.created_at * 1000);
  const ordered = () => [...records.values()].sort((a,b) => b.created_at-a.created_at);

  function showNative(status) {
    native = status;
    const hint = get('shortcut'), state = get('native-status');
    hint.hidden = !native.hotkey_registered;
    hint.textContent = native.hotkey || '';
    hint.title = 'Windows 截图快捷键';
    state.hidden = !native.error;
    state.textContent = native.error || '';
    paintActions();
  }

  function paintActions() {
    const item = records.get(active);
    get('picked').textContent = '已选 ' + picked.size + ' 张';
    get('copy-batch').disabled = !picked.size || !native.available || selectionBusy;
    get('export').disabled = !picked.size || selectionBusy;
    get('copy').disabled = !item || !native.available || selectionBusy || deleting || saving.has(active);
    get('delete').disabled = !item || deleting || selectionBusy || saving.has(active);
    get('save').disabled = !item || !edits.has(active) || saving.has(active) || deleting;
    get('import').disabled = importBusy;
    get('refresh').disabled = Boolean(pendingPage);
    get('more').hidden = nextBefore == null;
    get('more').disabled = Boolean(pendingPage);
  }

  function paintList() {
    const focused = list.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    let date;
    let markup = '';
    for (const item of ordered()) {
      const currentDay = dayName(item);
      if (currentDay !== date) {
        if (date) markup += '</ul></section>';
        markup += `<section class="screenshot-day"><h2>${escapeHTML(currentDay)}</h2><ul>`;
        date = currentDay;
      }
      const id = escapeHTML(item.id);
      const time = escapeHTML(timeText(item.created_at));
      const label = escapeHTML(item.name);
      markup += `<li class="screenshot-row${item.id===active?' active':''}">
        <input type="checkbox" data-pick="${id}" data-focus="pick-${id}"
          aria-label="勾选 ${time} ${label}" ${picked.has(item.id)?'checked':''}>
        <button type="button" class="screenshot-record" data-node="${id}" data-focus="node-${id}"
          ${item.id===active?'aria-current="true"':''}>
          <img src="${escapeHTML(item.url)}" alt="" loading="lazy">
          <span class="screenshot-row-text">
            <time datetime="${new Date(item.created_at*1000).toISOString()}">${time}</time>
            <span>${escapeHTML(item.note || item.name)}</span>
          </span>
        </button>
      </li>`;
    }
    if (date) markup += '</ul></section>';
    else if (!pendingPage) markup = emptyState('暂无截图','可用全局快捷键截图，也可导入本地图片。','camera');
    if (renderedList === markup) return;
    renderedList = markup;
    list.innerHTML = markup;
    if (focused) [...list.querySelectorAll('[data-focus]')].find(element => element.dataset.focus === focused)?.focus({preventScroll:true});
  }

  function paintDetail() {
    const item = records.get(active);
    get('detail-empty').hidden = Boolean(item);
    get('detail-content').hidden = !item;
    if (!item) return;

    const shown = get('preview');
    if (shown.getAttribute('src') !== item.url) {
      shown.src = item.url;
      shown.alt = item.name;
      get('original').href = item.url;
    }
    const timestamp = get('detail-time');
    timestamp.dateTime = new Date(item.created_at * 1000).toISOString();
    timestamp.textContent = dayName(item) + ' · ' + timeText(item.created_at);
    const value = edits.get(active) ?? item.note;
    if (note.value !== value) note.value = value;
    note.disabled = saving.has(active) || deleting;
    get('note-status').textContent = saving.has(active) ? '正在保存…' : edits.has(active) ? '备注尚未保存' : '';
  }

  function paint() {
    paintList();
    paintDetail();
    paintActions();
  }

  function loadPage(more = false) {
    if (pendingPage) return pendingPage;
    if (more && nextBefore == null) return Promise.resolve();
    const listState = get('list-state');
    if (!records.size) listState.textContent = '正在读取截图…';
    const url = '/api/draft/timeline' + (more ? '?before=' + encodeURIComponent(nextBefore) : '');
    const requestedMutation = mutation;
    pendingPage = request(url).then(data => {
      if (requestedMutation !== mutation) return;
      records = mergeScreenshotPage(records, data, {more, retainOlder:loadedExtra});
      if (more || !loadedExtra || data.next_before == null) nextBefore = data.next_before;
      loadedExtra = (more || loadedExtra) && records.size > data.items.length;
      if (!records.has(active)) active = records.keys().next().value ?? null;
      for (const id of picked) if (!records.has(id)) picked.delete(id);
      const archive = get('legacy');
      archive.hidden = !data.legacy_text_url;
      if (data.legacy_text_url) archive.href = data.legacy_text_url;
      showNative(data.native);
      listState.textContent = '';
    }).catch(error => {
      listState.textContent = '截图读取失败。' + error.message;
    }).finally(() => {
      pendingPage = null;
      paint();
    });
    paintActions();
    return pendingPage;
  }

  async function runSelection(ids, operation) {
    if (!ids.length || selectionBusy) return;
    if (ids.some(id => edits.has(id))) {
      notify('请先保存所选截图的备注', true);
      return;
    }
    selectionBusy = true;
    paintActions();
    try {
      if (operation === 'copy') {
        await post('copy', {ids});
        notify(ids.length===1?'已复制截图和备注':'已按勾选顺序复制 ' + ids.length + ' 张截图');
      } else {
        const response = await fetch('/api/draft/timeline/export', {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ids}),
          signal:AbortSignal.timeout(30000),
        });
        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          throw new Error(error.error || '导出失败');
        }
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = url;
        link.download = 'focus-time-screenshots.html';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        notify('已导出 ' + ids.length + ' 张截图');
      }
    } catch (error) {
      notify((operation==='copy'?'复制失败。':'导出失败。') + error.message, true);
    } finally {
      selectionBusy = false;
      paintActions();
    }
  }

  async function importPictures(files, paths = []) {
    if (importBusy || (!files.length && !paths.length)) return;
    importBusy = true;
    paintActions();
    const imported = [], errors = [];
    for (const file of files) {
      const type = draftImageTypes[file.name.split('.').pop().toLowerCase()] || file.type;
      try {
        if (!Object.values(draftImageTypes).includes(type)) throw new Error('不支持的图片类型');
        imported.push(await request('/api/draft/import?name=' + encodeURIComponent(file.name), {
          method:'POST', body:file, headers:{'Content-Type':type},
        }));
      } catch (error) { errors.push(file.name + '（' + error.message + '）'); }
    }
    for (const path of paths) {
      try {
        imported.push(await request('/api/draft/import', {method:'POST', body:JSON.stringify({path})}));
      } catch (error) { errors.push(error.message); }
    }
    if (imported.length) {
      await pendingPage;
      await loadPage();
      const last = imported.at(-1);
      if (records.has(last.id)) active = last.id;
      paint();
    }
    if (errors.length) notify('图片导入失败。' + errors.join('；'), true);
    else notify('已导入 ' + imported.length + ' 张图片');
    importBusy = false;
    paintActions();
  }

  list.addEventListener('click', event => {
    const row = event.target.closest('[data-node]');
    if (!row) return;
    active = row.dataset.node;
    paint();
    if (matchMedia('(max-width: 780px)').matches) get('detail').scrollIntoView({block:'start'});
  });
  list.addEventListener('change', event => {
    const checkbox = event.target;
    const id = checkbox.dataset.pick;
    if (!id) return;
    if (checkbox.checked && picked.size >= 256) {
      checkbox.checked = false;
      notify('单次最多勾选 256 张截图', true);
      return;
    }
    if (checkbox.checked) picked.add(id);
    else picked.delete(id);
    paintActions();
  });

  note.addEventListener('input', () => {
    if (note.value === records.get(active)?.note) edits.delete(active);
    else edits.set(active, note.value);
    paintDetail();
    paintActions();
  });
  get('note-form').addEventListener('submit', async event => {
    event.preventDefault();
    const id = active;
    if (get('save').disabled) return;
    saving.add(id);
    paint();
    try {
      const item = await post('note', {id, note:edits.get(id)});
      mutation++;
      records.set(id, item);
      edits.delete(id);
      notify('备注已保存');
    } catch (error) {
      notify('备注保存失败。' + error.message, true);
    } finally {
      saving.delete(id);
      paint();
    }
  });

  get('delete').addEventListener('click', async () => {
    const id = active;
    if (get('delete').disabled || !window.confirm('删除这张截图和备注？本机图片文件也会移除。')) return;
    deleting = true;
    paint();
    try {
      await post('delete', {id});
      mutation++;
      const visible = ordered();
      const index = visible.findIndex(item => item.id === id);
      records.delete(id);
      picked.delete(id);
      edits.delete(id);
      if (active === id) active = visible[index + 1]?.id ?? visible[index - 1]?.id ?? null;
      notify('截图和备注已删除');
    } catch (error) {
      notify('删除失败。' + error.message, true);
    } finally {
      deleting = false;
      paint();
      if (!records.size && nextBefore != null) void loadPage(true);
    }
  });

  get('copy').addEventListener('click', () => void runSelection([active], 'copy'));
  get('copy-batch').addEventListener('click', () => void runSelection([...picked], 'copy'));
  get('export').addEventListener('click', () => void runSelection([...picked], 'export'));
  get('refresh').addEventListener('click', () => void loadPage());
  get('more').addEventListener('click', () => void loadPage(true));
  get('import').addEventListener('click', () => get('files').click());
  get('files').addEventListener('change', event => {
    const files = [...event.target.files];
    event.target.value = '';
    void importPictures(files);
  });

  // Timeline and note can coexist without interpreting pasted note text as an image path.
  document.addEventListener('paste', event => {
    if (!list.isConnected || event.target.closest?.('input, textarea, [contenteditable]')) return;
    const data = event.clipboardData;
    if (!data) return;
    const files = [...data.files];
    const paths = data.getData('text/plain').split(/\r?\n/).map(draftPath).filter(Boolean);
    if (!files.length && !paths.length) return;
    event.preventDefault();
    void importPictures(paths.length ? [] : files, paths);
  });
  const refreshVisible = () => {
    if (list.isConnected && !document.hidden) void loadPage();
  };
  window.addEventListener('focus', refreshVisible);
  document.addEventListener('visibilitychange', refreshVisible);
  window.addEventListener('beforeunload', event => {
    if (!edits.size) return;
    event.preventDefault();
    event.returnValue = '';
  });

  void loadPage();
  return {refresh:loadPage, showNative};
}

function mountHotkeySettings(form, {request, onUpdate}) {
  const input = form.querySelector('#screenshot-hotkey');
  const button = document.querySelector('[form="hotkey-form"]');
  const current = form.querySelector('#hotkey-current');
  const feedback = form.querySelector('#hotkey-feedback');

  function showStatus(status) {
    input.value = status.hotkey;
    current.textContent = status.hotkey_registered
      ? '当前生效 · ' + status.hotkey
      : '当前未注册 · ' + status.hotkey;
    input.disabled = button.disabled = !status.hotkey_configurable;
    onUpdate(status);
  }

  function showFeedback(message, error = false) {
    feedback.textContent = message;
    feedback.classList.toggle('error', error);
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const hotkey = input.value;
    input.disabled = button.disabled = true;
    showFeedback('正在应用…');
    try {
      showStatus(await request('/api/draft/hotkey', {method:'POST', body:JSON.stringify({hotkey})}));
      showFeedback('已保存并生效');
    } catch (error) {
      input.disabled = button.disabled = false;
      showFeedback(error.message, true);
      input.focus();
    }
  });

  void request('/api/draft/hotkey').then(status => {
    showStatus(status);
    if (!status.hotkey_registered) {
      showFeedback(status.error || '当前服务未启用截图快捷键', Boolean(status.error));
    }
  }).catch(error => {
    current.textContent = '无法读取截图快捷键';
    showFeedback(error.message, true);
  });
}

if (typeof module !== 'undefined') module.exports = {draftPath, mergeScreenshotPage};
