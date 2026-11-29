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

function appendDraftText(blocks, text) {
  if (!text) return;
  const previous = blocks.at(-1);
  if (previous && 'text' in previous) previous.text += text;
  else blocks.push({text});
}

function readDraftContent(container) {
  const blocks = [];
  function walk(parent) {
    let seen = false;
    let previousParagraph = false;
    for (const child of parent.childNodes) {
      if (child.nodeType !== 1 && child.nodeType !== 3) continue;
      const paragraph = ['DIV', 'P'].includes(child.nodeName);
      if (seen && (paragraph || previousParagraph)) appendDraftText(blocks, '\n');
      if (child.nodeType === 3) appendDraftText(blocks, child.nodeValue.replaceAll('\u00a0', ' '));
      else if (child.nodeName === 'IMG' && child.dataset.image) blocks.push({image:child.dataset.image});
      else if (child.nodeName === 'BR') {
        // Chromium leaves a final filler BR in an empty editor line.
        if (child.nextSibling) appendDraftText(blocks, '\n');
      } else walk(child);
      seen = true;
      previousParagraph = paragraph;
    }
  }
  walk(container);
  return blocks;
}

function draftPlainText(blocks, images) {
  let text = '';
  let previousWasImage = false;
  for (const block of blocks) {
    if ('text' in block) {
      if (previousWasImage && !text.endsWith('\n') && !block.text.startsWith('\n')) text += '\n';
      text += block.text;
    } else {
      if (text && !text.endsWith('\n')) text += '\n';
      text += images.get(block.image).path;
    }
    previousWasImage = 'image' in block;
  }
  return text;
}

function mountDraft(panel, {request, notify, escapeHTML}) {
  const editor = panel.querySelector('#draft-editor');
  const state = panel.querySelector('#draft-save-state');
  const files = panel.querySelector('#draft-files');
  const fileSelect = panel.querySelector('#draft-file-select');
  const recent = panel.querySelector('#draft-recent');
  const recentList = panel.querySelector('#draft-recent-list');
  const retry = panel.querySelector('#draft-retry');
  const shortcut = panel.querySelector('#draft-shortcut');
  const images = new Map();
  let native = {};
  let revision;
  let version = 0;
  let saved = 0;
  let saving = false;
  let importing = false;
  let cutting = false;
  let composing = false;
  let saveTimer;
  let savedCaret;
  let selectedImage;

  const post = (path, body, options = {}) => request(path, {method:'POST', body:JSON.stringify(body), ...options});

  function html(blocks) {
    return blocks.map(block => {
      if ('text' in block) return escapeHTML(block.text);
      const image = images.get(block.image);
      return `<img class="draft-image" data-image="${image.id}" src="${escapeHTML(image.url)}" alt="${escapeHTML(image.name)}" draggable="false">`;
    }).join('');
  }

  function showState(message, failed = false) {
    state.textContent = message;
    state.classList.toggle('error', failed);
  }

  function showNative(status) {
    native = status;
    shortcut.textContent = native.hotkey_registered ? native.hotkey : (native.error || '');
    shortcut.title = native.hotkey_registered ? 'Windows 框选截图' : '';
    shortcut.toggleAttribute('data-error', Boolean(native.error));
    shortcut.hidden = !shortcut.textContent;
  }

  async function load() {
    retry.hidden = true;
    showState('正在读取草稿…');
    try {
      const data = await request('/api/draft');
      const blocks = data.blocks.map(block => {
        if ('text' in block) return block;
        images.set(block.image.id, block.image);
        return {image:block.image.id};
      });
      editor.innerHTML = html(blocks);
      editor.contentEditable = 'true';
      editor.setAttribute('aria-disabled', 'false');
      files.disabled = false;
      fileSelect.disabled = false;
      revision = data.revision;
      showNative(data.native);
      if (!native.available && !native.error) {
        setTimeout(async () => {
          try { showNative((await request('/api/draft')).native); }
          catch (error) { showNative({error:error.message}); }
        }, 1500);
      }
      showState('已保存');
    } catch (error) {
      showState('草稿读取失败', true);
      retry.hidden = false;
      notify(error.message, true);
    }
  }

  async function save() {
    clearTimeout(saveTimer);
    if (revision === undefined || saving || composing || saved === version) return;
    saving = true;
    retry.hidden = true;
    const current = version;
    const blocks = readDraftContent(editor);
    const payload = JSON.stringify({revision, blocks});
    showState('正在保存…');
    try {
      const result = await request('/api/draft', {
        method:'POST', body:payload, keepalive:new TextEncoder().encode(payload).length < 60_000,
      });
      revision = result.revision;
      saved = current;
      if (saved === version) showState('已保存');
    } catch (error) {
      showState('草稿未保存', true);
      retry.hidden = false;
      notify(error.message, true);
    } finally {
      saving = false;
      if (saved === current && version !== saved) void save();
    }
  }

  function changed() {
    if (composing) return;
    version += 1;
    showState('正在保存…');
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 220);
  }

  function rangeInEditor() {
    const selection = getSelection();
    if (!selection.rangeCount) return null;
    const range = selection.getRangeAt(0);
    return editor.contains(range.commonAncestorContainer) ? range : null;
  }

  function select(range) {
    editor.focus({preventScroll:true});
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }

  function preserveRange(range) {
    const {startContainer, startOffset, endContainer, endOffset} = range;
    return () => {
      if (!editor.contains(startContainer) || !editor.contains(endContainer)) return null;
      const restored = document.createRange();
      restored.setStart(startContainer, startOffset);
      restored.setEnd(endContainer, endOffset);
      return restored;
    };
  }

  function insertionRange() {
    const remembered = rangeInEditor() || savedCaret;
    if (remembered && editor.contains(remembered.commonAncestorContainer)) return remembered.cloneRange();
    const end = document.createRange();
    end.selectNodeContents(editor);
    end.collapse(false);
    return end;
  }

  function insert(blocks, range) {
    if (!blocks.length) return;
    select(range);
    document.execCommand('insertHTML', false, html(blocks));
  }

  function imageBlock(image) {
    images.set(image.id, image);
    return {image:image.id};
  }

  async function importFile(file) {
    const suffix = file.name.split('.').pop().toLowerCase();
    const type = draftImageTypes[suffix] || file.type;
    if (!Object.values(draftImageTypes).includes(type)) throw new Error('请选择 PNG、JPEG、GIF 或 BMP 图片');
    const image = await request('/api/draft/import?name=' + encodeURIComponent(file.name), {
      method:'POST', body:file, headers:{'Content-Type':type},
    });
    return imageBlock(image);
  }

  async function importAtCaret(work) {
    if (revision === undefined || importing || cutting) return;
    const restore = preserveRange(insertionRange());
    importing = true;
    editor.setAttribute('aria-busy', 'true');
    try {
      const {blocks, errors} = await work();
      const range = restore() || insertionRange();
      if (panel.isConnected) insert(blocks, range);
      else if (blocks.length) {
        // The draft can be left while a file is being read.
        range.deleteContents();
        const template = document.createElement('template');
        template.innerHTML = html(blocks);
        range.insertNode(template.content);
        changed();
      }
      if (errors.length) notify('图片导入失败：' + errors.join('；'), true);
    } finally {
      importing = false;
      editor.removeAttribute('aria-busy');
    }
  }

  function addFiles(list) {
    return importAtCaret(async () => {
      const blocks = [], errors = [];
      for (const file of list) {
        try { blocks.push(await importFile(file)); }
        catch (error) { errors.push(file.name + '（' + error.message + '）'); }
      }
      return {blocks, errors};
    });
  }

  async function addText(lines) {
    const blocks = [], errors = [];
    for (const [index, line] of lines.entries()) {
      if (index) appendDraftText(blocks, '\n');
      const path = draftPath(line);
      if (!path) {
        appendDraftText(blocks, line);
        continue;
      }
      try {
        blocks.push(imageBlock(await post('/api/draft/import', {path})));
      } catch (error) {
        appendDraftText(blocks, line);
        errors.push(line + '（' + error.message + '）');
      }
    }
    return {blocks, errors};
  }

  function copy(event, cut) {
    const range = rangeInEditor();
    if (!range || range.collapsed) return;
    const blocks = readDraftContent(range.cloneContents());
    if (!blocks.length) return;
    event.preventDefault();
    if (importing || cutting) return;
    const containsImage = blocks.some(block => 'image' in block);
    if (containsImage && (native.available || !native.error)) {
      const restore = preserveRange(range);
      cutting = cut;
      void post('/api/draft/copy', {blocks}).then(() => {
        const original = cut && restore();
        if (original) {
          if (panel.isConnected) {
            select(original);
            document.execCommand('delete');
          } else {
            original.deleteContents();
            changed();
          }
        }
        notify(original ? '已剪切' : '已复制');
      }).catch(error => notify('剪贴板写入失败：' + error.message, true))
        .finally(() => { cutting = false; });
    } else {
      event.clipboardData.setData('text/plain', draftPlainText(blocks, images));
      if (containsImage) {
        const rich = blocks.map(block => 'text' in block
          ? escapeHTML(block.text).replaceAll('\n', '<br>')
          : `<p><img src="${escapeHTML(new URL(images.get(block.image).url, location.href))}" alt="${escapeHTML(images.get(block.image).name)}"></p>`);
        event.clipboardData.setData('text/html', rich.join(''));
        notify('已复制图文与图片路径。Windows 图片剪贴板不可用。');
      }
      if (cut) document.execCommand('delete');
    }
  }

  editor.addEventListener('beforeinput', event => {
    if (importing || cutting || event.inputType === 'insertFromDrop') event.preventDefault();
  });
  editor.addEventListener('input', changed);
  editor.addEventListener('compositionstart', () => { composing = true; });
  editor.addEventListener('compositionend', () => { composing = false; changed(); });
  editor.addEventListener('blur', () => { void save(); });
  editor.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') {
      event.preventDefault();
      const range = document.createRange();
      range.selectNodeContents(editor);
      select(range);
    }
  });
  editor.addEventListener('paste', event => {
    event.preventDefault();
    if (importing || cutting) return;
    const text = event.clipboardData.getData('text/plain').replace(/\r\n?/g, '\n');
    const lines = text.split('\n');
    const pastedFiles = [...event.clipboardData.files];
    if (lines.some(draftPath)) void importAtCaret(() => addText(lines));
    else if (pastedFiles.length) void addFiles(pastedFiles);
    else if (text) insert([{text}], insertionRange());
  });
  editor.addEventListener('copy', event => copy(event, false));
  editor.addEventListener('cut', event => copy(event, true));
  editor.addEventListener('click', event => {
    if (!event.target.matches('.draft-image')) return;
    const range = document.createRange();
    range.selectNode(event.target);
    select(range);
  });
  editor.addEventListener('error', event => {
    if (event.target.matches('.draft-image')) notify('无法打开图片：' + event.target.alt, true);
  }, true);
  document.addEventListener('selectionchange', () => {
    const range = rangeInEditor();
    if (range) savedCaret = range.cloneRange();
    const target = range && range.startContainer === range.endContainer &&
      range.endOffset === range.startOffset + 1 && range.startContainer.childNodes[range.startOffset];
    selectedImage?.classList.remove('selected');
    selectedImage = target?.matches?.('.draft-image') ? target : null;
    selectedImage?.classList.add('selected');
  });
  fileSelect.addEventListener('click', () => {
    if (revision !== undefined && !importing && !cutting) files.click();
  });
  files.addEventListener('change', () => {
    const list = [...files.files];
    files.value = '';
    if (list.length) void addFiles(list);
  });
  recent.addEventListener('toggle', async () => {
    if (!recent.open) return;
    recentList.textContent = '正在读取截图…';
    try {
      const {items} = await request('/api/draft/screenshots');
      recentList.replaceChildren();
      if (!items.length) recentList.textContent = '还没有截图';
      for (const image of items) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'button quiet';
        const thumbnail = document.createElement('img');
        thumbnail.src = image.url;
        thumbnail.alt = '';
        button.append(thumbnail, image.name);
        button.addEventListener('click', () => {
          if (revision === undefined || importing || cutting) return;
          recent.open = false;
          insert([imageBlock(image)], insertionRange());
        });
        recentList.append(button);
      }
    } catch (error) {
      recentList.textContent = error.message;
    }
  });
  retry.addEventListener('click', () => { void (revision === undefined ? load() : save()); });
  window.addEventListener('pagehide', () => { void save(); });
  window.addEventListener('beforeunload', event => {
    if (saved !== version || importing || composing) {
      void save();
      event.preventDefault();
      event.returnValue = '';
    }
  });
  void load();
  return showNative;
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

if (typeof module !== 'undefined') module.exports = {draftPath, readDraftContent, draftPlainText};
