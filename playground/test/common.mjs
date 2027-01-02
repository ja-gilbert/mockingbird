// What the tests share. Written by Claude; see docs/ai-use.md.
import {readFileSync, readdirSync} from 'node:fs';
import {Chip} from '../web/chip.js';

export const ROOT = new URL('../../', import.meta.url);
export const SEED = Number(process.env.SEED ?? 1);
const module = new WebAssembly.Module(readFileSync(new URL('../web/chip.wasm', import.meta.url)));
export const chipOf = seed => new Chip(module, seed);
export const programs = Object.fromEntries(readdirSync(new URL('programs/', ROOT)).filter(f => f.endsWith('.s')).sort()
  .map(f => [f, readFileSync(new URL(`programs/${f}`, ROOT), 'utf8')]));

// Random numbers that come again with the same seed.
export function dice(seed) {
  let s = seed * 2654435769 >>> 0 || 1;
  const next = () => { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; return (s >>>= 0) / 2 ** 32; };
  for (let k = 0; k < 8; k++) next();
  const below = n => Math.floor(next() * n);
  return {next, below, pick: list => list[below(list.length)], long: (low, high) => Math.round(low * (high / low) ** next())};
}
