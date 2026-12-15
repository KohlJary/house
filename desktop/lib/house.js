'use strict';
// The parts of the desktop app that don't need a window: reading ./house's event lines,
// finding what's missing before it can run, and saying exactly what Remove deletes.
// Plain Node, so `node --test` covers them without Electron.

const KINDS = ['say', 'ask', 'them', 'you', 'status', 'done', 'error'];

// One line of ./house's stdout in app mode (HOUSE_UI=app). JSON events are its own words;
// anything else is docker or git talking, and goes to the build log.
function parseLine(line) {
  const text = String(line).replace(/\r$/, '');
  if (text.startsWith('{')) {
    try {
      const ev = JSON.parse(text);
      if (ev && typeof ev === 'object' && KINDS.some((k) => k in ev)) return ev;
    } catch (_) { /* not ours */ }
  }
  return { log: text };
}

// Splits a stream's chunks into whole lines; the last partial line waits for the next chunk.
class LineSplitter {
  constructor(onLine) { this.buf = ''; this.onLine = onLine; }
  push(chunk) {
    this.buf += chunk.toString();
    const lines = this.buf.split('\n');
    this.buf = lines.pop();
    for (const l of lines) this.onLine(l);
  }
  end() { if (this.buf) this.onLine(this.buf); this.buf = ''; }
}

function pythonCommand(platform = process.platform) {
  return platform === 'win32' ? 'py' : 'python3';
}

// What has to be on the machine before ./house can run at all, in plain words with where to
// get it. ./house's own preflight covers the rest (docker running, permissions, ports).
function missingTools(has, platform = process.platform) {
  const out = [];
  const mac = platform === 'darwin';
  const win = platform === 'win32';
  if (!has(pythonCommand(platform))) {
    out.push(win ? 'Python 3 isn\'t installed. Get it from https://www.python.org/downloads/ and open this app again.'
      : mac ? 'Python 3 isn\'t installed. Run xcode-select --install once, or get it from https://www.python.org/downloads/.'
        : 'Python 3 isn\'t installed. Install python3 with your system\'s package manager.');
  }
  if (!has('git')) {
    out.push(mac ? 'git isn\'t installed. Run xcode-select --install once, then open this app again.'
      : win ? 'git isn\'t installed. Get it from https://git-scm.com/download/win and open this app again.'
        : 'git isn\'t installed. Install git with your system\'s package manager.');
  }
  if (!has('docker')) {
    out.push(mac || win
      ? 'Docker Desktop isn\'t installed. Get it from https://www.docker.com/products/docker-desktop/, start it once, then open this app again.'
      : 'Docker isn\'t installed. See https://docs.docker.com/engine/install/ for your system, then open this app again.');
  }
  return out;
}

// house.env: KEY=value lines (the house writes it; values aren't quoted).
function readEnv(text) {
  const v = {};
  for (const line of String(text).split('\n')) {
    const m = line.match(/^([A-Z0-9_]+)=(.*)$/);
    if (m) v[m[1]] = m[2];
  }
  return v;
}

// What "Remove the house" deletes, exactly, before anyone clicks it.
function removalList(env, dir, images = []) {
  const project = env.HOUSE_PROJECT || 'house';
  const who = env.DAEMON_NAME ? `${env.DAEMON_NAME}, ` : '';
  const out = [
    `Your daemon and everything in the house: ${who}every message, memory and account (docker project "${project}": its containers and volumes).`,
    `The house's folder, ${dir}, with house.env (your API key and the house's passwords) and the Babelr and vessel sources.`,
  ];
  if (images.length) out.push(`The ${images.length} docker image(s) the house built (${images.join(', ')}).`);
  out.push('Nothing else: Docker itself, other docker projects, and your Anthropic account stay as they are. '
    + 'If you connected Claude Desktop, its entry stays in Claude\'s config until you remove it there.');
  return out;
}

module.exports = { parseLine, LineSplitter, pythonCommand, missingTools, readEnv, removalList, KINDS };
