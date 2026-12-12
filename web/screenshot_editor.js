'use strict';

const editorText = typeof module !== 'undefined' ? require('./locale.js').focusText : focusText;

const screenshotTools = [
  ['select', editorText("选择图形")], ['brush', editorText("画笔")], ['rectangle', editorText("矩形")], ['ellipse', editorText("椭圆")], ['line', editorText("直线")], ['arrow', editorText("箭头")], ['text', editorText("文字")],
];
const screenshotGlyphs = {
  select:'M3 2l10 7-5 1-3 4z',
  brush:'M2 14 3 10 11 2 14 5 6 13ZM9 4l3 3',
  rectangle:'M1.5 3h13v10h-13z', ellipse:'M1.5 8a6.5 5 0 1 0 13 0 6.5 5 0 1 0-13 0',
  line:'M2 8h12', arrow:'M2 14 14 2M8 2h6v6', text:'M2 3h12M8 3v11',
  undo:'M5 3 1 7l4 4M2 7C7 7 14 5 14 12.5',
  remove:'M2.5 4h11M6 4V2.5h4V4M4 4l.8 9h6.4l.8-9M6.8 6.5v4M9.2 6.5v4',
  close:'m2.5 2.5 11 11m0-11-11 11', save:'m2 8 4 4 8-8',
};
const screenshotColors = [
  [editorText("红色"), '#eb4e45'], [editorText("黄色"), '#e6a62a'], [editorText("绿色"), '#299a6a'],
  [editorText("蓝色"), '#357bdf'], [editorText("白色"), '#ffffff'], [editorText("黑色"), '#242a27'],
];
const screenshotWeights = [[editorText("细"), 2], [editorText("中"), 3.5], [editorText("粗"), 6]];
const screenshotLineSnapRatio = 0.099;

function snapScreenshotLine(start, end) {
  const dx = Math.abs(end.x - start.x);
  const dy = Math.abs(end.y - start.y);
  // Snap within about 5.7 degrees of either axis.
  if (dy <= dx * screenshotLineSnapRatio) return {x:end.x, y:start.y};
  if (dx <= dy * screenshotLineSnapRatio) return {x:start.x, y:end.y};
  return end;
}

const isScreenshotBox = tool => tool === 'rectangle' || tool === 'ellipse';
const isScreenshotShape = tool => isScreenshotBox(tool) || tool === 'line' || tool === 'arrow';
const boundScreenshotPoint = (value, min, max) => Math.max(min, Math.min(max, value));

const screenshotSideGrips = [
  [-1, 0, 'ew-resize'], [0, -1, 'ns-resize'], [1, 0, 'ew-resize'], [0, 1, 'ns-resize'],
];
const screenshotCornerGrips = [
  [-1, -1, 'nwse-resize'], [1, -1, 'nesw-resize'], [-1, 1, 'nesw-resize'], [1, 1, 'nwse-resize'],
];
const screenshotBoxGrips = [...screenshotCornerGrips, ...screenshotSideGrips];

function screenshotBounds(points) {
  let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
  for (const {x, y} of points) {
    left = Math.min(left, x);
    right = Math.max(right, x);
    top = Math.min(top, y);
    bottom = Math.max(bottom, y);
  }
  return {left, right, top, bottom};
}

function screenshotShapeGrips(tool, points) {
  if (tool === 'brush') return [];
  if (tool !== 'text' && !isScreenshotBox(tool)) {
    return points.map((point, endpoint) => ({...point, endpoint, cursor:'crosshair'}));
  }
  const [a, b] = points;
  const x = [Math.min(a.x, b.x), (a.x + b.x) / 2, Math.max(a.x, b.x)];
  const y = [Math.min(a.y, b.y), (a.y + b.y) / 2, Math.max(a.y, b.y)];
  const grips = tool === 'text' ? screenshotCornerGrips :
    tool === 'rectangle' ? screenshotBoxGrips : screenshotSideGrips;
  return grips.map(([sideX, sideY, cursor]) => ({x:x[sideX + 1], y:y[sideY + 1], sideX, sideY, cursor}));
}

function adjustScreenshotShape(tool, points, grip, dx, dy, width, height) {
  const [a, b] = points;
  if (!dx && !dy) return points;
  const {left, right, top, bottom} = screenshotBounds(points);
  if (!grip) {
    dx = boundScreenshotPoint(dx, Math.min(0, -left), Math.max(0, width - right));
    dy = boundScreenshotPoint(dy, Math.min(0, -top), Math.max(0, height - bottom));
    return points.map(({x, y}) => ({x:x + dx, y:y + dy}));
  }
  if (grip.endpoint !== undefined) {
    const moved = points[grip.endpoint], fixed = points[1 - grip.endpoint];
    let next = {x:boundScreenshotPoint(moved.x + dx, 0, width), y:boundScreenshotPoint(moved.y + dy, 0, height)};
    if (tool === 'line') next = snapScreenshotLine(fixed, next);
    if (next.x === fixed.x && next.y === fixed.y) return null;
    return grip.endpoint === 0 ? [next, fixed] : [fixed, next];
  }

  if (tool === 'text') {
    const boxWidth = right - left, boxHeight = bottom - top;
    const anchorX = grip.sideX < 0 ? right : left, anchorY = grip.sideY < 0 ? bottom : top;
    const cornerX = grip.sideX * boxWidth, cornerY = grip.sideY * boxHeight;
    // Project the drag onto the diagonal from the opposite corner.
    const scale = 1 + (dx * cornerX + dy * cornerY) / (cornerX ** 2 + cornerY ** 2);
    const maxScale = Math.max(1, Math.min(
      (grip.sideX < 0 ? anchorX : width - anchorX) / boxWidth,
      (grip.sideY < 0 ? anchorY : height - anchorY) / boxHeight));
    const factor = boundScreenshotPoint(scale, Math.min(1, 7 / boxHeight), maxScale);
    const x = anchorX + cornerX * factor, y = anchorY + cornerY * factor;
    return [
      {x:Math.min(anchorX, x), y:Math.min(anchorY, y)},
      {x:Math.max(anchorX, x), y:Math.max(anchorY, y)},
    ];
  }

  return [
    {
      x:grip.sideX < 0 ? boundScreenshotPoint(left + dx, Math.min(0, left), right - Math.min(1, right - left)) : left,
      y:grip.sideY < 0 ? boundScreenshotPoint(top + dy, Math.min(0, top), bottom - Math.min(1, bottom - top)) : top,
    },
    {
      x:grip.sideX > 0 ? boundScreenshotPoint(right + dx, left + Math.min(1, right - left), Math.max(width, right)) : right,
      y:grip.sideY > 0 ? boundScreenshotPoint(bottom + dy, top + Math.min(1, bottom - top), Math.max(height, bottom)) : bottom,
    },
  ];
}

function screenshotArrowWings(start, end, weight) {
  const angle = Math.atan2(end.y - start.y, end.x - start.x);
  const length = Math.min(Math.hypot(end.x - start.x, end.y - start.y) / 3, weight * 4);
  return [angle + .5, angle - .5].map(direction => ({
    x:end.x - length * Math.cos(direction), y:end.y - length * Math.sin(direction),
  }));
}

function nearScreenshotSegment(point, a, b, tolerance) {
  const dx = b.x - a.x, dy = b.y - a.y;
  const x = point.x - a.x, y = point.y - a.y;
  const t = boundScreenshotPoint((x * dx + y * dy) / (dx * dx + dy * dy), 0, 1);
  return Math.hypot(x - dx * t, y - dy * t) <= tolerance;
}

function hitScreenshotShape(mark, point, scale, interior) {
  const [a, b] = mark.points;
  if (mark.tool === 'text') {
    const inset = 3 * scale;
    return interior && point.x >= a.x - inset && point.x <= b.x + inset &&
      point.y >= a.y - inset && point.y <= b.y + inset;
  }
  const tolerance = Math.max(5 * scale, mark.weight / 2 + 2 * scale);
  if (mark.tool === 'brush') {
    if (mark.points.length === 1) return Math.hypot(point.x - a.x, point.y - a.y) <= tolerance;
    return mark.points.some((next, index) =>
      index > 0 && nearScreenshotSegment(point, mark.points[index - 1], next, tolerance));
  }
  if (!isScreenshotShape(mark.tool)) return false;
  if (!isScreenshotBox(mark.tool)) {
    return nearScreenshotSegment(point, a, b, tolerance) ||
      mark.tool === 'arrow' && screenshotArrowWings(a, b, mark.weight)
        .some(wing => nearScreenshotSegment(point, b, wing, tolerance));
  }
  const rx = Math.abs(a.x - b.x) / 2, ry = Math.abs(a.y - b.y) / 2;
  const x = Math.abs(point.x - (a.x + b.x) / 2), y = Math.abs(point.y - (a.y + b.y) / 2);
  if (mark.tool === 'rectangle') {
    return x <= rx + tolerance && y <= ry + tolerance &&
      (interior || x >= rx - tolerance || y >= ry - tolerance);
  }
  const inEllipse = (w, h) => w > 0 && h > 0 && (x / w) ** 2 + (y / h) ** 2 <= 1;
  return inEllipse(rx + tolerance, ry + tolerance) && (interior || !inEllipse(rx - tolerance, ry - tolerance));
}

const screenshotTextFont = '"Microsoft YaHei UI", sans-serif';
const screenshotTextSizes = [[editorText("小"), 14], [editorText("中"), 18], [editorText("大"), 28]];
const screenshotCharacters = new Intl.Segmenter(undefined, {granularity:'grapheme'});
const screenshotTextLineHeight = 1.2;

function measureScreenshotText(context, fontSize, text) {
  context.font = `${fontSize}px ${screenshotTextFont}`;
  context.textBaseline = 'alphabetic';
  return context.measureText(text);
}

function wrapScreenshotText(context, text, width) {
  const lines = [];
  for (const paragraph of text.split('\n')) {
    let line = '';
    for (const word of paragraph.match(/[^\s]+[ \t]*|[ \t]+/g) || []) {
      if (line && context.measureText(line + word.trimEnd()).width > width) {
        lines.push(line.trimEnd());
        line = '';
      }
      if (context.measureText(word.trimEnd()).width > width) {
        for (const {segment} of screenshotCharacters.segment(word)) {
          if (line && context.measureText(line + segment).width > width) {
            lines.push(line);
            line = '';
          }
          line += segment;
        }
      } else line += word;
    }
    lines.push(line);
  }
  return lines;
}

function layoutScreenshotText(context, text, origin, fontSize, imageWidth, imageHeight, padding) {
  const y = boundScreenshotPoint(origin.y, 0, Math.max(0, imageHeight - fontSize * screenshotTextLineHeight));
  const availableHeight = imageHeight - y;
  measureScreenshotText(context, fontSize, '');
  let lines = wrapScreenshotText(context, text, imageWidth - padding);
  const size = Math.min(fontSize, availableHeight / (lines.length * screenshotTextLineHeight));
  measureScreenshotText(context, size, '');
  lines = wrapScreenshotText(context, text, imageWidth - padding);
  const textWidth = Math.max(1, ...lines.map(line => context.measureText(line.trimEnd()).width));
  const width = Math.min(imageWidth, Math.max(size, textWidth) + padding);
  const height = size * screenshotTextLineHeight * lines.length;
  const x = boundScreenshotPoint(origin.x, 0, imageWidth - width);
  return {x, y, width, height, size, lines};
}

function drawScreenshotMark(context, mark) {
  const [start, end] = mark.points;
  context.fillStyle = context.strokeStyle = mark.color;
  if (mark.tool === 'text') {
    const lineHeight = (end.y - start.y) / mark.lines.length;
    const {fontBoundingBoxAscent, fontBoundingBoxDescent} =
      measureScreenshotText(context, lineHeight / screenshotTextLineHeight, '');
    const baseline = (lineHeight + fontBoundingBoxAscent - fontBoundingBoxDescent) / 2;
    mark.lines.forEach((line, index) => context.fillText(line, start.x, start.y + baseline + index * lineHeight));
    return;
  }
  context.lineWidth = mark.weight;
  context.lineCap = context.lineJoin = 'round';
  context.beginPath();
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
      for (const wing of screenshotArrowWings(start, end, mark.weight)) {
        context.moveTo(end.x, end.y);
        context.lineTo(wing.x, wing.y);
      }
      break;
    }
    default:
      context.moveTo(start.x, start.y);
      for (const point of mark.points.slice(1)) context.lineTo(point.x, point.y);
  }
  context.stroke();
}

function mountScreenshotViewer(dialog, {onLoad, onSave, confirmAction, allowUnchanged=false}) {
  const icon = name => `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${screenshotGlyphs[name]}"/></svg>`;
  const control = (action, title, body, attrs = '', kind = '') =>
    `<button type="button" class="icon-button ${kind}" data-viewer="${action}" aria-label="${title}" title="${title}" ${attrs}>${body}</button>`;
  dialog.innerHTML = `
    <div class="screenshot-viewer-head">
      <span data-viewer="name"></span>
      <span class="screenshot-editor-error inline-feedback" role="status"></span>
      <div class="screenshot-actions">
        ${control('close',editorText("关闭"),icon('close'))}
        ${control('save',editorText("保存涂鸦"),icon('save'),'disabled hidden','editor-confirm')}
      </div>
    </div>
    <div class="screenshot-editor-stage">
      <div class="screenshot-image-stack">
        <img alt="" draggable="false">
        <canvas class="screenshot-editor-base" aria-hidden="true" hidden></canvas>
        <canvas class="screenshot-editor-ink" aria-label="${editorText("截图涂鸦画布")}" hidden></canvas>
        <textarea aria-label="${editorText("图内文字")}" maxlength="1024" spellcheck="false" autocomplete="off" hidden></textarea>
      </div>
    </div>
    <div class="screenshot-editor-toolbar" hidden>
      <div class="screenshot-editor-tools" role="group" aria-label="${editorText("标注工具")}">
        ${screenshotTools.map(([tool,title]) =>
          control(tool, title, icon(tool), tool === 'select' ? 'aria-pressed="false"' :
            'aria-pressed="false" aria-expanded="false" aria-controls="editor-options"')).join('')}
        <div class="screenshot-editor-history-actions">
          <span class="editor-divider" aria-hidden="true"></span>
          ${control('undo',editorText("撤销标注"),icon('undo'),'disabled')}
          ${control('remove',editorText("删除当前标注"),icon('remove'),'disabled')}
        </div>
      </div>
      <div class="screenshot-editor-options-slot">
        <div class="screenshot-editor-options" id="editor-options" aria-label="${editorText("标注颜色与粗细")}" role="group" hidden>
          ${screenshotColors.map(([name,color]) => control('color-'+color,name,
            '<span class="editor-color"></span>','aria-pressed="false"')).join('')}
          <span class="editor-divider" aria-hidden="true"></span>
          ${screenshotWeights.map(([label,weight]) => control('weight-'+weight,label+editorText("线条"),
            '<span class="editor-weight"></span>','aria-pressed="false"')).join('')}
          ${screenshotTextSizes.map(([label,size]) => control('size-'+size,label+editorText("字号"), label,
            'aria-pressed="false" hidden','editor-font-size')).join('')}
        </div>
      </div>
    </div>`;
  const get = key => dialog.querySelector('[data-viewer="' + key + '"]');
  const stage = dialog.querySelector('.screenshot-editor-stage');
  const stack = dialog.querySelector('.screenshot-image-stack');
  const toolbar = dialog.querySelector('.screenshot-editor-toolbar');
  const options = toolbar.querySelector('.screenshot-editor-options');
  const error = dialog.querySelector('.screenshot-editor-error');
  const image = stack.querySelector('img');
  const base = stack.querySelector('.screenshot-editor-base');
  const canvas = stack.querySelector('.screenshot-editor-ink');
  const input = stack.querySelector('textarea');
  input.style.fontFamily = screenshotTextFont;
  const preview = canvas.getContext('2d');
  const marks = [];
  const undoActions = [];
  let item, opening, editing, ready, busy, stroke, textMark, pointer, frame, selectedShape;
  let tool = 'brush', color = screenshotColors[0][1], weight = screenshotWeights[1][1];
  let fontSize = screenshotTextSizes[1][1];

  for (const [,color] of screenshotColors) get('color-'+color).firstElementChild.style.backgroundColor = color;
  for (const [,weight] of screenshotWeights) {
    get('weight-'+weight).firstElementChild.style.height = weight + 'px';
  }

  function paintTools() {
    for (const [name] of screenshotTools) {
      get(name).setAttribute('aria-pressed', name === tool);
      if (name !== 'select') get(name).setAttribute('aria-expanded', name === tool && !options.hidden);
    }
    for (const [,value] of screenshotColors) {
      get('color-'+value).setAttribute('aria-pressed', value === (textMark?.color ?? selectedShape?.color ?? color));
    }
    const textOptions = (selectedShape?.tool ?? tool) === 'text';
    const selectedWeight = selectedShape?.weight ? selectedShape.weight / pointerGeometry().xScale : weight;
    options.setAttribute('aria-label', textOptions ? editorText("文字颜色与字号") : editorText("标注颜色与粗细"));
    for (const [,value] of screenshotWeights) {
      get('weight-'+value).hidden = textOptions;
      get('weight-'+value).setAttribute('aria-pressed', Math.abs(value - selectedWeight) < 0.01);
    }
    for (const [,value] of screenshotTextSizes) {
      get('size-'+value).hidden = !textOptions;
      get('size-'+value).setAttribute('aria-pressed', value === fontSize);
    }
    get('undo').disabled = busy || Boolean(pointer) || !undoActions.length;
    get('remove').disabled = busy || Boolean(pointer) || !selectedShape;
    get('save').disabled = busy || Boolean(pointer) || !ready || (!allowUnchanged && !hasChanges());
    get('close').disabled = busy;
  }

  function visibleGrips(mark) {
    return screenshotShapeGrips(mark.tool, mark.points).filter(({x, y}) =>
      x >= 0 && x <= image.naturalWidth && y >= 0 && y <= image.naturalHeight);
  }

  function redraw() {
    if (!editing || !ready || frame) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      preview.resetTransform();
      preview.clearRect(0, 0, canvas.width, canvas.height);
      preview.scale(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight);
      for (const mark of marks) if (mark !== textMark?.original) drawScreenshotMark(preview, mark);
      if (stroke) drawScreenshotMark(preview, stroke);
      if (selectedShape) {
        const xScale = image.naturalWidth / stack.clientWidth;
        const yScale = image.naturalHeight / stack.clientHeight;
        preview.lineWidth = xScale;
        if (selectedShape.tool === 'text' || selectedShape.tool === 'brush') {
          const {left, top, right, bottom} = screenshotBounds(selectedShape.points);
          preview.strokeStyle = '#6ba689';
          preview.strokeRect(left - xScale, top - yScale, right - left + 2 * xScale, bottom - top + 2 * yScale);
        }
        preview.fillStyle = '#f1f7f4';
        preview.strokeStyle = '#193a2c';
        for (const {x, y} of visibleGrips(selectedShape)) {
          const left = boundScreenshotPoint(x - 4 * xScale, 0, image.naturalWidth - 8 * xScale);
          const top = boundScreenshotPoint(y - 4 * yScale, 0, image.naturalHeight - 8 * yScale);
          preview.fillRect(left, top, 8 * xScale, 8 * yScale);
          preview.strokeRect(left, top, 8 * xScale, 8 * yScale);
        }
      }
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
      positionTextInput();
      redraw();
    }
  }
  const resize = new ResizeObserver(layout);
  resize.observe(stage);

  function hasChanges() {
    if (!dialog.open) return false;
    if (undoActions.length) return true;
    const original = textMark?.original;
    return original ? input.value !== original.text || textMark.color !== original.color || textMark.resized :
      Boolean(input.value.trim());
  }

  function addMark(mark) {
    marks.push(mark);
    undoActions.push(() => {
      if (selectedShape === mark) selectedShape = null;
      marks.pop();
    });
  }

  function updateMark(mark, changes) {
    const before = {...mark};
    Object.assign(mark, changes);
    undoActions.push(() => {
      Object.assign(mark, before);
      selectedShape = mark;
    });
  }

  function removeMark(mark) {
    const index = marks.indexOf(mark);
    marks.splice(index, 1);
    selectedShape = null;
    undoActions.push(() => {
      marks.splice(index, 0, mark);
      selectedShape = mark;
    });
  }

  function startText(origin, original) {
    const {xScale} = pointerGeometry();
    const size = original ? (original.points[1].y - origin.y) /
      (original.lines.length * screenshotTextLineHeight) : fontSize * xScale;
    textMark = {color:original?.color ?? color, origin, fontSize:size, original};
    selectedShape = null;
    input.value = original?.text ?? '';
    input.style.color = textMark.color;
    positionTextInput();
    input.hidden = false;
    input.focus({preventScroll:true});
    if (original) input.setSelectionRange(input.value.length, input.value.length);
    paintTools();
    redraw();
  }

  function finishText(accept = true) {
    if (!textMark) return;
    const {original, color, points, lines} = textMark;
    const text = input.value;
    if (original) selectedShape = original;
    if (accept && original && !text.trim()) {
      removeMark(original);
    } else if (accept && text.trim()) {
      const next = {tool:'text', text, color, points, lines};
      if (!original) {
        selectedShape = next;
        addMark(next);
      } else if (text !== original.text || color !== original.color || textMark.resized) {
        updateMark(original, next);
      }
    }
    textMark = null;
    input.value = '';
    input.hidden = true;
    paintTools();
    redraw();
  }

  function pointerGeometry() {
    const bounds = canvas.getBoundingClientRect();
    return {left:bounds.left, top:bounds.top, xScale:image.naturalWidth / bounds.width,
      yScale:image.naturalHeight / bounds.height, width:bounds.width, height:bounds.height};
  }

  function positionTextInput() {
    if (!textMark) return;
    const {xScale, yScale} = pointerGeometry();
    const padding = Math.min(3 * xScale, image.naturalWidth / 2);
    const {x, y, width, height, size, lines} = layoutScreenshotText(
      preview, input.value, textMark.origin, textMark.fontSize, image.naturalWidth, image.naturalHeight, padding);
    textMark.lines = lines;
    textMark.points = [{x, y}, {x:x + width, y:y + height}];
    input.style.left = x / xScale + 'px';
    input.style.top = y / yScale + 'px';
    input.style.width = width / xScale + 'px';
    input.style.fontSize = size / xScale + 'px';
    input.style.lineHeight = size * screenshotTextLineHeight / yScale + 'px';
    input.style.height = height / yScale + 'px';
  }

  const point = (event, geometry = pointer) => ({
    x:boundScreenshotPoint((event.clientX - geometry.left) * geometry.xScale, 0, image.naturalWidth),
    y:boundScreenshotPoint((event.clientY - geometry.top) * geometry.yScale, 0, image.naturalHeight),
  });

  function hitGrip(at, geometry) {
    if (!selectedShape) return null;
    let nearest = null, distance = 9;
    for (const grip of visibleGrips(selectedShape)) {
      const next = Math.hypot((grip.x - at.x) / geometry.xScale, (grip.y - at.y) / geometry.yScale);
      if (next < distance) {
        nearest = grip;
        distance = next;
      }
    }
    return nearest;
  }

  function findShape(at, scale) {
    if (selectedShape?.tool === 'text' && hitScreenshotShape(selectedShape, at, scale, true)) return selectedShape;
    if (tool === 'text') return marks.findLast(mark => mark.tool === 'text' && hitScreenshotShape(mark, at, scale, true));
    const strokeHit = marks.findLast(mark => (mark.tool !== 'brush' || tool === 'select') &&
      hitScreenshotShape(mark, at, scale, mark.tool === 'text'));
    if (strokeHit) return strokeHit;
    if (selectedShape && hitScreenshotShape(selectedShape, at, scale, true)) return selectedShape;
    return tool === 'select' ? marks.findLast(mark => hitScreenshotShape(mark, at, scale, true)) : null;
  }

  function setCursor(grip, shape) {
    canvas.style.cursor = grip?.cursor ?? (shape ? 'move' : tool === 'select' ? 'default' :
      tool === 'text' ? 'text' : 'crosshair');
  }

  canvas.addEventListener('pointerdown', event => {
    if (!ready || busy || pointer || event.button !== 0) return;
    finishText();
    const geometry = pointerGeometry();
    const start = point(event, geometry);
    const grip = hitGrip(start, geometry);
    selectedShape = (grip ? selectedShape : findShape(start, geometry.xScale)) || null;
    setCursor(grip, selectedShape);
    if (selectedShape) {
      pointer = {...geometry, id:event.pointerId, start, grip, mark:selectedShape, before:selectedShape.points};
      options.hidden = false;
    } else if (tool === 'text') {
      options.hidden = false;
      // The canvas's default mouse action would take focus back from the editor.
      event.preventDefault();
      startText(start);
    } else if (tool !== 'select') {
      options.hidden = false;
      stroke = {tool, color, weight:weight * geometry.xScale, points:[start]};
      pointer = {...geometry, id:event.pointerId};
    }
    if (pointer) canvas.setPointerCapture(event.pointerId);
    paintTools();
    redraw();
  });

  canvas.addEventListener('dblclick', event => {
    if (!ready || busy || pointer || textMark) return;
    const geometry = pointerGeometry();
    const at = point(event, geometry);
    const mark = marks.findLast(mark => mark.tool === 'text' && hitScreenshotShape(mark, at, geometry.xScale, true));
    if (!mark) return;
    tool = 'text';
    options.hidden = false;
    startText(mark.points[0], mark);
  });

  function extend(event) {
    const end = point(event);
    if (pointer.mark) {
      const {before, start, grip, mark} = pointer;
      const next = adjustScreenshotShape(mark.tool, before, grip, end.x - start.x, end.y - start.y,
        image.naturalWidth, image.naturalHeight);
      if (next) mark.points = next;
    } else if (stroke.tool === 'brush') {
      const samples = event.getCoalescedEvents?.() || [];
      for (const sample of samples.length ? samples : [event]) stroke.points.push(point(sample));
    } else {
      stroke.points[1] = stroke.tool === 'line' ? snapScreenshotLine(stroke.points[0], end) : end;
    }
    redraw();
  }

  canvas.addEventListener('pointermove', event => {
    if (!ready || busy) return;
    if (pointer) {
      if (event.pointerId === pointer.id) extend(event);
      return;
    }
    const geometry = pointerGeometry();
    const at = point(event, geometry);
    const grip = hitGrip(at, geometry);
    setCursor(grip, grip ? selectedShape : findShape(at, geometry.xScale));
  });

  canvas.addEventListener('pointerup', event => {
    if (!pointer || event.pointerId !== pointer.id) return;
    extend(event);
    if (pointer.mark) {
      const {mark, before} = pointer;
      if (mark.points.some((p, i) => p.x !== before[i].x || p.y !== before[i].y)) {
        undoActions.push(() => {
          mark.points = before;
          selectedShape = mark;
        });
      }
    } else {
      const [start, end] = stroke.points;
      if (stroke.tool === 'brush') {
        if (stroke.points.every(p => p.x === start.x && p.y === start.y)) stroke.points.length = 1;
        addMark(stroke);
        selectedShape = stroke;
      } else if (Math.hypot(end.x - start.x, end.y - start.y) > pointer.xScale * 2 &&
                 (!isScreenshotBox(stroke.tool) || (end.x !== start.x && end.y !== start.y))) {
        addMark(stroke);
        selectedShape = stroke;
      }
    }
    stroke = pointer = null;
    paintTools();
    redraw();
  });

  function cancelPointer(event) {
    if (!pointer || event.pointerId !== pointer.id) return;
    if (pointer.mark) pointer.mark.points = pointer.before;
    stroke = pointer = null;
    paintTools();
    redraw();
  }
  canvas.addEventListener('pointercancel', cancelPointer);
  canvas.addEventListener('lostpointercapture', cancelPointer);

  input.addEventListener('input', () => {
    positionTextInput();
    paintTools();
  });
  input.addEventListener('blur', () => finishText());
  input.addEventListener('keydown', event => {
    if (event.isComposing || event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    finishText(false);
    get('text').focus({preventScroll:true});
  });

  function close() {
    if (busy) return;
    if (hasChanges()) confirmAction(editorText("放弃这次涂鸦？"), editorText("放弃"), () => dialog.close());
    else dialog.close();
  }
  function undo() {
    if (busy || pointer) return;
    undoActions.pop()?.();
    paintTools();
    redraw();
  }

  async function save() {
    if (busy || pointer || !ready) return;
    finishText();
    if (!allowUnchanged && !undoActions.length) return;
    busy = true;
    error.textContent = error.title = '';
    paintTools();
    const output = document.createElement('canvas');
    try {
      output.width = image.naturalWidth;
      output.height = image.naturalHeight;
      const context = output.getContext('2d');
      context.drawImage(image, 0, 0);
      for (const mark of marks) drawScreenshotMark(context, mark);
      const png = await new Promise(resolve => output.toBlob(resolve, 'image/png'));
      if (!png) throw new Error(editorText("无法导出图片"));
      await onSave(item, png, marks);
      undoActions.length = 0;
      dialog.close();
    } catch (reason) {
      error.textContent = error.title = editorText("保存涂鸦失败。") + reason.message;
    } finally {
      output.width = output.height = 0;
      busy = false;
      paintTools();
    }
  }

  options.addEventListener('pointerdown', event => {
    if (textMark && event.target.closest('button')) event.preventDefault();
  });

  dialog.addEventListener('click', event => {
    const action = event.target.closest('button[data-viewer]')?.dataset.viewer;
    if (!action || busy || pointer) return;
    if (action === 'save') void save();
    else if (action === 'close') close();
    else if (action === 'undo') undo();
    else if (action === 'remove' && selectedShape) removeMark(selectedShape);
    else if (action.startsWith('color-')) {
      color = action.slice(6);
      if (textMark) input.style.color = textMark.color = color;
      else if (selectedShape && selectedShape.color !== color) updateMark(selectedShape, {color});
    } else if (action.startsWith('size-')) {
      fontSize = Number(action.slice(5));
      if (!textMark && selectedShape?.tool === 'text') {
        tool = 'text';
        startText(selectedShape.points[0], selectedShape);
      }
      if (textMark) {
        textMark.fontSize = fontSize * pointerGeometry().xScale;
        textMark.resized = true;
        positionTextInput();
      }
    } else if (action.startsWith('weight-')) {
      weight = Number(action.slice(7));
      const next = weight * pointerGeometry().xScale;
      if (selectedShape && selectedShape.weight !== next) updateMark(selectedShape, {weight:next});
    } else {
      options.hidden = action === 'select' || (tool === action && !options.hidden);
      tool = action;
      selectedShape = null;
      setCursor(null, null);
    }
    paintTools();
    redraw();
  });
  dialog.addEventListener('keydown', event => {
    if (event.target.closest('input, textarea, select') || event.target.isContentEditable) return;
    if (editing && event.key === 'Delete' && !get('remove').disabled) {
      event.preventDefault();
      get('remove').click();
    }
    if (editing && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      undo();
    }
  });
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('close', () => {
    item = opening = null;
    stroke = textMark = pointer = selectedShape = null;
    input.value = '';
    marks.length = undoActions.length = 0;
    if (frame) cancelAnimationFrame(frame);
    frame = null;
    canvas.width = canvas.height = 0;
    base.width = base.height = 0;
    image.removeAttribute('src');
  });

  async function open(record, annotate, label) {
    if (dialog.open) return;
    item = record;
    const session = opening = {};
    editing = annotate;
    ready = busy = false;
    error.textContent = error.title = '';
    image.alt = editorText("截图");
    image.hidden = base.hidden = true;
    get('name').textContent = label;
    get('save').hidden = !annotate;
    toolbar.hidden = canvas.hidden = !annotate;
    input.hidden = true;
    options.hidden = !annotate || tool === 'select';
    setCursor(null, null);
    paintTools();
    dialog.setAttribute('aria-label', annotate ? editorText("截图涂鸦") : editorText("查看截图"));
    dialog.showModal();
    try {
      let source = record.url, sourceMime;
      if (annotate) {
        const {marks: saved, mime} = await onLoad(record);
        sourceMime = mime;
        if (opening !== session || !dialog.open) return;
        if (saved) {
          marks.push(...saved);
          const version = new URL(record.url, location.origin).searchParams.get('v') || '0';
          source = record.url.split('?')[0] + '?editor=' + version;
        }
      }
      const imageUrl = typeof focusImageUrl === 'function' ? focusImageUrl(source) : source;
      if (imageUrl !== source) image.crossOrigin = 'anonymous';
      else image.removeAttribute('crossorigin');
      image.src = imageUrl;
      await image.decode();
      if (opening !== session || !dialog.open) return;
      image.hidden = sourceMime === 'image/gif';
      base.hidden = !image.hidden;
      ready = true;
      layout();
      paintTools();
    } catch (reason) {
      if (opening === session && dialog.open) error.textContent = error.title = editorText("无法读取截图。") + reason.message;
    }
  }
  return {open, hasChanges};
}

if (typeof module !== 'undefined' && module.exports) module.exports = {
  snapScreenshotLine, screenshotShapeGrips, adjustScreenshotShape, layoutScreenshotText,
};
