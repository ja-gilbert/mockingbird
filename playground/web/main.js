// The playground page: four engines, three things on a bench. Written by Claude; see
// docs/ai-use.md.
import wasm from './chip.wasm';
import {Chip, CLOCK_HZ, ENGINES, host} from './chip.js';
import {assemble, AsmError, OP} from './asm.js';
import lights, {Bulbs, PALETTE} from './toys/lights.js';
import {X, Y, Motor, pen, BIRD, HOME, WIDE, HIGH} from './toys/sketch.js';
import piano, {Uart, Midi, TUNE, LOW, MIDDLE, HIGH as TOP} from './toys/piano.js';
import {fitted} from './toys/fit.js';
import {birdArt, noteBird, PERCH} from './art.js';

const $ = id => document.getElementById(id);
const svg = (tag, attributes, inner = '') => {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.innerHTML = inner;
  return node;
};
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;

// ---- the chip, and what sits at the other end of its pins
const chip = new Chip(await WebAssembly.compile(wasm), 1 + Math.random() * 2 ** 31);
const bulbs = new Bulbs(), motorX = new Motor(HOME[0], WIDE), motorY = new Motor(HOME[1], HIGH);
const midi = new Midi(heard), cable = new Uart(byte => { arrived.push(byte); midi.byte(byte); });
const arrived = [];
let track = [[motorX.at, motorY.at]];

chip.onpins = (out, oe, clock) => {
  const pin = k => out >> k & 1;
  bulbs.edge(pin(0), clock);
  const movedX = motorX.edge(pin(1), pin(2)), movedY = motorY.edge(pin(3), pin(4));
  if (movedX || movedY) track.push([motorX.at, motorY.at]);
  cable.edge(pin(5), clock);
};

// One colour for the wire on each output; an engine has the colour of its first one.
const WIRES = ['#ffc42e', '#ff5436', '#ff9a80', '#3f9cff', '#9accff', '#4fca7b', '#c9cdc6'];
const sockets = [lights, X, Y, piano].map((toy, engine) => {
  const text = fitted(toy);
  return {engine, toy, text, first: text, program: assemble(text), colour: WIRES[Math.min(...Object.values(toy.pins))]};
});

// ---- the jobs of the host
let dead = false, jobs = [];
const wanted = [];
let shift = 0, painted = Array.from({length: 16}, (_, k) => k % 6);
const path = [];
const notes = [];

function plugIn(load) {
  notes.length = path.length = 0;             // what was pressed and drawn while nobody took it
  jobs.forEach(job => chip.cancel(job));
  const [l, mx, my, p] = sockets;
  function* boot(list, then) {
    if (load) for (const s of list) yield* host.load(s.engine, s.program);
    yield* then;
  }
  path.unshift({home: [motorX.at, motorY.at]});
  jobs = [
    chip.task(boot([l], lights.job(0, wanted)), true),
    chip.task(boot([mx, my], pen(1, 2, path))),
    chip.task(boot([p], piano.job(3, notes))),
  ];
  colour();
}

function colour() {
  wanted.push(painted.map((_, k) => PALETTE[painted[(k + shift) % 16]]));
}

// New text in a socket: only that engine is loaded again.
function change(socket, text) {
  socket.text = text;
  try {
    socket.program = assemble(text);
    socket.error = null;
    chip.cancel(socket.loading);              // two loads at once would mix their words
    // While only the copy works, an engine without one is left stopped. The repair loads them all.
    if (dead !== 'spare' || socket.engine === 0) socket.loading = chip.task(reload(socket));
    say();
    fitWords();
    findLanes();
  } catch (error) {
    if (!(error instanceof AsmError)) throw error;
    socket.error = error.message;
  }
}
function* reload(socket) {
  yield* host.load(socket.engine, socket.program);
  if (socket.engine === 0) colour();
  // what was on its way to the motor is gone: go on from where the pen is
  if (socket.toy === X || socket.toy === Y) path.unshift({home: [motorX.at, motorY.at]});
}

// ---- string lights
const garland = $('garland'), singer = () => $('singer');
let bulbNodes = [];
function hang() {
  const width = garland.clientWidth, high = 112, from = width > 480 ? .2 : .03;
  garland.setAttribute('viewBox', `0 0 ${width} ${high}`);
  // the wire comes from the chip at the left edge, and hangs in two bows
  const top = 46, sag = t => top + 26 * Math.sin(Math.PI * (t < .5 ? t * 2 : t * 2 - 1)) ** .9;
  const line = Array.from({length: 97}, (_, k) => `${(k / 96 * width).toFixed(1)} ${sag(k / 96).toFixed(1)}`).join('L');
  garland.innerHTML = `<path d="M${line}" class="cord" stroke="${WIRES[0]}"/>${[.5, 1].map(t => `<circle class="hook" cx="${t * width}" cy="${top - 1}" r="4"/>`).join('')}`;
  const size = Math.min(1, width * (1 - from) / 16 / 30);
  bulbNodes = Array.from({length: 16}, (_, k) => {
    const t = from + (1 - from) * (k + .5) / 16, node = svg('g', {class: 'bulb', tabindex: 0, role: 'button', 'aria-label': `Light ${k + 1}`,
      transform: `translate(${t * width} ${sag(t)}) rotate(${(k % 2 ? 1 : -1) * (2 + k * 7 % 5)}) scale(${size})`}, `
      <radialGradient id="glow${k}"><stop offset="0" stop-color="currentColor" stop-opacity=".95"/>
        <stop offset=".4" stop-color="currentColor" stop-opacity=".3"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></radialGradient>
      <circle class="halo" cy="23" r="44" fill="url(#glow${k})"/><rect class="socket" x="-4.5" y="-3" width="9" height="13" rx="1.5"/>
      <path class="glass" d="M-4 10C-6 15-10 18-10 25a10 10.500 0 0 0 20 0C10 18 6 15 4 10Z"/>
      <path class="light" d="M-4 10C-6 15-10 18-10 25a10 10.500 0 0 0 20 0C10 18 6 15 4 10Z"/>
      <ellipse class="core" cy="24" rx="4.500" ry="6"/><rect class="touch" x="-15" y="-8" width="30" height="50"/>`);
    garland.append(node);
    return node;
  });
  const scale = singer().clientWidth / 200, t = width > 480 ? .1 : .5;
  singer().hidden = width <= 480;
  singer().style.left = `${t * width - PERCH[0] * scale}px`;
  singer().style.top = `${sag(t) - PERCH[1] * scale}px`;
}
function paint(k) {
  const at = (k + shift) % 16;
  painted[at] = (painted[at] + 1) % PALETTE.length;
  colour();
  look(0);
}
let brush = null;
garland.addEventListener('pointerdown', event => {
  const k = bulbNodes.indexOf(event.target.closest('.bulb'));
  if (k >= 0) paint(brush = k);
});
garland.addEventListener('pointermove', event => {
  if (brush === null) return;
  const k = bulbNodes.indexOf(document.elementFromPoint(event.clientX, event.clientY)?.closest('.bulb'));
  if (k >= 0 && k !== brush) paint(brush = k);
});
addEventListener('pointerup', () => { brush = null; });
garland.addEventListener('keydown', event => {
  const k = bulbNodes.indexOf(event.target);
  if (k >= 0 && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); paint(k); }
});
setInterval(() => {
  if (calm || garland.matches(':hover') || document.hidden) return;
  shift = (shift + 15) % 16;
  colour();
}, 900);

// ---- the drawing toy
const paper = $('paper'), ink = paper.getContext('2d');
let drawn = 0, scale = 1, ghost = [], wipe = 0;
const SILVER = '#b4b8b1', LINE = '#26292a';
function sizePaper() {
  const width = paper.clientWidth, dots = Math.min(2, devicePixelRatio || 1);
  paper.width = width * dots;
  paper.height = width * HIGH / WIDE * dots;
  scale = paper.width / WIDE;
  drawn = 0;
}
function drawPaper() {
  if (!drawn) { ink.fillStyle = SILVER; ink.fillRect(0, 0, paper.width, paper.height); drawn = 1; }
  if (drawn < track.length) {
    ink.beginPath();
    ink.moveTo(track[drawn - 1][0] * scale, track[drawn - 1][1] * scale);
    for (; drawn < track.length; drawn++) ink.lineTo(track[drawn][0] * scale, track[drawn][1] * scale);
    ink.strokeStyle = LINE;
    ink.lineWidth = 2.4 * scale;
    ink.lineJoin = ink.lineCap = 'round';
    ink.stroke();
  }
  $('knobx').firstElementChild.style.rotate = `${motorX.turned * 1.8}deg`;
  $('knoby').firstElementChild.style.rotate = `${motorY.turned * 1.8}deg`;
}
function clean() {
  track = [[motorX.at, motorY.at]];
  drawn = 0;
}
function drawBird() {
  const line = svg('path', {d: BIRD}), length = line.getTotalLength();
  for (let at = 0; at < length + 7; at += 7) {
    const point = line.getPointAtLength(Math.min(at, length));
    path.push([Math.round(point.x), Math.round(point.y)]);
  }
}
const spot = event => {
  const box = paper.getBoundingClientRect();
  return [Math.round((event.clientX - box.left) / box.width * WIDE), Math.round((event.clientY - box.top) / box.height * HIGH)]
    .map((v, k) => Math.min([WIDE, HIGH][k], Math.max(0, v)));
};
let drawing = false;
paper.addEventListener('pointerdown', event => {
  if (!$('hint').hidden) { $('hint').hidden = true; path.length = 0; path.push(spot(event), {then: clean}); }
  drawing = true;
  paper.setPointerCapture(event.pointerId);
  path.push(spot(event));
  if (open.engine !== 2) look(1);
});
paper.addEventListener('pointermove', event => {
  if (drawing) for (const e of event.getCoalescedEvents?.() ?? [event]) path.push(spot(e));
});
for (const end of ['pointerup', 'pointercancel']) paper.addEventListener(end, () => { drawing = false; });
$('clear').onclick = () => { $('hint').hidden = true; path.length = 0; path.push({then: clean}); };
$('bird').onclick = () => { $('hint').hidden = true; path.length = 0; path.push(HOME, {then: clean}); drawBird(); if (open.engine !== 2) look(1); };

// ---- the piano
let sound = true, audio = null;
const keyNodes = {}, staffNodes = [];
function heard(note, force) {
  const key = keyNodes[note];
  key?.classList.toggle('down', force > 0);
  if (!force) return;
  ring(note);
  sing();
  if (playing !== null) {
    const k = staffNodes.findIndex((n, i) => i >= playing && TUNE[i][0] === note);
    if (k >= 0) { hop(staffNodes[k]); playing = k + 1; }
  }
}
function ring(note) {
  if (!sound || !audio || note > 96) return;
  const now = audio.currentTime, f = 440 * 2 ** ((note - 69 + 12) / 12);
  for (const [times, loud, long] of [[1, .32, 1.1], [2.01, .09, .5], [5.4, .05, .12]]) {
    const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = f * times;
    g.gain.setValueAtTime(0, now);
    g.gain.linearRampToValueAtTime(loud, now + .004);
    g.gain.exponentialRampToValueAtTime(.0005, now + long);
    o.connect(g).connect(audio.destination);
    o.start(now);
    o.stop(now + long);
  }
}
const wake = () => { audio ??= new (window.AudioContext ?? window.webkitAudioContext)(); audio.resume(); };
const press = note => { wake(); notes.push([0x90, note, 100]); };
const release = note => notes.push([0x80, note, 0]);
function buildKeys() {
  const black = n => [1, 3, 6, 8, 10].includes(n % 12);
  let white = 0;
  for (let n = LOW; n <= TOP; n++) {
    const key = document.createElement('button');
    key.className = black(n) ? 'black' : 'white';
    key.setAttribute('aria-label', 'C C# D D# E F F# G G# A A# B'.split(' ')[n % 12]);
    key.style.setProperty('--at', white);
    if (!black(n)) white++;
    let held = false;
    const up = () => { if (held) { held = false; release(n); } };
    key.addEventListener('pointerdown', event => { event.preventDefault(); stopTune(); held = true; press(n); look(3); });
    key.addEventListener('pointerup', up);
    key.addEventListener('pointerleave', up);
    key.addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { stopTune(); held = true; press(n); } });
    key.addEventListener('keyup', up);
    $('keys').append(key);
    keyNodes[n] = key;
  }
}
const KEYBOARD = 'awsedftgyhujk';
addEventListener('keydown', event => {
  const k = KEYBOARD.indexOf(event.key);
  if (k < 0 || event.repeat || event.ctrlKey || event.metaKey || event.altKey || event.target.isContentEditable || /INPUT|TEXTAREA/.test(event.target.tagName)) return;
  stopTune();
  press(MIDDLE + k);
  setTimeout(release, 180, MIDDLE + k);
});
// The staff is five wires, and the notes sit on them.
function buildStaff() {
  const staff = $('staff'), rung = {60: -2, 62: -1, 64: 0, 65: 1, 67: 2, 69: 3, 70: 4, 72: 5};
  staff.innerHTML = [0, 1, 2, 3, 4].map(k => `<path d="M14 ${18 + k * 11}H546" class="stave"/>`).join('');
  let at = 0;
  const all = TUNE.reduce((sum, [, beats]) => sum + beats + 1.2, 0);
  for (const [note, beats] of TUNE) {
    const node = svg('g', {class: 'note', transform: `translate(${34 + at / all * 516} ${61.500 - rung[note] * 5.5}) scale(.62)`}, `<g>${noteBird}</g>`);
    at += beats + 1.2;
    staff.append(node);
    staffNodes.push(node);
  }
}
let playing = null, timers = [];
function stopTune() {
  timers.forEach(clearTimeout);
  timers = [];
  playing = null;
  $('tune').textContent = 'Play';
}
$('tune').onclick = () => {
  if (playing !== null) return stopTune();
  wake();
  look(3);
  playing = 0;
  $('tune').textContent = 'Stop';
  let at = 0;
  for (const [note, beats] of TUNE) {
    timers.push(setTimeout(press, at, note), setTimeout(release, at + beats * 300 - 60, note));
    at += beats * 300;
  }
  timers.push(setTimeout(stopTune, at + 400));
};
function hop(node) {
  const bird = node.firstElementChild;
  bird.classList.remove('hop');
  void bird.getBoundingClientRect();
  bird.classList.add('hop');
}
let singing = 0;
function sing() {
  singer().classList.add('open');
  clearTimeout(singing);
  singing = setTimeout(() => singer().classList.remove('open'), 170);
}
$('sound').onclick = () => {
  sound = !sound;
  $('sound').textContent = sound ? 'Sound on' : 'Sound off';
  $('sound').setAttribute('aria-pressed', sound);
  wake();
};

// ---- the chip's package
function buildChip() {
  $('die').innerHTML = sockets.map(({toy, engine, colour}) =>
    `<button class="engine" role="tab" data-engine="${engine}" style="--wire:${colour}"><span>${toy.name}</span><b>${toy.title}</b><i class="words"></i></button>`).join('');
  $('die').onclick = event => {
    const tile = event.target.closest('.engine');
    if (tile) look(+tile.dataset.engine);
  };
  const jack = (thing, pin, top) => thing.insertAdjacentHTML('beforeend', `<i class="jack" data-jack="${pin}" style="top:${top}%"></i>`);
  [1, 2, 3, 4].forEach((pin, k) => jack($('plotter'), pin, 20 + 20 * k));
  jack($('synth').querySelector('.body'), 5, 50);
  fitWords();
}
// One small square for every word of a program, and a lead for every pin.
function fitWords() {
  for (const tile of document.querySelectorAll('.engine'))
    tile.querySelector('.words').innerHTML = '<u></u>'.repeat(Math.min(40, sockets[tile.dataset.engine].program.words.length));
}
function drawChip() {
  for (const tile of document.querySelectorAll('.engine')) {
    const e = +tile.dataset.engine, visits = chip.visits[e], cells = tile.querySelectorAll('u');
    let all = 0;
    cells.forEach((_, k) => { all += visits[k]; });
    const waits = chip.engine[e][5] && !dead;
    cells.forEach((cell, k) => {
      const share = all ? visits[k] / all : 0;
      cell.style.opacity = waits ? (k === chip.engine[e][0] ? 1 : .2) : .2 + .8 * Math.min(1, Math.sqrt(share) * 1.6);
    });
  }
  for (const v of chip.visits) v.fill(0);
}

// ---- the wires: each one runs from its pin to its thing, and on the way it shows what was on it
let lanes = [];
const FREE = 600e-6 * CLOCK_HZ;
// The outputs, and the pads 8 to 15 that a program drives: {pin, names, engine}
function findLanes() {
  const used = new Map(Array.from({length: 7}, (_, pin) => [pin, {pin, names: [], engine: null}]));
  for (const {engine, program} of sockets) {
    const pins = new Set();
    for (const word of program.words) {
      // OUT moves as many pins side by side as it has bits, 8 of them where the field is 0
      if (word >> 12 === OP.OUT) for (let k = 0; k < (word & 7 || 8); k++) pins.add((word >> 3 & 15) + k);
      if (word >> 12 === OP.SETP) pins.add(word & 15);
    }
    for (const pin of pins) {
      if (pin === 7 || pin > 15) continue;                  // 7 is the chip's answer to the host
      if (!used.has(pin)) used.set(pin, {pin, names: [], engine: null});
      const lane = used.get(pin), name = Object.keys(program.pins).find(n => program.pins[n] === pin) ?? '';
      lane.engine ??= engine;
      lane.names.push(name);
    }
  }
  lanes = [...used.values()].sort((a, b) => a.pin - b.pin);
  $('leads').innerHTML = lanes.map(({pin}) => `<li><i>${pin}</i></li>`).join('');
  fitWires();
}
const wires = $('wires'), plot = wires.getContext('2d');
function fitWires() {
  const box = wires.getBoundingClientRect(), dots = Math.min(2, devicePixelRatio || 1);
  wires.width = box.width * dots;
  wires.height = box.height * dots;
  const leads = $('leads').children, bare = !$('leads').offsetParent;
  lanes.forEach((lane, k) => {
    const lead = leads[k].getBoundingClientRect();
    const jack = lane.pin === 0 ? garland : document.querySelector(`[data-jack="${lane.pin}"]`);
    const end = jack?.getBoundingClientRect();
    lane.y = bare ? (k + .62) * box.height / lanes.length : lead.top + lead.height / 2 - box.top;
    lane.from = bare ? 0 : lead.right - box.left;
    lane.to = bare ? null : end ? [box.width, lane.pin === 0 ? end.top + 46 - box.top : end.top + end.height / 2 - box.top] : null;
  });
}
function drawWires() {
  const dots = Math.min(2, devicePixelRatio || 1), width = wires.width / dots, high = 12;
  plot.setTransform(dots, 0, 0, dots, 0, 0);
  plot.clearRect(0, 0, width, wires.height / dots);
  plot.lineJoin = plot.lineCap = 'round';
  const views = sockets.map(socket => {
    const {engine, toy, text, first} = socket;
    const mask = lanes.reduce((m, lane) => lane.engine === engine ? m | 1 << lane.pin : m, 0);
    if (!mask) return null;
    // A program of the visitor's own can be far faster or slower than the one before it: fit its window to it.
    if (text === first) socket.span = toy.span * (width > 180 ? 1 : .4);
    const span = socket.span, view = chip.window(mask, span), moves = view.edges.length;
    if (text !== first) socket.span = Math.min(toy.span * 8, Math.max(100, span * (moves > 60 ? .5 : moves < 8 ? 2 : 1)));
    return {...view, span};
  });
  // The pins that no program names: dead memories can move them all the same.
  const others = chip.window(lanes.reduce((m, lane) => lane.engine === null ? m | 1 << lane.pin : m, 0), FREE);
  others.span = FREE;
  for (const {pin, names, engine, y, from, to} of lanes) {
    const bare = !from && !to, left = bare ? 2 : from + Math.min(24, width * .1), right = bare ? width - 2 : width - Math.min(96, width * .25);
    const view = views[engine] ?? others;
    const colour = WIRES[pin] ?? WIRES[6], line = new Path2D(), at = level => level ? y - high : y + high;
    let level = view.edges[0][1] >> pin & 1;
    if (bare) line.moveTo(left, at(level));
    else { line.moveTo(from - 2, y); line.bezierCurveTo((from + left) / 2, y, (from + left) / 2, at(level), left, at(level)); }
    for (const [clock, now] of view.edges) {
      const next = now >> pin & 1;
      if (next === level) continue;
      const x = left + (clock - view.begin) / view.span * (right - left);
      line.lineTo(x, at(level));
      line.lineTo(x, at(next));
      level = next;
    }
    line.lineTo(right, at(level));
    if (to) line.bezierCurveTo(right + (width - right) * .6, at(level), right + (width - right) * .4, to[1], width - (pin ? 4 : 0), to[1]);
    plot.save();
    plot.translate(2, 4);
    plot.strokeStyle = '#0006';
    plot.lineWidth = 3;
    plot.stroke(line);
    plot.restore();
    plot.strokeStyle = colour;
    plot.lineWidth = 2.5;
    plot.stroke(line);
    plot.font = '500 12px "Martian Mono", monospace';
    plot.fillStyle = '#ece7d9';
    plot.fillText(names.filter(Boolean).join(' + ') || (engine === null ? 'free' : `pin ${pin}`), left, y - high - 9);
    if (engine !== null) {
      const narrow = right - left < 130;
      plot.fillStyle = '#a9b0aa';
      plot.textAlign = narrow ? 'left' : 'right';
      plot.fillText(unit(view.span / CLOCK_HZ), narrow ? left : right, narrow ? y + high + 20 : y - high - 9);
      plot.textAlign = 'left';
    }
  }
}

// The one line above the program.
const COPY = 32;
function say() {
  const {text, first, program} = sockets[0], long = program.words.length;
  $('dare').textContent = dead === 'all' ? `All four engines now read noise. Engine 0, the lights, has a spare copy of its first ${COPY} words.`
    : !dead ? open.toy.dare
    : open.engine !== 0 ? 'This engine has no copy. It stays stopped until the memory is repaired.'
    : long > COPY ? `The copy holds ${COPY} words, and this program has ${long}. It cannot run from the copy.`
    : text === first ? 'The lights are back, and the memory is still dead.'
    : 'This runs from the copy. The memory is still dead.';
}

// ---- the memory
function zap() {
  if (!dead) {
    dead = 'all';
    chip.kill(15);
    $('bench').classList.add('dead');
    $('zap').textContent = 'Use the spare copy';
    say();
  } else if (dead === 'all') {
    dead = 'spare';
    jobs.forEach(job => chip.cancel(job));
    jobs = [chip.task((function* () {
      for (let e = 0; e < ENGINES; e++) yield* host.stop(e);
      yield* host.fallback(true);
      yield* host.start(0);
      yield* lights.job(0, wanted);
    })(), true)];
    colour();
    $('zap').textContent = 'Repair the memory';
    say();
  } else {
    dead = false;
    chip.kill(0);
    chip.task((function* () { yield* host.stop(0); yield* host.fallback(false); plugIn(true); })());
    $('bench').classList.remove('dead');
    $('zap').textContent = 'Zap the memory';
    say();
  }
}
$('zap').onclick = zap;

// ---- inside one engine
let open = sockets[1];
function look(engine) {
  if (open === sockets[engine] && $('listing').firstChild) return;
  open = sockets[engine];
  document.querySelectorAll('.engine').forEach(t => t.setAttribute('aria-selected', +t.dataset.engine === engine));
  typing(false);
}
const escape = s => s.replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
function list() {
  const {text, program} = open;
  $('listing').style.setProperty('--wire', open.colour);
  say();
  const at = Object.fromEntries(program.lines.map((line, address) => [line, address]));
  let html = '';
  text.split('\n').forEach((line, k) => {
    const cut = line.indexOf(';'), code = (cut < 0 ? line : line.slice(0, cut)).trimEnd();
    if (!code.trim()) return;
    let column = 0;
    const body = code.split(/(\b(?:0x[\da-f]+|\d+)\b)/i).map((part, j) => {
      const start = column;
      column += part.length;
      return j % 2 ? `<button class="num" data-line="${k}" data-at="${start}">${part}</button>`
        : escape(part).replace(/\b(JMPF?|WAIT|IN|OUT|PUSH|PULL|MOV|SETP?|CRC|NOP)\b/g, '<b>$1</b>').replace(/^(\.\w+)/, '<em>$1</em>');
    }).join('');
    html += `<span class="row" data-word="${at[k + 1] ?? ''}">${body}</span>`;
  });
  $('listing').innerHTML = html;
  $('undo').hidden = open.text === open.first;
  $('error').textContent = open.error ?? '';
}
// A number: click for one more, shift or right click for one less, drag for any.
let grip = null;
$('listing').addEventListener('pointerdown', event => {
  const node = event.target.closest('.num');
  if (!node) return;
  event.preventDefault();
  grip = {line: +node.dataset.line, at: +node.dataset.at, x: event.clientX, from: Number(node.textContent), long: node.textContent.length, moved: false};
  $('listing').setPointerCapture(event.pointerId);
});
$('listing').addEventListener('keydown', event => {
  const node = event.target.closest('.num'), by = {ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1}[event.key];
  if (!node || !by) return;
  event.preventDefault();
  grip = {line: +node.dataset.line, at: +node.dataset.at, long: node.textContent.length};
  setNumber(Number(node.textContent) + by);
  $('listing').querySelector(`[data-line="${grip.line}"][data-at="${grip.at}"]`)?.focus();
  grip = null;
});
const setNumber = value => {
  const rows = open.text.split('\n'), row = rows[grip.line];
  const text = String(Math.max(0, value));
  if (row.slice(grip.at, grip.at + grip.long) === text) return;
  rows[grip.line] = row.slice(0, grip.at) + text + row.slice(grip.at + grip.long);
  grip.long = text.length;
  change(open, rows.join('\n'));
  list();
};
$('listing').addEventListener('pointermove', event => {
  if (!grip) return;
  const steps = Math.round((event.clientX - grip.x) / 9);
  if (steps) grip.moved = true;
  if (grip.moved) setNumber(grip.from + steps);
});
$('listing').addEventListener('pointerup', event => {
  if (grip && !grip.moved) setNumber(grip.from + (event.shiftKey ? -1 : 1));
  grip = null;
});
$('undo').onclick = () => { change(open, open.first); typing(false); };

// The whole program as text: every version that assembles goes into the chip at once.
function typing(on) {
  $('editor').hidden = !on;
  $('listing').hidden = on;
  $('edit').textContent = on ? 'Done' : 'Type your own';
  if (on) $('editor').value = open.text;
  list();
  if (on) $('editor').focus();
}
$('edit').onclick = () => typing($('editor').hidden);
let typed = 0;
$('editor').oninput = () => {
  clearTimeout(typed);
  const socket = open;
  typed = setTimeout(() => { change(socket, $('editor').value); if (socket === open) list(); }, 250);
};
function glow() {
  const e = open.engine, here = chip.engine[e][0], runs = !dead || dead === 'spare' && e === 0;
  $('listing').classList.toggle('lost', !runs);
  for (const row of $('listing').children) row.classList.toggle('here', row.dataset.word !== '' && +row.dataset.word === here && runs);
}

// ---- time
const pace = {speed: 100, owed: 0, ran: 0, since: performance.now(), rate: 0};
$('speed').oninput = event => { pace.speed = +event.target.value; };
const unit = s => s >= 1 ? `${+s.toPrecision(2)} s` : s >= 1e-3 ? `${+(s * 1e3).toPrecision(2)} ms` : s >= 1e-6 ? `${+(s * 1e6).toPrecision(2)} \u00b5s` : `${Math.round(s * 1e9)} ns`;
function turn(now, passed) {
  let ran = 0;
  if (!idle()) {
    if (pace.speed >= 100) {
      for (const stop = performance.now() + 9; performance.now() < stop && !idle();) { chip.run(4000); ran += 4000; }
    } else {
      pace.owed += 10 ** (1.5 + pace.speed / 100 * 5) * passed;
      ran = Math.floor(Math.min(pace.owed, 60000));
      pace.owed -= ran;
      if (ran) chip.run(ran);
    }
  }
  pace.ran += ran;
  if (now - pace.since > 500) {
    const rate = pace.ran / (now - pace.since) * 1000 / CLOCK_HZ;
    $('pace').textContent = rate ? `1 second here is ${unit(rate)} on the chip` : 'waiting for you';
    pace.ran = 0;
    pace.since = now;
  }
}
// A stalled engine that reads noise finds another instruction there at any moment.
const idle = () => dead !== 'all' && chip.quiet;

// ---- go
let before = performance.now();
function tick(now) {
  turn(now, Math.min(.1, (now - before) / 1000));
  before = now;
  bulbs.look(chip.clock);
  cable.look(chip.clock);
  bulbNodes.forEach((node, k) => {
    const [r, g, b] = bulbs.shown[k], lit = Math.max(r, g, b) / 255;
    node.style.color = `rgb(${r} ${g} ${b})`;
    node.style.setProperty('--lit', lit);
  });
  drawPaper();
  drawChip();
  glow();
  drawWires();
  $('registers').innerHTML = ['X', 'Y', 'ISR', 'OSR'].map((name, k) => `<span>${name}<b>${chip.engine[open.engine][k + 1]}</b></span>`).join('');
  requestAnimationFrame(tick);
}
buildKeys();
buildStaff();
buildChip();
$('lights').insertAdjacentHTML('beforeend', birdArt);
function fit() { hang(); sizePaper(); findLanes(); }
new ResizeObserver(fit).observe($('bench'));
fit();
document.fonts?.ready.then(fit);
look(1);
plugIn(true);
drawBird();
requestAnimationFrame(tick);
window.playground = {chip, sockets, motorX, motorY, bulbs, arrived, get lanes() { return lanes; }};
