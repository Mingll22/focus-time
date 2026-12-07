'use strict';

const assert = require('node:assert/strict');
const {test} = require('node:test');
const {draftPath, mergeScreenshotPage} = require('../web/draft.js');
const {mountHotkeySettings} = require('../web/hotkey-settings.js');
const {snapScreenshotLine, screenshotShapeGrips, adjustScreenshotShape, layoutScreenshotText} = require('../web/screenshot_editor.js');

test('recognizes whole local image paths with spaces and URI encoding', () => {
  const paths = [
    'F:\\InputTemp\\问题 1.PNG',
    'file:///F:/InputTemp/%E9%97%AE%E9%A2%98%201.png',
    '/mnt/f/InputTemp/问题 1.jpg',
    '/home/local/问题 1.bmp',
    'file:///mnt/f/InputTemp/问题%201.png',
  ];
  for (const path of paths) assert.equal(draftPath(' "' + path + '" '), path);
  for (const text of [
    '图在 F:\\InputTemp\\问题.png',
    'https://example.test/foo.png',
    'foo.png',
    'file:///a%ZZ.png',
    '/tmp/notes.txt',
  ]) assert.equal(draftPath(text), null);
});

test('refreshes recent nodes and retains older pages and their order', () => {
  const node = (id, created_at, note = '') => ({id,created_at,note});
  const current = new Map([['a',node('a',100)], ['b',node('b',90)], ['c',node('c',80)]]);
  const newest = {items:[node('d',110),node('b',90,'edited')],next_before:'older'};
  const result = mergeScreenshotPage(current, newest, {more:false,retainOlder:true});
  assert.deepEqual([...result.keys()], ['d','b','c']);
  assert.equal(result.get('b').note, 'edited');
  const older = mergeScreenshotPage(result, {items:[node('e',70)]}, {more:true});
  assert.deepEqual([...older.keys()], ['d','b','c','e']);
  assert.deepEqual([...mergeScreenshotPage(older, {items:[node('d',110)], next_before:null},
    {more:false,retainOlder:true}).keys()], ['d']);
});

test('snaps near-axis lines in either direction and preserves diagonals', () => {
  const start = {x:120, y:100};
  const examples = [
    [{x:220, y:109}, {x:220, y:100}],
    [{x:20, y:91}, {x:20, y:100}],
    [{x:129, y:200}, {x:120, y:200}],
    [{x:111, y:0}, {x:120, y:0}],
    [{x:220, y:110}, {x:220, y:110}],
    [{x:130, y:200}, {x:130, y:200}],
    [{x:160, y:60}, {x:160, y:60}],
  ];
  for (const [end, expected] of examples) assert.deepEqual(snapScreenshotLine(start, end), expected);
});

test('keeps the opposite edges fixed for every rectangle and ellipse grip', () => {
  const points = [{x:90, y:80}, {x:20, y:30}];
  for (const [tool, count] of [['rectangle', 8], ['ellipse', 4]]) {
    const grips = screenshotShapeGrips(tool, points);
    assert.equal(grips.length, count);
    assert.equal(new Set(grips.map(({x, y}) => `${x},${y}`)).size, count);
    for (const grip of grips) {
      assert.deepEqual(adjustScreenshotShape(tool, points, grip, 10, 5, 120, 100), [
        {x:grip.x === 20 ? 30 : 20, y:grip.y === 30 ? 35 : 30},
        {x:grip.x === 90 ? 100 : 90, y:grip.y === 80 ? 85 : 80},
      ]);
    }
  }
});

test('translates shapes without changing size and adjusts each line or arrow endpoint independently', () => {
  const points = [{x:10, y:18}, {x:50, y:40}];
  for (const tool of ['rectangle', 'ellipse', 'line', 'arrow']) {
    assert.deepEqual(adjustScreenshotShape(tool, points, null, 80, -24, 100, 80),
      [{x:60, y:0}, {x:100, y:22}]);
  }
  for (const tool of ['line', 'arrow']) {
    const [start, end] = screenshotShapeGrips(tool, points);
    assert.deepEqual(adjustScreenshotShape(tool, points, start, -8, 20, 100, 80),
      [{x:2, y:tool === 'line' ? 40 : 38}, points[1]]);
    assert.deepEqual(adjustScreenshotShape(tool, points, end, 5, -20, 100, 80),
      [points[0], {x:55, y:tool === 'line' ? 18 : 20}]);
  }
});

test('moves annotations clipped by a Windows crop without snapping hidden portions into view', () => {
  const points = [{x:-20, y:10}, {x:130, y:70}];
  assert.deepEqual(adjustScreenshotShape('rectangle', points, null, 12, 5, 120, 90),
    [{x:-20, y:15}, {x:130, y:75}]);
  const partlyClipped = [{x:-16, y:10}, {x:60, y:70}];
  assert.deepEqual(adjustScreenshotShape('ellipse', partlyClipped, null, 5, 0, 120, 90),
    [{x:-11, y:10}, {x:65, y:70}]);
  const bottomRight = screenshotShapeGrips('rectangle', partlyClipped).at(3);
  assert.deepEqual(adjustScreenshotShape('rectangle', partlyClipped, bottomRight, 10, 12, 120, 90),
    [{x:-16, y:10}, {x:70, y:82}]);
});

test('appending text lines grows downward and fits at the bottom without moving the start', () => {
  const context = {font:'', measureText(text) { return {width:text.length * parseFloat(this.font) / 2}; }};
  const anchor = {x:80,y:60};
  const first = layoutScreenshotText(context, 'first', anchor, 18, 400, 166, 3);
  const multiline = layoutScreenshotText(context, 'first\nsecond\n', anchor, 18, 400, 166, 3);
  assert.equal(multiline.y, first.y);
  assert.equal(multiline.size, 18);
  assert.ok(multiline.height > first.height);
  assert.deepEqual(multiline.lines, ['first','second','']);

  const nearBottom = {x:80,y:137};
  const edge = layoutScreenshotText(context, 'first\nsecond', nearBottom, 18, 400, 166, 3);
  assert.equal(edge.y, nearBottom.y);
  assert.ok(edge.y + edge.height <= 166);
  assert.ok(edge.size < 18);
  assert.deepEqual(edge.lines, ['first','second']);
});

test('moves text and proportionally resizes it from all four corners', () => {
  const points = [{x:45, y:45}, {x:105, y:75}];
  const grips = screenshotShapeGrips('text', points);
  assert.equal(grips.length, 4);
  for (const grip of grips) {
    assert.notEqual(grip.sideX, 0);
    assert.notEqual(grip.sideY, 0);
    const [topLeft, bottomRight] = adjustScreenshotShape('text', points, grip,
      grip.sideX * 30, grip.sideY * 15, 180, 160);
    assert.deepEqual(topLeft, {x:grip.sideX < 0 ? 15 : 45, y:grip.sideY < 0 ? 30 : 45});
    assert.deepEqual(bottomRight, {x:grip.sideX > 0 ? 135 : 105, y:grip.sideY > 0 ? 90 : 75});
  }
  const [left, right] = adjustScreenshotShape('text', points, grips.at(-1), 300, 0, 120, 140);
  assert.deepEqual(left, points[0]);
  assert.equal(right.x, 120);
  assert.equal(right.y, 82.5);
  assert.deepEqual(adjustScreenshotShape('text', points, null, 250, -250, 180, 160),
    [{x:120, y:0}, {x:180, y:30}]);
});

const registeredHotkey = {hotkey:'Ctrl+Alt+Shift+S', hotkey_configurable:true, hotkey_registered:true};

async function hotkeySettings(request) {
  const capture = new EventTarget();
  const label = {};
  const feedback = {classList:{toggle(_name, error) { feedback.error = error; }}};
  capture.disabled = true;
  capture.toggleAttribute = (_name, recording) => { capture.recording = recording; };
  const fields = {
    '#screenshot-hotkey':capture, '#hotkey-capture-label':label,
    '#hotkey-feedback':feedback,
  };
  const form = {querySelector: selector => fields[selector]};
  const updates = [];
  mountHotkeySettings(form, {request, onUpdate: status => updates.push(status)});
  await Promise.resolve();
  return {capture, label, feedback, updates};
}

function hotkeyKeydown(capture, key, options = {}) {
  const event = new Event('keydown', {cancelable:true});
  Object.assign(event, {key, code:'', getModifierState:() => false}, options);
  capture.dispatchEvent(event);
  return event;
}

test('applies an activated capture immediately and allows re-capture after a conflict', async () => {
  const attempts = [];
  let rejectFirstAttempt;
  const firstAttempt = new Promise((_, reject) => { rejectFirstAttempt = reject; });
  const {capture, label, feedback, updates} = await hotkeySettings((url, options) => {
    assert.equal(url, '/api/draft/hotkey');
    if (!options) return Promise.resolve(registeredHotkey);
    assert.equal(options.method, 'POST');
    const {hotkey} = JSON.parse(options.body);
    attempts.push(hotkey);
    return attempts.length === 1 ? firstAttempt : Promise.resolve({...registeredHotkey, hotkey});
  });
  assert.equal(hotkeyKeydown(capture, 'F8', {altKey:true}).defaultPrevented, false);
  assert.deepEqual(attempts, []);
  assert.equal(label.textContent, 'Ctrl+Alt+Shift+S');

  capture.dispatchEvent(new Event('click'));
  assert.equal(hotkeyKeydown(capture, 'f', {ctrlKey:true, altKey:true}).defaultPrevented, true);
  assert.equal(label.textContent, 'Ctrl+Alt+F');
  assert.equal(capture.disabled, true);
  capture.dispatchEvent(new Event('click'));
  hotkeyKeydown(capture, 'F8', {altKey:true});
  assert.deepEqual(attempts, ['Ctrl+Alt+F']);

  rejectFirstAttempt(new Error('快捷键已被占用'));
  await Promise.resolve();
  assert.equal(label.textContent, 'Ctrl+Alt+Shift+S');
  assert.equal(feedback.textContent, '快捷键已被占用');
  assert.equal(feedback.error, true);
  assert.equal(capture.disabled, false);
  assert.equal(updates.length, 1);

  capture.dispatchEvent(new Event('click'));
  hotkeyKeydown(capture, 'f', {ctrlKey:true, altKey:true});
  assert.deepEqual(attempts, ['Ctrl+Alt+F', 'Ctrl+Alt+F']);
  await Promise.resolve();
  assert.equal(label.textContent, 'Ctrl+Alt+F');
  assert.equal(updates.at(-1).hotkey, 'Ctrl+Alt+F');
  assert.equal(feedback.textContent, '快捷键已生效');
  assert.equal(feedback.error, false);
  assert.equal(capture.disabled, false);
});

test('filters unsupported combinations and cancels recording without applying a change', async () => {
  const attempts = [];
  const {capture, label, feedback} = await hotkeySettings(async (_url, options) => {
    if (!options) return registeredHotkey;
    const {hotkey} = JSON.parse(options.body);
    attempts.push(hotkey);
    return {...registeredHotkey, hotkey};
  });
  capture.dispatchEvent(new Event('click'));
  assert.equal(label.textContent, '按下组合键…');
  assert.equal(feedback.textContent, '');
  hotkeyKeydown(capture, 'Alt', {altKey:true});
  assert.equal(capture.recording, true);
  for (const [key, options] of [
    ['x', {shiftKey:true}],
    ['x', {ctrlKey:true, metaKey:true}],
    ['F12', {ctrlKey:true}],
    ['1', {altKey:true, code:'Numpad1'}],
  ]) {
    hotkeyKeydown(capture, key, options);
    assert.equal(capture.recording, true);
    assert.equal(feedback.error, true);
  }

  assert.equal(hotkeyKeydown(capture, 'Tab').defaultPrevented, false);
  assert.equal(label.textContent, 'Ctrl+Alt+Shift+S');
  capture.dispatchEvent(new Event('click'));
  assert.equal(hotkeyKeydown(capture, 'Escape').defaultPrevented, true);
  assert.equal(label.textContent, 'Ctrl+Alt+Shift+S');
  capture.dispatchEvent(new Event('click'));
  capture.dispatchEvent(new Event('blur'));
  assert.equal(label.textContent, 'Ctrl+Alt+Shift+S');
  assert.deepEqual(attempts, []);
  assert.equal(label.textContent, 'Ctrl+Alt+Shift+S');

  capture.dispatchEvent(new Event('click'));
  hotkeyKeydown(capture, '!', {code:'Digit1', ctrlKey:true, shiftKey:true});
  assert.deepEqual(attempts, ['Ctrl+Shift+1']);
  await Promise.resolve();
  assert.equal(label.textContent, 'Ctrl+Shift+1');
});

test('leaves a shortcut-disabled preview quiet while showing actual registration errors', async () => {
  const preview = {hotkey:registeredHotkey.hotkey, hotkey_configurable:false, hotkey_registered:false};
  const inactive = await hotkeySettings(async () => preview);
  assert.equal(inactive.capture.disabled, true);
  assert.equal(inactive.label.textContent, '无');
  assert.equal(inactive.feedback.textContent ?? '', '');

  const failed = await hotkeySettings(async () => ({
    ...preview, hotkey_configurable:true, error:'截图快捷键无法注册',
  }));
  assert.equal(failed.capture.disabled, false);
  assert.equal(failed.label.textContent, '无');
  assert.equal(failed.feedback.textContent, '截图快捷键无法注册');
  assert.equal(failed.feedback.error, true);
});
