'use strict';

const draftText = typeof module !== 'undefined' ? require('./locale.js').focusText : focusText;

const draftImageTypes = {
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', bmp: 'image/bmp',
};
const draftImageMaxBytes = 24 * 1024 * 1024;
const draftNoteMaxChars = 20000;
const draftNoteError = value => value.length > draftNoteMaxChars && [...value].length > draftNoteMaxChars
  ? draftText("备注最多可保存 20,000 个字符。") : '';
const foldSearchText = value => value.replace(/[A-Z]/g, letter => letter.toLowerCase());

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
const screenshotWeekday = new Intl.DateTimeFormat(typeof focusLanguage==='undefined'?'zh-CN':focusLanguage, {
  timeZone:'Asia/Shanghai', weekday:'long',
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

const screenshotDraftKey = 'new-record';

function openScreenshotDraftDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('focus-time-screenshot-drafts', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('drafts');
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const database = request.result;
      database.onversionchange = () => database.close();
      resolve(database);
    };
  });
}

function screenshotDraftTransaction(database, mode, operation) {
  return new Promise((resolve, reject) => {
    const transaction = database.transaction('drafts', mode);
    const request = operation(transaction.objectStore('drafts'));
    transaction.oncomplete = () => resolve(request.result);
    transaction.onabort = () => reject(transaction.error ?? request.error ?? new Error(draftText("草稿写入中断")));
  });
}

function mountScreenshotNote(get, escapeHTML) {
  const note = get('note');
  const reader = get('note-reader');
  const readingPane = get('note-reading');
  const outline = get('note-outline');
  const outlineFloat = get('note-outline-float');
  const outlineToggle = get('note-outline-toggle');
  const links = get('note-outline-links');
  const edit = get('note-edit');
  const read = get('note-read');
  const markdown = globalThis.markdownit({html:false, breaks:true});
  // Keep note viewing local. An image URL is opened only when the reader follows the link.
  markdown.renderer.rules.image = (tokens, index, options, _env, renderer) => {
    const token = tokens[index];
    const label = escapeHTML(renderer.renderInlineAsText(token.children, options, {}).trim() || draftText("查看图片"));
    return '<a href="' + escapeHTML(token.attrGet('src')) + '" rel="noreferrer noopener" target="_blank">' + label + '</a>';
  };
  markdown.renderer.rules.link_open = (tokens, index, options, _env, renderer) => {
    tokens[index].attrSet('target', '_blank');
    tokens[index].attrSet('rel', 'noreferrer noopener');
    return renderer.renderToken(tokens, index, options);
  };

  let reading = false;
  let outlineOpen = true;
  let lastValue, lastRecord, currentRecord;
  let headings = [];

  function paintOutline() {
    const available = reading && headings.length > 0;
    const open = available && outlineOpen;
    outlineFloat.hidden = !available;
    outlineToggle.setAttribute('aria-expanded', String(open));
    const label = open ? draftText("收起备注大纲") : draftText("展开备注大纲");
    outlineToggle.setAttribute('aria-label', label);
    outlineToggle.dataset.tip = label;
    outline.inert = !open;
    readingPane.classList.toggle('has-headings', available);
    readingPane.classList.toggle('has-outline', open);
  }

  function paint(value, record) {
    note.hidden = reading;
    readingPane.hidden = !reading;
    edit.setAttribute('aria-pressed', String(!reading));
    read.setAttribute('aria-pressed', String(reading));
    if (reading && (lastRecord !== record || lastValue !== value)) {
      if (lastRecord !== record) reader.scrollTop = 0;
      lastRecord = record;
      lastValue = value;
      reader.innerHTML = value.trim() ? markdown.render(value) : `<p class="subtle">${draftText("暂无备注")}</p>`;
      headings = [...reader.querySelectorAll('h1,h2,h3,h4,h5,h6')];
      links.replaceChildren(...headings.map(heading => {
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.level = heading.tagName.slice(1);
        button.textContent = heading.textContent || draftText("无标题");
        button.addEventListener('click', () => {
          if (matchMedia('(max-width:760px)').matches) {
            outlineOpen = false;
            paintOutline();
          }
          const offset = heading.getBoundingClientRect().top - reader.getBoundingClientRect().top;
          reader.scrollTop += offset - 12;
          links.querySelector('[aria-current]')?.removeAttribute('aria-current');
          button.setAttribute('aria-current', 'location');
          reader.focus({preventScroll:true});
        });
        return button;
      }));
    }
    paintOutline();
  }

  edit.addEventListener('click', () => {
    reading = false;
    paint(note.value, currentRecord);
  });
  read.addEventListener('click', () => {
    reading = true;
    paint(note.value, currentRecord);
  });
  outlineToggle.addEventListener('click', () => {
    outlineOpen = !outlineOpen;
    paintOutline();
  });
  readingPane.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || outline.inert) return;
    outlineOpen = false;
    paintOutline();
    outlineToggle.focus({preventScroll:true});
  });

  function enter(record) {
    currentRecord = record;
    reading = record !== 'new';
    outlineOpen = true;
    reader.scrollTop = 0;
  }

  return {
    enter,
    paint(value, record) {
      if (currentRecord !== record) enter(record);
      paint(value, record);
    },
    focus() { (reading ? reader : note).focus({preventScroll:true}); },
  };
}

function mountScreenshotDivider(get) {
  const panes = get('detail-panes');
  const media = get('detail-media');
  const divider = get('detail-divider');
  const noteField = get('note').closest('.screenshot-note-field');
  let currentRecord, drag;

  function limits() {
    const styles = getComputedStyle(panes);
    const minimum = parseFloat(styles.getPropertyValue('--split-min-image'));
    const remaining = parseFloat(getComputedStyle(noteField).minBlockSize);
    const maximum = Math.max(minimum, panes.clientHeight - remaining);
    return {minimum, maximum};
  }

  function reportPosition() {
    if (divider.hidden || !divider.offsetHeight) return;
    const {minimum, maximum} = limits();
    const fraction = maximum === minimum ? 0 : (media.offsetHeight - minimum) / (maximum - minimum);
    divider.setAttribute('aria-valuenow', String(Math.round(Math.min(1, Math.max(0, fraction)) * 100)));
  }

  function resize(height) {
    const {minimum, maximum} = limits();
    const clamped = Math.min(maximum, Math.max(minimum, height));
    panes.style.setProperty('--split-size', (clamped * 100 / panes.clientHeight) + '%');
  }

  divider.addEventListener('pointerdown', event => {
    if (event.button !== 0 || !event.isPrimary) return;
    divider.focus({preventScroll:true});
    divider.setPointerCapture(event.pointerId);
    drag = {id:event.pointerId, y:event.clientY, lastY:event.clientY, height:media.offsetHeight};
    divider.classList.add('is-dragging');
    event.preventDefault();
  });
  divider.addEventListener('pointermove', event => {
    if (drag?.id !== event.pointerId || event.clientY === drag.lastY) return;
    drag.lastY = event.clientY;
    resize(drag.height + event.clientY - drag.y);
  });
  divider.addEventListener('lostpointercapture', event => {
    if (drag?.id !== event.pointerId) return;
    drag = undefined;
    divider.classList.remove('is-dragging');
  });
  divider.addEventListener('keydown', event => {
    const directions = {ArrowUp:-16, ArrowDown:16, Home:-Infinity, End:Infinity};
    const offset = directions[event.key];
    if (offset === undefined) return;
    event.preventDefault();
    resize(media.offsetHeight + offset);
  });
  new ResizeObserver(reportPosition).observe(media);

  return {
    select(record) {
      if (record === currentRecord) return;
      currentRecord = record;
      panes.style.removeProperty('--split-size');
    },
  };
}

function screenshotTagColor(value) {
  return typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value) ? value : '';
}

function screenshotTagChip(tag, escapeHTML) {
  const label = escapeHTML(tag.name);
  return `<span class="screenshot-tag-chip" data-tag-color="${screenshotTagColor(tag.color)}" data-tip="${label}">${label}</span>`;
}

function paintScreenshotTagColors(root) {
  for (const chip of root.querySelectorAll('[data-tag-color]')) {
    const color = screenshotTagColor(chip.dataset.tagColor);
    if (!color) continue;
    const [red, green, blue] = [1, 3, 5].map(offset => {
      const channel = parseInt(color.slice(offset, offset + 2), 16) / 255;
      return channel <= .04045 ? channel / 12.92 : ((channel + .055) / 1.055) ** 2.4;
    });
    const luminance = .2126 * red + .7152 * green + .0722 * blue;
    chip.style.setProperty('--tag-background', color);
    chip.style.setProperty('--tag-ink', luminance >= .179 ? '#000' : '#fff');
  }
}

function screenshotRecordTagLine(tags, escapeHTML) {
  if (!tags.length) return '<span class="screenshot-record-tag-line" aria-hidden="true"></span>';
  const all = escapeHTML(tags.map(tag => tag.name).join('、'));
  function group(limit, widthClass) {
    const remaining = tags.length - limit;
    const chips = tags.slice(0, limit).map(tag => screenshotTagChip(tag, escapeHTML)).join('');
    const more = remaining > 0 ? `<span class="screenshot-record-tag-more" data-tip="${all}">+${remaining}</span>` : '';
    return `<span class="screenshot-record-tags ${widthClass}">${chips}${more}</span>`;
  }
  return `<span class="screenshot-record-tag-line">${group(2, 'screenshot-record-tags-wide')}${group(1, 'screenshot-record-tags-narrow')}</span>`;
}

function screenshotHslFromColor(color) {
  const [red, green, blue] = [1, 3, 5].map(offset => parseInt(color.slice(offset, offset + 2), 16) / 255);
  const high = Math.max(red, green, blue), low = Math.min(red, green, blue);
  const lightness = (high + low) / 2;
  const difference = high - low;
  if (!difference) return [0, 0, Math.round(lightness * 100)];
  let hue;
  if (high === red) hue = ((green - blue) / difference + 6) % 6;
  else if (high === green) hue = (blue - red) / difference + 2;
  else hue = (red - green) / difference + 4;
  const saturation = difference / (1 - Math.abs(2 * lightness - 1));
  return [Math.round(hue * 60) % 360, Math.round(saturation * 100), Math.round(lightness * 100)];
}

function screenshotColorFromHsl(hue, saturation, lightness) {
  const light = lightness / 100;
  const chroma = (1 - Math.abs(2 * light - 1)) * saturation / 100;
  const sector = hue / 60;
  const side = chroma * (1 - Math.abs(sector % 2 - 1));
  const offset = light - chroma / 2;
  const channels = [[chroma, side, 0], [side, chroma, 0], [0, chroma, side],
    [0, side, chroma], [side, 0, chroma], [chroma, 0, side]][Math.floor(sector)];
  return '#' + channels.map(channel => Math.round((channel + offset) * 255).toString(16).padStart(2, '0')).join('');
}

function mountScreenshotTagColorEditor(get, {apply, close}) {
  const form = get('tag-color-form');
  const label = get('tag-color-name');
  const preview = get('tag-color-preview');
  const palette = get('tag-palette');
  const hex = get('tag-hex');
  const ranges = [get('tag-hue'), get('tag-saturation'), get('tag-lightness')];
  const submit = get('tag-color-apply');
  const cancel = get('tag-color-cancel');
  let tag, current;
  let saving = false;

  function paint(color) {
    current = color.toLowerCase();
    const [hue, saturation, lightness] = ranges.map(input => Number(input.value));
    preview.style.setProperty('--picker-color', current);
    form.style.setProperty('--picker-hue', hue);
    form.style.setProperty('--picker-saturation', saturation + '%');
    form.style.setProperty('--picker-lightness', lightness + '%');
    for (const option of palette.querySelectorAll('button'))
      option.setAttribute('aria-pressed', String(option.dataset.tagColor === current));
    hex.setAttribute('aria-invalid', 'false');
    submit.disabled = saving;
  }

  function setColor(color) {
    screenshotHslFromColor(color).forEach((value, index) => { ranges[index].value = value; });
    hex.value = color.toUpperCase();
    paint(color);
  }

  function dismiss(restoreFocus = true) {
    if (saving) return;
    const previous = tag;
    tag = undefined;
    form.hidden = true;
    if (previous && restoreFocus) close(previous);
  }

  function open(selected, colors) {
    tag = selected;
    label.textContent = selected.name;
    palette.replaceChildren(...colors.map(value => {
      const option = document.createElement('button');
      option.type = 'button';
      option.dataset.tagColor = value;
      option.setAttribute('aria-label', draftText("选择颜色 {0}", (value.toUpperCase())));
      option.style.setProperty('--picker-color', value);
      return option;
    }));
    palette.hidden = !colors.length;
    form.hidden = false;
    setColor(screenshotTagColor(tag.color) || '#267157');
    hex.focus({preventScroll:true});
  }

  palette.addEventListener('click', event => {
    const option = event.target.closest('button[data-tag-color]');
    if (option && !saving) setColor(option.dataset.tagColor);
  });
  for (const range of ranges) {
    range.addEventListener('input', () => {
      const color = screenshotColorFromHsl(...ranges.map(input => Number(input.value)));
      hex.value = color.toUpperCase();
      paint(color);
    });
  }
  hex.addEventListener('input', () => {
    const raw = hex.value.trim();
    const candidate = screenshotTagColor(raw.startsWith('#') ? raw : '#' + raw);
    if (!candidate) {
      hex.setAttribute('aria-invalid', 'true');
      submit.disabled = true;
      return;
    }
    screenshotHslFromColor(candidate).forEach((value, index) => { ranges[index].value = value; });
    paint(candidate);
  });
  cancel.addEventListener('click', () => dismiss());
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!tag || submit.disabled || saving) return;
    saving = true;
    for (const control of form.elements) control.disabled = true;
    try {
      if (tag.color !== current && !await apply(tag, current)) return;
      saving = false;
      dismiss();
    } finally {
      saving = false;
      for (const control of form.elements) control.disabled = false;
    }
  });

  return {open, dismiss, isOpen: () => !form.hidden};
}

function mountTimelineTags(get, {request, loadTags, escapeHTML, icon, confirmAction, record, refresh, save}) {
  const dialog = get('tag-dialog');
  const list = get('tag-list');
  const existing = get('tag-existing');
  const newRow = get('tag-new-row');
  const newName = get('tag-new-name');
  const newSelected = get('tag-new-selected');
  const search = get('tag-search');
  const name = get('tag-name');
  const submit = get('tag-submit');
  const form = get('tag-form');
  const cancelEdit = get('tag-cancel-edit');
  const addNew = get('tag-add-new');
  const feedback = get('tag-feedback');
  let tags = [], colors = [], item, editing, selected, busy = false, loaded = false, colorTag;
  let keyboardSelection = false, pendingSelection = false, writingSelection = false;
  let closeAfterSelection = false;
  let pendingName, savedName;
  const colorEditor = mountScreenshotTagColorEditor(get, {
    apply: (tag, color) => mutate('/api/draft/tags', {id:tag.id, color}),
    close: tag => {
      colorTag = undefined;
      form.hidden = Boolean(item);
      const button = existing.querySelector(`[data-color-id="${tag.id}"]`);
      button?.setAttribute('aria-expanded', 'false');
      (button ?? search).focus({preventScroll:true});
    },
  });

  function message(text = '', error = false) {
    feedback.textContent = feedback.title = text;
    feedback.classList.toggle('error', error);
  }

  function paintList() {
    const query = foldSearchText(search.value.trim());
    const matches = tags.filter(tag => foldSearchText(tag.name).includes(query));
    existing.innerHTML = matches.map(tag => {
      const label = escapeHTML(tag.name);
      return item
        ? `<label class="screenshot-tag-row screenshot-tag-option">
          <input class="sr-only" type="checkbox" value="${tag.id}" ${selected.has(tag.id) ? 'checked' : ''}>
          <span class="screenshot-tag-mark" aria-hidden="true">${icon('check')}</span>${screenshotTagChip(tag, escapeHTML)}
        </label>`
        : `<div class="screenshot-tag-row"><span>${label}</span>
          <button type="button" class="screenshot-tag-color" data-color-id="${tag.id}" aria-label="${draftText("修改 {0} 的颜色", (label))}"
            aria-controls="screenshot-tag-color-form" aria-expanded="${colorTag === tag.id}" data-tip="${draftText("修改标签颜色")}">
            <span class="screenshot-tag-color-swatch" data-tag-color="${screenshotTagColor(tag.color)}" aria-hidden="true"></span>
          </button>
          <button class="icon-button" type="button" data-rename="${tag.id}" aria-label="${draftText("重命名 {0}", (label))}">${icon('pencil')}</button>
          <button class="icon-button" type="button" data-remove="${tag.id}" aria-label="${draftText("删除 {0}", (label))}">${icon('trash')}</button></div>`;
    }).join('') || `<p class="subtle tag-empty">${!loaded ? draftText("正在读取标签…") : query ? draftText("没有匹配的标签") : draftText("暂无标签")}</p>`;
    paintScreenshotTagColors(existing);
  }

  function editTag(tag) {
    editing = tag?.id;
    name.value = tag?.name ?? '';
    name.placeholder = tag ? draftText("标签名称") : draftText("新标签名称");
    submit.textContent = tag ? draftText("保存") : draftText("新建");
    cancelEdit.hidden = !tag;
  }

  function setBusy(value) {
    busy = value;
    for (const control of [submit, name]) control.disabled = value;
    get('tag-close').disabled = value || writingSelection;
    list.inert = value;
  }

  async function fetchTags(refresh = false) {
    const response = await loadTags(refresh);
    if (JSON.stringify(tags) !== JSON.stringify(response.items)) tags = response.items;
    colors = (response.palette ?? []).map(screenshotTagColor).filter(Boolean).map(color => color.toLowerCase());
    loaded = true;
  }

  async function open(node = null, keyboard = false) {
    if (dialog.open || writingSelection) return;
    item = node;
    keyboardSelection = keyboard;
    closeAfterSelection = false;
    colorTag = undefined;
    colorEditor.dismiss(false);
    selected = new Set(node?.tags?.map(tag => tag.id));
    dialog.setAttribute('aria-label', item ? draftText("记录标签") : draftText("标签管理"));
    form.hidden = Boolean(item);
    newRow.hidden = !item;
    newName.value = node?.newTagName ?? '';
    pendingName = savedName = node?.newTagName;
    selectNewTag();
    editTag();
    message();
    search.value = '';
    setBusy(!loaded || !item);
    paintList();
    dialog.showModal();
    if (keyboard) focusTag(0);
    else search.focus();
    try {
      const previous = tags;
      await fetchTags(true);
      if (previous !== tags) {
        const focus = document.activeElement;
        const focusedTag = existing.contains(focus) ? focus.value : null;
        paintList();
        const reachable = focusedTag && [...existing.querySelectorAll('input')].find(input => input.value === focusedTag);
        if (reachable) reachable.focus();
        else if (keyboard && (focus === search || focusedTag)) focusTag(0);
      }
    } catch (error) {
      if (!loaded) existing.textContent = '';
      message(error.message, true);
    } finally {
      setBusy(false);
    }
  }

  function focusTag(index) {
    const inputs = [...existing.querySelectorAll('input[type=checkbox]')];
    if (!inputs.length) return search.focus();
    (inputs.at(index) ?? inputs[0]).focus();
  }

  async function mutate(path, body) {
    if (busy) return false;
    setBusy(true);
    message();
    try {
      const result = await request(path, {method:'POST', body:JSON.stringify(body)});
      if (result.deleted) tags = tags.filter(tag => tag.id !== body.id);
      else if (body.id) tags = tags.map(tag => tag.id === result.id ? result : tag);
      else tags = [result, ...tags];
      loaded = true;
      paintList();
      refresh(tags, result.deleted || Object.hasOwn(body, 'name'));
      return true;
    } catch (error) {
      message(error.message, true);
      return false;
    } finally {
      setBusy(false);
    }
  }

  function selectNewTag() {
    const value = newName.value.trim();
    newSelected.checked = Boolean(value && value === savedName);
    newSelected.disabled = addNew.disabled = !value;
  }

  newName.addEventListener('input', selectNewTag);
  newName.addEventListener('compositionend', selectNewTag);
  newRow.addEventListener('dblclick', event => {
    if (!event.target.closest('.screenshot-tag-mark')) newName.focus();
  });
  newName.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      addNew.click();
    }
  });
  addNew.addEventListener('click', () => {
    pendingName = newName.value.trim();
    void saveSelection();
  });
  newSelected.addEventListener('change', () => {
    pendingName = newSelected.checked ? newName.value.trim() : undefined;
    void saveSelection();
  });
  get('tag-manage').addEventListener('click', () => void open());
  const assign = get('assign-tags');
  let focusAfterPicture = false;
  assign.addEventListener('click', () => { const node = record(); if (node) void open(node); });
  assign.addEventListener('blur', () => { focusAfterPicture = false; });
  assign.addEventListener('keydown', event => {
    if (event.key !== 'Tab' || event.shiftKey || !focusAfterPicture) return;
    const node = record();
    if (!node) return;
    event.preventDefault();
    void open(node, true);
  });
  get('tag-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => {
    if (busy || writingSelection) event.preventDefault();
    else if (colorEditor.isOpen()) {
      event.preventDefault();
      colorEditor.dismiss();
    }
  });
  search.addEventListener('input', () => {
    if (loaded) paintList();
  });
  dialog.addEventListener('keydown', event => {
    if (!item || event.isComposing || event.keyCode === 229) return;
    const inputs = [...existing.querySelectorAll('input[type=checkbox]')];
    const index = inputs.indexOf(event.target);
    if (keyboardSelection && event.key === 'Tab' && (index >= 0 || event.target === search) && inputs.length) {
      event.preventDefault();
      focusTag((index + (event.shiftKey ? -1 : 1) + inputs.length) % inputs.length);
    } else if (event.key === 'Enter' && index >= 0) {
      event.preventDefault();
      closeAfterSelection = keyboardSelection;
      event.target.click();
    }
  });
  cancelEdit.addEventListener('click', () => { editTag(); name.focus(); });
  existing.addEventListener('change', event => {
    const input = event.target;
    if (input.matches('input[type=checkbox]')) {
      const {value, checked} = event.target;
      if (checked) selected.add(value);
      else selected.delete(value);
      void saveSelection();
    }
  });
  list.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    const {rename, remove, colorId} = button.dataset;
    const tag = tags.find(tag => tag.id === (rename ?? remove ?? colorId));
    if (!tag) return;
    if (colorId) {
      if (colorId === colorTag) {
        colorEditor.dismiss();
        return;
      }
      colorTag = colorId;
      existing.querySelector('[data-color-id][aria-expanded=true]')?.setAttribute('aria-expanded', 'false');
      button.setAttribute('aria-expanded', 'true');
      form.hidden = true;
      colorEditor.open(tag, colors);
      message();
    } else if (rename) {
      colorEditor.dismiss(false);
      colorTag = undefined;
      form.hidden = false;
      existing.querySelector('[data-color-id][aria-expanded=true]')?.setAttribute('aria-expanded', 'false');
      editTag(tag);
      name.focus();
      name.select();
    } else {
      confirmAction(draftText("删除标签「{0}」？", (escapeHTML(tag.name))), draftText("删除标签"), async () => {
        if (await mutate('/api/draft/tags/delete', {id:tag.id})) {
          if (editing === tag.id) editTag();
          search.focus();
        }
      });
    }
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!name.value.trim()) {
      message(draftText("请输入标签名称"), true);
      name.focus();
      return;
    }
    if (await mutate('/api/draft/tags', editing ? {id:editing, name:name.value} : {name:name.value})) {
      editTag();
      name.focus();
    }
  });
  async function saveSelection() {
    if (!item || busy || !loaded) return;
    pendingSelection = true;
    if (writingSelection) return;
    writingSelection = true;
    get('tag-close').disabled = true;
    message();
    try {
      while (pendingSelection) {
        pendingSelection = false;
        const newTag = pendingName;
        const chosen = tags.filter(tag => selected.has(tag.id));
        const saved = await save(item, chosen, newTag);
        savedName = item.draft ? newTag : undefined;
        if (!item.draft && newTag) {
          for (const tag of saved) {
            if (!tags.some(choice => choice.id === tag.id)) tags = [tag, ...tags];
            if (!chosen.some(choice => choice.id === tag.id)) selected.add(tag.id);
          }
          if (pendingName === newTag) pendingName = undefined;
          if (newName.value.trim() === newTag) newName.value = '';
          paintList();
        }
        selectNewTag();
      }
      if (closeAfterSelection) dialog.close();
    } catch (error) {
      message(error.message, true);
      selected = new Set(record()?.tags?.map(tag => tag.id));
      pendingName = savedName = record()?.newTagName;
      paintList();
      selectNewTag();
    } finally {
      writingSelection = false;
      closeAfterSelection = false;
      get('tag-close').disabled = busy;
    }
  }

  void fetchTags().catch(() => {});
  return {focusAfterPicture: () => {
    focusAfterPicture = true;
    assign.focus({preventScroll:true});
  }};
}

function mountScreenshotTimeline(root, {request, notify, escapeHTML, emptyState, timeText, icon, confirmAction, openDateRange}) {
  const elements = new Map([...root.querySelectorAll('[id^=screenshot-]')].map(element => [element.id, element]));
  const get = id => elements.get('screenshot-' + id);
  const list = get('list');
  const search = get('search');
  const searchSlot = get('search-slot');
  const filterMenu = get('filter-menu');
  const tagFilterInput = get('tag-filter');
  const tagOptions = get('tag-filter-options');
  const tagToggle = get('tag-filter-toggle');
  const noteFilters = [...filterMenu.querySelectorAll('[data-has-note]')];
  const readFilters = [...filterMenu.querySelectorAll('[data-unread]')];
  const detail = get('detail');
  const detailScroll = detail.querySelector('.screenshot-detail-scroll');
  const mobile = matchMedia('(max-width:760px)');
  const scroll = get('scroll');
  const note = get('note');
  const noteView = mountScreenshotNote(get, escapeHTML);
  const dividerView = mountScreenshotDivider(get);
  const edits = new Map();
  const picked = new Set();
  const newNode = 'new';
  const draftDatabase = openScreenshotDraftDatabase();
  let records = new Map();
  let active;
  let excludedActive;
  let dateRange = null;
  let query = '';
  let noteFilter = '';
  let unreadFilter = '';
  let tagFilter = '';
  let tagId = '';
  let tagChoices, tagLoad, tagError;
  let tagCatalog, tagCatalogRequest;
  let activeTagOption = -1;
  let searchTimer, tagTimer;
  let sheetOpen = false;
  let nextBefore = null;
  let loadedExtra = false;
  let pendingPage;
  let pageController;
  let listReadFailed = false;
  let loadingOlder = false;
  let olderPageFailed = false;
  let mutation = 0;
  let importBusy = false;
  let saving = null;
  let selecting = false;
  let autoRefresh = false;
  let attachmentId;
  let selectionBusy = false;
  let deleting = null;
  let native = {};
  let renderedList, renderedTags;
  let draftReady = false;
  let draftRevision;
  let draftWrite;
  let draftNeedsWrite = false;
  let draftError = '';

  const post = (operation, body) => request('/api/draft/timeline/' + operation, {
    method:'POST', body:JSON.stringify(body),
  });
  function loadTags(refresh = false) {
    if (tagCatalog && !refresh) return Promise.resolve(tagCatalog);
    if (!tagCatalogRequest) {
      tagCatalogRequest = request('/api/draft/tags').then(data => {
        tagCatalog = data;
        return data;
      }).finally(() => { tagCatalogRequest = undefined; });
    }
    return tagCatalogRequest;
  }
  const dayName = item => screenshotDay.format(item.created_at * 1000);
  const labelTime = item => dayName(item) + ' · ' + timeText(item.created_at);
  const ordered = () => [...records.values()].sort((a,b) => b.created_at-a.created_at);
  const recordFor = id => records.get(id) ?? (excludedActive?.id === id ? excludedActive : undefined);
  const isForeground = () => list.isConnected && !document.hidden && document.hasFocus();
  const imageVersion = item => new URL(item.url, location.origin).searchParams.get('v') || '0';
  const editorParams = item => new URLSearchParams({id:item.id, v:imageVersion(item)});
  const viewer = mountScreenshotViewer(get('viewer'), {
    confirmAction,
    onLoad: item => request('/api/draft/timeline/editor?' + editorParams(item)),
    onSave: async (item, png, marks) => {
      const data = await focusBlobBase64(png);
      const saved = await request('/api/draft/timeline/image?' + editorParams(item), {
        method:'POST', body:JSON.stringify({png:data, marks}),
      });
      updateMedia(saved, marks);
      paint();
    },
  });

  function storeSavedRecord(item) {
    if (excludedActive?.id === item.id) excludedActive = undefined;
    const day = dateRange && dayName(item);
    // Match SQLite's literal substring search, which folds ASCII letters.
    if ((!dateRange || day >= dateRange.start && day <= dateRange.end) &&
        (!query || item.annotation_match || foldSearchText(item.note).includes(foldSearchText(query))) &&
        (!tagFilter || item.tags?.some(tag => tagId ? tag.id === tagId : foldSearchText(tag.name).includes(foldSearchText(tagFilter)))) &&
        (!noteFilter || String(Boolean(item.note.trim())) === noteFilter) &&
        (!unreadFilter || String(item.unread) === unreadFilter)) {
      records.set(item.id, item);
    } else {
      records.delete(item.id);
      picked.delete(item.id);
      if (active === item.id) excludedActive = item;
    }
  }

  function updateMedia({id, name, url, path, windows_path}, marks = []) {
    mutation++;
    const record = recordFor(id);
    if (!record) return;
    const keyword = foldSearchText(query);
    const annotation_match = Boolean(keyword && marks.some(mark =>
      mark.tool === 'text' && foldSearchText(mark.text).includes(keyword)
    ));
    storeSavedRecord({...record, name, url, path, windows_path, annotation_match});
  }

  function showNative(status) {
    native = status;
    const hint = get('shortcut'), state = get('native-status');
    hint.hidden = !native.hotkey_registered;
    hint.textContent = native.hotkey || '';
    hint.title = draftText("Windows 截图快捷键");
    state.hidden = !native.error;
    state.textContent = native.error || '';
    paintActions();
  }

  function canSaveNewRecord() {
    const edit = edits.get(newNode);
    return Boolean(edit?.attachment || edit?.note?.trim());
  }

  function hasNewDraft() {
    const edit = edits.get(newNode);
    return canSaveNewRecord() || Boolean(edit?.tags?.length || edit?.newTagName);
  }

  function selectDefaultRecord() {
    if (active !== undefined || !draftReady || mobile.matches) return;
    active = hasNewDraft() ? newNode : records.keys().next().value;
  }

  async function restoreNewDraft() {
    try {
      const database = await draftDatabase;
      const snapshot = await screenshotDraftTransaction(database, 'readonly', store => store.get(screenshotDraftKey));
      if (snapshot) {
        draftRevision = snapshot.revision;
        const attachment = snapshot.attachment;
        edits.set(newNode, {
          note:snapshot.note,
          tags:snapshot.tags,
          newTagName:snapshot.newTagName,
          attachment:attachment && {...attachment, preview:attachment.file ? URL.createObjectURL(attachment.file) : null},
        });
      }
    } catch (error) {
      draftError = draftText("草稿无法保留。") + error.message;
    } finally {
      draftReady = true;
      selectDefaultRecord();
      paint();
    }
  }

  function queueDraftWrite() {
    draftNeedsWrite = true;
    draftError = '';
    if (!draftWrite) draftWrite = flushNewDraft();
  }

  async function flushNewDraft() {
    try {
      const database = await draftDatabase;
      while (draftNeedsWrite) {
        draftNeedsWrite = false;
        if (hasNewDraft()) {
          const {note, attachment, tags, newTagName} = edits.get(newNode);
          const revision = crypto.randomUUID();
          const draft = {
            revision, note, tags, newTagName,
            attachment:attachment && {
              file:attachment.file, path:attachment.path, name:attachment.name, uploadId:attachment.uploadId,
            },
          };
          await screenshotDraftTransaction(database, 'readwrite', store => store.put(draft, screenshotDraftKey));
          draftRevision = revision;
        } else if (draftRevision) {
          await screenshotDraftTransaction(database, 'readwrite', store => {
            const previous = store.get(screenshotDraftKey);
            previous.onsuccess = () => {
              // An older tab must not clear a draft written by a newer tab.
              if (previous.result?.revision === draftRevision) store.delete(screenshotDraftKey);
            };
            return previous;
          });
          draftRevision = undefined;
        }
      }
    } catch (error) {
      draftError = draftText("草稿无法保留。") + error.message;
      if (!hasNewDraft() && draftRevision) notify(draftText("无法清除之前的草稿。") + error.message, true);
    } finally {
      draftWrite = null;
      if (active === newNode) paintDetail();
    }
  }

  function clearEdit(id) {
    const edit = edits.get(id);
    const preview = edit?.attachment?.preview;
    if (preview) URL.revokeObjectURL(preview);
    clearTimeout(edit?.noteTimer);
    edits.delete(id);
    if (id === newNode) queueDraftWrite();
  }

  function paintRefresh() {
    const button = get('refresh');
    button.setAttribute('aria-pressed', autoRefresh);
    button.toggleAttribute('data-paused', autoRefresh && !isForeground());
  }

  function paintFilters() {
    const rangeValue = get('range-value');
    const rangeButton = get('range');
    if (dateRange) {
      const {start, end} = dateRange;
      const sameYear = start.slice(0, 4) === end.slice(0, 4);
      rangeValue.textContent = start === end ? start : start +  draftText("至")  + (sameYear ? end.slice(5) : end);
      rangeButton.setAttribute('aria-label', start === end ? draftText("日期，") + start : draftText("日期范围，") + start +  draftText("至")  + end);
    } else {
      rangeValue.textContent = draftText("全部日期");
      rangeButton.removeAttribute('aria-label');
    }
    get('range-clear').hidden = !dateRange;
    let filterLabel = dateRange ? draftText("筛选，已选日期范围") : draftText("筛选");
    for (const option of noteFilters) {
      const selected = option.dataset.hasNote === noteFilter;
      option.setAttribute('aria-pressed', String(selected));
      if (selected && noteFilter) filterLabel += '，' + option.textContent.trim();
    }
    for (const option of readFilters) {
      const selected = option.dataset.unread === unreadFilter;
      option.setAttribute('aria-pressed', String(selected));
      if (selected && unreadFilter) filterLabel += '，' + option.textContent.trim();
    }
    const toggle = get('filter-toggle');
    get('tag-filter-clear').hidden = !tagFilterInput.value;
    if (tagFilter) filterLabel += draftText("，标签")  + tagFilter;
    const hasFilters = Boolean(dateRange || noteFilter || unreadFilter || tagFilter);
    get('filter-reset').disabled = !(hasFilters || query || search.value.trim() || tagFilterInput.value.trim());
    toggle.toggleAttribute('data-active', hasFilters);
    toggle.setAttribute('aria-label', filterLabel);
    get('search-toggle').toggleAttribute('data-active', Boolean(query));
  }

  function paintActions() {
    const item = recordFor(active);
    get('select').setAttribute('aria-pressed', selecting);
    paintRefresh();
    get('picked').hidden = !selecting;
    get('copy-batch').hidden = get('export').hidden = !selecting;
    get('picked').textContent = picked.size +  draftText("条");
    get('copy-batch').disabled = !picked.size || !native.available || selectionBusy;
    get('export').disabled = !picked.size || selectionBusy;
    const isNew = active === newNode;
    if (!canAddPicture(active)) detail.classList.remove('is-dropping');
    const edit = edits.get(active);
    const writing = saving !== null || deleting !== null || Boolean(edit?.attachmentWriting);
    const attachment = edit?.attachment;
    get('detail-media').hidden = !(item?.url || attachment);
    get('detail-divider').hidden = !(item?.url || attachment?.preview);
    get('copy').hidden = get('delete').hidden = !item;
    get('tag-controls').hidden = !item && !isNew;
    get('tag-add-label').hidden = !get('tag-chips').hidden;
    get('assign-tags').disabled = writing || selecting;
    get('copy').disabled = !item || !(item.url || item.note.trim()) || !native.available || selectionBusy || writing;
    get('delete').disabled = !item || writing || selectionBusy || importBusy;
    for (const id of ['expand', 'annotate', 'preview-open']) {
      get(id).hidden = !item?.url;
      get(id).disabled = writing;
    }
    get('attach').hidden = !(item || isNew) || Boolean(item?.url || attachment);
    get('attach').disabled = writing || importBusy;
    get('detach').disabled = saving === active || Boolean(edit?.attachmentWriting);
    get('back').hidden = !isNew || !mobile.matches;
    get('close').hidden = isNew || !mobile.matches;
    get('save').hidden = !isNew;
    get('back').disabled = get('close').disabled = saving === active;
    get('save').disabled = writing || importBusy || !isNew || Boolean(draftNoteError(edit?.note ?? '')) || !canSaveNewRecord();
    get('retry-attachment').hidden = !item || Boolean(item.url) || !attachment || !edit.error;
    get('retry-attachment').disabled = writing;
    const retryList = listReadFailed && !records.size;
    get('pagination').hidden = nextBefore == null && !retryList;
    get('retry').hidden = !olderPageFailed && !retryList;
    get('retry').disabled = Boolean(pendingPage);
    get('retry').setAttribute('aria-label', retryList ? draftText("重试加载记录") : draftText("重试加载更早记录"));
    paintFilters();
    const pageStatus = get('page-status');
    const message = loadingOlder ? draftText("正在加载更早记录…") : olderPageFailed ? draftText("更早记录加载失败") : '';
    if (pageStatus.textContent !== message) pageStatus.textContent = message;
  }

  function paintList() {
    const focused = list.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    const currentId = !mobile.matches || sheetOpen || selecting ? active : null;
    const creating = !selecting && currentId === newNode;
    const today = screenshotDay.format(Date.now());
    let date;
    let markup = `<ul class="screenshot-new"><li class="screenshot-row is-new${creating?' active':''}">
      <button type="button" id="screenshot-create" class="screenshot-record" data-node="${newNode}" data-focus="node-new"
        ${selecting||!draftReady?'disabled':creating?'aria-current="true"':''}>
        <span class="screenshot-text-thumb" aria-hidden="true">${icon('plus')}</span>
        <span class="screenshot-row-text"><strong>${draftText("新建记录")}</strong>
          ${hasNewDraft()?`<span class="screenshot-summary">${draftText("有草稿")}</span>`:''}</span>
      </button>
    </li></ul>`;
    for (const item of ordered()) {
      const currentDay = dayName(item);
      if (currentDay !== date) {
        if (date) markup += '</ul></section>';
        const weekday = currentDay === today ? draftText("今天") : screenshotWeekday.format(item.created_at * 1000);
        const day = escapeHTML(currentDay);
        markup += `<section class="screenshot-day"><h2><time datetime="${day}">${day}</time>
          <span>${escapeHTML(weekday)}</span></h2><ul>`;
        date = currentDay;
      }
      const id = escapeHTML(item.id);
      const time = escapeHTML(timeText(item.created_at));
      const sequence = escapeHTML(item.sequence);
      const line = item.note.split(/\r?\n/).find(line => line.trim())?.trim() || '';
      const summary = line.length <= 160 ? line : line.slice(0, 160).replace(/[\uD800-\uDBFF]$/u, '') + '…';
      const thumb = item.url
        ? `<img src="${escapeHTML(focusImageUrl(item.url))}" alt="" loading="lazy">`
        : `<span class="screenshot-text-thumb" aria-hidden="true">${icon('file')}</span>`;
      const selected = selecting && picked.has(item.id);
      const current = item.id === currentId;
      const selectionState = [
        selecting ? `aria-pressed="${selected}"` : '',
        current ? 'aria-current="true"' : '',
      ].join(' ');
      markup += `<li class="screenshot-row${current?' active':''}${selected?' is-picked':''}">
        <button type="button" class="screenshot-record" data-node="${id}" data-focus="node-${id}" ${selectionState}>
          ${thumb}
          <span class="screenshot-row-text">
            <span class="screenshot-record-heading">
              <time datetime="${new Date(item.created_at*1000).toISOString()}">${time}</time>
              <span class="screenshot-sequence" title="#${sequence}">#${sequence}</span>
              ${item.unread ? `<span class="screenshot-unread">${draftText("未读")}</span>` : ''}
            </span>
            <span class="screenshot-summary" title="${escapeHTML(summary)}">${escapeHTML(summary)}</span>
            ${screenshotRecordTagLine(item.tags ?? [], escapeHTML)}
          </span>
        </button>
      </li>`;
    }
    if (date) markup += '</ul></section>';
    else if (!pendingPage && !listReadFailed) {
      markup += emptyState(dateRange || query || noteFilter || unreadFilter || tagFilter ? draftText("没有匹配的记录") : draftText("暂无记录"),'','camera');
    }
    if (renderedList === markup) return;
    renderedList = markup;
    const scrollTop = scroll.scrollTop;
    list.innerHTML = markup;
    paintScreenshotTagColors(list);
    scroll.scrollTop = scrollTop;
    if (focused) [...list.querySelectorAll('[data-focus]')].find(element => element.dataset.focus === focused)?.focus({preventScroll:true});
  }

  function paintDetail() {
    dividerView.select(active);
    const item = recordFor(active);
    const isNew = active === newNode;
    const visible = Boolean(item || isNew);
    get('detail-empty').hidden = visible;
    get('detail-content').hidden = !visible;
    if (!visible) return;
    const chips = get('tag-chips');
    const edit = edits.get(active);
    const labels = isNew ? [...(edit?.tags ?? [])] : item?.tags ?? [];
    if (isNew && edit?.newTagName) labels.push({name:edit.newTagName});
    chips.hidden = !labels.length;
    const tagMarkup = labels.map(tag => screenshotTagChip(tag, escapeHTML)).join('');
    if (renderedTags !== tagMarkup) {
      renderedTags = tagMarkup;
      chips.innerHTML = tagMarkup;
      paintScreenshotTagColors(chips);
    }

    const attachment = edit?.attachment;
    paintImage(get('preview'), focusImageUrl(item?.url));
    const pending = get('pending-preview');
    paintImage(pending, attachment?.preview);
    pending.hidden = !attachment?.preview;
    get('attachment').hidden = !attachment;
    const filename = get('attachment-name');
    filename.textContent = filename.title = attachment?.name ?? '';

    const timestamp = get('detail-time');
    timestamp.hidden = isNew;
    get('detail-new').hidden = !isNew;
    if (item) {
      timestamp.dateTime = new Date(item.created_at * 1000).toISOString();
      timestamp.textContent = labelTime(item);
    }
    const value = edit?.note ?? item?.note ?? '';
    if (note.value !== value) note.value = value;
    noteView.paint(value, active);
    note.disabled = deleting === active || saving === active;

    const state = get('note-status');
    const error = draftNoteError(value) || edit?.noteError || edit?.error || (isNew && hasNewDraft() ? draftError : '');
    state.classList.toggle('error', Boolean(error));
    let status = '';
    if (edit?.attachmentWriting) status = draftText("正在保存图片…");
    else if (saving === active || (!isNew && edit?.note !== undefined)) status = draftText("正在保存…");
    else if (isNew && hasNewDraft()) status = draftWrite ? draftText("正在保留草稿…") : draftText("草稿已保留");
    if (state.textContent !== (error || status)) {
      state.textContent = error || status;
      state.title = state.textContent;
    }
  }

  function paintImage(image, url) {
    if (url) {
      if (image.getAttribute('src') !== url) image.src = url;
    } else if (image.hasAttribute('src')) image.removeAttribute('src');
  }

  function paint() {
    paintList();
    paintDetail();
    paintActions();
    const open = mobile.matches && sheetOpen && (active === newNode || Boolean(recordFor(active)));
    detail.classList.toggle('is-sheet-open', open);
    detail.inert = mobile.matches && !open;
    get('history').inert = open;
    loadOlderAtEnd();
  }

  function openRecord(id) {
    const showSheet = mobile.matches;
    if (active !== id) {
      void saveNote(active);
      excludedActive = undefined;
    }
    if (active !== id || (showSheet && !sheetOpen)) noteView.enter(id);
    active = id;
    sheetOpen = showSheet;
    paint();
    detailScroll.scrollTop = 0;
    if (sheetOpen) get(id === newNode ? 'back' : 'close').focus({preventScroll:true});
    else if (id === newNode) noteView.focus();
  }

  function closeDetail() {
    const id = active;
    void saveNote(id);
    detail.classList.remove('is-dropping');
    if (mobile.matches) sheetOpen = false;
    if (!mobile.matches || excludedActive) active = null;
    excludedActive = undefined;
    paint();
    const row = [...list.querySelectorAll('[data-node]')].find(button => button.dataset.node === id);
    (row && !row.disabled ? row : get('select')).focus({preventScroll:true});
  }

  async function saveNewRecord() {
    if (active !== newNode || get('save').disabled) return;
    const edit = edits.get(newNode);
    const {note:value, attachment, tags, newTagName} = edit;
    const fields = {note:value ?? '', tag_ids:tags?.map(tag => tag.id), new_tag_name:newTagName};
    delete edit.error;
    saving = newNode;
    paint();
    try {
      const item = attachment ? await savePicture(attachment, null, fields) : await post('create', fields);
      mutation++;
      clearEdit(newNode);
      if (newTagName) tagCatalog = undefined;
      if (active === newNode) active = item.id;
      storeSavedRecord(item);
      notify(draftText("记录已保存"));
    } catch (error) {
      edit.error = draftText("保存失败。") + error.message;
      notify(edit.error, true);
    } finally {
      saving = null;
      paint();
      if (active === newNode || !edits.has(newNode)) {
        // Save is disabled after a successful write. Keep keyboard focus in the detail.
        if (document.activeElement === document.body && list.isConnected) noteView.focus();
      }
    }
  }

  async function saveAttachment(id) {
    const edit = edits.get(id);
    if (!edit?.attachment || !canAddPicture(id)) return;
    edit.attachmentWriting = true;
    delete edit.error;
    paint();
    try {
      const item = await savePicture(edit.attachment, id);
      setAttachment(id, undefined);
      updateMedia(item);
      notify(draftText("图片已保存"));
    } catch (error) {
      edit.error = draftText("图片保存失败。") + error.message;
      notify(edit.error, true);
    } finally {
      delete edit.attachmentWriting;
      paint();
    }
  }

  async function saveNote(id, leaving = document.hidden) {
    if (id === newNode) return;
    const edit = edits.get(id);
    if (edit?.note === undefined || edit.composing) return;
    clearTimeout(edit.noteTimer);
    delete edit.noteTimer;
    if (edit.noteWriting || deleting === id) return edit.noteWriting;

    const value = edit.note;
    if (draftNoteError(value)) return;
    edit.noteWriting = persistNote(id, edit, value, leaving);
    if (active === id) paintDetail();
    return edit.noteWriting;
  }

  async function persistNote(id, edit, value, leaving) {
    delete edit.noteError;
    try {
      const body = JSON.stringify({id, note:value});
      const keepalive = leaving && new Blob([body]).size <= 64 * 1024;
      const saved = await request('/api/draft/timeline/note', {
        method:'POST', body, keepalive,
      });
      mutation++;
      const record = recordFor(id);
      if (record) storeSavedRecord({...record, note:saved.note, note_revision:saved.note_revision, unread:saved.unread});
      if (edit.note === saved.note) delete edit.note;
    } catch (error) {
      if (edits.get(id) === edit && edit.note === value) {
        edit.noteError = draftText("备注保存失败。") + error.message;
        if (active !== id) notify(edit.noteError, true);
      }
    } finally {
      delete edit.noteWriting;
      if (edits.get(id) === edit) {
        if (edit.note === undefined && !edit.attachment) edits.delete(id);
        paint();
        // If another edit is waiting without a timer, the timer expired during the write.
        if (edit.note !== undefined && edit.note !== value && !edit.noteTimer) void saveNote(id);
      }
    }
  }

  function applyCriteria(range, text, presence = noteFilter, unread = unreadFilter, tag = tagFilter, selectedTag = tagId) {
    if (dateRange?.start === range?.start && dateRange?.end === range?.end &&
        query === text && noteFilter === presence && unreadFilter === unread && tagFilter === tag && tagId === selectedTag) return;
    void saveNote(active);
    dateRange = range;
    query = text;
    noteFilter = presence;
    unreadFilter = unread;
    tagFilter = tag;
    tagId = selectedTag;
    pageController?.abort();
    pageController = null;
    pendingPage = null;
    records = new Map();
    excludedActive = undefined;
    nextBefore = null;
    loadedExtra = listReadFailed = olderPageFailed = false;
    picked.clear();
    scroll.scrollTop = 0;
    void loadPage();
    paint();
  }

  function loadOlderAtEnd() {
    if (pendingPage || nextBefore == null || olderPageFailed || !scroll.isConnected || get('history').inert) return;
    const remaining = scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop;
    if (remaining <= 96) void loadPage(true);
  }

  function loadPage(more = false) {
    if (pendingPage) return pendingPage;
    if (more && nextBefore == null) return Promise.resolve();
    const listState = get('list-state');
    if (!more && !records.size) listState.textContent = listState.title = draftText("正在读取记录…");
    loadingOlder = more;
    const params = new URLSearchParams();
    if (dateRange) {
      params.set('start', dateRange.start);
      params.set('end', dateRange.end);
    }
    if (query) params.set('q', query);
    if (noteFilter) params.set('has_note', noteFilter);
    if (unreadFilter) params.set('unread', unreadFilter);
    if (tagId) params.set('tag_id', tagId);
    else if (tagFilter) params.set('tag', tagFilter);
    if (more) params.set('before', nextBefore);
    const url = '/api/draft/timeline' + (params.size ? '?' + params : '');
    const controller = new AbortController();
    pageController = controller;
    const requestedMutation = mutation;
    let stale = false;
    pendingPage = request(url, {}, controller.signal).then(data => {
      if (controller.signal.aborted) return;
      stale = requestedMutation !== mutation;
      if (stale) return;
      records = mergeScreenshotPage(records, data, {more, retainOlder:loadedExtra});
      if (more || !loadedExtra || data.next_before == null) nextBefore = data.next_before;
      if (more || nextBefore == null) olderPageFailed = false;
      loadedExtra = (more || loadedExtra) && records.size > data.items.length;
      if (excludedActive && records.has(excludedActive.id)) excludedActive = undefined;
      if (typeof active === 'string' && active !== newNode && !recordFor(active)) active = undefined;
      selectDefaultRecord();
      for (const id of picked) if (!records.has(id)) picked.delete(id);
      const archive = get('legacy');
      archive.hidden = !data.legacy_text_url;
      if (data.legacy_text_url) {
        archive.href = data.legacy_text_url;
        if (typeof focusDesktop !== 'undefined' && focusDesktop) archive.onclick = async event => {
          event.preventDefault();
          try {
            const response = await focusFetch(data.legacy_text_url);
            if (!response.ok) throw new Error(draftText("无法读取旧草稿文字"));
            const link = document.createElement('a');
            link.download = 'focus-time-legacy-draft.txt';
            link.href = URL.createObjectURL(await response.blob());
            link.click();
            setTimeout(() => URL.revokeObjectURL(link.href), 1000);
          } catch (error) {
            notify(error.message, true);
          }
        };
      }
      showNative(data.native);
      if (!more) {
        listReadFailed = false;
        listState.textContent = listState.title = '';
      }
    }).catch(error => {
      if (controller.signal.aborted) return;
      if (more) olderPageFailed = true;
      else {
        listReadFailed = true;
        listState.textContent = listState.title = draftText("记录读取失败。") + error.message;
      }
    }).finally(() => {
      if (pageController !== controller) return;
      pageController = null;
      loadingOlder = false;
      pendingPage = null;
      if (stale && !more && list.isConnected) void loadPage();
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
      if (operation === 'copy') {
        for (const id of ids) {
          let edit;
          while ((edit = edits.get(id))?.note !== undefined) {
            if (edit.composing) throw new Error(draftText("请先完成备注输入"));
            await saveNote(id);
            if (edit.noteError) throw new Error(edit.noteError);
          }
        }
        const {note_revisions:revisions} = await post('copy', {ids});
        mutation++;
        for (const id of ids) {
          const item = recordFor(id);
          if (item?.unread && item.note_revision === revisions[id]) storeSavedRecord({...item, unread:false});
        }
        paint();
        notify(ids.length===1?draftText("已复制记录"):draftText("已按勾选顺序复制")  + ids.length +  draftText("条记录"));
      } else {
        const response = await (typeof focusFetch === 'function' ? focusFetch : fetch)('/api/draft/timeline/export', {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ids}),
          signal:AbortSignal.timeout(30000),
        });
        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          throw new Error(error.error || draftText("导出失败"));
        }
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = url;
        link.download = 'focus-time-screenshots.html';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        notify(draftText("已导出")  + ids.length +  draftText("条记录"));
      }
    } catch (error) {
      notify((operation==='copy'?draftText("复制失败。"):draftText("导出失败。")) + error.message, true);
    } finally {
      selectionBusy = false;
      paintActions();
    }
  }

  function pictureType(file) {
    if (file.size > draftImageMaxBytes) throw new Error(draftText("单张图片不能超过 24 MiB"));
    const type = draftImageTypes[file.name.split('.').pop().toLowerCase()] || file.type;
    if (!Object.values(draftImageTypes).includes(type)) throw new Error(draftText("不支持的图片类型"));
    return type;
  }

  function uploadPicture(file, id) {
    const headers = {'Content-Type':pictureType(file)};
    const params = new URLSearchParams({filename:file.name});
    if (id) params.set('id', id);
    return request('/api/draft/import?' + params, {method:'POST', body:file, headers});
  }

  function importPicturePath(path, id, fields) {
    const query = id ? '?id=' + encodeURIComponent(id) : '';
    return request('/api/draft/import' + query, {method:'POST', body:JSON.stringify({path, ...fields})});
  }

  async function savePicture(attachment, id, fields) {
    const {file, path} = attachment;
    if (!file) return importPicturePath(path, id, fields);
    if (!fields) return uploadPicture(file, id);
    if (!attachment.uploadId) {
      const params = new URLSearchParams({filename:file.name});
      const staged = await request('/api/draft/uploads?' + params, {
        method:'POST', body:file, headers:{'Content-Type':pictureType(file)},
      });
      attachment.uploadId = staged.upload_id;
      queueDraftWrite();
    }
    try {
      return await post('create', {...fields, upload_id:attachment.uploadId});
    } catch (error) {
      if (error.status === 404) {
        delete attachment.uploadId;
        queueDraftWrite();
      }
      throw error;
    }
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
      if (records.has(last.id)) openRecord(last.id);
    }
    if (errors.length) notify(draftText("图片导入失败。") + errors.join('；'), true);
    else notify(draftText("已导入")  + imported.length +  draftText("张图片"));
    importBusy = false;
    paintActions();
  }

  function setAttachment(id, attachment) {
    const edit = edits.get(id) ?? {};
    if (edit.attachment?.preview) URL.revokeObjectURL(edit.attachment.preview);
    edit.attachment = attachment;
    delete edit.error;
    if (attachment || edit.note !== undefined || edit.tags?.length || edit.newTagName) edits.set(id, edit);
    else edits.delete(id);
    if (id === newNode) queueDraftWrite();
  }

  function canAddPicture(id) {
    const item = recordFor(id);
    return (id === newNode || Boolean(item && !item.url)) &&
      saving !== id && deleting !== id && !edits.get(id)?.attachmentWriting;
  }

  function stagePicture(id, file, path) {
    if (!canAddPicture(id)) return;
    try {
      if (file) pictureType(file);
      const name = file?.name || path.split(/[\\/]/).at(-1).replace(/"$/, '');
      const preview = file ? URL.createObjectURL(file) : null;
      setAttachment(id, {file, path, name, preview});
      if (id === newNode) {
        paint();
        tagDialog.focusAfterPicture();
      }
      else void saveAttachment(id);
    } catch (error) {
      notify(draftText("添加图片失败。") + error.message, true);
    }
  }

  list.addEventListener('click', event => {
    const row = event.target.closest('[data-node]');
    if (!row || row.disabled) return;
    const id = row.dataset.node;
    if (!selecting || id !== active) {
      openRecord(id);
      return;
    }
    if (picked.has(id)) picked.delete(id);
    else if (picked.size >= 256) {
      notify(draftText("单次最多勾选 256 条记录"), true);
      return;
    } else picked.add(id);
    paintList();
    paintActions();
  });

  function editNote(composing) {
    if (!active) return;
    const id = active;
    const edit = edits.get(id) ?? {};
    const previous = recordFor(id)?.note ?? '';
    edit.note = note.value === previous && !edit.noteWriting && !edit.noteError ? undefined : note.value;
    delete edit.noteError;
    if (id === newNode) delete edit.error;
    if (edit.note === undefined && !edit.attachment && !edit.tags?.length && !edit.newTagName) edits.delete(id);
    else edits.set(id, edit);
    if (active === newNode) {
      queueDraftWrite();
      paintList();
    } else {
      clearTimeout(edit.noteTimer);
      delete edit.noteTimer;
      edit.composing = composing;
      if (edit.note !== undefined && !composing) edit.noteTimer = setTimeout(() => void saveNote(id), 400);
    }
    paintDetail();
    paintActions();
  }

  note.addEventListener('input', event => editNote(event.isComposing));
  note.addEventListener('compositionend', () => editNote(false));
  note.addEventListener('blur', () => void saveNote(active));
  get('save').addEventListener('click', () => void saveNewRecord());
  get('retry-attachment').addEventListener('click', () => {
    if (active !== newNode) void saveAttachment(active);
  });
  get('back').addEventListener('click', closeDetail);
  get('close').addEventListener('click', closeDetail);
  detail.addEventListener('keydown', event => {
    if (event.key === 'Escape' && mobile.matches && sheetOpen && saving !== active) closeDetail();
  });
  mobile.addEventListener('change', () => {
    selectDefaultRecord();
    paint();
  });

  async function deleteRecord(id) {
    deleting = id;
    paint();
    try {
      await post('delete', {id});
      mutation++;
      const visible = ordered();
      const index = visible.findIndex(item => item.id === id);
      records.delete(id);
      if (excludedActive?.id === id) excludedActive = undefined;
      picked.delete(id);
      clearEdit(id);
      if (active === id) active = visible[index + 1]?.id ?? visible[index - 1]?.id ?? null;
      notify(draftText("记录已删除"));
    } catch (error) {
      notify(draftText("删除失败。") + error.message, true);
    } finally {
      deleting = null;
      paint();
      if (recordFor(id)) void saveNote(id);
    }
  }

  get('delete').addEventListener('click', () => {
    const id = active;
    if (get('delete').disabled) return;
    confirmAction(draftText("删除这条记录？"), draftText("删除"), () => void deleteRecord(id));
  });

  get('copy').addEventListener('click', () => void runSelection([active], 'copy'));
  get('select').addEventListener('click', () => {
    selecting = !selecting;
    if (!selecting) picked.clear();
    paintList();
    paintActions();
  });
  get('copy-batch').addEventListener('click', () => void runSelection([...picked], 'copy'));
  get('export').addEventListener('click', () => void runSelection([...picked], 'export'));
  for (const id of ['expand', 'preview-open', 'annotate']) {
    get(id).addEventListener('click', () => {
      const item = recordFor(active);
      if (item?.url) viewer.open(item, id === 'annotate', labelTime(item));
    });
  }
  get('refresh').addEventListener('click', () => {
    autoRefresh = !autoRefresh;
    paintRefresh();
    void refreshVisible();
  });
  scroll.addEventListener('scroll', loadOlderAtEnd, {passive:true});
  new ResizeObserver(loadOlderAtEnd).observe(scroll);
  get('retry').addEventListener('click', () => void loadPage(!(listReadFailed && !records.size)));

  function applySearch() {
    clearTimeout(searchTimer);
    applyCriteria(dateRange, search.value.trim());
  }

  function scheduleSearch(composing = false) {
    paintFilters();
    clearTimeout(searchTimer);
    if (!composing) searchTimer = setTimeout(() => {
      if (list.isConnected) applySearch();
    }, 250);
  }

  search.addEventListener('input', event => scheduleSearch(event.isComposing));
  search.addEventListener('compositionend', () => scheduleSearch());
  search.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) applySearch();
  });
  function showSearch(open) {
    searchSlot.toggleAttribute('data-open', open);
    get('search-field').hidden = !open;
    get('search-toggle').setAttribute('aria-expanded', String(open));
    if (open) {
      filterMenu.open = false;
      search.focus({preventScroll:true});
    }
  }

  get('search-toggle').addEventListener('click', () => showSearch(!searchSlot.hasAttribute('data-open')));
  searchSlot.addEventListener('focusout', event => {
    if (!searchSlot.hasAttribute('data-open') || searchSlot.contains(event.relatedTarget) || search.value.trim()) return;
    showSearch(false);
    applySearch();
  });
  searchSlot.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || !searchSlot.hasAttribute('data-open')) return;
    event.preventDefault();
    showSearch(false);
    get('search-toggle').focus({preventScroll:true});
  });
  get('history').addEventListener('keydown', event => {
    const menu = event.target.closest('.screenshot-list-menu[open]');
    if (event.key !== 'Escape' || !menu) return;
    event.preventDefault();
    menu.open = false;
    menu.querySelector('summary').focus({preventScroll:true});
  });
  get('range').addEventListener('click', () => {
    filterMenu.open = false;
    get('filter-toggle').focus({preventScroll:true});
    openDateRange(dateRange, range => applyCriteria(range, query));
  });
  get('range-clear').addEventListener('click', () => {
    get('range').focus({preventScroll:true});
    applyCriteria(null, query);
  });
  for (const option of [...noteFilters, ...readFilters]) {
    option.addEventListener('click', () => {
      applyCriteria(dateRange, query, option.dataset.hasNote, option.dataset.unread);
    });
  }
  get('filter-reset').addEventListener('click', () => {
    clearTimeout(searchTimer);
    clearTimeout(tagTimer);
    search.value = tagFilterInput.value = '';
    showSearch(false);
    showTagOptions(false);
    get('range').focus({preventScroll:true});
    applyCriteria(null, '', '', '', '', '');
    paintFilters();
  });
  function applyTagSearch(name = tagFilterInput.value.trim(), id = '') {
    clearTimeout(tagTimer);
    applyCriteria(dateRange, query, noteFilter, unreadFilter, name, id);
    paintFilters();
  }

  function paintTagOptions() {
    const typed = tagFilterInput.value.trim();
    const search = tagId && typed === tagFilter ? '' : foldSearchText(typed);
    const matches = (tagChoices ?? []).filter(tag => foldSearchText(tag.name).includes(search));
    const choices = search ? matches : [{id:'', name:draftText("全部标签")}, ...matches];
    tagFilterInput.removeAttribute('aria-activedescendant');
    activeTagOption = -1;
    tagOptions.replaceChildren(...choices.map(({id, name}, index) => {
      const option = document.createElement('div');
      option.id = 'screenshot-tag-option-' + index;
      option.dataset.tagId = id;
      option.setAttribute('role', 'option');
      option.setAttribute('aria-selected', String(id === tagId && (Boolean(id) || !tagFilter)));
      option.textContent = name;
      return option;
    }));
    const status = tagLoad ? draftText("正在读取标签…") : tagError || (search && !matches.length ? draftText("没有匹配的标签") : '');
    if (status) {
      const message = document.createElement('p');
      message.setAttribute('role', 'status');
      message.textContent = status;
      tagOptions.append(message);
    }
  }

  function showTagOptions(open) {
    const changed = tagOptions.hidden === open;
    tagOptions.hidden = !open;
    tagFilterInput.setAttribute('aria-expanded', String(open));
    tagToggle.setAttribute('aria-expanded', String(open));
    tagToggle.setAttribute('aria-label', open ? draftText("收起标签选项") : draftText("展开标签选项"));
    if (!open) {
      tagFilterInput.removeAttribute('aria-activedescendant');
      return;
    }
    if (changed && !tagLoad) {
      tagError = '';
      const load = loadTags(true);
      tagLoad = load;
      load.then(({items}) => {
        if (tagLoad === load) tagChoices = items;
      }).catch(error => {
        if (tagLoad === load) tagError = error.message;
      }).finally(() => {
        if (tagLoad !== load) return;
        tagLoad = undefined;
        if (!tagOptions.hidden) paintTagOptions();
      });
    }
    paintTagOptions();
  }

  function chooseTag(option) {
    const id = option.dataset.tagId;
    const name = id ? option.textContent : '';
    tagFilterInput.value = name;
    applyTagSearch(name, id);
    tagFilterInput.focus({preventScroll:true});
    showTagOptions(false);
  }

  tagFilterInput.addEventListener('focus', () => showTagOptions(true));
  tagFilterInput.addEventListener('click', () => {
    if (tagOptions.hidden) showTagOptions(true);
  });
  tagFilterInput.addEventListener('input', event => {
    clearTimeout(tagTimer);
    showTagOptions(true);
    paintFilters();
    if (!event.isComposing) tagTimer = setTimeout(() => applyTagSearch(), 200);
  });
  tagFilterInput.addEventListener('compositionend', () => {
    applyTagSearch();
    paintTagOptions();
  });
  tagFilterInput.addEventListener('keydown', event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === 'Escape' && !tagOptions.hidden) {
      event.preventDefault();
      event.stopPropagation();
      showTagOptions(false);
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (tagOptions.hidden) showTagOptions(true);
      const options = [...tagOptions.querySelectorAll('[role=option]')];
      if (!options.length) return;
      const step = event.key === 'ArrowDown' ? 1 : -1;
      activeTagOption = activeTagOption < 0 && step < 0 ? options.length - 1 :
        (activeTagOption + step + options.length) % options.length;
      const option = options[activeTagOption];
      tagOptions.querySelector('.is-active')?.classList.remove('is-active');
      option.classList.add('is-active');
      tagFilterInput.setAttribute('aria-activedescendant', option.id);
      option.scrollIntoView({block:'nearest'});
    } else if (event.key === 'Enter') {
      event.preventDefault();
      const option = !tagOptions.hidden && tagOptions.querySelector('.is-active');
      if (option) chooseTag(option);
      else {
        if (tagFilterInput.value.trim() !== tagFilter) applyTagSearch();
        showTagOptions(false);
      }
    }
  });
  tagToggle.addEventListener('click', () => {
    const open = tagOptions.hidden;
    if (open) tagFilterInput.focus({preventScroll:true});
    showTagOptions(open);
  });
  tagOptions.addEventListener('mousedown', event => event.preventDefault());
  tagOptions.addEventListener('click', event => {
    const option = event.target.closest('[role=option]');
    if (option) chooseTag(option);
  });
  get('tag-filter-area').addEventListener('focusout', event => {
    if (!event.currentTarget.contains(event.relatedTarget)) showTagOptions(false);
  });
  filterMenu.addEventListener('toggle', () => {
    if (!filterMenu.open) showTagOptions(false);
  });
  get('tag-filter-clear').addEventListener('click', () => {
    tagFilterInput.value = '';
    applyTagSearch();
    tagFilterInput.focus();
    showTagOptions(true);
  });
  const tagDialog = mountTimelineTags(get, {request, loadTags, escapeHTML, icon, confirmAction,
    record: () => active === newNode ? {
      id:newNode, draft:true, tags:edits.get(newNode)?.tags, newTagName:edits.get(newNode)?.newTagName,
    } : recordFor(active),
    refresh: (tags, tagNamesChanged) => {
      mutation++;
      if (tags) {
        if (tagCatalog) tagCatalog = {...tagCatalog, items:tags};
        tagLoad = tagError = undefined;
        tagChoices = tags;
        const tagsById = new Map(tags.map(tag => [tag.id, tag]));
        if (tagId && !tagsById.has(tagId)) {
          tagFilterInput.value = '';
          applyTagSearch('', '');
        } else if (tagId && tagNamesChanged && tagFilterInput.value === tagFilter) {
          tagFilterInput.value = tagFilter = tagsById.get(tagId).name;
        }
        for (const item of [...records.values(), ...(excludedActive ? [excludedActive] : [])]) {
          if (item.tags?.length) storeSavedRecord({...item, tags:item.tags.map(tag => tagsById.get(tag.id)).filter(Boolean)});
        }
      }
      paint();
      // A name change may affect records beyond the loaded page.
      if (tagFilter && tagNamesChanged) {
        pageController?.abort();
        pendingPage = null;
        records.clear();
        nextBefore = null;
        picked.clear();
        loadedExtra = olderPageFailed = false;
        void loadPage();
      }
    },
    save: async (item, tags, newName) => {
      if (item.draft) {
        const edit = edits.get(newNode) ?? {};
        edit.tags = tags;
        edit.newTagName = newName;
        delete edit.error;
        edits.set(newNode, edit);
        queueDraftWrite();
        paint();
        return tags;
      }
      const ids = tags.map(tag => tag.id);
      const saved = await post('tags', {id:item.id, tag_ids:ids, new_tag_name:newName});
      mutation++;
      const current = recordFor(item.id) ?? item;
      storeSavedRecord({...current, tags:saved.tags});
      if (newName) tagCatalog = undefined;
      paint();
      return saved.tags;
    },
  });
  get('attach').addEventListener('click', () => {
    attachmentId = active;
    get('files').click();
  });
  get('files').addEventListener('change', event => {
    const [file] = event.target.files;
    event.target.value = '';
    if (attachmentId && file) stagePicture(attachmentId, file);
    attachmentId = null;
  });
  get('detach').addEventListener('click', () => {
    setAttachment(active, undefined);
    paint();
    get('attach').focus({preventScroll:true});
  });

  const droppingFile = event => (active === newNode || recordFor(active)) && event.dataTransfer?.types.includes('Files');
  detail.addEventListener('dragover', event => {
    if (!droppingFile(event)) return;
    event.preventDefault();
    const allowed = canAddPicture(active);
    event.dataTransfer.dropEffect = allowed ? 'copy' : 'none';
    detail.classList.toggle('is-dropping', allowed);
  });
  detail.addEventListener('dragleave', event => {
    if (!detail.contains(event.relatedTarget)) detail.classList.remove('is-dropping');
  });
  detail.addEventListener('drop', event => {
    if (!droppingFile(event)) return;
    event.preventDefault();
    detail.classList.remove('is-dropping');
    if (!canAddPicture(active)) return;
    const files = event.dataTransfer.files;
    if (files.length === 1) stagePicture(active, files[0]);
    else if (files.length > 1) notify(draftText("每条记录可添加一张图片。"), true);
  });

  document.addEventListener('paste', event => {
    if (!list.isConnected || get('viewer').open || get('tag-dialog').open) return;
    const data = event.clipboardData;
    if (!data) return;
    const files = [...data.files];
    const text = data.getData('text/plain');
    const editable = event.target.closest?.('input, textarea, [contenteditable]');
    const path = draftPath(text);
    if (canAddPicture(active) && (active === newNode || detail.contains(event.target)) &&
        (!editable || editable === note) && (path || files.length === 1 && !text.trim())) {
      event.preventDefault();
      stagePicture(active, path ? null : files[0], path);
      return;
    }
    if (editable) return;
    const paths = text.split(/\r?\n/).map(draftPath).filter(Boolean);
    if (!files.length && !paths.length) return;
    event.preventDefault();
    void importPictures(paths.length ? [] : files, paths);
  });
  const refreshVisible = () => {
    if (autoRefresh && isForeground()) return loadPage();
  };
  window.addEventListener('focus', () => {
    paintRefresh();
    void refreshVisible();
  });
  window.addEventListener('blur', paintRefresh);
  document.addEventListener('visibilitychange', () => {
    paintRefresh();
    if (document.hidden) void saveNote(active);
  });
  window.addEventListener('beforeunload', event => {
    void saveNote(active, true);
    const dirtyExisting = [...edits].some(([id, edit]) => id !== newNode && (edit.note !== undefined || edit.attachment));
    const dirtyDraft = draftWrite || saving === newNode || (draftError && hasNewDraft());
    if (!dirtyExisting && !dirtyDraft && !viewer.hasChanges()) return;
    event.preventDefault();
    event.returnValue = '';
  });

  detail.inert = mobile.matches;
  void restoreNewDraft();
  void loadPage();
  function refresh() {
    if (search.value.trim() !== query) applySearch();
    else return loadPage();
  }

  return {refresh, refreshVisible, refreshDateLabels:paintList, showNative};
}

if (typeof module !== 'undefined') module.exports = {draftPath, mergeScreenshotPage};
