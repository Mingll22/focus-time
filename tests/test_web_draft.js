'use strict';

const assert = require('node:assert/strict');
const {test} = require('node:test');
const {draftPath, mergeScreenshotPage, mountHotkeySettings} = require('../web/draft.js');
const {snapScreenshotLine} = require('../web/screenshot_editor.js');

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


const registeredHotkey = {hotkey:'Ctrl+Alt+Shift+S', hotkey_configurable:true, hotkey_registered:true};

async function hotkeySettings(request) {
  const form = new EventTarget(), capture = new EventTarget();
  const label = {}, save = {disabled:true}, current = {};
  const feedback = {classList:{toggle(_name, error) { feedback.error = error; }}};
  capture.disabled = true;
  capture.toggleAttribute = (_name, recording) => { capture.recording = recording; };
  const fields = {
    '#screenshot-hotkey':capture, '#hotkey-capture-label':label,
    '#hotkey-current':current, '#hotkey-feedback':feedback,
  };
  form.querySelector = selector => fields[selector];
  save.type = 'submit';
  form.elements = [save];
  const updates = [];
  mountHotkeySettings(form, {request, onUpdate: status => updates.push(status)});
  await Promise.resolve();
  return {form, capture, label, save, current, feedback, updates};
}

function hotkeyKeydown(capture, key, options = {}) {
  const event = new Event('keydown', {cancelable:true});
  Object.assign(event, {key, code:'', getModifierState:() => false}, options);
  capture.dispatchEvent(event);
  return event;
}

test('captures only after activation and saves explicitly, preserving conflicts for retry', async () => {
  const attempts = [];
  const {form, capture, label, save, current, feedback, updates} = await hotkeySettings(async (url, options) => {
    assert.equal(url, '/api/draft/hotkey');
    if (!options) return registeredHotkey;
    assert.equal(options.method, 'POST');
    const {hotkey} = JSON.parse(options.body);
    attempts.push(hotkey);
    if (attempts.length === 1) throw new Error('快捷键已被占用');
    return {...registeredHotkey, hotkey};
  });
  assert.equal(save.disabled, true);
  assert.equal(hotkeyKeydown(capture, 'F8', {altKey:true}).defaultPrevented, false);
  form.dispatchEvent(new Event('submit'));
  assert.deepEqual(attempts, []);

  capture.dispatchEvent(new Event('click'));
  assert.equal(hotkeyKeydown(capture, 'f', {ctrlKey:true, altKey:true}).defaultPrevented, true);
  assert.equal(label.textContent, 'Ctrl+Alt+F');
  assert.equal(save.disabled, false);
  assert.deepEqual(attempts, []);
  form.dispatchEvent(new Event('submit'));
  form.dispatchEvent(new Event('submit'));
  await Promise.resolve();
  assert.deepEqual(attempts, ['Ctrl+Alt+F']);
  assert.equal(label.textContent, 'Ctrl+Alt+F');
  assert.equal(current.textContent, '当前生效 · Ctrl+Alt+Shift+S');
  assert.equal(feedback.textContent, '快捷键已被占用');
  assert.equal(feedback.error, true);
  assert.equal(save.disabled, false);

  capture.dispatchEvent(new Event('click'));
  hotkeyKeydown(capture, 'F8', {altKey:true});
  form.dispatchEvent(new Event('submit'));
  await Promise.resolve();
  assert.deepEqual(attempts, ['Ctrl+Alt+F', 'Alt+F8']);
  assert.equal(current.textContent, '当前生效 · Alt+F8');
  assert.equal(updates.at(-1).hotkey, 'Alt+F8');
  assert.equal(feedback.textContent, '已保存并生效');
  assert.equal(save.disabled, true);
});

test('filters unsupported combinations and preserves a candidate when recording is canceled', async () => {
  const {capture, label, save, feedback} = await hotkeySettings(async () => registeredHotkey);
  capture.dispatchEvent(new Event('click'));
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
    assert.equal(save.disabled, true);
    assert.equal(feedback.error, true);
  }
  hotkeyKeydown(capture, '!', {code:'Digit1', ctrlKey:true, shiftKey:true});
  assert.equal(label.textContent, 'Ctrl+Shift+1');

  capture.dispatchEvent(new Event('click'));
  assert.equal(hotkeyKeydown(capture, 'Tab').defaultPrevented, false);
  assert.equal(label.textContent, 'Ctrl+Shift+1');
  capture.dispatchEvent(new Event('click'));
  assert.equal(hotkeyKeydown(capture, 'Escape').defaultPrevented, true);
  assert.equal(label.textContent, 'Ctrl+Shift+1');
  capture.dispatchEvent(new Event('click'));
  capture.dispatchEvent(new Event('blur'));
  assert.equal(label.textContent, 'Ctrl+Shift+1');
  assert.equal(save.disabled, false);
});

test('leaves a shortcut-disabled preview quiet while showing actual registration errors', async () => {
  const preview = {hotkey:registeredHotkey.hotkey, hotkey_configurable:false, hotkey_registered:false};
  const inactive = await hotkeySettings(async () => preview);
  assert.equal(inactive.capture.disabled, true);
  assert.equal(inactive.save.disabled, true);
  assert.equal(inactive.current.textContent, '');
  assert.equal(inactive.feedback.textContent ?? '', '');

  const failed = await hotkeySettings(async () => ({
    ...preview, hotkey_configurable:true, error:'截图快捷键无法注册',
  }));
  assert.equal(failed.capture.disabled, false);
  assert.equal(failed.save.disabled, true);
  assert.equal(failed.feedback.textContent, '截图快捷键无法注册');
  assert.equal(failed.feedback.error, true);
});
