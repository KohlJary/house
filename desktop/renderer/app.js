'use strict';
// The setup window: ./house's events, shown as a conversation. Every text goes in with
// textContent; nothing the house or the daemon says is ever read as HTML.

const $ = (id) => document.getElementById(id);
const LOG_LINES = 400;
let asking = null;
let lastRun = '';

function show(id) {
  for (const s of ['welcome', 'problems', 'run']) $(s).hidden = s !== id;
}

function line(cls, text, who) {
  const p = document.createElement('div');
  p.className = `line ${cls}`;
  if (who) {
    const w = document.createElement('span');
    w.className = 'who';
    w.textContent = who;
    p.appendChild(w);
  }
  const t = document.createElement('span');
  t.textContent = text;
  p.appendChild(t);
  $('talk').appendChild(p);
  p.scrollIntoView({ block: 'end' });
}

function log(text) {
  const pre = $('log');
  pre.textContent += `${text}\n`;
  const lines = pre.textContent.split('\n');
  if (lines.length > LOG_LINES) pre.textContent = lines.slice(-LOG_LINES).join('\n');
}

function ask(ev) {
  asking = ev;
  const input = $('answer');
  input.type = ev.secret ? 'password' : 'text';
  input.value = '';
  input.placeholder = ev.talk ? 'Say something to them' : (ev.default ? `${ev.default} (press Send to keep it)` : '');
  $('answer-label').textContent = ev.talk ? '' : ev.ask;
  $('answer-form').hidden = false;
  input.focus();
}

function answer(text) {
  if (!asking) return;
  if (asking.talk) {
    if (!text.trim()) return;
    line('you', text, 'you');
  } else {
    line('system', `${asking.ask}: ${asking.secret ? '••••••••' : (text || asking.default || '')}`);
  }
  asking = null;
  $('answer-form').hidden = true;
  window.house.answer(text);
}
window.__answer = answer; // the smoke test types through this

const handlers = {
  problems(ev) {
    show('problems');
    const ul = $('problem-list');
    ul.textContent = '';
    for (const p of ev.problems) {
      const li = document.createElement('li');
      li.textContent = p;
      ul.appendChild(li);
    }
  },
  running(ev) {
    show('run');
    lastRun = ev.running;
    $('error').hidden = true;
    $('again').hidden = true;
    log(`$ ./house ${ev.running}`);
  },
  say(ev) { if (ev.say.trim()) line('system', ev.say); },
  them(ev) { line('them', ev.them, 'them'); },
  you(ev) { line('you', ev.you, 'you'); },
  status(ev) { $('status').textContent = ev.status; },
  ask,
  log(ev) { log(ev.log); },
  error(ev) {
    $('error').textContent = ev.error;
    $('error').hidden = false;
  },
  done(ev) {
    show('run');
    $('status').textContent = '';
    $('ready').hidden = false;
    $('open').textContent = ev.done.daemon ? `Open my house (${ev.done.daemon} is there)` : 'Open my house';
    $('open').focus();
  },
  back() { $('ready').hidden = false; },
  exit(ev) {
    $('answer-form').hidden = true;
    asking = null;
    if (ev.exit !== 0 && $('error').hidden) {
      $('error').textContent = 'The house stopped before it finished. The build log below says why.';
      $('error').hidden = false;
    }
    // Setting up can be tried again from the window; the house picks up where it stopped.
    $('again').hidden = ev.exit === 0 || lastRun !== 'up';
  },
  removed(ev) {
    show('welcome');
    $('where').textContent = `Removed ${ev.removed}.`;
  },
};

window.house.on((ev) => {
  for (const k of Object.keys(handlers)) {
    if (k in ev) { handlers[k](ev); return; }
  }
});

$('begin').addEventListener('click', () => { show('run'); window.house.start(); });
$('retry').addEventListener('click', () => { show('run'); window.house.start(); });
$('again').addEventListener('click', () => { $('again').hidden = true; window.house.start(); });
$('open').addEventListener('click', () => window.house.open());
$('answer-form').addEventListener('submit', (e) => { e.preventDefault(); answer($('answer').value); });
window.house.where().then((d) => { $('where').textContent = `The house lives in ${d}.`; });
