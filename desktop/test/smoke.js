'use strict';
// Smoke test: the real window, a fake ./house (test/fake-house), no docker, no key, no
// network. Needs electron on PATH (and xvfb-run on a machine without a display).
// Saves a screenshot to $SMOKE_OUT (default /tmp/house-desktop-smoke.png).
const { spawnSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'house-desktop-'));
fs.copyFileSync(path.join(__dirname, 'fake-house'), path.join(dir, 'house'));
const out = process.env.SMOKE_OUT || path.join(os.tmpdir(), 'house-desktop-smoke.png');
const cmd = process.env.DISPLAY ? ['electron'] : ['xvfb-run', '-a', 'electron'];
const r = spawnSync(cmd[0], [...cmd.slice(1), path.join(__dirname, '..'), '--no-sandbox'], {
  env: {
    ...process.env, HOUSE_DIR: dir, HOUSE_DESKTOP_SNAPSHOT: out,
    HOUSE_DESKTOP_ANSWERS: 'sk-ant-smoke|sam|hi, I\'m Sam|what will you call yourself?',
  },
  encoding: 'utf8', timeout: 60000,
});
if (r.status !== 0 || !fs.existsSync(out)) {
  console.error(r.stdout, r.stderr);
  process.exit(1);
}
console.log(`ok: ${out} (window at ${fs.readFileSync(`${out}.url`, 'utf8')})`);
