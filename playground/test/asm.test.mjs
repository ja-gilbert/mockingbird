// The page's assembler against mockingbird/asm.py: the same words, settings,
// pins and labels, or the same message. Written by Claude; see docs/ai-use.md.
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {assemble, AsmError} from '../web/asm.js';
import {programs, SEED} from './common.mjs';

const COUNT = 20000;

test('every program, and thousands of broken ones', () => {
  const out = execFileSync('python3', [new URL('asm.py', import.meta.url).pathname, SEED, COUNT], {maxBuffer: 2 ** 30});
  const cases = JSON.parse(out), kinds = new Set();
  assert.equal(cases.length, Object.keys(programs).length + COUNT);
  let right = 0;
  cases.forEach(([text, want], k) => {
    let got;
    try {
      const {words, cfg, cfg2, pins, labels} = assemble(text);
      // JSON has no whole numbers past 2^53, and the names stand in objects without a prototype
      const plain = names => Object.fromEntries(Object.entries(names).map(([name, n]) => [name, Number(n)]));
      got = {words, cfg, cfg2, pins: plain(pins), labels: plain(labels)};
    } catch (error) {
      if (!(error instanceof AsmError)) throw Object.assign(error, {message: `${error.message}\n${text}`});
      got = {error: error.message};
    }
    assert.deepEqual(got, want, `text ${k} with SEED ${SEED}:\n${text}`);
    if (want.error) kinds.add(want.error.replace(/^line \d+: /, '').replace(/'.*'|".*"|\d+|\w+_\w+/g, '_'));
    else right++;
  });
  console.log(`${cases.length} texts, ${right} assemble, ${kinds.size} kinds of message`);
  assert.ok(right > COUNT / 10 && right < COUNT && kinds.size > 30);
});
