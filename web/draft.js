'use strict';

const draftImageTypes = {
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', bmp: 'image/bmp',
};

function draftPath(line) {
  const candidate = line.trim().replace(/^"([^"]+)"$/, '$1');
  if (/[\r\n]/.test(candidate)) return null;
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

function screenshotDateLabel(date, today) {
  const [year, month, day] = date.split('-');
  return (year === today.slice(0, 4) ? '' : year + '年') + Number(month) + '月' + Number(day) + '日';
}

function screenshotDateHeading(date, today, yesterday) {
  const relative = date === today ? '今天' : date === yesterday ? '昨天' : '';
  return (relative ? '<span>' + relative + '</span>' : '') +
    `<time datetime="${date}">${screenshotDateLabel(date, today)}</time>`;
}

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

function mountScreenshotTimeline(root, {request, notify, escapeHTML, timeText, icon, confirmAction}) {
  const newNode = 'new';
  const blank = {note:'', url:null};
  const elements = new Map([...root.querySelectorAll('[id^=screenshot-]')].map(element => [element.id, element]));
  const get = id => elements.get('screenshot-' + id);
  const list = get('list');
  const scroll = get('scroll');
  const note = get('note');
  const preview = get('preview');
  const previewIssue = get('preview-issue');
  const previewLoading = get('preview-loading');
  const edits = new Map();
  const picked = new Set();
  const saving = new Map();
  const saveTimers = new Map();
  const noteErrors = new Set();
  let records = new Map();
  let active = null;
  let nextBefore = null;
  let loadedExtra = false;
  let pendingPage;
  let mutation = 0;
  let importBusy = false;
  let composer = {};
  let selecting = false;
  let attachment;
  let composingNote;
  let selectionBusy = false;
  let deleting = null;
  let native = {};
  let renderedList;

  const post = (operation, body) => request('/api/draft/timeline/' + operation, {
    method:'POST', body:JSON.stringify(body),
  });
  const dayName = item => screenshotDay.format(item.created_at * 1000);
  const labelTime = item => screenshotDateLabel(dayName(item), screenshotDay.format()) + ' · ' + timeText(item.created_at);
  const ordered = () => [...records.values()].sort((a,b) => b.created_at-a.created_at);
  const viewer = mountScreenshotViewer(get('viewer'), {confirmAction, onSave: async (item, png) => {
    const params = new URLSearchParams({
      id:item.id, v:new URL(item.url, location.origin).searchParams.get('v') || '0',
    });
    const saved = await request('/api/draft/timeline/image?' + params, {
      method:'POST', headers:{'Content-Type':'image/png'}, body:png,
    });
    updateMedia(saved);
  }});

  function updateMedia({id, name, url, path, windows_path}) {
    mutation++;
    if (records.has(id)) records.set(id, {...records.get(id), name, url, path, windows_path});
    paint();
  }

  function showNative(status) {
    native = status;
    const hint = get('shortcut'), state = get('native-status');
    hint.hidden = !native.hotkey_registered;
    hint.innerHTML = (native.hotkey || '').split('+').map(key => `<kbd>${escapeHTML(key)}</kbd>`).join('');
    hint.setAttribute('aria-label', 'Windows 截图快捷键 ' + (native.hotkey || ''));
    hint.title = 'Windows 截图快捷键';
    state.hidden = !native.error;
    state.textContent = native.error || '';
    paintActions();
  }

  function paintActions() {
    const item = records.get(active);
    const isNew = active === newNode;
    get('composer-row').classList.toggle('active', isNew);
    get('create').setAttribute('aria-current', isNew);
    selecting = selecting && records.size > 0;
    list.classList.toggle('is-selecting', selecting);
    const select = get('select');
    select.hidden = !records.size;
    select.setAttribute('aria-pressed', selecting);
    select.setAttribute('aria-label', selecting ? '退出批量选择' : '批量选择');
    select.querySelector('span').textContent = selecting ? '完成' : '选择';
    get('history-title').hidden = selecting;
    get('picked').hidden = !selecting;
    get('copy-batch').hidden = get('export').hidden = !selecting;
    get('picked').textContent = '已选 ' + picked.size + ' 条';
    get('copy-batch').disabled = !picked.size || !native.available || selectionBusy;
    get('export').disabled = !picked.size || selectionBusy;
    get('copy').hidden = get('delete').hidden = !item;
    get('copy').disabled = !item || !(item.url || item.note || edits.get(active)) || !native.available || selectionBusy || deleting != null;
    get('delete').disabled = !item || deleting != null || selectionBusy || importBusy;
    for (const id of ['expand', 'annotate', 'preview-open']) {
      get(id).hidden = !item?.url;
      get(id).disabled = deleting === active || !previewIssue.hidden || id === 'preview-open' && preview.hidden;
    }
    get('attach').hidden = !isNew && (!item || Boolean(item.url));
    get('attach').disabled = importBusy || deleting === active;
    get('refresh').disabled = Boolean(pendingPage);
    get('more').hidden = nextBefore == null;
    get('more').disabled = Boolean(pendingPage);
  }

  function paintList() {
    const focused = list.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    const today = screenshotDay.format();
    const yesterday = screenshotDay.format(Date.parse(today + 'T00:00:00+08:00') - 86400000);
    get('current-day').innerHTML = screenshotDateHeading(today, today, yesterday);
    let date;
    let markup = '';
    for (const item of ordered()) {
      const currentDay = dayName(item);
      if (currentDay !== date) {
        if (date) markup += '</ul></section>';
        const heading = currentDay === today ? '' :
          `<h3 class="screenshot-day-heading">${screenshotDateHeading(currentDay, today, yesterday)}</h3>`;
        markup += `<section class="screenshot-day">${heading}<ul>`;
        date = currentDay;
      }
      const id = escapeHTML(item.id);
      const time = escapeHTML(timeText(item.created_at));
      const summary = item.note.trim();
      const thumb = item.url
        ? `<span class="screenshot-thumbnail"><img src="${escapeHTML(item.url)}" alt="" loading="lazy"></span>`
        : `<span class="screenshot-thumbnail is-text">${icon('file')}</span>`;
      markup += `<li class="screenshot-row${item.id===active?' active':''}">
        <label class="screenshot-pick">
          <input type="checkbox" data-pick="${id}" data-focus="pick-${id}"
            aria-label="勾选 ${time} ${escapeHTML(summary.slice(0,70))}" ${picked.has(item.id)?'checked':''}>
        </label>
        <button type="button" class="screenshot-record" data-node="${id}" data-focus="node-${id}"
          aria-label="${item.url?'截图':'文字记录'} ${time} ${escapeHTML(summary.slice(0,70))}"
          ${item.id===active?'aria-current="true"':''}>
          ${thumb}
          <span class="screenshot-caption${summary?'':' is-empty'}">${escapeHTML(summary || '无备注')}</span>
        </button>
      </li>`;
    }
    if (date) markup += '</ul></section>';
    if (renderedList === markup) return;
    renderedList = markup;
    const scrollTop = scroll.scrollTop;
    list.innerHTML = markup;
    scroll.scrollTop = scrollTop;
    if (focused) [...list.querySelectorAll('[data-focus]')].find(element => element.dataset.focus === focused)?.focus({preventScroll:true});
  }

  function paintDetail() {
    const item = active === newNode ? blank : records.get(active);
    get('detail-content').hidden = !item;
    if (!item) return;
    get('detail').classList.toggle('is-writing', !item.url);

    if (preview.getAttribute('src') !== item.url) {
      preview.hidden = previewIssue.hidden = true;
      previewLoading.hidden = !item.url;
      if (item.url) preview.src = item.url;
      else preview.removeAttribute('src');
    }
    const isNew = active === newNode;
    get('detail-title').textContent = isNew ? '新建记录' : item.url ? '截图' : '文字记录';
    const timestamp = get('detail-time');
    timestamp.hidden = isNew;
    if (!isNew) {
      timestamp.dateTime = new Date(item.created_at * 1000).toISOString();
      timestamp.textContent = labelTime(item);
    }
    const value = edits.get(active) ?? item.note;
    if (note.value !== value) note.value = value;
    note.placeholder = isNew ? '输入文字，或粘贴图片…' : '添加备注…';
    note.disabled = deleting === active;
    const state = get('note-status');
    const failed = noteErrors.has(active);
    state.classList.toggle('error', failed);
    state.textContent = failed ? '保存失败，重新编辑可重试' :
      saving.has(active) || active === newNode && composer.pending ? '正在保存…' :
      edits.has(active) ? '待保存' : item.note.trim() ? '已保存' : '';
  }

  function paint() {
    paintList();
    paintDetail();
    paintActions();
  }

  function queueNote(id) {
    clearTimeout(saveTimers.get(id));
    if (composingNote !== id) saveTimers.set(id, setTimeout(() => void saveNote(id), 450));
  }

  function persistComposer(draft, write) {
    if (draft.pending) return draft.pending;
    draft.pending = Promise.resolve().then(write).then(item => {
      draft.id = item.id;
      mutation++;
      records.set(item.id, item);
      const updated = edits.get(newNode);
      clearTimeout(saveTimers.get(newNode));
      saveTimers.delete(newNode);
      edits.delete(newNode);
      noteErrors.delete(newNode);
      composer = {};
      const opened = active === newNode;
      if (opened) active = item.id;
      if (composingNote === newNode) composingNote = item.id;
      if (updated != null && updated !== item.note && (updated.trim() || item.note)) {
        edits.set(item.id, updated);
        queueNote(item.id);
      }
      paint();
      if (opened) scroll.scrollTop = 0;
      return item;
    }).finally(() => {
      draft.pending = null;
      paintDetail();
    });
    paintDetail();
    return draft.pending;
  }

  function saveNote(id) {
    clearTimeout(saveTimers.get(id));
    saveTimers.delete(id);
    if (saving.has(id)) return saving.get(id);
    if (!edits.has(id) || deleting === id) return Promise.resolve(true);
    const value = edits.get(id);
    if (id === newNode) {
      if (composer.pending) return composer.pending.then(() => true, () => false);
      if (!value.trim()) return Promise.resolve(true);
      const draft = composer;
      return persistComposer(draft, () => post('create', {note:value})).then(() => true, error => {
        noteErrors.add(id);
        notify('新建失败。' + error.message, true);
        paintDetail();
        return false;
      });
    }
    noteErrors.delete(id);
    const pending = post('note', {id, note:value}).then(item => {
      mutation++;
      if (records.has(id)) records.set(id, {...records.get(id), note:item.note});
      if (edits.get(id) === value) edits.delete(id);
      if (edits.has(id) && !saveTimers.has(id) && deleting !== id) queueNote(id);
      return true;
    }).catch(error => {
      noteErrors.add(id);
      notify('备注保存失败。' + error.message, true);
      return false;
    }).finally(() => {
      saving.delete(id);
      paint();
    });
    saving.set(id, pending);
    paintDetail();
    return pending;
  }

  async function flushNote(id) {
    if (id === newNode) return saveNote(id);
    while (edits.has(id) || saving.has(id)) {
      if (deleting === id || !await saveNote(id)) return false;
    }
    return true;
  }

  function loadPage(more = false) {
    if (pendingPage) return pendingPage;
    if (more && nextBefore == null) return Promise.resolve();
    const listState = get('list-state');
    if (!records.size) {
      if (!listState.classList.contains('error')) listState.textContent = '正在读取记录…';
    }
    const url = '/api/draft/timeline' + (more ? '?before=' + encodeURIComponent(nextBefore) : '');
    const requestedMutation = mutation;
    pendingPage = request(url).then(data => {
      if (requestedMutation !== mutation) return;
      records = mergeScreenshotPage(records, data, {more, retainOlder:loadedExtra});
      if (more || !loadedExtra || data.next_before == null) nextBefore = data.next_before;
      loadedExtra = (more || loadedExtra) && records.size > data.items.length;
      if (active !== newNode && !records.has(active)) active = records.keys().next().value ?? newNode;
      for (const id of picked) if (!records.has(id)) picked.delete(id);
      const archive = get('legacy');
      archive.hidden = !data.legacy_text_url;
      if (data.legacy_text_url) archive.href = data.legacy_text_url;
      showNative(data.native);
      listState.classList.remove('error');
      listState.textContent = records.size ? '' : '暂无记录';
    }).catch(error => {
      const message = '记录读取失败。' + error.message;
      if (listState.textContent !== message) notify(message, true);
      listState.classList.add('error');
      listState.textContent = message;
    }).finally(() => {
      pendingPage = null;
      paint();
    });
    paintActions();
    return pendingPage;
  }

  async function runSelection(ids, operation) {
    if (!ids.length || selectionBusy || deleting != null) return;
    selectionBusy = true;
    paintActions();
    try {
      if (!(await Promise.all(ids.map(flushNote))).every(Boolean)) return;
      if (operation === 'copy') {
        await post('copy', {ids});
        notify(ids.length===1?'已复制记录':'已按勾选顺序复制 ' + ids.length + ' 条记录');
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
        notify('已导出 ' + ids.length + ' 条记录');
      }
    } catch (error) {
      notify((operation==='copy'?'复制失败。':'导出失败。') + error.message, true);
    } finally {
      selectionBusy = false;
      paintActions();
    }
  }

  function uploadPicture(file, id, newRecord = false) {
    const type = draftImageTypes[file.name.split('.').pop().toLowerCase()] || file.type;
    if (!Object.values(draftImageTypes).includes(type)) throw new Error('不支持的图片类型');
    const params = new URLSearchParams({name:file.name});
    if (id) params.set('id', id);
    if (newRecord) params.set('new', '1');
    return request('/api/draft/import?' + params, {method:'POST', body:file, headers:{'Content-Type':type}});
  }

  function importPicturePath(path, id, newRecord = false) {
    const query = id ? '?id=' + encodeURIComponent(id) : newRecord ? '?new=1' : '';
    const url = '/api/draft/import' + query;
    return request(url, {method:'POST', body:JSON.stringify({path})});
  }

  async function importPictures(files, paths = []) {
    if (importBusy || (!files.length && !paths.length)) return;
    importBusy = true;
    paintActions();
    const imported = [], errors = [];
    for (const file of files) {
      try {
        imported.push(await uploadPicture(file));
      } catch (error) { errors.push(file.name + '（' + error.message + '）'); }
    }
    for (const path of paths) {
      try {
        imported.push(await importPicturePath(path));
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

  async function attachPicture(write, target) {
    if (importBusy) return;
    importBusy = true;
    paintActions();
    try {
      if (typeof target === 'string') {
        updateMedia(await write(target));
      } else {
        await target.pending;
        if (target.id) updateMedia(await write(target.id));
        else await persistComposer(target, () => write(null, true));
      }
    } catch (error) {
      notify('添加图片失败。' + error.message, true);
      if (target === composer && edits.get(newNode)?.trim()) queueNote(newNode);
    } finally {
      importBusy = false;
      paintActions();
    }
  }

  function selectRecord(id) {
    active = id;
    paint();
    get('detail-content').querySelector('.screenshot-detail-scroll').scrollTop = 0;
  }
  get('create').addEventListener('click', () => {
    selectRecord(newNode);
    note.focus({preventScroll:true});
  });

  list.addEventListener('click', event => {
    const row = event.target.closest('[data-node]');
    if (!row) return;
    selectRecord(row.dataset.node);
  });
  get('create').closest('.screenshot-history').addEventListener('keydown', event => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const keys = ['ArrowUp', 'ArrowDown', 'Home', 'End'];
    const row = event.target.closest('.screenshot-record, #screenshot-create');
    if (!row || !keys.includes(event.key)) return;
    const ids = [newNode, ...ordered().map(item => item.id)];
    const index = ids.indexOf(row.dataset.node ?? newNode);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? ids.length - 1 :
      Math.max(0, Math.min(ids.length - 1, index + (event.key === 'ArrowUp' ? -1 : 1)));
    event.preventDefault();
    if (index === next) return;
    const id = ids[next];
    selectRecord(id);
    const target = id === newNode ? get('create') : list.querySelector(`[data-node="${id}"]`);
    target?.focus();
  });
  list.addEventListener('change', event => {
    const checkbox = event.target;
    const id = checkbox.dataset.pick;
    if (!id) return;
    if (checkbox.checked && picked.size >= 256) {
      checkbox.checked = false;
      notify('单次最多勾选 256 条记录', true);
      return;
    }
    if (checkbox.checked) picked.add(id);
    else picked.delete(id);
    paintActions();
  });

  function recordNoteEdit() {
    if (!active) return;
    if (note.value === (records.get(active)?.note ?? '') && !saving.has(active) && !(active === newNode && composer.pending)) edits.delete(active);
    else edits.set(active, note.value);
    noteErrors.delete(active);
    queueNote(active);
    paintDetail();
    paintActions();
  }
  note.addEventListener('input', recordNoteEdit);
  note.addEventListener('compositionstart', () => {
    composingNote = active;
    clearTimeout(saveTimers.get(active));
    saveTimers.delete(active);
  });
  note.addEventListener('compositionend', () => {
    composingNote = null;
    recordNoteEdit();
  });
  note.addEventListener('blur', () => {
    composingNote = null;
    void flushNote(active);
  });

  get('delete').addEventListener('click', async () => {
    const id = active;
    if (get('delete').disabled) return;
    const message = records.get(id).url ? '删除这条记录？本机图片文件也会移除。' : '删除这条记录？';
    if (!await confirmAction('删除记录', message, '删除')) return;
    deleting = id;
    paint();
    try {
      await saving.get(id);
      await post('delete', {id});
      mutation++;
      const visible = ordered();
      const index = visible.findIndex(item => item.id === id);
      records.delete(id);
      picked.delete(id);
      edits.delete(id);
      noteErrors.delete(id);
      if (active === id) active = visible[index + 1]?.id ?? visible[index - 1]?.id ?? newNode;
      notify('记录已删除');
    } catch (error) {
      notify('删除失败。' + error.message, true);
    } finally {
      deleting = null;
      paint();
      if (!records.size) {
        if (nextBefore != null) void loadPage(true);
        else if (!get('list-state').classList.contains('error')) get('list-state').textContent = '暂无记录';
      }
      (get('delete').hidden ? get('create') : get('delete')).focus({preventScroll:true});
    }
  });

  get('copy').addEventListener('click', () => void runSelection([active], 'copy'));
  get('select').addEventListener('click', () => {
    selecting = !selecting;
    if (!selecting) {
      picked.clear();
      paintList();
    }
    paintActions();
  });
  get('copy-batch').addEventListener('click', () => void runSelection([...picked], 'copy'));
  get('export').addEventListener('click', () => void runSelection([...picked], 'export'));
  for (const id of ['expand', 'preview-open', 'annotate']) {
    get(id).addEventListener('click', () => {
      const item = records.get(active);
      if (item?.url) viewer.open(item, id === 'annotate', labelTime(item));
    });
  }
  get('refresh').addEventListener('click', () => void loadPage());
  get('more').addEventListener('click', () => void loadPage(true));
  preview.addEventListener('load', () => {
    preview.hidden = false;
    previewLoading.hidden = true;
    paintActions();
  });
  preview.addEventListener('error', () => {
    previewLoading.hidden = true;
    previewIssue.hidden = !preview.hasAttribute('src');
    paintActions();
  });
  get('attach').addEventListener('click', () => {
    attachment = active === newNode ? composer : active;
    get('files').click();
  });
  get('files').addEventListener('change', event => {
    const [file] = event.target.files;
    event.target.value = '';
    if (file && attachment) void attachPicture((id, newRecord) => uploadPicture(file, id, newRecord), attachment);
    attachment = null;
  });

  // Timeline and note can coexist without interpreting pasted note text as an image path.
  document.addEventListener('paste', event => {
    if (!list.isConnected || get('viewer').open) return;
    const data = event.clipboardData;
    if (!data) return;
    const files = [...data.files];
    const text = data.getData('text/plain');
    const editable = event.target.closest?.('input, textarea, [contenteditable]');
    if (active === newNode && (!editable || editable === note)) {
      const path = draftPath(text);
      if (path || files.length === 1 && !text.trim()) {
        event.preventDefault();
        void attachPicture((id, newRecord) => path ? importPicturePath(path, id, newRecord) :
          uploadPicture(files[0], id, newRecord), composer);
        return;
      }
    }
    if (editable) return;
    const paths = text.split(/\r?\n/).map(draftPath).filter(Boolean);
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
    const hasNote = edits.size > Number(edits.has(newNode)) || edits.get(newNode)?.trim();
    if (!hasNote && !composer.pending && !viewer.hasChanges()) return;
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
