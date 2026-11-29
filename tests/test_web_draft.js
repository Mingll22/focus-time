'use strict';

const assert = require('node:assert/strict');
const {test} = require('node:test');
const {draftPath, mergeScreenshotPage} = require('../web/draft.js');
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
