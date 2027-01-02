// The plotter: two stepper motors behind one pen, and no way to lift it.
// Written by Claude; see docs/ai-use.md.
import source from '../../../programs/stepper.s';
import {CLOCK_HZ, host} from '../chip.js';

const US = CLOCK_HZ / 1e6;
export const WIDE = 640, HIGH = 360;
export const HOME = [20, 330];                          // where the pen was left

// A motor with its driver: a step on every rising edge of STEP, the way DIR says.
export class Motor {
  #step = 0;
  constructor(at, end) { this.at = at; this.end = end; this.turned = 0; }
  edge(step, dir) {
    const moved = step && !this.#step;
    this.#step = step;
    if (!moved) return false;
    this.turned += dir ? 1 : -1;
    this.at = Math.min(this.end, Math.max(0, this.at + (dir ? 1 : -1)));
    return true;
  }
}

const axis = (title, pins, dare) => ({
  name: 'stepper.s', title, source, pins, cfg: {},
  dare,
  span: 600 * US,
});
export const X = axis('Knob X', {STEP: 1, DIR: 2}, 'Make the 2 of DIR a 6 and draw. Left and right, the pen now only goes one way.');
export const Y = axis('Knob Y', {STEP: 3, DIR: 4}, 'Make the 3 of STEP a 1 and draw. Two engines now turn knob X, and none turns knob Y.');

// Two engines, one line: both motors get a run of steps that takes the same
// time, then the host waits until both stand still. queue: points [x, y].
export function* pen(ex, ey, queue) {
  const PACE = 8;                                       // the faster motor's speed byte
  let [x, y] = HOME;                                    // where the host believes the pen is
  for (;;) {
    yield {until: () => queue.length};
    const goal = queue.shift();
    if (goal.home) { [x, y] = goal.home; continue; }
    if (goal.then) { goal.then(); continue; }
    while (goal[0] !== x || goal[1] !== y) {
      const far = Math.max(Math.abs(goal[0] - x), Math.abs(goal[1] - y)), part = Math.min(1, 24 / far);
      const dx = Math.round((goal[0] - x) * part), dy = Math.round((goal[1] - y) * part);
      const time = Math.max(Math.abs(dx), Math.abs(dy)) * (2 * PACE + 10);
      const run = d => [(d > 0) << 7 | Math.abs(d), Math.min(255, Math.max(0, Math.round((time / Math.abs(d) - 10) / 2)))];
      const jobs = [[ex, dx], [ey, dy]].filter(([, d]) => d).map(([engine, d]) => [engine, run(d)]);
      for (const k of [0, 1]) for (const [engine, bytes] of jobs) yield* host.push(engine, bytes[k], 100e3);
      for (const [engine] of jobs) yield* host.settled(engine, 400e3);
      x += dx;
      y += dy;
    }
  }
}

// One line, from the wire on the left round the whole bird to the wire on the right.
export const BIRD = 'M20 330 L266 330 L277 267 C230 254 200 216 198 178 C197 160 190 149 178 142 L92 130 L176 117 L203 111 '
  + 'C205 101 219 101 220 111 C220 121 206 121 203 112 L178 106 C184 84 206 72 228 74 C256 76 270 96 278 118 '
  + 'C288 138 326 148 360 170 C382 184 396 196 408 208 L556 92 C566 86 582 100 575 111 L430 236 '
  + 'C372 248 312 230 276 168 C284 206 312 244 380 262 C360 274 338 280 314 279 L322 330 L620 330';
