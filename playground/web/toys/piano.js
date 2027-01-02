// The keyboard: a synthesizer on a MIDI cable, 31,250 bits a second. The
// chip sends the notes, and only what arrives on its pin is heard. Written by
// Claude; see docs/ai-use.md.
import source from '../../../programs/uart_tx.s';
import {CLOCK_HZ, host} from '../chip.js';

const BIT = CLOCK_HZ / 31250;

// The far end of the cable: 8N1, looked at in the middle of every bit.
export class Uart {
  #level = 1; #start = null; #k = 0; #byte = 0;
  constructor(onbyte) { this.onbyte = onbyte; }

  edge(level, clock) {
    if (level === this.#level) return;
    this.look(clock);
    this.#level = level;
    if (!level && this.#start === null) [this.#start, this.#k, this.#byte] = [clock, 0, 0];
  }

  look(clock) {
    while (this.#start !== null && this.#start + (this.#k + 0.5) * BIT < clock) {
      const k = this.#k++, level = this.#level;
      if (k === 0 && level) this.#start = null;         // no start bit after all
      else if (k >= 1 && k <= 8) this.#byte |= level << k - 1;
      else if (k === 9) {
        this.#start = null;
        if (level) this.onbyte(this.#byte);
      }
    }
  }
}

// Note on and note off, with running status; everything else passes by.
export class Midi {
  #status = 0; #data = [];
  constructor(onnote) { this.onnote = onnote; }
  byte(b) {
    if (b >= 0xF8) return;
    if (b & 0x80) { this.#status = b; this.#data = []; return; }
    this.#data.push(b);
    if (this.#data.length < 2) return;
    const [note, force] = this.#data, kind = this.#status >> 4;
    this.#data = [];
    if (kind === 9 || kind === 8) this.onnote(note, kind === 9 ? force : 0);
  }
}

// "Hush, Little Baby", traditional, in F: [note, eighths]
export const TUNE = [[60, 1], [69, .5], [69, .5], [69, 1], [70, 1], [69, 1], [67, .5], [67, .5], [67, 2],
  [60, .5], [60, .5], [67, .5], [67, .5], [67, 1], [67, .5], [67, .5], [69, 1], [67, 1], [65, 2]];
export const LOW = 48, MIDDLE = 60, HIGH = 72;

export default {
  name: 'uart_tx.s', title: 'Keyboard', source, pins: {TX: 5}, cfg: {CLKDIV: 200},
  dare: 'Turn CLKDIV down from 200 and play. How far can you go before it falls silent?',
  span: 1300 * CLOCK_HZ / 1e6,
  // queue: messages of three bytes
  * job(engine, queue) {
    for (;;) {
      yield {until: () => queue.length};
      for (const byte of queue.shift()) yield* host.push(engine, byte, 500e3);
    }
  },
};
