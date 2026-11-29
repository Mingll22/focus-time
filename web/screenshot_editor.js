'use strict';

const screenshotTools = [
  ['brush', '画笔'], ['rectangle', '矩形'], ['ellipse', '椭圆'], ['line', '直线'], ['arrow', '箭头'], ['text', '文字'],
];
const screenshotGlyphs = {
  brush:'M2 14 3 10 11 2 14 5 6 13ZM9 4l3 3',
  rectangle:'M1.5 3h13v10h-13z', ellipse:'M1.5 8a6.5 5 0 1 0 13 0 6.5 5 0 1 0-13 0',
  line:'M2 8h12', arrow:'M2 14 14 2M8 2h6v6', text:'M2 3h12M8 3v11',
  undo:'M5 3 1 7l4 4M2 7C7 7 14 5 14 12.5',
  close:'m2.5 2.5 11 11m0-11-11 11', save:'m2 8 4 4 8-8',
};
const screenshotColors = [
  ['红色', '#eb4e45'], ['黄色', '#e6a62a'], ['绿色', '#299a6a'],
  ['蓝色', '#357bdf'], ['白色', '#ffffff'], ['黑色', '#242a27'],
];
const screenshotWeights = [['细', 2], ['中', 3.5], ['粗', 6]];
const screenshotLineSnapRatio = 0.099;

function snapScreenshotLine(start, end) {
  const dx = Math.abs(end.x - start.x);
  const dy = Math.abs(end.y - start.y);
  // Snap within about 5.7 degrees of either axis.
  if (dy <= dx * screenshotLineSnapRatio) return {x:end.x, y:start.y};
  if (dx <= dy * screenshotLineSnapRatio) return {x:start.x, y:end.y};
  return end;
}

function drawScreenshotMark(context, mark) {
  const [start, end] = mark.points;
  context.fillStyle = context.strokeStyle = mark.color;
  context.lineWidth = mark.weight;
  context.lineCap = context.lineJoin = 'round';
  context.beginPath();
  if (mark.tool === 'text') {
    context.font = `${mark.fontSize}px "Microsoft YaHei UI", sans-serif`;
    context.textBaseline = 'top';
    context.fillText(mark.text, start.x, start.y);
    return;
  }
  if (!end) {
    context.arc(start.x, start.y, mark.weight / 2, 0, Math.PI * 2);
    context.fill();
    return;
  }
  const dx = end.x - start.x, dy = end.y - start.y;
  switch (mark.tool) {
    case 'rectangle':
      context.rect(start.x, start.y, dx, dy);
      break;
    case 'ellipse':
      context.ellipse(start.x + dx / 2, start.y + dy / 2, Math.abs(dx / 2), Math.abs(dy / 2), 0, 0, 2 * Math.PI);
      break;
    case 'arrow': {
      context.moveTo(start.x, start.y);
      context.lineTo(end.x, end.y);
      const angle = Math.atan2(dy, dx);
      const length = Math.min(Math.hypot(dx, dy) / 3, mark.weight * 4);
      for (const direction of [angle + .5, angle - .5]) {
        context.moveTo(end.x, end.y);
        context.lineTo(end.x - length * Math.cos(direction), end.y - length * Math.sin(direction));
      }
      break;
    }
    default:
      context.moveTo(start.x, start.y);
      for (const point of mark.points.slice(1)) context.lineTo(point.x, point.y);
  }
  context.stroke();
}

function mountScreenshotViewer(dialog, {onSave, confirmAction}) {
  const icon = name => `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${screenshotGlyphs[name]}"/></svg>`;
  const control = (action, title, body, attrs = '', kind = '') =>
    `<button type="button" class="icon-button ${kind}" data-viewer="${action}" aria-label="${title}" title="${title}" ${attrs}>${body}</button>`;
  dialog.innerHTML = `
    <div class="screenshot-viewer-head">
      <span data-viewer="name"></span>
      <div class="screenshot-actions">
        ${control('close','关闭',icon('close'))}
        ${control('save','保存涂鸦',icon('save'),'disabled hidden','editor-confirm')}
      </div>
    </div>
    <div class="screenshot-editor-stage">
      <div class="screenshot-image-stack">
        <img alt="" draggable="false">
        <canvas class="screenshot-editor-base" aria-hidden="true" hidden></canvas>
        <canvas class="screenshot-editor-ink" aria-label="截图涂鸦画布" hidden></canvas>
        <input type="text" aria-label="图内文字" maxlength="200" autocomplete="off" hidden>
      </div>
    </div>
    <div class="screenshot-editor-toolbar" hidden>
      <div class="screenshot-editor-tools" role="group" aria-label="标注工具">
        ${screenshotTools.map(([tool,title]) =>
          control(tool,title,icon(tool),'aria-pressed="false" aria-expanded="false" aria-controls="editor-options"')).join('')}
        <span class="editor-divider" aria-hidden="true"></span>
        ${control('undo','撤销标注',icon('undo'),'disabled')}
      </div>
      <div class="screenshot-editor-options-slot">
        <div class="screenshot-editor-options" id="editor-options" aria-label="标注颜色与粗细" role="group" hidden>
          ${screenshotColors.map(([name,color]) => control('color-'+color,name,
            '<span class="editor-color"></span>','aria-pressed="false"')).join('')}
          <span class="editor-divider" aria-hidden="true"></span>
          ${screenshotWeights.map(([label,weight]) => control('weight-'+weight,label+'线条',
            '<span class="editor-weight"></span>','aria-pressed="false"')).join('')}
        </div>
      </div>
    </div>
    <div class="screenshot-editor-error" role="status"></div>`;
  const get = key => dialog.querySelector('[data-viewer="' + key + '"]');
  const stage = dialog.querySelector('.screenshot-editor-stage');
  const stack = dialog.querySelector('.screenshot-image-stack');
  const toolbar = dialog.querySelector('.screenshot-editor-toolbar');
  const options = toolbar.querySelector('.screenshot-editor-options');
  const error = dialog.querySelector('.screenshot-editor-error');
  const image = stack.querySelector('img');
  const base = stack.querySelector('.screenshot-editor-base');
  const canvas = stack.querySelector('.screenshot-editor-ink');
  const input = stack.querySelector('input');
  const preview = canvas.getContext('2d');
  const marks = [];
  let item, editing, ready, busy, stroke, textMark, pointer, frame;
  let tool = 'brush', color = screenshotColors[0][1], weight = screenshotWeights[1][1];

  for (const [,color] of screenshotColors) get('color-'+color).firstElementChild.style.backgroundColor = color;
  for (const [,weight] of screenshotWeights) {
    get('weight-'+weight).firstElementChild.style.height = weight + 'px';
  }

  function paintTools() {
    for (const [name] of screenshotTools) {
      get(name).setAttribute('aria-pressed', name === tool);
      get(name).setAttribute('aria-expanded', name === tool && !options.hidden);
    }
    for (const [,value] of screenshotColors) get('color-'+value).setAttribute('aria-pressed', value === color);
    for (const [,value] of screenshotWeights) get('weight-'+value).setAttribute('aria-pressed', value === weight);
    get('undo').disabled = busy || !marks.length;
    get('save').disabled = busy || !ready || !hasChanges();
    get('close').disabled = busy;
  }

  function redraw() {
    if (!editing || !ready || frame) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      preview.resetTransform();
      preview.clearRect(0, 0, canvas.width, canvas.height);
      preview.scale(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight);
      for (const mark of marks) drawScreenshotMark(preview, mark);
      if (stroke) drawScreenshotMark(preview, stroke);
    });
  }

  function layout() {
    if (!dialog.open || !ready) return;
    const scale = Math.min(stage.clientWidth / image.naturalWidth, stage.clientHeight / image.naturalHeight);
    const width = Math.max(1, Math.round(image.naturalWidth * scale));
    const height = Math.max(1, Math.round(image.naturalHeight * scale));
    stack.style.width = width + 'px';
    stack.style.height = height + 'px';
    if (editing) {
      const inset = Math.max(0, Math.min((stage.clientWidth - width) / 2, stage.clientWidth - toolbar.offsetWidth));
      toolbar.style.marginInlineEnd = Math.round(inset) + 'px';
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const pixels = [Math.round(width * ratio), Math.round(height * ratio)];
      if (canvas.width !== pixels[0] || canvas.height !== pixels[1]) {
        canvas.width = pixels[0];
        canvas.height = pixels[1];
      }
      if (!base.hidden && (base.width !== pixels[0] || base.height !== pixels[1])) {
        [base.width, base.height] = pixels;
        base.getContext('2d').drawImage(image, 0, 0, base.width, base.height);
      }
      redraw();
    }
  }
  const resize = new ResizeObserver(layout);
  resize.observe(stage);

  function hasChanges() {
    return dialog.open && Boolean(marks.length || input.value.trim());
  }

  function finishText(accept = true) {
    if (!textMark) return;
    const text = input.value.trim();
    if (accept && text) marks.push({...textMark, text});
    textMark = null;
    input.value = '';
    input.hidden = true;
    paintTools();
    redraw();
  }

  const point = event => ({
    x:Math.min(image.naturalWidth, Math.max(0, (event.clientX-pointer.left) * pointer.xScale)),
    y:Math.min(image.naturalHeight, Math.max(0, (event.clientY-pointer.top) * pointer.yScale)),
  });

  canvas.addEventListener('pointerdown', event => {
    if (!ready || busy || stroke || event.button !== 0) return;
    const bounds = canvas.getBoundingClientRect();
    pointer = {
      id:event.pointerId, left:bounds.left, top:bounds.top,
      xScale:image.naturalWidth / bounds.width, yScale:image.naturalHeight / bounds.height,
    };
    const start = point(event);
    const mark = {tool, color, weight:weight * pointer.xScale, points:[start]};
    if (tool === 'text') {
      finishText();
      textMark = {...mark, fontSize:Math.round(18 * pointer.xScale)};
      input.style.left = Math.min(start.x / image.naturalWidth * 100, 76) + '%';
      input.style.top = Math.max(0, Math.min(start.y / pointer.yScale, bounds.height - 35)) + 'px';
      input.hidden = false;
      input.focus();
    } else {
      stroke = mark;
      canvas.setPointerCapture(event.pointerId);
      redraw();
    }
  });

  function extend(event) {
    if (!stroke || event.pointerId !== pointer.id) return;
    if (stroke.tool === 'brush') {
      const samples = event.getCoalescedEvents?.() || [];
      for (const sample of samples.length ? samples : [event]) stroke.points.push(point(sample));
    } else {
      const end = point(event);
      stroke.points[1] = stroke.tool === 'line' ? snapScreenshotLine(stroke.points[0], end) : end;
    }
    redraw();
  }

  canvas.addEventListener('pointermove', extend);
  canvas.addEventListener('pointerup', event => {
    if (!stroke || event.pointerId !== pointer.id) return;
    extend(event);
    const [start,end] = stroke.points;
    if (stroke.tool === 'brush' && end && stroke.points.every(p => p.x === start.x && p.y === start.y)) {
      stroke.points.length = 1;
    }
    if (stroke.tool === 'brush' || (end && Math.hypot(end.x-start.x, end.y-start.y) > pointer.xScale * 2)) {
      marks.push(stroke);
    }
    stroke = null;
    paintTools();
    redraw();
  });
  canvas.addEventListener('lostpointercapture', () => {
    if (!stroke) return;
    stroke = null;
    redraw();
  });

  input.addEventListener('input', paintTools);
  input.addEventListener('blur', () => finishText());
  input.addEventListener('keydown', event => {
    if (event.isComposing || event.key !== 'Enter' && event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    finishText(event.key === 'Enter');
  });

  function close() {
    if (busy) return;
    if (hasChanges()) confirmAction('放弃这次涂鸦？', '放弃', () => dialog.close());
    else dialog.close();
  }
  function undo() {
    if (busy) return;
    marks.pop();
    paintTools();
    redraw();
  }

  async function save() {
    if (busy || !ready) return;
    finishText();
    if (!marks.length) return;
    busy = true;
    error.textContent = '';
    paintTools();
    const output = document.createElement('canvas');
    try {
      output.width = image.naturalWidth;
      output.height = image.naturalHeight;
      const context = output.getContext('2d');
      context.drawImage(image, 0, 0);
      for (const mark of marks) drawScreenshotMark(context, mark);
      const png = await new Promise(resolve => output.toBlob(resolve, 'image/png'));
      if (!png) throw new Error('无法导出图片');
      await onSave(item, png);
      marks.length = 0;
      dialog.close();
    } catch (reason) {
      error.textContent = '保存涂鸦失败。' + reason.message;
    } finally {
      output.width = output.height = 0;
      busy = false;
      paintTools();
    }
  }

  dialog.addEventListener('click', event => {
    const action = event.target.closest('button[data-viewer]')?.dataset.viewer;
    if (!action || busy) return;
    if (action === 'save') void save();
    else if (action === 'close') close();
    else if (action === 'undo') undo();
    else if (action.startsWith('color-')) color = action.slice(6);
    else if (action.startsWith('weight-')) weight = Number(action.slice(7));
    else {
      options.hidden = tool === action && !options.hidden;
      tool = action;
    }
    paintTools();
  });
  dialog.addEventListener('keydown', event => {
    if (editing && event.target !== input && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      undo();
    }
  });
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('close', () => {
    item = null;
    stroke = textMark = null;
    input.value = '';
    marks.length = 0;
    if (frame) cancelAnimationFrame(frame);
    frame = null;
    canvas.width = canvas.height = 0;
    base.width = base.height = 0;
    image.removeAttribute('src');
  });

  async function open(record, annotate, label) {
    if (dialog.open) return;
    item = record;
    editing = annotate;
    ready = busy = false;
    error.textContent = '';
    image.alt = '截图';
    image.src = record.url;
    image.hidden = annotate && /\.gif$/i.test(record.path);
    base.hidden = !image.hidden;
    get('name').textContent = label;
    get('save').hidden = !annotate;
    toolbar.hidden = canvas.hidden = !annotate;
    input.hidden = true;
    options.hidden = !annotate;
    paintTools();
    dialog.setAttribute('aria-label', annotate ? '截图涂鸦' : '查看截图');
    dialog.showModal();
    try {
      await image.decode();
      if (item !== record || !dialog.open) return;
      ready = true;
      layout();
      paintTools();
    } catch {
      if (item === record && dialog.open) error.textContent = '无法读取截图。';
    }
  }
  return {open, hasChanges};
}

if (typeof module !== 'undefined' && module.exports) module.exports = {snapScreenshotLine};
