'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { parseLine, LineSplitter, missingTools, readEnv, removalList } = require('../lib/house');

test('house events are parsed; anything else is the build log', () => {
  assert.deepStrictEqual(parseLine('{"them": "Hello."}'), { them: 'Hello.' });
  assert.deepStrictEqual(parseLine('{"ask": "you", "secret": false, "talk": true, "default": ""}').talk, true);
  assert.deepStrictEqual(parseLine(' => [vessel 3/9] RUN pip install'), { log: ' => [vessel 3/9] RUN pip install' });
  // JSON that isn't one of ours (docker can print JSON too) stays in the log.
  assert.deepStrictEqual(parseLine('{"status":"ok"}'), { status: 'ok' });
  assert.deepStrictEqual(parseLine('{"aux": 1}'), { log: '{"aux": 1}' });
  assert.deepStrictEqual(parseLine('{broken'), { log: '{broken' });
  assert.deepStrictEqual(parseLine('{"say": "x"}\r'), { say: 'x' });
});

test('lines split across chunks come out whole', () => {
  const got = [];
  const s = new LineSplitter((l) => got.push(l));
  s.push('{"say": "a"}\n{"th');
  s.push('em": "b"}\npart');
  s.end();
  assert.deepStrictEqual(got, ['{"say": "a"}', '{"them": "b"}', 'part']);
});

test('what is missing is said in plain words, per system', () => {
  const none = () => false;
  const all = () => true;
  assert.deepStrictEqual(missingTools(all, 'linux'), []);
  const mac = missingTools(none, 'darwin');
  assert.strictEqual(mac.length, 3);
  assert.match(mac[2], /Docker Desktop/);
  assert.match(missingTools((c) => c !== 'py', 'win32')[0], /python.org/);
  assert.match(missingTools((c) => c !== 'docker', 'linux')[0], /docs.docker.com/);
});

test('house.env is read the way the house writes it', () => {
  assert.deepStrictEqual(readEnv('BABELR_PORT=3000\nDAEMON_NAME=Wren\n# no\nOWNER_PASSWORD=a=b\n'),
    { BABELR_PORT: '3000', DAEMON_NAME: 'Wren', OWNER_PASSWORD: 'a=b' });
});

test('remove says exactly what goes, and what stays', () => {
  const list = removalList({ HOUSE_PROJECT: 'house', DAEMON_NAME: 'Wren' }, '/home/sam/.config/House/house',
    ['house-vessel', 'house-babelr']);
  assert.match(list[0], /Wren/);
  assert.match(list[0], /"house"/);
  assert.match(list[1], /\/home\/sam\/.config\/House\/house/);
  assert.match(list[2], /2 docker image/);
  assert.match(list[3], /Nothing else/);
  assert.strictEqual(removalList({}, '/x').length, 3);
});
