// The built page in Chrome, worked with the mouse and the keys as a visitor
// would: dist/index.html has to be there (build.py). Written by Claude; see
// docs/ai-use.md.
import test from 'node:test';
import assert from 'node:assert/strict';
import {setTimeout as sleep} from 'node:timers/promises';
import {chromium} from 'playwright-core';

const SIZES = {laptop: {width: 1366, height: 850}, phone: {width: 390, height: 844}};
const browser = await chromium.launch({channel: 'chrome', args: ['--no-sandbox']});
test.after(() => browser.close());

async function open(size) {
  const page = await browser.newPage({viewport: SIZES[size]}), wrong = [];
  page.setDefaultTimeout(5000);
  page.on('console', m => { if (m.type() === 'error') wrong.push(m.text()); });
  page.on('pageerror', e => wrong.push(String(e)));
  page.on('request', r => { if (!/^(file|data|blob):/.test(r.url())) wrong.push(`asks for ${r.url()}`); });
  await page.goto(new URL('../dist/index.html', import.meta.url).href);
  await page.waitForFunction(() => window.playground);
  const see = what => page.evaluate(`playground.${what}`);
  // asks until the answer is right, as the chip needs some time: 10 s at most
  const until = async (what, right) => {
    let got;
    for (let k = 0; k < 100; k++) {
      if (right(got = await see(what))) return got;
      await sleep(100);
    }
    assert.fail(`${what} is still ${JSON.stringify(got)}`);
  };
  return {page, wrong, see, until};
}
const same = want => got => JSON.stringify(got) === JSON.stringify(want);
const WHITE = [255, 255, 255];

test('everything that matters is on the first screen of a laptop', async () => {
  const {page, wrong} = await open('laptop');
  for (const id of ['zap', 'die', 'listing', 'edit', 'wires', 'garland', 'paper', 'knobx', 'knoby', 'bird', 'keys', 'tune', 'speed']) {
    const box = await page.locator(`#${id}`).boundingBox();
    assert.ok(box && box.y >= 0 && box.y + box.height <= SIZES.laptop.height && box.x + box.width <= SIZES.laptop.width, id);
  }
  assert.deepEqual(wrong, []);
  await page.close();
});

test('draw, play, change a number, type a program, zap', async () => {
  const {page, wrong, see, until} = await open('laptop'), engine = k => page.locator(`.engine[data-engine="${k}"]`).click();
  const paper = await page.locator('#paper').boundingBox();
  const spot = (x, y) => [paper.x + x / 640 * paper.width, paper.y + y / 360 * paper.height];

  await page.mouse.move(...spot(100, 100));
  await page.mouse.down();
  await page.mouse.move(...spot(300, 200), {steps: 10});
  await page.mouse.up();
  await until('motorX.at', x => Math.abs(x - 300) <= 1);
  await until('motorY.at', y => Math.abs(y - 200) <= 1);

  const key = page.locator('.white').nth(7), heard = async want => {
    await page.evaluate(() => { playground.arrived.length = 0; });
    await key.click();
    await until('arrived', want);
  };
  await heard(same([0x90, 60, 100, 0x80, 60, 0]));

  // the first dare, with the arrow keys
  await engine(0);
  await page.locator('#listing .row', {hasText: 'PIN DIN, 1 [9]'}).first().locator('.num').nth(1).focus();
  for (let k = 9; k < 15; k++) await page.keyboard.press('ArrowUp');
  await until('bulbs.shown', same(Array(16).fill(WHITE)));
  await page.locator('#undo').click();
  await until('bulbs.shown', shown => shown.some(c => !same(WHITE)(c) && c[2] === 30));

  // a program of the visitor's own: pin 6 goes up and down
  await engine(3);
  await page.locator('#edit').click();
  await page.locator('#editor').fill('.pin LED 6\non: SETP PIN LED, 1 [9]\n SETP PIN LED, 0 [9]\n JMP on');
  await until('chip.window(1 << 6, 1000).edges.length', n => n > 10);
  await page.locator('#editor').fill('on: OUT PIN 5, 2\n JMP on');
  await until('lanes.find(lane => lane.pin === 6).engine', e => e === 3);        // OUT of two pins: both have their signal
  await page.locator('#editor').fill('.pin LED 6\non: SETP PIN LED, 2');
  await page.locator('#error', {hasText: 'line 2: value must be 0 or 1'}).waitFor();
  await page.locator('#undo').click();
  await heard(same([0x90, 60, 100, 0x80, 60, 0]));

  const zap = page.locator('#zap'), moving = async () => {
    const before = await see('bulbs.shown');
    await until('bulbs.shown', shown => !same(before)(shown) && shown.some(c => c[2] === 30) && shown.some(c => c[2] === 90));
  };
  const says = text => page.locator('#dare', {hasText: text}).waitFor();
  await zap.click();
  await says('All four engines now read noise.');
  await zap.click();
  await moving();
  // only engine 0 has a copy: a change to another program, or a key, starts nothing
  await engine(3);
  await says('This engine has no copy.');
  await page.locator('#listing .num').first().click();
  await page.locator('#undo').click();
  await key.click();
  await moving();
  assert.deepEqual(await see('chip.engine.map(e => e[6])'), [1, 0, 0, 0]);
  await page.evaluate(() => { playground.arrived.length = 0; });
  await zap.click();
  await until('chip.engine.map(e => e[6])', same([1, 1, 1, 1]));
  await sleep(500);
  assert.deepEqual(await see('arrived'), []);
  await heard(same([0x90, 60, 100, 0x80, 60, 0]));

  // a lights program that does not fit into the copy
  await engine(0);
  await page.locator('#edit').click();
  await page.locator('#editor').fill('NOP\n'.repeat(30) + 'loop: PULL\nNOP\nJMPF loop');
  await until('chip.engine[0][5]', Boolean);
  await zap.click();
  await zap.click();
  await says('The copy holds 32 words, and this program has 33.');
  assert.deepEqual(wrong, []);
  await page.close();
});

test('on a phone nothing is wider than the screen, and the bird gets drawn', async () => {
  const {page, wrong, until} = await open('phone');
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth) <= SIZES.phone.width);
  await until('motorX.at', x => x === 620);
  assert.deepEqual(wrong, []);
  await page.close();
});
