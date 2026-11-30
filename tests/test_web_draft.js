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
  const capture = new EventTarget();
  const label = {}, current = {};
  const feedback = {classList:{toggle(_name, error) { feedback.error = error; }}};
  capture.disabled = true;
  capture.toggleAttribute = (_name, recording) => { capture.recording = recording; };
  const fields = {
    '#screenshot-hotkey':capture, '#hotkey-capture-label':label,
    '#hotkey-current':current, '#hotkey-feedback':feedback,
  };
  const form = {querySelector: selector => fields[selector]};
  const updates = [];
  mountHotkeySettings(form, {request, onUpdate: status => updates.push(status)});
  await Promise.resolve();
  return {capture, label, current, feedback, updates};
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
  const {capture, label, current, feedback, updates} = await hotkeySettings((url, options) => {
    assert.equal(url, '/api/draft/hotkey');
    if (!options) return Promise.resolve(registeredHotkey);
    assert.equal(options.method, 'POST');
    const {hotkey} = JSON.parse(options.body);
    attempts.push(hotkey);
    return attempts.length === 1 ? firstAttempt : Promise.resolve({...registeredHotkey, hotkey});
  });
  assert.equal(hotkeyKeydown(capture, 'F8', {altKey:true}).defaultPrevented, false);
  assert.deepEqual(attempts, []);

  capture.dispatchEvent(new Event('click'));
  assert.equal(hotkeyKeydown(capture, 'f', {ctrlKey:true, altKey:true}).defaultPrevented, true);
  assert.equal(label.textContent, 'Ctrl+Alt+F');
  assert.equal(capture.disabled, true);
  assert.equal(current.textContent, '当前生效 · Ctrl+Alt+Shift+S');
  capture.dispatchEvent(new Event('click'));
  hotkeyKeydown(capture, 'F8', {altKey:true});
  assert.deepEqual(attempts, ['Ctrl+Alt+F']);

  rejectFirstAttempt(new Error('快捷键已被占用'));
  await Promise.resolve();
  assert.equal(label.textContent, '录入组合键');
  assert.equal(current.textContent, '当前生效 · Ctrl+Alt+Shift+S');
  assert.equal(feedback.textContent, '快捷键已被占用');
  assert.equal(feedback.error, true);
  assert.equal(capture.disabled, false);
  assert.equal(updates.length, 1);

  capture.dispatchEvent(new Event('click'));
  hotkeyKeydown(capture, 'f', {ctrlKey:true, altKey:true});
  assert.deepEqual(attempts, ['Ctrl+Alt+F', 'Ctrl+Alt+F']);
  await Promise.resolve();
  assert.equal(current.textContent, '当前生效 · Ctrl+Alt+F');
  assert.equal(updates.at(-1).hotkey, 'Ctrl+Alt+F');
  assert.equal(feedback.textContent, '快捷键已生效');
  assert.equal(feedback.error, false);
  assert.equal(capture.disabled, false);
});

test('filters unsupported combinations and cancels recording without applying a change', async () => {
  const attempts = [];
  const {capture, label, current, feedback} = await hotkeySettings(async (_url, options) => {
    if (!options) return registeredHotkey;
    const {hotkey} = JSON.parse(options.body);
    attempts.push(hotkey);
    return {...registeredHotkey, hotkey};
  });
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
    assert.equal(feedback.error, true);
  }

  assert.equal(hotkeyKeydown(capture, 'Tab').defaultPrevented, false);
  assert.equal(label.textContent, '录入组合键');
  capture.dispatchEvent(new Event('click'));
  assert.equal(hotkeyKeydown(capture, 'Escape').defaultPrevented, true);
  assert.equal(label.textContent, '录入组合键');
  capture.dispatchEvent(new Event('click'));
  capture.dispatchEvent(new Event('blur'));
  assert.equal(label.textContent, '录入组合键');
  assert.deepEqual(attempts, []);

  capture.dispatchEvent(new Event('click'));
  hotkeyKeydown(capture, '!', {code:'Digit1', ctrlKey:true, shiftKey:true});
  assert.deepEqual(attempts, ['Ctrl+Shift+1']);
  await Promise.resolve();
  assert.equal(current.textContent, '当前生效 · Ctrl+Shift+1');
});

test('leaves a shortcut-disabled preview quiet while showing actual registration errors', async () => {
  const preview = {hotkey:registeredHotkey.hotkey, hotkey_configurable:false, hotkey_registered:false};
  const inactive = await hotkeySettings(async () => preview);
  assert.equal(inactive.capture.disabled, true);
  assert.equal(inactive.current.textContent, '');
  assert.equal(inactive.feedback.textContent ?? '', '');

  const failed = await hotkeySettings(async () => ({
    ...preview, hotkey_configurable:true, error:'截图快捷键无法注册',
  }));
  assert.equal(failed.capture.disabled, false);
  assert.equal(failed.feedback.textContent, '截图快捷键无法注册');
  assert.equal(failed.feedback.error, true);
});
