// Is the chip in the page the chip in src/? chip.wasm runs, every port is
// written down at every clock edge, and the RTL in Icarus gets the same inputs
// (rtl.v). Written by Claude; see docs/ai-use.md.
//
//   CLOCKS=1000000 SEED=7 npm run rtl       a longer run with other numbers
//   SRC=/tmp/src npm run rtl                the RTL of another folder: does a fault in it get noticed?
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFile, execFileSync} from 'node:child_process';
import {promisify} from 'node:util';
import {availableParallelism} from 'node:os';
import {mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {CFG, CLR_OVF, CMD, ENGINES, frame, host, RUN, status} from '../web/chip.js';
import {assemble} from '../web/asm.js';
import {chipOf, dice, programs, ROOT, SEED} from './common.mjs';

const CLOCKS = Number(process.env.CLOCKS ?? 60000), INPUTS = [0, 1, 2, 3, 4, 8, 9, 10, 11, 12, 13, 14, 15];
const work = mkdtempSync(join(tmpdir(), 'playground-')), at = path => new URL(path, ROOT).pathname;
test.after(() => rmSync(work, {recursive: true}));

// The same files as in the page (build.py), once with IHP's wrapper of the macro and once with the page's own.
const listed = /^ +source_files:\n((?: +- .*\n)+)/m.exec(readFileSync(at('info.yaml'), 'utf8'))[1];
const src = [...listed.matchAll(/"(.+?)"/g)].map(m => join(process.env.SRC ?? at('src'), m[1])).filter(f => !f.endsWith('sram_bb.v'));
const models = readdirSync(at('test/sram_model')).filter(f => f.endsWith('.v')).map(f => at(`test/sram_model/${f}`));
// With the frame memory in the chip (none on main yet) both sides start from zeros: see rtl.v.
const FRAME = models.some(f => f.includes('4096x16')), wake = seed => FRAME ? 0 : seed;
const rtl = Object.fromEntries([['plain', [], models],
  ['switch', ['-DSWITCH'], [at('playground/chip/sram.v'), ...models.filter(f => !f.includes('256x16'))]]].map(([name, more, macro]) => {
  const out = join(work, name);
  execFileSync('iverilog', ['-g2012', '-DSIM', '-DFUNCTIONAL', ...(FRAME ? ['-DFRAME'] : []), ...more, '-s', 'rtl', '-o', out,
    new URL('rtl.v', import.meta.url).pathname, ...src, ...macro], {stdio: ['ignore', 'pipe', 'ignore']});
  return [name, out];
}));

// As many simulations at a time as there are processors.
const free = Array.from({length: availableParallelism()}, () => Promise.resolve());
let files = 0;
const inTurn = work => {
  const k = free.length > 1 ? files % free.length : 0;
  return free[k] = free[k].catch(() => {}).then(work);
};

class Log {
  #parts = []; dead = 0;
  constructor(chip) {
    this.chip = chip;
    for (let k = 0; k < 10; k++) this.#parts.push(Buffer.from([0, 0, 0x20, 0, 0, 0]));       // the reset: CS is high
  }
  // n clocks; before(k) may change an input
  run(n, before = () => {}) {
    const part = Buffer.alloc(6 * n);
    for (let k = 0; k < n; k++) {
      before(k);
      this.chip.run(1);
      const [into, out] = this.chip.ports;
      part[6 * k] = 0x40 | this.dead;
      part.writeUInt16BE(into, 6 * k + 1);
      part.writeUIntBE(out, 6 * k + 3, 3);
    }
    this.#parts.push(part);
  }
  kill(mask) { this.dead = mask; this.chip.kill(mask); }
  get bytes() { return Buffer.concat(this.#parts); }
  // -> the number of clocks, after every output bit at every one of them was the same in the RTL
  async same(model, what) {
    const [clocks, wrong, text] = await compare(model, this.bytes);
    assert.equal(wrong, 0, `${what} with SEED ${SEED}:\n${text}`);
    return clocks;
  }
}

async function compare(model, bytes) {
  const file = join(work, `log${files++}`);
  writeFileSync(file, bytes);
  const {stdout} = await inTurn(() => promisify(execFile)('vvp', ['-n', rtl[model], `+log=${file}`]));
  const [, clocks, wrong] = /(\d+) clocks, (\d+) different/.exec(stdout);
  assert.equal(+clocks, bytes.length / 6);
  return [+clocks, +wrong, stdout];
}
const sum = async list => (await Promise.all(list)).reduce((a, b) => a + b, 0);

// Levels that change at random, slowly or fast, on everything that is not an output.
function shaker(chip, d) {
  const next = INPUTS.map(() => 0), slow = INPUTS.map(() => d.long(4, 4000));
  return () => INPUTS.forEach((pin, k) => {
    if (next[k]-- > 0) return;
    next[k] = d.long(1, 2 * slow[k]);
    chip.drive(pin, d.below(2));
  });
}

// A program with a CLKDIV of at most 20, or the slow ones would do nothing in so few clocks.
function hurried(name) {
  const program = assemble(programs[name]);
  program.cfg.CLKDIV = Math.min(program.cfg.CLKDIV ?? 0, 20);
  return program;
}

// A host that pushes, pops, looks, stops and starts as it likes.
function* restless(d, got, times = Infinity) {
  while (times-- > 0) {
    const engine = d.below(ENGINES), what = d.below(40);
    if (what < 18) yield* host.push(engine, d.below(256), 400);
    else if (what < 36) { if ((yield* host.pop(engine)) !== null) got(); }
    else if (what < 38) yield engine << 19;                         // STATUS
    else {
      yield* host.stop(engine);
      yield {wait: d.long(1, 3000)};
      yield* host.start(engine);
    }
    yield {wait: d.long(1, 2000)};
  }
}

test('every program in programs/, four at a time', async () => {
  const names = Object.keys(programs), d = dice(SEED), runs = [], still = [];      // still: no sign of life
  for (let k = 0; k < names.length; k += ENGINES) {
    const chip = chipOf(wake(SEED + k)), log = new Log(chip), four = names.slice(k, k + ENGINES);
    let loaded = false, signs = 0;                                        // a pin moved, or a byte came back
    chip.task((function* () {
      for (const [e, name] of four.entries()) yield* host.load(e, hurried(name));
      loaded = true;
      yield* restless(d, () => { signs++; });
    })());
    while (!loaded) log.run(1000);
    chip.onpins = () => { signs++; };
    log.run(CLOCKS, shaker(chip, d));
    if (signs < 20) still.push(`${four}: ${signs}`);
    runs.push(log.same('plain', four));
  }
  console.log(`${names.length} programs, ${await sum(runs)} clocks, no output bit different`);
  assert.deepEqual(still, [], 'these hardly did anything, so this says little');
});

test('random words on all four engines, random settings, random frames', async () => {
  const d = dice(SEED + 1000), runs = [];
  for (let k = 0; k < 4; k++) {
    const chip = chipOf(wake(SEED + k)), log = new Log(chip);
    chip.task((function* () {
      for (let e = 0; e < ENGINES; e++) {
        const cfg = {CLKDIV: d.pick([0, 0, 1, 3, 40]), START: d.below(65536), SHIFT: d.below(4), JMPPIN: d.below(16),
          LINK: d.below(8), POLY: d.below(65536)};
        yield* host.load(e, {words: Array.from({length: 256}, () => d.below(65536)), cfg, cfg2: {POLYH: d.below(65536)}});
      }
      for (;;) {
        yield d.below(3) ? d.below(1 << 24) : (d.pick([3, 4]) << 21 | d.below(1 << 21)) >>> 0;
        yield {wait: d.long(1, 2000)};
      }
    })());
    log.run(4 * 270 * 196 + CLOCKS, shaker(chip, d));
    runs.push(log.same('plain', `round ${k}`));
  }
  console.log(`${await sum(runs)} clocks, no output bit different`);
});

// Random words hardly ever make a program that gets far: these do. Nothing in them waits and the jumps only go on, so
// every word runs, and what the CRC register and X, Y, ISR and OSR hold comes out on the pins. Half a polynomial is often
// empty or a single bit, because ONES looks for the highest bit there is.
const half = d => d.pick([d.below(65536), 0, 1 << d.below(16)]);
function busy(d, length) {
  const reg = () => d.pick(['X', 'Y', 'ISR', 'OSR', 'NULL', 'CRCL', 'CRCH']), pin = () => d.pick([0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12]);
  const kinds = [() => `OUT PIN ${pin()}, ${1 + d.below(8)}`, () => `OUT DIR ${8 + d.below(8)}, ${1 + d.below(8)}`,
    () => `IN PIN ${d.below(16)}, ${1 + d.below(8)}`, () => `MOV ${d.pick(['X', 'Y', 'ISR', 'OSR'])}, ${d.pick(['', '~', '::'])}${reg()}`,
    () => `MOV OSR, ${d.pick(['CRCL', 'CRCH'])}`, () => `SET ${d.pick(['X', 'Y'])}, ${d.below(128)}`, () => `SETP PIN ${pin()}, ${d.below(2)}`,
    () => `CRC ${d.pick(['OSR', 'ISR', 'PIN', 'SHIFT'])}`, () => `CRC ${d.pick(['OSR', 'ISR', 'PIN', 'SHIFT'])}`,
    () => `CRC ${d.pick(['SWAP', 'SWAP', 'SWAP', 'ONES', 'ZEROS'])}`, () => d.pick(['PUSH NOBLOCK', 'PULL NOBLOCK']),
    k => `JMPF ${d.pick(['X--', '!X', 'Y--', '!Y', 'X!=Y', 'PIN', '!PIN'])}, ${Math.min(length - 1, k + 2)}`];
  return assemble([`.cfg LAST ${length - 1}`, `.cfg CLKDIV ${d.below(4)}`, `.cfg SHIFT ${d.below(4)}`, `.cfg JMPPIN ${d.below(16)}`,
    `.cfg POLY ${half(d)}`, `.cfg POLYH ${half(d)}`, ...Array.from({length}, (_, k) => d.pick(kinds)(k))].join('\n'));
}

test('programs of random instructions, and a wide polynomial that changes under way', async () => {
  const d = dice(SEED + 3000), runs = [];
  for (let k = 0; k < 4; k++) {
    const chip = chipOf(wake(SEED + k)), log = new Log(chip);
    chip.task((function* () {
      for (let e = 0; e < ENGINES; e++) yield* host.load(e, busy(d, d.pick([32, 64, 100])));
      for (;;) {
        const e = d.below(ENGINES);
        if (d.below(2)) yield frame(CMD.CFG, e, CFG.POLY, half(d));
        if (d.below(2)) yield frame(CMD.CFG2, e, 0, half(d));
        yield* restless(d, () => {}, 20);
      }
    })());
    log.run(80000 + CLOCKS, shaker(chip, d));
    runs.push(log.same('plain', `round ${k}`));
  }
  console.log(`${await sum(runs)} clocks, no output bit different`);
});

test('reading the memory back', async () => {
  const d = dice(SEED + 4000), chip = chipOf(wake(SEED)), log = new Log(chip);
  let done = false;
  chip.task((function* () {
    for (let e = 0; e < ENGINES; e++) {
      const words = Array.from({length: 256}, () => d.below(65536)), from = d.below(256);
      yield* host.stop(e);
      yield frame(CMD.CFG, e, CFG.PTR, 0);
      for (const word of words) yield frame(CMD.PROG, e, 0, word);
      yield frame(CMD.CFG, e, CFG.PTR, from);
      yield frame(CMD.PEEK, e);
      for (let k = 0; k < 40; k++) assert.equal((yield frame(CMD.PEEK, e)) & 0xFFFF, words[(from + k) % 256]);
      yield* host.start(e);
      yield frame(CMD.PEEK, e);                              // a running engine: nothing is read or written,
      yield frame(CMD.PROG, e, 0, 0);                        // and PTR stays where it is
      yield* host.stop(e);
      yield frame(CMD.PEEK, e);
      assert.equal((yield frame(CMD.PEEK, e)) & 0xFFFF, words[(from + 41) % 256]);
      yield* host.start(e);
    }
    done = true;
  })());
  while (!done) log.run(1000);
  console.log(`${await log.same('plain', 'PEEK')} clocks, no output bit different`);
});

// A byte dropped right when the host clears RX_OVF: the pin that lets it go comes at every clock around that.
test('RX_OVF cleared around the clock of a drop', async () => {
  const chip = chipOf(wake(SEED)), log = new Log(chip), seen = [];
  let done = false;
  chip.task((function* () {
    yield* host.load(0, assemble(`SET X, 15\nfill: PUSH NOBLOCK\nJMP X--, fill
      on: WAIT PIN 0, 1\nPUSH NOBLOCK\nWAIT PIN 0, 0\nJMP on`));
    yield {wait: 500};
    for (let d = 150; d < 230; d++) {
      chip.at(chip.clock + d, () => chip.drive(0, 1));
      yield frame(CMD.CFG, 0, CFG.CTRL, RUN | CLR_OVF);
      yield {wait: 100};
      seen.push(status(yield frame(CMD.STATUS, 0)) >> 6 & 1);
      chip.drive(0, 0);
      yield {wait: 50};
    }
    done = true;
  })());
  while (!done) log.run(1000);
  assert.match(seen.join(''), /^0+1+$/);                     // dropped before the clear: gone. After it: there.
  console.log(`${await log.same('plain', 'CLR_OVF')} clocks, no output bit different`);
});

// The button "Zap the memory". The noise here starts from another number than in the page, so this also says that
// no pin hangs on a word of the dead memory once the host has stopped the engines and set FALLBACK.
test('engine 0 on its spare copy while every memory reads noise', async () => {
  const d = dice(SEED + 2000), runs = [], short = Object.keys(programs).filter(name => assemble(programs[name]).words.length <= 32);
  for (const name of ['ws2812.s', d.pick(short), d.pick(short), '32 words', '32 words']) {
    const chip = chipOf(wake(SEED)), log = new Log(chip);
    let ready = false, moves = 0;
    chip.task((function* () {
      yield* host.load(0, name === '32 words' ? busy(d, 32) : hurried(name));
      for (let e = 0; e < ENGINES; e++) yield* host.stop(e);
      ready = true;
    })());
    while (!ready) log.run(200);
    log.kill(15);
    chip.task((function* () {
      yield* host.fallback(true);
      yield* host.start(0);
      for (;;) {
        if (d.below(3)) yield* host.push(0, d.below(256), 2000);
        else yield* host.pop(0);
        yield {wait: d.long(1, 1000)};
      }
    })());
    chip.onpins = () => { moves++; };
    log.run(CLOCKS, shaker(chip, d));
    if (name === 'ws2812.s') assert.ok(moves > 100, 'the lights have to run');
    runs.push(log.same('switch', name));
  }
  console.log(`${await sum(runs)} clocks, no output bit different`);
});

test('one wrong bit in the log is found', async () => {
  const chip = chipOf(wake(SEED)), log = new Log(chip);
  log.run(3000);
  const bytes = log.bytes;
  bytes[6 * 2000 + 5] ^= 1 << 3;
  const [, wrong, text] = await compare('plain', bytes);
  assert.equal(wrong, 1);
  assert.match(text, /^clock 2000:/m);
});
