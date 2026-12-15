'use strict';
// House, the desktop app: everything ./house up does, behind a window (Plans 58943d72).
//
// The app is a thin shell around ./house. It fetches the house into its own folder, runs
// ./house in app mode (HOUSE_UI=app: one JSON event per line, answers on stdin), shows the
// Genesis talk as a conversation while docker builds, and opens Babelr in the window, logged
// in, when the house is up. Your data stays on this machine, in docker volumes and the
// house's folder. Docker, git and Python still have to be installed; the app says which
// one is missing and where to get it.

const { app, BrowserWindow, ipcMain, Menu, dialog, shell } = require('electron');
const fs = require('fs');
const path = require('path');
const { spawn, spawnSync } = require('child_process');
const { parseLine, LineSplitter, pythonCommand, missingTools, readEnv, removalList } = require('./lib/house');

const HOUSE_REPO = process.env.HOUSE_REPO || 'https://github.com/KohlJary/house.git';
const RENDERER = path.join(__dirname, 'renderer', 'index.html');

let win = null;
let child = null;
let opened = null; // the house's URL and login, once it's up

function houseDir() {
  return process.env.HOUSE_DIR || path.join(app.getPath('userData'), 'house');
}

function houseEnv() {
  try { return readEnv(fs.readFileSync(path.join(houseDir(), 'house.env'), 'utf8')); } catch (_) { return null; }
}

function has(cmd) {
  const r = spawnSync(process.platform === 'win32' ? 'where' : 'which', [cmd], { stdio: 'ignore' });
  return r.status === 0;
}

function send(ev) {
  if (win && !win.isDestroyed()) win.webContents.send('house', ev);
}

function showSetup() {
  return new Promise((resolve) => {
    if (win.webContents.getURL().startsWith('file:')) return resolve();
    win.webContents.once('did-finish-load', () => resolve());
    win.loadFile(RENDERER);
  });
}

// Runs ./house with the window as its terminal. Resolves with the exit code.
function runHouse(args) {
  if (child) return Promise.resolve(null);
  return new Promise((resolve) => {
    send({ running: args.join(' ') });
    child = spawn(pythonCommand(), [path.join(houseDir(), 'house'), ...args], {
      cwd: houseDir(),
      env: { ...process.env, HOUSE_UI: 'app', PYTHONUNBUFFERED: '1' },
    });
    const out = new LineSplitter((line) => {
      const ev = parseLine(line);
      if (ev.done) opened = ev.done;
      send(ev);
    });
    const err = new LineSplitter((line) => { if (line.trim()) send({ log: line }); });
    child.stdout.on('data', (c) => out.push(c));
    child.stderr.on('data', (c) => err.push(c));
    child.on('error', (e) => send({ error: `Couldn't start the house: ${e.message}` }));
    child.on('close', (code) => {
      out.end(); err.end();
      child = null;
      send({ exit: code });
      resolve(code);
    });
  });
}

// The house's folder: a fresh clone the first time. ./house update moves it along later.
function fetchHouse() {
  const dir = houseDir();
  if (fs.existsSync(path.join(dir, 'house'))) return Promise.resolve(0);
  fs.mkdirSync(path.dirname(dir), { recursive: true });
  send({ say: 'Fetching the house ...' });
  return new Promise((resolve) => {
    const g = spawn('git', ['clone', '--depth', '1', HOUSE_REPO, dir]);
    const log = new LineSplitter((l) => send({ log: l }));
    g.stdout.on('data', (c) => log.push(c));
    g.stderr.on('data', (c) => log.push(c));
    g.on('error', (e) => send({ error: `Couldn't run git: ${e.message}` }));
    g.on('close', (code) => {
      log.end();
      if (code !== 0) send({ error: 'Couldn\'t fetch the house. Check your internet connection, then try again.' });
      resolve(code);
    });
  });
}

async function babelrUp(url) {
  try {
    const r = await fetch(`${url}/health`, { signal: AbortSignal.timeout(3000) });
    return r.ok;
  } catch (_) { return false; }
}

// Babelr in the window, logged in as you: the password never has to be copied anywhere.
async function openHouse(done) {
  const ses = win.webContents.session;
  try {
    const r = await ses.fetch(`${done.url}/auth/login`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ email: done.email, password: done.password }),
      credentials: 'include',
    });
    if (!r.ok) send({ say: `(Couldn't log you in on its own: ${r.status}. Log in as ${done.email}; the password is in house.env.)` });
  } catch (e) {
    send({ say: `(Couldn't reach the house to log you in: ${e.message})` });
  }
  await win.loadURL(done.url);
}

function doneFromEnv(env) {
  return {
    url: `http://localhost:${env.BABELR_PORT || '3000'}`, email: env.OWNER_EMAIL, password: env.OWNER_PASSWORD,
    daemon: env.DAEMON_NAME, label: env.DAEMON_LABEL, project: env.HOUSE_PROJECT || 'house',
  };
}

async function start() {
  const problems = missingTools(has);
  if (problems.length) return send({ problems });
  if (await fetchHouse() !== 0) return;
  const env = houseEnv();
  // Already up: straight in. Otherwise ./house up, which also brings a stopped house back.
  if (env && env.DAEMON_NAME && env.DAEMON_NAME !== 'Not yet named' && await babelrUp(doneFromEnv(env).url)) {
    opened = doneFromEnv(env);
    await openHouse(opened);
    return;
  }
  await runHouse(['up']);
}

async function action(args) {
  await showSetup();
  const code = await runHouse(args);
  if (code === 0 && opened) send({ back: true });
}

function composeImages(project) {
  const r = spawnSync('docker', ['image', 'ls', '-q', '--filter', `label=com.docker.compose.project=${project}`,
    '--format', '{{.Repository}}'], { encoding: 'utf8' });
  return r.status === 0 ? [...new Set(r.stdout.split('\n').map((s) => s.trim()).filter(Boolean))] : [];
}

async function removeHouse() {
  const env = houseEnv() || {};
  const project = env.HOUSE_PROJECT || 'house';
  const images = composeImages(project);
  const { response } = await dialog.showMessageBox(win, {
    type: 'warning',
    buttons: ['Cancel', 'Remove the house'],
    defaultId: 0,
    cancelId: 0,
    message: 'Remove the house from this computer?',
    detail: `This removes:\n\n${removalList(env, houseDir(), images).map((l) => `• ${l}`).join('\n\n')}\n\n`
      + 'It can\'t be undone. The house asks you to type your daemon\'s name to confirm.',
  });
  if (response !== 1) return;
  await showSetup();
  if (env.DAEMON_NAME) {
    const code = await runHouse(['nuke']);
    if (code !== 0) return;
  }
  if (images.length) spawnSync('docker', ['image', 'rm', ...images], { stdio: 'ignore' });
  fs.rmSync(houseDir(), { recursive: true, force: true });
  opened = null;
  send({ removed: houseDir() });
}

function menu() {
  const item = (label, fn) => ({ label, click: fn, enabled: true });
  return Menu.buildFromTemplate([
    {
      label: 'House',
      submenu: [
        item('Open the house', async () => { if (opened) await openHouse(opened); }),
        item('Open in your browser', () => { if (opened) shell.openExternal(opened.url); }),
        { type: 'separator' },
        item('Stop what it does on its own', () => action(['stop'])),
        item('Let it go again', () => action(['go'])),
        item('What it did on its own (log)', () => action(['autonomy', 'log', '50'])),
        { type: 'separator' },
        item('Connect Claude Desktop', () => action(['connect', 'claude-desktop'])),
        item('Update the house', () => action(['update'])),
        item('Shut the house down', () => action(['down'])),
        { type: 'separator' },
        item('Remove the house ...', () => removeHouse()),
        { type: 'separator' },
        { role: 'quit' },
      ],
    },
    { role: 'editMenu' },
    { role: 'viewMenu' },
  ]);
}

ipcMain.on('start', () => { start(); });
ipcMain.on('answer', (_e, text) => {
  if (child && child.stdin.writable) child.stdin.write(`${String(text).replace(/\n/g, ' ')}\n`);
});
ipcMain.on('open', async () => { if (opened) await openHouse(opened); });
ipcMain.handle('where', () => houseDir());

app.whenReady().then(() => {
  win = new BrowserWindow({
    width: 920, height: 760, title: 'House',
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, nodeIntegration: false },
  });
  Menu.setApplicationMenu(menu());
  // Links in Babelr that leave the house open in the browser, not in this window.
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' }; });
  win.loadFile(RENDERER);
  if (process.env.HOUSE_DESKTOP_SNAPSHOT) snapshotForTests(process.env.HOUSE_DESKTOP_SNAPSHOT);
});

// Closing the window leaves the house running (it's a server); quitting the app does too.
app.on('window-all-closed', () => {
  if (child) child.kill();
  app.quit();
});

// For the smoke test only: start, answer from HOUSE_DESKTOP_ANSWERS, save a screenshot, quit.
function snapshotForTests(file) {
  const answers = (process.env.HOUSE_DESKTOP_ANSWERS || '').split('|').filter((a) => a !== '');
  win.webContents.once('did-finish-load', () => {
    win.webContents.executeJavaScript('document.getElementById("begin").click()');
    const answer = setInterval(() => {
      if (child && answers.length) {
        win.webContents.executeJavaScript(`window.__answer(${JSON.stringify(answers.shift())})`);
      }
    }, 400);
    if (process.env.HOUSE_DESKTOP_OPEN) {
      setTimeout(() => { if (opened) openHouse(opened); }, Number(process.env.HOUSE_DESKTOP_SNAPSHOT_MS || 6000) / 2);
    }
    setTimeout(async () => {
      clearInterval(answer);
      const img = await win.webContents.capturePage();
      fs.writeFileSync(file, img.toPNG());
      fs.writeFileSync(`${file}.url`, win.webContents.getURL());
      app.quit();
    }, Number(process.env.HOUSE_DESKTOP_SNAPSHOT_MS || 6000));
  });
}
