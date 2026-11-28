'use strict';

const assert = require('node:assert/strict');
const {test} = require('node:test');
const {draftPath, draftPlainText, readDraftContent} = require('../web/draft.js');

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

test('reads text, paragraph breaks and images in the editor selection order', () => {
  const text = nodeValue => ({nodeType:3, nodeValue});
  const element = (nodeName, childNodes = []) => ({nodeType:1, nodeName, childNodes});
  const image = id => ({...element('IMG'), dataset:{image:id}});
  const result = readDraftContent(element('DIV', [
    text('起始'),
    image('first'),
    element('DIV', [text('中间'), element('BR')]),
    element('DIV', [element('BR')]),
    element('DIV', [image('second'), text('末尾')]),
  ]));
  assert.deepEqual(result, [
    {text:'起始'}, {image:'first'}, {text:'\n中间\n\n'}, {image:'second'}, {text:'末尾'},
  ]);
});

test('plain copy preserves notes and places each persistent path on its own line', () => {
  const first = '/mnt/c/managed/图 1.png';
  const second = '/mnt/c/managed/图 2.png';
  const images = new Map([['first',{path:first}], ['second',{path:second}]]);
  const blocks = [{text:'开始'}, {image:'first'}, {text:'\n中间\n'}, {image:'second'}, {text:'结尾'}];
  assert.equal(draftPlainText(blocks, images), ['开始', first, '中间', second, '结尾'].join('\n'));
  assert.equal(draftPlainText([{image:'first'}], images), first);
  assert.equal(draftPlainText([{image:'first'}, {image:'second'}], images), first + '\n' + second);
});
