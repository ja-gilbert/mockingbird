// The assembler, for the browser: mockingbird/asm.py again, line for line and
// message for message. playground/test/asm.test.mjs holds the two against each
// other on every program in programs/ and on thousands of broken ones.
// Written by Claude; see docs/ai-use.md.

export const DEPTH = 256, LAST_DEFAULT = 63, NPINS = 16;
const OPS = ['JMP', 'WAIT', 'IN', 'OUT', 'PUSH', 'PULL', 'MOV', 'SET', 'SETP', 'CRC', 'JMPF'];
export const OP = Object.fromEntries(OPS.map((name, code) => [name, code]));
const COND = {'': 0, '!X': 1, 'X--': 2, '!Y': 3, 'Y--': 4, 'X!=Y': 5, 'PIN': 6, '!PIN': 7};
const REG = {X: 0, Y: 1, ISR: 2, OSR: 3, NULL: 4, PC: 5, CRCL: 6, CRCH: 7};
const MOVOP = {'': 0, '~': 1, '::': 2};
const CRC_WHOLE = {ZEROS: 0x80, ONES: 0x81, SWAP: 0x82}, CRC_BIT = {OSR: 0, ISR: 1, PIN: 2, SHIFT: 3};
const CFG_BITS = {CLKDIV: 16, CTRL: 3, START: 8, SHIFT: 2, JMPPIN: 4, PTR: 8, LINK: 3, POLY: 16, LAST: 8, POLYH: 16};
const has = (table, key) => Object.hasOwn(table, key);
// Python's \w and \s: letters and digits of every script, and white space without the byte order mark.
const W = '[\\p{L}\\p{N}_]', S = '[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]';
const ENDS = RegExp(`^${S}+|${S}+$`, 'gu'), SPACES = RegExp(`${S}+`, 'u');
const LABEL = RegExp(`^(${W}+):${S}*(.*)$`, 'su'), INSTRUCTION = RegExp(`^(${W}+)${S}*(.*?)${S}*(?:\\[([^\\[\\]]*)\\])?$`, 'su');
const strip = s => s.replace(ENDS, '');

export class AsmError extends Error {}

const need = (ok, message) => { if (!ok) throw new AsmError(message); };
// Python's repr() of a string, for the messages.
const repr = s => {
  const quote = s.includes("'") && !s.includes('"') ? '"' : "'";
  const hex = (c, digits) => c.codePointAt(0).toString(16).padStart(digits, '0');
  return quote + s.replace(/\\/g, '\\\\').replace(/\t/g, '\\t').replaceAll(quote, '\\' + quote)
    .replace(/(?! )[\p{C}\p{Z}]/gu, c => c < '\u0100' ? `\\x${hex(c, 2)}` : c.length < 2 ? `\\u${hex(c, 4)}` : `\\U${hex(c, 8)}`) + quote;
};
const num = s => {
  need(/^([0-9]+|0[xX][0-9a-fA-F]+)$/.test(s),
    `bad number ${repr(s)}: a number is decimal digits, or 0x and hex digits`);
  const n = Number(s);
  return Number.isSafeInteger(n) ? n : BigInt(s);           // only ever to be refused, with all its digits
};
const words = s => s.split(SPACES).filter(Boolean);

function pin(token, pins, allowDir = true) {
  const parts = words(token);
  need(parts.length === 2 && ['PIN', 'DIR'].includes(parts[0].toUpperCase()),
    `expected 'PIN name' or 'DIR name', got ${repr(token)}`);
  const isDir = parts[0].toUpperCase() === 'DIR';
  const index = has(pins, parts[1]) ? pins[parts[1]] : num(parts[1]);
  need(index < NPINS, `pin index ${index} out of range`);
  need(allowDir || !isDir, 'DIR is not valid here');
  need(!isDir || index >= 8, `pin ${index} has no direction (only 8..15 do)`);
  return [isDir, index];
}

function count(s) {
  const n = num(s);
  need(n >= 1 && n <= 8, `bit count ${n} not in 1..8`);
  return n & 7;
}

// -> the word without its delay
function encode(mnemonic, ops, address, labels, pins) {
  let n = ops.length;
  const op = (name, arg) => OP[name] << 12 | arg;
  if (mnemonic === 'NOP') {
    need(n === 0, 'NOP takes no operands');
    [mnemonic, ops, n] = ['MOV', ['Y', 'Y'], 2];
  }
  switch (mnemonic) {
    case 'JMP': case 'JMPF': {
      need(n === 1 || n === 2, `${mnemonic} takes [cond,] target`);
      const cond = n === 2 ? ops[0].toUpperCase().replaceAll(' ', '') : '';
      need(has(COND, cond) && (n === 1 || cond), `bad condition ${repr(ops[0])}`);
      const name = ops[n - 1], target = has(labels, name) ? labels[name] : num(name);
      if (mnemonic === 'JMPF') {
        need(target < DEPTH, `target ${repr(name)} is not a word of the memory, 0..${DEPTH - 1}`);
        return op('JMPF', COND[cond] << 9 | target);
      }
      need(target < DEPTH && target >> 5 === address >> 5, `target ${repr(name)} is outside this 32-word page: JMPF reaches any word`);
      return op('JMP', COND[cond] << 5 | target & 31);
    }
    case 'WAIT': {
      need(n === 2 || n === 3, 'WAIT takes PIN name, polarity and, to end it at X = 0, LIMIT');
      const [, index] = pin(ops[0], pins, false), level = num(ops[1]);
      need(level === 0 || level === 1, 'polarity must be 0 or 1');
      need(n === 2 || ops[2].toUpperCase() === 'LIMIT', `the third word of WAIT is LIMIT, not ${repr(ops[n - 1])}`);
      return op('WAIT', level << 7 | (n === 3 ? 0x40 : 0) | index);
    }
    case 'IN': {
      need(n === 2, 'IN takes PIN name|NULL, count');
      if (ops[0].toUpperCase() === 'NULL') return op('IN', 0x80 | count(ops[1]));
      const [, index] = pin(ops[0], pins, false);
      return op('IN', index << 3 | count(ops[1]));
    }
    case 'OUT': {
      need(n === 2, 'OUT takes PIN|DIR name, count');
      const [isDir, index] = pin(ops[0], pins);
      return op('OUT', isDir << 7 | index << 3 | count(ops[1]));
    }
    case 'PUSH': case 'PULL':
      need(n === 0 || n === 1 && ops[0].toUpperCase() === 'NOBLOCK', `${mnemonic} takes nothing or NOBLOCK`);
      return op(mnemonic, n ? 0 : 0x80);
    case 'MOV': {
      need(n === 2, 'MOV takes dst, [~|::]src');
      const dst = ops[0].toUpperCase();
      let src = ops[1].toUpperCase().replaceAll(' ', '');
      const mod = ['::', '~'].find(p => src.startsWith(p)) ?? '';
      src = src.slice(mod.length);
      need(!src.startsWith('::') && !src.startsWith('~'), 'a MOV has one operation, ~ or ::, not both');
      need(has(REG, dst) && has(REG, src), `bad MOV register in [${ops.map(repr).join(', ')}]`);
      need(dst !== 'PC' && src !== 'PC', 'MOV PC is reserved');
      need(!dst.startsWith('CRC'), 'CRCL and CRCH are sources only: the CRC instruction writes the register');
      return op('MOV', REG[dst] << 5 | MOVOP[mod] << 3 | REG[src]);
    }
    case 'SET': {
      need(n === 2 && ['X', 'Y'].includes(ops[0].toUpperCase()), 'SET takes X|Y, imm');
      const value = num(ops[1]);
      need(value <= 127, `immediate ${value} not in 0..127`);
      return op('SET', (ops[0].toUpperCase() === 'Y') << 7 | value);
    }
    case 'SETP': {
      need(n === 2, 'SETP takes PIN|DIR name, 0|1');
      const [isDir, index] = pin(ops[0], pins), level = num(ops[1]);
      need(level === 0 || level === 1, 'value must be 0 or 1');
      return op('SETP', isDir << 7 | level << 6 | index);
    }
    case 'CRC': {
      need(n === 1, 'CRC takes ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT');
      const what = ops[0].toUpperCase();
      if (has(CRC_WHOLE, what)) return op('CRC', CRC_WHOLE[what]);
      need(has(CRC_BIT, what), `bad CRC operand ${repr(ops[0])}: ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT`);
      return op('CRC', CRC_BIT[what]);
    }
  }
  throw new AsmError(`unknown mnemonic ${mnemonic}`);
}

// text -> {words, cfg, cfg2, pins, labels, lines}; lines[address] is the
// number of the source line, from 1. Throws AsmError, with .line where one
// line is to blame.
export function assemble(text) {
  const pins = Object.create(null), labels = Object.create(null), cfg = {}, cfg2 = {}, items = [];
  let last = null;
  const at = (line, work) => {
    try { return work(); } catch (error) {
      if (!(error instanceof AsmError)) throw error;
      throw Object.assign(new AsmError(`line ${line}: ${error.message}`), {line});
    }
  };
  text.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/).forEach((raw, k) => at(k + 1, () => {
    let line = strip(raw.split(';', 1)[0]);
    if (!line) return;
    const label = LABEL.exec(line);
    if (label) {
      need(!has(labels, label[1]), `duplicate label ${label[1]}`);
      labels[label[1]] = items.length;
      line = strip(label[2]);
      if (!line) return;
    }
    if (line.startsWith('.')) {
      const [what, ...rest] = words(line);
      const reg = rest[0]?.toUpperCase();
      if (what === '.pin' && rest.length === 2) {
        need(!has(pins, rest[0]), `${rest[0]} is already pin ${pins[rest[0]]}`);
        pins[rest[0]] = num(rest[1]);
      } else if (what === '.cfg' && rest.length === 2 && has(CFG_BITS, reg)) {
        const value = num(rest[1]), top = 2 ** CFG_BITS[reg] - 1;
        need(value <= top, `${reg} ${value} is not in 0..${top}`);
        if (reg === 'LAST') {
          need(value > 0, 'LAST 0 is not a last word: in the register 0 stands for 63');
          last = value;
        } else (reg === 'POLYH' ? cfg2 : cfg)[reg] = value;
      } else if (what === '.word' && rest.length === 1) {
        items.push({line: k + 1, raw, mnemonic: '.word', ops: rest, delay: 0});
      } else throw new AsmError(`bad directive ${repr(line)}`);
      return;
    }
    const m = INSTRUCTION.exec(line);
    need(m, `cannot parse ${repr(line)}`);
    need(!/[\[\]]/.test(m[2]), `brackets hold the delay, one number at the end of the line like [3], in ${repr(line)}`);
    const delay = m[3] === undefined ? 0 : num(strip(m[3]));
    need(delay <= 15, `delay ${delay} is not in 0..15`);
    items.push({line: k + 1, raw, mnemonic: m[1].toUpperCase(), ops: m[2] ? m[2].split(',').map(strip) : [], delay});
  }));
  need(items.length <= DEPTH, `program has ${items.length} words, memory holds ${DEPTH}`);
  need(items.length <= LAST_DEFAULT + 1 || last !== null,
    `program has ${items.length} words and no .cfg LAST: without it the word after ${LAST_DEFAULT} is word 0`);
  if (last !== null) cfg.START = last << 8 | (cfg.START ?? 0);
  const code = items.map((item, address) => at(item.line, () => {
    if (item.mnemonic === '.word') {
      const word = num(item.ops[0]);
      need(word < 65536, `word 0x${word.toString(16)} does not fit 16 bits`);
      return word;
    }
    const word = encode(item.mnemonic, item.ops, address, labels, pins);
    if (word >> 12 !== OP.JMPF) return word | item.delay << 8;
    need(!strip(item.raw.split(';', 1)[0]).endsWith(']'), 'JMPF has no delay: its condition is where the delay is');
    return word;
  }));
  return {words: code, cfg, cfg2, pins, labels, lines: items.map(item => item.line)};
}
