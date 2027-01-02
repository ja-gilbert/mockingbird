// String lights: sixteen WS2812B bulbs on one wire. Written by Claude; see
// docs/ai-use.md.
import source from '../../../programs/ws2812.s';
import {CLOCK_HZ, host} from '../chip.js';

const US = CLOCK_HZ / 1e6, BULBS = 16;
export const PALETTE = [[255, 40, 30], [255, 170, 0], [255, 245, 200], [0, 190, 90], [0, 140, 255], [255, 60, 150], [0, 0, 0]];

// The bulbs' side. A bulb looks at the line about 0.6 us after it rose: still
// high is a 1. Bit by bit, green first, top bit first, each bulb keeps the
// first 24 it sees and hands on the rest. 50 us of low shows the colours.
export class Bulbs {
  shown = Array.from({length: BULBS}, () => [0, 0, 0]);
  #bits = []; #rose = 0; #fell = 0; #level = 0;

  edge(level, clock) {
    if (level === this.#level) return;
    this.#level = level;
    if (level) {
      this.look(clock);
      this.#rose = clock;
    } else {
      this.#bits.push(+(clock - this.#rose > 0.6 * US));
      this.#fell = clock;
    }
  }

  look(clock) {
    if (this.#level || !this.#bits.length || clock - this.#fell < 50 * US) return;
    const byte = at => this.#bits.slice(at, at + 8).reduce((sum, bit) => sum * 2 + bit, 0);
    for (let k = 0; k < BULBS && 24 * (k + 1) <= this.#bits.length; k++)
      this.shown[k] = [byte(24 * k + 8), byte(24 * k), byte(24 * k + 16)];
    this.#bits = [];
  }
}

export default {
  name: 'ws2812.s', title: 'Lights', source, pins: {DIN: 0}, cfg: {},
  dare: 'Make the first 9 a 15. Every 0 is now so long that the bulbs read a 1.',
  span: 30 * US,
  // queue: the colours to show, the newest last; older ones are left out
  * job(engine, queue) {
    for (;;) {
      yield {until: () => queue.length};
      const colours = queue.pop();
      queue.length = 0;
      for (const [r, g, b] of colours)
        for (const byte of [g, r, b]) yield* host.push(engine, byte, 50e3);
      yield* host.settled(engine, 50e3);
      yield {wait: 60 * US};
    }
  },
};
