// What the page says, tried on the chip without the page: the gadgets read
// their pins right, every dare does what it says, and so does the button for
// the memory. Written by Claude; see docs/ai-use.md.
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {assemble} from '../web/asm.js';
import {ENGINES, host} from '../web/chip.js';
import {fitted} from '../web/toys/fit.js';
import lights, {Bulbs} from '../web/toys/lights.js';
import {X, Y, Motor, pen, BIRD, HOME, WIDE, HIGH} from '../web/toys/sketch.js';
import piano, {Uart, Midi, TUNE, LOW, HIGH as TOP} from '../web/toys/piano.js';
import {chipOf, dice, SEED} from './common.mjs';

const MS = 50000;

// The bench of main.js without a window; edits: engine -> what becomes of its text.
function bench(edits = {}) {
  const b = {chip: chipOf(SEED), bulbs: new Bulbs(), x: new Motor(HOME[0], WIDE), y: new Motor(HOME[1], HIGH), bytes: [], heard: [],
    colours: [], path: [], notes: [], edges: [[], []]};
  const midi = new Midi((note, force) => b.heard.push([note, force]));
  b.cable = new Uart(byte => { b.bytes.push(byte); midi.byte(byte); });
  const last = [0, 1];
  b.chip.onpins = (out, oe, clock) => {
    const pin = k => out >> k & 1;
    b.bulbs.edge(pin(0), clock);
    b.x.edge(pin(1), pin(2));
    b.y.edge(pin(3), pin(4));
    b.cable.edge(pin(5), clock);
    [0, 5].forEach((k, j) => { if (pin(k) !== last[j]) b.edges[j].push([clock - 1, last[j] = pin(k)]); });
  };
  b.programs = [lights, X, Y, piano].map((toy, e) => {
    const text = fitted(toy), edited = (edits[e] ?? (t => t))(text);
    assert.ok(!edits[e] || edited !== text, 'the edit found nothing to change');
    return assemble(edited);
  });
  const load = function* (engines, then) { for (const e of engines) yield* host.load(e, b.programs[e]); yield* then; };
  b.jobs = [b.chip.task(load([0], lights.job(0, b.colours)), true), b.chip.task(load([1, 2], pen(1, 2, b.path))),
    b.chip.task(load([3], piano.job(3, b.notes)))];
  b.chip.run(MS);
  b.run = clocks => { b.chip.run(clocks); b.bulbs.look(b.chip.clock); b.cable.look(b.chip.clock); };
  return b;
}
const colours = d => Array.from({length: 16}, () => [d.below(256), d.below(256), d.below(256)]);
// A change as the dares put it: the nth word of a kind, and the number in it.
const swap = (from, to) => text => text.replace(from, to);

test('lights, pen and notes at the same time, and the project\'s own decoders see the same', () => {
  const d = dice(SEED), b = bench(), sent = [], played = [];
  for (let k = 0; k < 12; k++) {
    const show = colours(d), at = [d.below(WIDE + 1), d.below(HIGH + 1)], note = LOW + d.below(TOP - LOW + 1);
    b.colours.push(show);
    b.path.push(at);
    b.notes.push([0x90, note, 100], [0x80, note, 0]);
    sent.push(show);
    played.push([note, 100], [note, 0]);
    b.run(2e6);
    assert.deepEqual(b.bulbs.shown, show);
    assert.deepEqual([b.x.at, b.y.at], at);
    assert.deepEqual(b.heard, played);
  }
  const clocks = b.chip.clock;
  const seen = JSON.parse(execFileSync('python3', [new URL('decode.py', import.meta.url).pathname],
    {input: JSON.stringify({clocks, lights: b.edges[0], midi: b.edges[1]}), maxBuffer: 2 ** 28}));
  assert.deepEqual(seen.lights, sent.map(show => show.flatMap(([r, g, b]) => [g, r, b])));
  assert.deepEqual(seen.midi, b.bytes);
});

test('the bird and the tune stay on the page', () => {
  for (const [, x, y] of BIRD.replace(/[A-Z]/g, ' ').trim().matchAll(/(\d+) (\d+)/g)) assert.ok(x <= WIDE && y <= HIGH);
  for (const [note] of TUNE) assert.ok(note >= LOW && note <= TOP);
});

test('dare, lights: with 15 in place of the first 9 every 0 reads as a 1', () => {
  assert.match(lights.dare, /^Make the first 9 a 15\. /);
  const b = bench({0: swap('9', '15')});
  b.colours.push(colours(dice(SEED)));
  b.run(3e6);
  assert.deepEqual(b.bulbs.shown, Array(16).fill([255, 255, 255]));
});

test('dare, knob X: with DIR on pin 6 the pen only goes one way', () => {
  assert.match(X.dare, /^Make the 2 of DIR a 6 and draw\. /);
  const b = bench({1: swap(/(DIR +)2/, '$16')}), way = [];
  for (const at of [[300, 100], [100, 200], [500, 50], [20, 330]]) {
    const before = b.x.turned;
    b.path.push(at);
    b.run(4e6);
    way.push(Math.sign(b.x.turned - before));
    assert.equal(b.y.at, at[1]);
  }
  assert.deepEqual(way, [way[0], way[0], way[0], way[0]]);
});

test('dare, knob Y: with STEP on pin 1 two engines turn knob X and none turns knob Y', () => {
  assert.match(Y.dare, /^Make the 3 of STEP a 1 and draw\. /);
  const b = bench({2: swap(/(STEP +)3/, '$11')});
  b.path.push([HOME[0], 100]);                            // only the engine of knob Y has steps to make
  b.run(4e6);
  assert.equal(b.y.turned, 0);
  assert.equal(Math.abs(b.x.turned), HOME[1] - 100);
  const before = b.x.turned;
  b.path.push([HOME[0] + 50, 100]);                       // and now only the engine of knob X
  b.run(4e6);
  assert.equal(Math.abs(b.x.turned - before), 50);
});

test('dare, keyboard: every note is right down to some CLKDIV, and one less is silence', () => {
  assert.match(piano.dare, /^Turn CLKDIV down from 200 /);
  const hears = div => {
    const b = bench({3: swap('CLKDIV 200', `CLKDIV ${div} `)}), want = [];
    for (let note = LOW; note <= TOP; note++) {
      b.notes.push([0x90, note, 100], [0x80, note, 0]);
      want.push([note, 100], [note, 0]);
      b.run(1.2e5);
    }
    return b.heard.length === 0 ? 'nothing' : JSON.stringify(b.heard) === JSON.stringify(want) ? 'every note' : 'wrong notes';
  };
  let div = 200, found;
  while ((found = hears(div)) === 'every note') div--;
  console.log(`right down to CLKDIV ${div + 1}`);
  assert.equal(found, 'nothing');
  assert.ok(div < 200);
});

test('the clock may only stop when nothing can happen any more', () => {
  const waits = (...texts) => {
    const chip = chipOf(SEED);
    texts.forEach((text, e) => chip.task(host.load(e, assemble(text))));
    return chip;
  };
  const stops = (chip, clocks) => {
    for (const end = chip.clock + clocks; chip.clock < end;) { chip.run(4000); if (chip.quiet) return true; }
    return false;
  };
  const moved = chip => { let out = 0; chip.onpins = now => { out = now; }; return () => out; };

  assert.ok(stops(waits('PULL', 'WAIT PIN 0, 1', 'fill: PUSH\nJMP fill'), 1e6), 'nothing to do: it stops');

  // X counts down in a WAIT with LIMIT, tick by tick, and then pin 6 goes up
  const limit = waits('.cfg CLKDIV 50000\nSET X, 100\nWAIT PIN 0, 1, LIMIT\nSETP PIN 6, 1\nPULL'), pins = moved(limit);
  assert.ok(stops(limit, 2e7));
  assert.equal(pins() >> 6 & 1, 1);

  // a pad moves, and the engine that waits for it looks only once in 60,000 clocks
  const pad = waits('SETP DIR 8, 1\nPULL\nSETP PIN 8, 1\nPULL', '.cfg CLKDIV 60000\nWAIT PIN 8, 1\nSETP PIN 6, 1\nPULL'), seen = moved(pad);
  assert.ok(stops(pad, 1e6));
  pad.task(host.push(0, 0));
  assert.ok(!pad.quiet);
  assert.ok(stops(pad, 1e6));
  assert.equal(seen() >> 6 & 1, 1);
});

test('zap: with all memories dead the lights stop, and on the spare copy they are right again', () => {
  const d = dice(SEED), b = bench(), {chip} = b;
  b.colours.push(colours(d));
  b.run(2e6);
  chip.kill(15);
  const show = colours(d);
  b.colours.push(show);
  b.run(2e6);
  assert.notDeepEqual(b.bulbs.shown, show);
  b.jobs.forEach(job => chip.cancel(job));
  chip.task((function* () {
    for (let e = 0; e < ENGINES; e++) yield* host.stop(e);
    yield* host.fallback(true);
    yield* host.start(0);
    yield* lights.job(0, b.colours);
  })());
  b.run(2e6);
  for (let k = 0; k < 5; k++) {
    const again = colours(d);
    b.colours.push(again);
    b.run(1e6);
    assert.deepEqual(b.bulbs.shown, again);
  }
  // a program that is changed now goes into the copy as well
  chip.task(host.load(0, assemble(fitted(lights).replace('9', '15'))), true);
  b.run(1e5);
  b.colours.push(colours(d));
  b.run(3e6);
  assert.deepEqual(b.bulbs.shown, Array(16).fill([255, 255, 255]));
});
