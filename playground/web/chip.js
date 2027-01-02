// The chip, as the page talks to it: chip.wasm is src/*.v, and everything a
// program or a byte needs goes through its SPI host port, frame by frame.
// Written by Claude; see docs/ai-use.md.

export const CLOCK_HZ = 50e6, ENGINES = 4;
export const CMD = {STATUS: 0, PROG: 1, CFG: 2, PUSH: 3, POP: 4, PEEK: 5, CFG2: 6};
export const CFG = {CLKDIV: 0, CTRL: 1, START: 2, SHIFT: 3, JMPPIN: 4, PTR: 5, LINK: 6, POLY: 7};
export const RUN = 1, CLR = 2, CLR_OVF = 4, FALLBACK = 7;
const RX_VALID = 1, TX_FULL = 2, STALLED = 8, TX_EMPTY = 16;
const RING = 1 << 16, WORDS = 256, TICK = 65536;       // TICK: no CLKDIV makes a longer one

// ---- what a host does, as generators. Each yields a frame and gets the 24
// bits that came back, or yields {wait: clocks}, or {until: () => boolean} to
// sleep without touching the port; until() is asked often and changes nothing.
export const frame = (cmd, engine, reg = 0, data = 0) => (cmd << 21 | engine << 19 | reg << 16 | data) >>> 0;
export const status = reply => reply >> 8 & 0xFF;

export const host = {
  * stop(engine) { yield frame(CMD.CFG, engine, CFG.CTRL, 0); },
  * start(engine) { yield frame(CMD.CFG, engine, CFG.CTRL, RUN | CLR); },
  * load(engine, program) {
    yield* host.stop(engine);
    yield frame(CMD.CFG, engine, CFG.PTR, 0);
    for (const word of program.words) yield frame(CMD.PROG, engine, 0, word);
    // What a program does not set goes back to 0: the one before it may have set it.
    for (const [name, reg] of Object.entries(CFG))
      if (name !== 'CTRL' && name !== 'PTR') yield frame(CMD.CFG, engine, reg, program.cfg[name] ?? 0);
    if (program.cfg2.POLYH) yield frame(CMD.CFG2, engine, 0, program.cfg2.POLYH);
    yield* host.start(engine);
  },
  // Engine 0 from now on runs its second copy of words 0 to 31, kept in flip-flops.
  * fallback(on) { yield frame(CMD.CFG2, 0, FALLBACK, +on); },
  // -> false when the FIFO stayed full for `patience` clocks: the program has stopped taking bytes
  * push(engine, byte, patience = Infinity) {
    for (let tries = 0; status(yield frame(CMD.PUSH, engine, 0, byte)) & TX_FULL; tries++) {
      if (tries * 400 > patience) return false;
      yield {wait: 200};
    }
    return true;
  },
  // -> the byte, or null
  * pop(engine) {
    const reply = yield frame(CMD.POP, engine);
    return status(reply) & RX_VALID ? reply & 0xFF : null;
  },
  // until the engine has used every byte and waits
  * settled(engine, patience = Infinity) {
    for (let tries = 0; ; tries++) {
      const now = status(yield frame(CMD.STATUS, engine));
      if (now & STALLED && now & TX_EMPTY) return true;
      if (tries * 400 > patience) return false;
      yield {wait: 200};
    }
  },
};

export class Chip {
  #wasm; #low = 0; #base = 0; #tasks = []; #turn = 0; #current = null; #events = [];
  #levels = 0;

  onpins = () => {};                          // (out, oe, clock) after the chip moved a pin

  constructor(module, seed = 1) {
    const none = () => 0;
    this.#wasm = new WebAssembly.Instance(module, {
      page: {
        pins: (out, oe) => { this.onpins(out, oe, this.clock); return this.#levels; },
        frame: () => this.#next(),
        reply: miso => this.#answer(miso),
      },
      wasi_snapshot_preview1: {proc_exit: code => { throw Error(`the chip stopped with ${code}`); },
        fd_write: none, fd_close: none, fd_seek: none, environ_sizes_get: none, environ_get: none},
    }).exports;
    this.#wasm._initialize?.();
    this.#wasm.boot(seed);
    const at = this.#wasm.state(), memory = this.#wasm.memory.buffer;
    let word = at >> 2;
    const take = n => new Uint32Array(memory, 4 * (word += n) - 4 * n, n);
    this.engine = Array.from({length: ENGINES}, () => take(8));
    this.visits = Array.from({length: ENGINES}, () => take(WORDS));
    this.ring = take(2 * RING);
    [this.changes, this.low] = [take(1), take(1)];
    take(1);
    this.ports = take(2);                     // into and out of the chip at the last clock edge
    this.busy = take(1);
  }

  // Clocks since the reset. The chip's side counts in 32 bits, 86 seconds.
  get clock() { return this.#base + (this.low[0] - this.#low >>> 0); }

  // The level something outside gives to input 0..4 or pad 8..15.
  drive(pin, level) {
    const levels = this.#levels & ~(1 << pin) | level << pin;
    if (levels === this.#levels) return;
    this.#levels = levels;
    this.#wasm.outside(levels);
  }

  // Every read of these engines' memories gives noise from now on: bit 0 is engine 0.
  kill(mask) { this.#wasm.dead(mask); }

  // fn at a clock in the future
  at(clock, fn) {
    let k = this.#events.length;
    while (k && this.#events[k - 1].clock > clock) k--;
    this.#events.splice(k, 0, {clock, fn});
  }

  // A host job of its own; jobs take turns at the port, one frame each. One that is `urgent` never has to wait for the
  // others: a frame takes 196 clocks, and a program that must not run dry cannot wait for three of them.
  task(job, urgent = false) {
    const task = {job, urgent, want: undefined, ready: 0, until: null, done: false};
    this.#advance(task);
    if (!task.done) this.#tasks.push(task);
    return task;
  }

  cancel(task) {
    if (!task) return;
    task.done = true;
    this.#tasks = this.#tasks.filter(t => t !== task);
  }

  #advance(task, reply) {
    const {value, done} = task.job.next(reply);
    task.done ||= !!done;
    task.want = typeof value === 'number' ? value : undefined;
    task.ready = value?.wait ? this.clock + value.wait : 0;
    task.until = value?.until ?? null;
    if (task.done) this.#tasks = this.#tasks.filter(t => t !== task);
  }

  #next() {
    return this.#pick(true) ?? this.#pick(false) ?? -1;
  }

  #pick(urgent) {
    for (let k = 0; k < this.#tasks.length; k++) {
      const turn = (this.#turn + k) % this.#tasks.length, task = this.#tasks[turn];
      if (task.urgent !== urgent || task.ready > this.clock || task.until && !task.until()) continue;
      if (task.want === undefined) this.#advance(task);
      if (task.done || task.want === undefined) continue;
      this.#turn = turn + 1;
      this.#current = task;
      return task.want;
    }
  }

  #answer(miso) {
    const task = this.#current;
    this.#current = null;
    if (!task.done) this.#advance(task, miso);
  }

  // Nothing will ever happen again unless somebody does something: no host job can go on, no input is about to change,
  // and every engine has stood still for so long that it has tried its instruction again since the last change.
  get quiet() {
    return !this.#current && !this.#events.length && (this.low[0] - this.busy[0] >>> 0) > 2 * TICK
      && this.#tasks.every(t => t.until && !t.until());
  }

  run(clocks) {
    for (const end = this.clock + clocks; this.clock < end;) {
      while (this.#events.length && this.#events[0].clock <= this.clock) this.#events.shift().fn();
      const next = Math.min(end, this.#events[0]?.clock ?? end);
      this.#wasm.run(next - this.clock);
    }
    this.#base = this.clock;
    this.#low = this.low[0];
  }

  // The newest `span` clocks in which a wire of `mask` moved: {begin, edges}, edges as [clock, wires], the first of them
  // what the wires were at the beginning.
  window(mask, span) {
    const now = this.clock, count = this.changes[0], oldest = Math.max(0, count - RING);
    const at = k => now - (this.low[0] - this.ring[2 * (k % RING)] >>> 0), wires = k => this.ring[2 * (k % RING) + 1];
    const moved = k => (wires(k) ^ wires(k - 1)) & mask;
    let k = count - 1;
    while (k > oldest && !moved(k)) k--;
    const begin = (k > oldest ? Math.min(now, at(k) + span * .06) : now) - span, edges = [];
    for (; k > oldest && at(k) > begin; k--) if (moved(k)) edges.push([at(k), wires(k)]);
    edges.push([begin, wires(k)]);
    return {begin, edges: edges.reverse()};
  }
}
