#!/usr/bin/env python3
"""Does prove.py notice a fault? Written by Claude (docs/ai-use.md).

    python verification/model/faults.py --jobs 4           every fault, about three hours on four cores
    python verification/model/faults.py --jobs 4 model     one of the lists: model, engine, project, fifo8, usb_line
    python verification/model/faults.py m07 p05_link_into_full

Each fault is one wrong edit to a copy of the model or of the RTL. The parts
of prove.py that look at the edited code run on that copy, the short ones
first, until one of them fails: then the proof as a whole fails
too. A fault whose note says NOT A BREAK changes nothing that the claim is
about, and has to pass; so does one under SAME_HERE. One under STRICTER_HERE
has such a note for the proofs of verification/formal and has to be noticed
here. The RTL's faults are those of verification/formal/mutants_*.py and some
more.
"""
import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import time
from multiprocessing.pool import ThreadPool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

# The model's faults, under the part of prove.py that looks at them: (file of mockingbird/, text, other text, what is
# wrong). They are named m01, m02 and so on in this order, and those of MODEL_USB below go on from there.
MODEL = {
    "instructions": [
        ("model", "cond, target = arg >> 5, (self.pc & ~(isa.PAGE - 1)) | (arg & (isa.PAGE - 1))",
         "cond, target = arg >> 5, arg & (isa.PAGE - 1)", "JMP leaves its page"),
        ("model", "take = self.x != 0\n                if take:\n                    self.x -= 1",
         "take = self.x != 0\n                self.x = (self.x - 1) & M8", "X-- counts down from 0"),
        ("model", "6: pin == 1, 7: pin == 0", "6: pin == 0, 7: pin == 1", "JMP PIN and !PIN swapped"),
        ("model", "& 1 != arg >> 7", "& 1 == arg >> 7", "WAIT waits for the other level"),
        ("model", "data = 0 if arg & 0x80 else", "data = 0 if arg & 0x40 else", "IN NULL decoded from the wrong bit"),
        ("model", "((self.isr >> n) | (data << (8 - n))) & M8", "((self.isr >> n) | data) & M8", "IN to the right puts the bits low"),
        ("model", "((self.isr << n) | data) & M8", "((self.isr << 1) | data) & M8", "IN to the left shifts by one"),
        ("model", "data, self.osr = self.osr & mask, self.osr >> n", "data, self.osr = self.osr & mask, self.osr >> 1",
         "OUT to the right shifts by one"),
        ("model", "(self.osr >> (8 - n)) & mask", "self.osr & mask", "OUT to the left sends the low bits"),
        ("model", "data >> k)", "data >> (n - 1 - k))", "OUT lays the bits on the pins the other way round"),
        ("model", "                self.rx_ovf = True\n", "                pass\n", "a dropped byte does not set RX_OVF"),
        ("model", "                self.rx.append(self.isr)\n            self.isr = 0",
         "                self.rx.append(self.isr)\n                self.isr = 0", "a dropped PUSH keeps ISR"),
        ("model", "                self.osr = self.x\n            else:", "                self.osr = 0\n            else:",
         "PULL NOBLOCK on empty loads 0"),
        ("model", "if arg & 0x80:\n                    return False\n                self.osr",
         "if not arg & 0x80:\n                    return False\n                self.osr", "PULL blocks when it should not"),
        ("model", "src != 5 and mop <= 2", "mop <= 2", "MOV from the reserved source writes 0"),
        ("model", "src != 5 and mop <= 2", "src != 5", "MOV with the reserved operation copies"),
        ("model", '[::-1], 2)\n                if dst', ', 2)\n                if dst', "MOV :: does not reverse"),
        ("model", "self.crc & M8, (self.crc >> 8) & M8)[src]", "(self.crc >> 8) & M8, self.crc & M8)[src]", "CRCL and CRCH swapped"),
        ("model", "self.y = arg & 0x7F", "self.y = arg & 0x3F", "SET Y loses a bit"),
        ("model", "(arg >> 6) & 1)", "(arg >> 5) & 1)", "SETP takes its value from the wrong bit"),
        ("model", "(self.osr & 1 if self.out_right else self.osr >> 7,", "(self.osr >> 7 if self.out_right else self.osr & 1,",
         "CRC OSR takes the bit OUT sends last"),
        ("model", "self.isr >> 7 if self.in_right else", "self.isr >> 7 if self.out_right else", "CRC ISR follows OUT_RIGHT"),
        ("isa", "CRC_LOAD, CRC_ONES, CRC_SWAP = 0x80, 0x01, 0x02", "CRC_LOAD, CRC_ONES, CRC_SWAP = 0x80, 0x04, 0x02",
         "CRC ONES decoded from the wrong bit"),
        ("isa", "return (1 << poly_reg.bit_length()) - 1", "return 0xFFFFFFFF", "CRC ONES sets all 32 bits"),
        ("isa", "return (crc >> 1) ^", "return (crc >> 2) ^", "a CRC step shifts by two"),
        ("isa", "if (crc ^ bit) & 1 else 0", "if crc & 1 else 0", "a CRC step ignores its data bit"),
        ("model", "        # reserved opcodes execute as NOP\n", "        elif op == 14:\n            self.x = 0\n",
         "a reserved opcode clears X"),
        ("model", "b = idx - 8", "b = (idx - 8) ^ 1", "directions land on the neighbour pin"),
        ("model", "elif idx != isa.HOST_MISO:", "else:", "an engine can write output 7"),
        ("model", "if idx >= isa.NPINS:\n            return", "if idx >= isa.NPINS:\n            idx -= 16", "a group past pin 15 wraps to pin 0"),
        ("model", "                self.rx.append(self.isr)\n", "                self.rx.append(self.isr)\n                self.rx_ovf = False\n",
         "a PUSH that fits clears RX_OVF"),
        ("model", "else (self.pc + 1) % isa.DEPTH", "else (self.pc + (1 if self.clkdiv < 1000 else 2)) % isa.DEPTH",
         "a slow engine skips every other word"),
        ("model", "self.x = arg & 0x7F", "self.x = arg & 0x7F if self.index != 2 else 0", "SET X loads 0 in engine 2"),
        # the far jump, the last word and the CRC of 32 bits (2026-12-30)
        ("model", "nxt = 0 if self.pc == self.last else", "nxt = 0 if self.pc == isa.LAST_DEFAULT else", "LAST is always 63"),
        ("model", "nxt = 0 if self.pc == self.last else", "nxt = 0 if self.pc >= self.last else", "PC above LAST goes to word 0"),
        ("model", "nxt = 0 if self.pc == self.last else", "nxt = self.start if self.pc == self.last else",
         "word START follows word LAST"),
        ("model", "            if take:\n                nxt = target", "            if take and self.pc != self.last:\n                nxt = target",
         "a taken jump at word LAST goes to word 0"),
        ("model", "if op in (isa.JMP, isa.JMPF):", "if op == isa.JMP:", "JMPF is a NOP"),
        ("model", "cond, target = isa.jmpf_cond(word), arg", "cond, target = isa.jmpf_cond(word), arg & 0x7F",
         "JMPF reaches only the lower 128 words"),
        ("model", "cond, target = isa.jmpf_cond(word), arg", "cond, target = arg >> 5, arg", "JMPF takes its condition from the target"),
        ("isa", "return (word >> 9) & 7", "return (word >> 8) & 7", "JMPF reads its condition one bit too low"),
        ("isa", "return ((crc << 16) | (crc >> 16)) & 0xFFFFFFFF", "return ((crc << 16) | (crc & 0xFFFF)) & 0xFFFFFFFF",
         "CRC SWAP copies the lower half up"),
        ("model", "if arg & isa.CRC_SWAP:", "if arg & isa.CRC_SWAP and not arg & isa.CRC_ONES:", "bit 0 is not ignored in a CRC SWAP"),
        ("isa", "return (crc >> 1) ^", "return ((crc >> 1) & 0xFFFF7FFF) ^", "a CRC step does not carry bit 16 into bit 15"),
        ("isa", "(poly_reg if (crc ^ bit) & 1 else 0)", "(poly_reg & 0xFFFF if (crc ^ bit) & 1 else 0)",
         "a CRC step applies only the lower half of the polynomial"),
        # WAIT with a limit (2026-12-31)
        ("isa", "WAIT_LIMIT = 0x40", "WAIT_LIMIT = 0x20", "LIMIT decoded from bit 5"),
        ("model", "if not arg & isa.WAIT_LIMIT:", "if arg & isa.WAIT_LIMIT:", "the WAITs without LIMIT get the limit, those with it none"),
        ("model", "self.x -= 1             # and at 0", "pass                    # and at 0", "X does not count while a WAIT with LIMIT stalls"),
        ("model", "self.x -= 1             # and at 0", "self.x -= 2             # and at 0", "X goes down by two on a tick of the stall"),
        ("model", "if self.x:                  # LIMIT", "if self.x > 1:              # LIMIT", "the limit runs out one tick early"),
        ("model", "if self.x:                  # LIMIT", "if True:                    # LIMIT", "the limit never runs out"),
        ("model", "        elif op == isa.WAIT:\n            if (inp",
         "        elif op == isa.WAIT:\n            if arg & isa.WAIT_LIMIT and (inp >> (arg & 15)) & 1 == arg >> 7:\n"
         "                self.x = 0\n            if (inp", "a WAIT with LIMIT whose input came clears X"),
    ],
    "frame": [          # the frame memory (2027-01-01)
        ("model", "and not src.rx_linked() and not self.full()", "and not src.rx_linked()", "RECORD writes to a full memory"),
        ("model", "and not src.rx_linked() and not self.full()", "and not self.full()", "RECORD takes a byte that a link has"),
        ("model", "record = src is not None and bool(src.rx) and", "record = src is not None and", "RECORD takes a byte from an empty RX FIFO"),
        ("model", "                and not dst.tx_linked())", "                )", "FEED pushes a TX FIFO that a link has"),
        ("model", "self.head is not None and len(dst.tx) < isa.FIFO_DEPTH", "self.head is not None and len(dst.tx) < isa.FIFO_DEPTH - 1",
         "FEED leaves the 16th place of the TX FIFO free"),
        ("model", "feed = (dst is not None and self.head is not None and", "feed = (dst is not None and", "FEED gives a byte from an empty head"),
        ("model", "self._read_now = (not record and self.head is None", "self._read_now = (self.head is None",
         "a read starts in the clock in which a byte is recorded"),
        ("model", "and arrived is None and self.rp != self.wp)", "and self.rp != self.wp)", "a second read starts while the first arrives"),
        ("model", "and arrived is None and self.rp != self.wp)", "and arrived is None)", "the empty memory is read"),
        ("model", "self.reading = self.mem[self.rp]", "self.reading = self.mem[self.rp ^ 1]", "a read takes the other byte of its word"),
        ("model", "            self.head = arrived\n", "            self.head = arrived & 0x7F\n", "the head loses bit 7 of its byte"),
        ("model", "arrived, self.reading = self.reading, None", "arrived, self.reading = self.reading, self.reading",
         "a byte that was read arrives in every clock after"),
        ("model", "isa.ROUTE_REPEAT and self.rp == self.end", "isa.ROUTE_REPEAT and self.rp >= self.end",
         "with REPEAT every byte from END on is followed by the byte at BEGIN"),
        ("model", "repeat = self.route & isa.ROUTE_REPEAT and", "repeat =", "the byte at END is followed by the byte at BEGIN without REPEAT"),
        ("model", "self.rp = self.begin if repeat else (self.rp + 1) % isa.MEM_BYTES", "self.rp = self.begin if repeat else self.rp + 1",
         "RP does not wrap"),
        ("model", "self.rp = self.begin if repeat else", "self.rp = self.end if repeat else", "REPEAT goes back to END"),
        ("model", "        byte, self.head = self.head, None\n", "        byte = self.head\n", "a byte that is taken stays in the head"),
        ("model", "self.mem[self.wp] = byte & M8", "self.mem[self.wp ^ 1] = byte & M8", "a byte lands in the other half of its word"),
        ("model", "self.mem[self.wp] = byte & M8", "self.mem[self.wp] = byte & 0x7F", "a byte loses bit 7 on its way into the memory"),
        ("model", "self.wp = (self.wp + 1) % isa.MEM_BYTES", "self.wp = (self.wp + 1) % (isa.MEM_BYTES // 2)", "WP wraps at 4096"),
        ("model", "return (self.wp + 1) % isa.MEM_BYTES == self.rp", "return self.wp + 1 == self.rp",
         "the memory is not full with WP at 8191 and RP at 0"),
        ("isa", "ROUTE_RECORD = 0x004", "ROUTE_RECORD = 0x008", "EN of RECORD decoded from bit 3"),
        ("isa", "ROUTE_FEED = 0x040", "ROUTE_FEED = 0x080", "EN of FEED decoded from bit 7"),
        ("isa", "ROUTE_REPEAT = 0x100", "ROUTE_REPEAT = 0x080", "REPEAT decoded from bit 7"),
        ("model", "e = (self.route >> 4) & 3", "e = (self.route >> 4) & 1", "FEED cannot name engines 2 and 3"),
        ("model", "e = self.route & 3\n", "e = (self.route & 3) ^ 1\n", "RECORD takes the neighbour engine"),
        ("model", "self._write(self._src().rx.popleft())", "self._write(self._src().rx[0])", "a recorded byte stays in its RX FIFO"),
        ("model", "self._dst().tx.append(self._take())", "self._dst().tx.append(self.head)", "a fed byte stays in the memory"),
        ("model", "        if record:\n            self._write(", "        if record and not feed:\n            self._write(",
         "nothing is recorded in a clock in which a byte is fed"),
        ("model", "        if feed:\n            self._dst().tx.append(self._take())\n",
         "        if feed:\n            self._dst().tx.append(self._take())\n            self._dst().stalled = False\n",
         "a fed byte clears STALLED of its engine"),
        ("model", "        if arrived is not None:\n            self.head = arrived\n",
         "        if arrived is not None:\n            self.head = arrived\n            self.begin = 0\n", "a byte that arrives clears BEGIN"),
    ],
    "ticks": [
        ("model", "self.delay -= 1", "self.delay = 0", "a delay takes one tick"),
        ("model", "self.stalled = not done", "self.stalled = self.stalled or not done", "STALLED never clears"),
        ("model", "max(self.clkdiv, 1) - 1", "max(self.clkdiv, 1)", "a tick comes one clock late"),
        ("model", "max(self.clkdiv, 1) - 1", "max(self.clkdiv, 2) - 1", "CLKDIV 0 and 1 run at half speed"),
        ("model", "self.cnt = 0                  # divider held at zero while stopped", "pass", "a stopped divider keeps its count"),
        ("model", "self.delay = isa.delay_of(word)", "self.delay = isa.delay_of(self.mem[self.pc])", "the delay comes from the next word"),
        ("isa", "else (word >> 8) & 0xF", "else (word >> 8) & 0x7", "a delay of 8 or more is cut"),
        ("isa", "return 0 if word >> 12 == JMPF else (word >> 8) & 0xF", "return (word >> 8) & 0xF", "JMPF waits out its condition bits"),
        ("model", "        if self.fallback:\n            return self.ff[self.pc % isa.FALLBACK_WORDS]", "        if False:\n            return 0",
         "engine 0 in fallback executes from the macro"),
        ("model", "return self.ff[self.pc % isa.FALLBACK_WORDS]", "return self.ff[min(self.pc, isa.FALLBACK_WORDS - 1)]",
         "the copy does not repeat above word 31"),
        ("model", "        self.stalled = not done\n", "        self.stalled = not done\n        self.rx_ovf = False\n", "an instruction clears RX_OVF"),
        ("model", "        if self.delay:\n", "        if self.delay and self.index != 3:\n", "engine 3 has no delays"),
        ("model", "        if done:\n", "        if True:\n", "an instruction that stalls starts its delay"),
    ],
    "clear": [
        ("model", "self.pc = self.start", "self.pc = 0", "CLR ignores START"),
        ("model", "self.crc = 0\n", "self.crc = getattr(self, 'crc', 0)\n", "CLR keeps the CRC register"),
        ("model", "        self.rx.clear()\n", "", "CLR keeps the RX FIFO"),
        ("model", "self.rx_ovf = False\n        self.stalled", "self.rx_ovf = getattr(self, 'rx_ovf', False)\n        self.stalled", "CLR keeps RX_OVF"),
        ("model", "self.cnt = 0\n        self.tx.clear()", "self.cnt = getattr(self, 'cnt', 0)\n        self.tx.clear()",
         "CLR does not restart the divider"),
        ("model", "        self.stalled = False\n\n", "        self.stalled = False\n        self.pins.oe = 0\n\n", "CLR lets go of the pins"),
        ("model", "        self.stalled = False\n\n", "        self.stalled = False\n        self.run = False\n\n", "CLR stops the engine"),
    ],
    "commands": [
        ("model", "if self.run:                      # loading needs", "if False:                      # loading needs",
         "PROG writes to a running engine"),
        ("model", "self.ptr = (self.ptr + 1) % isa.DEPTH", "self.ptr = self.ptr + 1", "PTR does not wrap"),
        ("model", "self.run = bool(val & isa.CTRL_RUN)", "self.run = bool(val)", "any bit of CTRL starts the engine"),
        ("isa", "CTRL_CLR_OVF = 4", "CTRL_CLR_OVF = 8", "CLR_OVF decoded from the wrong bit"),
        ("model", "self.start = val & (isa.DEPTH - 1)", "self.start = val & 31", "START cannot reach the second page"),
        ("model", "bool(val & isa.SHIFT_OUT_RIGHT)", "bool(val & isa.SHIFT_IN_RIGHT)", "OUT_RIGHT taken from the wrong bit"),
        ("model", "self.jmppin = val & 15", "self.jmppin = val & 7", "JMPPIN cannot name pins 8 to 15"),
        ("model", "self.link = val & 7", "self.link = val & 3", "a link is never enabled"),
        ("model", "self.poly = val", "self.poly = val & 0x7FFF", "POLY loses its top bit"),
        ("model", "if self.tx_linked() or self.tx_fed() or len(self.tx) >= isa.FIFO_DEPTH:",
         "if self.tx_linked() or self.tx_fed() or len(self.tx) >= isa.FIFO_DEPTH - 1:", "the host cannot push a 16th byte"),
        ("model", "if self.tx_linked() or self.tx_fed() or len(self.tx) >= isa.FIFO_DEPTH:",
         "if self.tx_fed() or len(self.tx) >= isa.FIFO_DEPTH:",
         "NOT A BREAK: push() accepts a byte for a linked FIFO, and by rule 2 no host calls it there"),
        ("model", "self.run = bool(val & isa.CTRL_RUN)\n", "self.run = bool(val & isa.CTRL_RUN)\n            self.stalled = False\n",
         "a CTRL write clears STALLED"),
        ("model", "self.mem[self.ptr] = word & 0xFFFF\n", "self.mem[self.ptr] = word & 0xFFFF\n        self.x = self.pc = 0\n",
         "PROG clears X and PC"),
        ("model", "        self.tx.append(byte & M8)\n", "        self.tx.append(byte & M8)\n        self.peers[0].osr = 0\n",
         "a PUSH clears OSR of engine 0"),
        # LAST, POLYH, the read-back and engine 0's copy (2026-12-30)
        ("isa", "return (start_reg >> 8) & 0xFF or LAST_DEFAULT", "return (start_reg >> 8) & 0xFF", "LAST 0 means word 0"),
        ("isa", "return (start_reg >> 8) & 0xFF or LAST_DEFAULT", "return (start_reg >> 8) & 0x7F or LAST_DEFAULT",
         "LAST cannot name the upper 128 words"),
        ("model", "self.poly = val               # the low half", "self.poly = (self.poly & ~0xFFFF) | val               # the low half",
         "a POLY write keeps POLYH"),
        ("model", "self.poly = ((val & 0xFFFF) << 16) | (self.poly & 0xFFFF)", "self.poly = (val & 0xFFFF) << 16", "a POLYH write clears POLY"),
        ("model", "if reg == isa.CFG2[\"POLYH\"]:", "if reg in (isa.CFG2[\"POLYH\"], 3):", "register 3 of the second bank writes POLYH too"),
        ("model", "self.index == 0 and not self.run:\n            self.fallback", "self.index == 0:\n            self.fallback",
         "FALLBACK changes while engine 0 runs"),
        ("model", "self.fallback = bool(val & 1)", "self.fallback = bool(val)", "any bit of the value sets FALLBACK"),
        ("model", "if self.index == 0 and self.ptr < isa.FALLBACK_WORDS:", "if self.index == 0 and self.ptr < isa.FALLBACK_WORDS and self.fallback:",
         "the copy is written only in fallback"),
        ("model", "            self.ff[self.ptr] = word & 0xFFFF     # both copies", "            self.ff[self.ptr ^ 1] = word & 0xFFFF     # both copies",
         "the copy takes the word at the neighbour address"),
        ("model", "        if self.run:\n            return None\n        word = self.mem[self.ptr]", "        word = self.mem[self.ptr]",
         "a PEEK reads back from a running engine"),
        ("model", "        word = self.mem[self.ptr]\n        self.ptr = (self.ptr + 1) % isa.DEPTH\n        return word",
         "        word = self.mem[self.ptr]\n        return word", "PTR stays after a PEEK"),
        ("model", "        word = self.mem[self.ptr]\n        self.ptr = (self.ptr + 1) % isa.DEPTH\n        return word",
         "        word = self.word_at_pc()\n        self.ptr = (self.ptr + 1) % isa.DEPTH\n        return word", "a PEEK reads the word at PC"),
        ("model", "        if word is not None:\n            self.peeked = word", "        self.peeked = word or 0",
         "a PEEK to a running engine clears the read-back register"),
        ("model", "        word = self.engines[eng].host_peek()", "        word = self.engines[0].host_peek()", "every PEEK reads engine 0"),
        # the frame memory (2027-01-01)
        ("model", "if self.tx_linked() or self.tx_fed() or len(self.tx) >= isa.FIFO_DEPTH:",
         "if self.tx_linked() or len(self.tx) >= isa.FIFO_DEPTH:",
         "NOT A BREAK: push() accepts a byte for a FIFO that FEED names, and by rule 2 no host calls it there"),
        ("model", "if self.rx and not self.rx_linked() and not self.rx_recorded() else None", "if self.rx and not self.rx_linked() else None",
         "NOT A BREAK: pop() gives a byte of a FIFO that RECORD names, and by rule 2 no host calls it there"),
        ("model", "                if self._read_now:          # a write goes first", "                if False:          # a write goes first",
         "a read that began at the edge of a PUT still arrives"),
        ("model", "                    self.reading, self._read_now = None, False\n", "                    self._read_now = False\n",
         "a read that gave way to a PUT still arrives, with the byte as it was before"),
        ("model", "            if accepted:\n                if self._read_now:", "            if True:\n                if self._read_now:",
         "a PUT that the reply refused is written"),
        ("model", "return self._take() if accepted else None", "return self._take()", "a GET that the reply refused takes the byte"),
        ("model", "return self._take() if accepted else None", "return self.head if accepted else None", "a GET leaves its byte in the head"),
        ("model", "            if data & isa.MEM_SET:\n", "            if True:\n", "a WP or RP frame without bit 15 writes the pointer"),
        ("isa", "MEM_SET = 0x8000", "MEM_SET = 0x4000", "a pointer is written by bit 14 of the frame"),
        ("model", "self.head = self.reading = None     # the head is read afresh", "self.reading = None     # the head is read afresh",
         "a pointer write keeps the head"),
        ("model", "self.head = self.reading = None     # the head is read afresh", "self.head = None     # the head is read afresh",
         "a pointer write lets a read that is under way arrive"),
        ("model", "self.wp = data % isa.MEM_BYTES", "self.wp = data % (isa.MEM_BYTES // 2)", "WP cannot be set above 4095"),
        ("model", "                    self.rp = data % isa.MEM_BYTES", "                    self.rp = (data + 1) % isa.MEM_BYTES",
         "an RP frame sets RP one too high"),
        ("model", "self.begin = data % isa.MEM_BYTES", "self.end = data % isa.MEM_BYTES", "a BEGIN frame writes END"),
        ("model", "self.end = data % isa.MEM_BYTES", "self.end = data % 256", "END cannot be set above 255"),
        ("model", "self.route = data & isa.ROUTE_BITS", "self.route = data & 0x77", "REPEAT cannot be set"),
        ("isa", '"WP": 2, "RP": 3', '"WP": 3, "RP": 2', "the WP frame and the RP frame change places"),
        ("isa", '"ROUTE": 6, "PC": 7', '"ROUTE": 7, "PC": 6', "the ROUTE frame and the PC frame change places"),
        ("model", "        elif reg == isa.MEM[\"ROUTE\"]:\n            self.route = data & isa.ROUTE_BITS\n",
         "        elif reg == isa.MEM[\"ROUTE\"]:\n            self.route = data & isa.ROUTE_BITS\n            self.head = None\n",
         "a ROUTE frame empties the head"),
    ],
    "status": [
        ("model", "((not self.tx) and isa.ST_TX_EMPTY)", "((not self.rx) and isa.ST_TX_EMPTY)", "TX_EMPTY shows the RX FIFO"),
        ("model", "(len(self.tx) >= isa.FIFO_DEPTH or self.tx_linked() or self.tx_fed()) and isa.ST_TX_FULL",
         "(len(self.tx) >= isa.FIFO_DEPTH or self.tx_fed()) and isa.ST_TX_FULL", "status does not refuse the host on a linked TX FIFO"),
        ("model", "(bool(self.rx) and not self.rx_linked() and not self.rx_recorded() and isa.ST_RX_VALID)",
         "(bool(self.rx) and not self.rx_recorded() and isa.ST_RX_VALID)", "status does not refuse the host on a linked RX FIFO"),
        ("model", "(self.rx_ovf and isa.ST_RX_OVF))", "(self.rx_ovf and (vars(self).update(rx_ovf=False) or isa.ST_RX_OVF)))",
         "reading the status byte clears RX_OVF"),
        # the frame memory (2027-01-01)
        ("model", "(len(self.tx) >= isa.FIFO_DEPTH or self.tx_linked() or self.tx_fed()) and isa.ST_TX_FULL",
         "(len(self.tx) >= isa.FIFO_DEPTH or self.tx_linked()) and isa.ST_TX_FULL", "status does not refuse the host on a TX FIFO that FEED names"),
        ("model", "(bool(self.rx) and not self.rx_linked() and not self.rx_recorded() and isa.ST_RX_VALID)",
         "(bool(self.rx) and not self.rx_linked() and isa.ST_RX_VALID)", "status does not refuse the host on an RX FIFO that RECORD names"),
        ("model", "return self._src() is engine", "return self._src() is not None", "RECORD closes every RX FIFO to the host"),
        ("model", "return self._dst() is engine", "return self._dst() is engine or self._src() is engine", "RECORD closes the TX FIFO of its engine too"),
        ("model", "(self.head is not None and not self.route & isa.ROUTE_FEED and isa.MS_VALID)", "(self.head is not None and isa.MS_VALID)",
         "VALID shows while FEED is on"),
        ("model", "((self.full() or bool(self.route & isa.ROUTE_RECORD)) and isa.MS_FULL)", "(self.full() and isa.MS_FULL)",
         "FULL does not show while RECORD is on"),
        ("model", "((self.full() or bool(self.route & isa.ROUTE_RECORD)) and isa.MS_FULL)",
         "(bool(self.route & isa.ROUTE_RECORD) and isa.MS_FULL)", "FULL does not show on a full memory"),
        ("isa", "MS_VALID, MS_FULL = 1, 2", "MS_VALID, MS_FULL = 2, 1", "VALID and FULL change places"),
        ("model", "return self.head if self.mstat() & isa.MS_VALID else 0", "return self.head or 0", "the reply shows the head byte while FEED is on"),
        ("model", "both = self.mstat() << 8 | self.head_byte()", "both = self.mstat() << 8 | self.head_byte() | self.route << 10",
         "ROUTE shows in the upper bits of MSTAT"),
        ("model", "e.status() << 8 | e.pc}", "e.status() << 8 | e.start}", "the PC frame shows START"),
        ("model", "        e = self.engines[eng]\n", "        e = self.engines[0]\n", "every PC frame shows engine 0"),
        ("model", "        e = self.engines[eng]\n", "        e = self.engines[eng % 2]\n", "the PC frame of engine 2 shows engine 0"),
        ("model", "isa.MEM[\"WP\"]: self.wp, isa.MEM[\"RP\"]: self.rp,", "isa.MEM[\"WP\"]: self.rp, isa.MEM[\"RP\"]: self.wp,",
         "the WP frame shows RP and the RP frame WP"),
    ],
    "links": [
        ("model", "winner[src] = dst", "winner.setdefault(src, dst)", "the lowest engine wins a shared source"),
        ("model", "if self.engines[s].rx and len(dst.tx) < isa.FIFO_DEPTH]", "if self.engines[s].rx]", "a link pushes a full FIFO"),
        ("model", "if self.engines[s].rx and len(dst.tx) < isa.FIFO_DEPTH]", "if len(dst.tx) < isa.FIFO_DEPTH]",
         "a link pops an empty FIFO"),
        ("model", "if dst.link & isa.LINK_EN and src <", "if src <", "a link that is switched off moves bytes"),
        ("model", "winner[src] = dst\n", "winner[src] = dst\n                dst.stalled = False\n", "a link clears STALLED of its engine"),
    ],
    "clock": [
        ("model", "for e in self.engines:      # ascending order", "for e in reversed(self.engines):      # ascending order",
         "the lower engine wins a pin"),
        ("model", """            moves = self._link_moves()  # decided on the FIFO state before this clock
            plan = self.memory.plan()   # and so is what the frame memory records and feeds
            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
""", """            plan = self.memory.plan()   # and so is what the frame memory records and feeds
            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
            moves = self._link_moves()  # decided on the FIFO state before this clock
""", "links decide after the engines have moved"),
        ("model", "self.s2, self.s1 = self.s1, self.inp", "self.s2, self.s1 = self.inp, self.inp", "one synchronizer stage"),
        ("model", "inp = self.pins.s2", "inp = self.pins.s1", "engines read the first synchronizer stage"),
        ("model", "            self.pins.sync()\n", "            self.pins.sync()\n            self.engines[0].stalled = False\n",
         "engine 0 never shows STALLED"),
        ("model", "            self.pins.sync()\n", "            self.pins.sync()\n            self.engines[3].cnt = 0\n", "the divider of engine 3 never counts"),
        # the frame memory (2027-01-01)
        ("model", """            moves = self._link_moves()  # decided on the FIFO state before this clock
            plan = self.memory.plan()   # and so is what the frame memory records and feeds
            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
""", """            moves = self._link_moves()  # decided on the FIFO state before this clock
            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
            plan = self.memory.plan()   # and so is what the frame memory records and feeds
""", "the frame memory decides after the engines have moved"),
        ("model", "            self.memory.clock(plan)\n", "", "the frame memory does nothing in a clock"),
        ("model", "            self.memory.clock(plan)\n", "            self.memory.clock(self.memory.plan())\n",
         "the frame memory decides again after the links have moved"),
        ("model", "            plan = self.memory.plan()   # and so is", "            plan = self.memory.plan()\n            self.memory.wp = 0   # and so is",
         "every clock puts WP back to 0"),
    ],
    "reset": [
        ("model", "        self.clkdiv = 0\n", "        self.clkdiv = 2\n", "another CLKDIV after reset"),
        ("model", "self.peeked = 0  # the read-back register", "self.peeked = 1  # the read-back register", "the read-back register is 1 after reset"),
        ("model", "self.fallback = False             # engine 0 only", "self.fallback = True             # engine 0 only", "FALLBACK is set after reset"),
        ("model", "self.last = isa.LAST_DEFAULT      # START bits 15:8", "self.last = isa.DEPTH - 1      # START bits 15:8", "LAST is 255 after reset"),
        # the frame memory (2027-01-01)
        ("model", "self.wp = self.rp = self.begin = self.end = self.route = 0", "self.wp = self.rp = self.begin = self.route = 0\n        self.end = 8191",
         "END is 8191 after reset"),
        ("model", "self.wp = self.rp = self.begin = self.end = self.route = 0", "self.wp = self.rp = self.begin = self.end = 0\n        self.route = 4",
         "RECORD of engine 0 is on after reset"),
        ("model", "self.head = None                # the byte at RP", "self.head = 0                # the byte at RP", "the head holds a byte after reset"),
        ("model", "self.reading = None             # the byte of a read", "self.reading = 0             # the byte of a read",
         "a read is under way after reset"),
    ],
    "host": [
        ("model", "LATCH = 4 + 7 * 8 + 3", "LATCH = 4 + 7 * 8 + 2", "Host reads the status one clock early"),
        ("model", "APPLY = 4 + 23 * 8 + 4", "APPLY = 4 + 23 * 8 + 5", "a command of Host comes one clock late"),
        ("model", "FRAME = 4 + 23 * 8 + 4 + 4", "FRAME = 4 + 23 * 8 + 4 + 3", "Host leaves CS high for 3 clocks only"),
        ("model", "else bool(valid)", "else True", "Host pops an empty FIFO"),
        ("model", "self.e.push(self.tx.popleft())", "self.e.push(self.tx.pop())", "Host sends its newest byte first"),
        ("model", "                self.refused += 1\n", "                self.refused += 1\n                self.tx and self.tx.popleft()\n",
         "Host drops a byte that was refused"),
        ("model", "if self._t == self.APPLY:", "if self._t % 1000 == self.APPLY:", "a slow Host gives its command twice"),
        ("model", 'self._op = "pop" if self._last == "push" else "push"', 'self._op = "push"', "Host never pops while it has bytes to send"),
        ("model", "self.e.push(self.tx.popleft())", "self.e.push(self.tx.popleft() if len(self.tx) < 4 else self.tx.pop())",
         "Host sends its newest byte first while four or more wait"),
        ("model", "self.rx.append(self.e.pop())", "self.rx.insert(0, self.e.pop())", "Host puts a popped byte in front of the others"),
        ("model", "self.tx.extend(data)", "self.tx.extendleft(data)", "send() puts its bytes in front of those that wait"),
    ],
    "chips": [
        ("model", "src = dst.link & 3", "src = dst.link & (len(self.engines) - 1)", "in a smaller Chip a link to a missing engine finds another one"),
        ("model", "src < len(self.engines)", "src <= len(self.engines)", "a link to a missing engine stops a smaller Chip"),
        ("model", "        for _ in range(n):\n            inp = self.pins.s2\n", "        inp = self.pins.s2\n        for _ in range(n):\n",
         "clock(n) samples the inputs once"),
        ("model", "for i, e in enumerate(self.engines):", "for i, e in enumerate(reversed(self.engines)):", "the engines are numbered from the end"),
        # the frame memory (2027-01-01)
        ("model", "e = self.route & 3\n        return self.engines[e] if self.route & isa.ROUTE_RECORD and e < len(self.engines) else None",
         "e = (self.route & 3) % len(self.engines)\n        return self.engines[e] if self.route & isa.ROUTE_RECORD else None",
         "in a smaller Chip RECORD from a missing engine finds another one"),
        ("model", "if self.route & isa.ROUTE_FEED and e < len(self.engines) else None", "if self.route & isa.ROUTE_FEED and e <= len(self.engines) else None",
         "FEED to the first missing engine stops a smaller Chip"),
        ("model", "self.memory = Memory(self.engines)", "self.memory = Memory(self.engines[:1])", "the frame memory knows engine 0 alone"),
    ],
}
# The line unit, RECV, SEND and CRCB (2027-01-01), in a list of their own after the others, so that the faults above
# keep their names. Under `line` is Line.clock(), one fault for a sentence of docs/isa-v1.md, "Line unit".
MODEL_USB = {
    "line": [
        # the bit clock
        ("model", "fell = (self.dp_was and not dp) or (self.dn_was and not dn)", "fell = self.dp_was and not dp",
         "D- falling does not set the bit clock"),
        ("model", "fell = (self.dp_was and not dp) or (self.dn_was and not dn)", "fell = (not self.dp_was and dp) or (self.dn_was and not dn)",
         "D+ rising sets the bit clock, D+ falling does not"),
        ("model", "p0 = 0 if fell and not sending else self.phase", "p0 = 0 if fell else self.phase",
         "a line that falls sets the bit clock while the unit sends"),
        ("model", "level = self.level if dp and dn else dp ", "level = dp ", "the level follows D+ while both lines are high"),
        ("model", "level = self.level if dp and dn else dp ", "level = self.level if dp or dn else dp ",
         "the level stays while either line is high"),
        ("model", "end = total >= mod ", "end = total > mod ", "a bit ends one step late when the sum meets MOD"),
        ("model", "look = mod >> 1 <= p0 < (mod >> 1) + inc", "look = mod >> 1 <= p0 <= (mod >> 1) + inc",
         "the middle of a bit is one step too long"),
        ("model", "look = mod >> 1 <= p0 < (mod >> 1) + inc", "look = mod >> 1 <= self.phase < (mod >> 1) + inc",
         "the look goes by the phase as it was before a line fell"),
        ("model", "look = mod >> 1 <= p0 < (mod >> 1) + inc", "look = (mod + 1) >> 1 <= p0 < ((mod + 1) >> 1) + inc",
         "half of MOD is rounded up"),
        ("model", "self.phase = 0 if start else (total - mod) & M8 if end else total", "self.phase = (total - mod) & M8 if end else total",
         "the start of a packet does not set the phase"),
        ("model", "self.phase = 0 if start else (total - mod) & M8 if end else total", "self.phase = 0 if start or end else total",
         "the end of a bit loses what the sum had above MOD"),
        ("model", "self.phase = 0 if start else (total - mod) & M8 if end else total", "self.phase = 0 if start else (total - mod) & M8 if end else total & M8",
         "NOT A BREAK: the sum below MOD has eight bits anyway"),
        ("model", "self.dp_was, self.dn_was, self.level = dp, dn, level", "self.dp_was, self.dn_was, self.level = dp, dp, level",
         "D- of the clock before is D+"),
        # what the engine did
        ("model", "        if take:\n            self.waits = False\n", "        if take:\n            pass\n", "a RECV leaves its byte waiting"),
        ("model", "        if clear:\n            self.ended = False\n", "        if clear:\n            pass\n", "a RECV leaves ENDED set"),
        ("model", "        if clear:\n            self.ended = False\n", "        if clear or take:\n            self.ended = False\n",
         "a RECV that takes a byte clears ENDED"),
        ("model", "self.hold, self.held = load, True", "self.hold, self.held = load, False", "a SEND does not set HELD"),
        ("model", "self.hold, self.held = load, True", "self.hold, self.held = load >> 1, True", "HOLD takes the byte shifted"),
        # the receiver
        ("model", "        if sending or held:\n            self.packet, self.zeros = False, 0", "        if sending:\n            self.packet, self.zeros = False, 0",
         "the receiver looks while a byte is held"),
        ("model", "        if sending or held:\n            self.packet, self.zeros = False, 0", "        if held:\n            self.packet, self.zeros = False, 0",
         "the receiver looks while the unit sends"),
        ("model", "        if sending or held:\n            self.packet, self.zeros = False, 0", "        if sending or held:\n            self.packet = False",
         "the zeros counted stay while the unit sends"),
        ("model", "        if sending or held:\n            self.packet, self.zeros = False, 0", "        if sending or held:\n            self.zeros = 0",
         "a packet that comes in goes on after the unit has sent"),
        ("model", "bit = int(level == self.seen)", "bit = int(level != self.seen)", "a change of level is a 1"),
        ("model", "se0 = not dp and not dn", "se0 = not dp", "D+ low alone counts as both lines low"),
        ("model", "            self.seen = level\n", "            self.seen = dp\n", "the look remembers D+, not the level"),
        ("model", "            self.seen = level\n", "", "the look does not remember the level"),
        ("model", "                if se0:\n                    self.zeros = 0\n", "                if False:\n                    self.zeros = 0\n",
         "both lines low count as a 0 or a 1 of SYNC"),
        ("model", "self.zeros = min(self.zeros + 1, 3)", "self.zeros = (self.zeros + 1) & 3", "a fourth 0 bit starts the count of SYNC again"),
        ("model", "if self.zeros == 3: ", "if self.zeros >= 2: ", "two 0 bits are enough for SYNC"),
        ("model", "self.packet, self.ones, self.nbits = True, 1, 0", "self.packet, self.ones, self.nbits = True, 0, 0",
         "the 1 that ends SYNC does not count as a 1"),
        ("model", "self.packet, self.ones, self.nbits = True, 1, 0", "self.packet, self.ones = True, 1",
         "a packet goes on with the bits counted in the one before"),
        ("model", "                        ev.append(\"sync\")\n                    self.zeros = 0\n", "                        ev.append(\"sync\")\n",
         "a 1 bit keeps the zeros counted"),
        ("model", "            elif se0:\n                self.packet, self.ended = False, True", "            elif se0:\n                self.packet = False",
         "both lines low end a packet without ENDED"),
        ("model", "            elif se0:\n                self.packet, self.ended = False, True", "            elif se0:\n                self.ended = True",
         "a packet goes on after both lines were low"),
        ("model", "elif self.ones == 6:", "elif self.ones == 5:", "the bit after five 1s is dropped"),
        ("model", "                self.ones = 0\n                ev.append(\"stuffed\")", "                ev.append(\"stuffed\")",
         "the count of 1s stays at six after a stuffed bit"),
        ("model", "if bit:                                 # a seventh 1", "if False:                               # a seventh 1",
         "a seventh 1 does not end the packet"),
        ("model", "                    self.packet, self.ended = False, True\n                    ev[-1] = \"error\"",
         "                    self.packet = False\n                    ev[-1] = \"error\"", "a seventh 1 ends the packet without ENDED"),
        ("model", "self.shift = (self.shift >> 1) | (bit << 7)", "self.shift = ((self.shift << 1) | bit) & M8", "a byte arrives with its last bit lowest"),
        ("model", "self.ones = self.ones + 1 if bit else 0", "self.ones = self.ones + 1 if bit else self.ones", "a 0 bit does not clear the count of 1s"),
        ("model", "self.nbits = (self.nbits + 1) & 7", "self.nbits = (self.nbits + 1) % 7", "a byte has seven bits"),
        ("model", "                    self.byte, self.waits = self.shift, True", "                    if not self.waits:\n                        self.byte = self.shift\n                    self.waits = True",
         "a byte that waits is not replaced by the next"),
        ("model", "                    self.byte, self.waits = self.shift, True", "                    self.byte, self.waits = self.shift, not take",
         "a byte that arrives at the edge of a RECV does not wait"),
        # the sender
        ("model", "j = (0, 1) if self.cfg & isa.LINE_LOW else (1, 0)", "j = (1, 0) if self.cfg & isa.LINE_LOW else (0, 1)",
         "J is D- high at full speed and D+ high at low speed"),
        ("model", "start = held and not sending", "start = held", "a held byte sets the phase while the unit sends"),
        ("model", "self.state, (self.dp, self.dn) = self.FIRST, j", "self.state, (self.dp, self.dn) = self.FIRST, j[::-1]", "a packet starts from K"),
        ("model", "self.out, self.left, self.sent_ones, self.held = self.hold, 8, 0, False", "self.out, self.left, self.sent_ones, self.held = self.hold, 8, 0, True",
         "the start leaves HELD set"),
        ("model", "self.out, self.left, self.sent_ones, self.held = self.hold, 8, 0, False", "self.out, self.left, self.sent_ones, self.held = self.hold, 7, 0, False",
         "the first byte of a packet has seven bits"),
        ("model", "self.out, self.left, self.sent_ones, self.held = self.hold, 8, 0, False", "self.out, self.left, self.held = self.hold, 8, False",
         "a packet starts with the 1s counted in the one before"),
        ("model", "        elif not end:\n            pass\n", "        elif False:\n            pass\n", "the sender moves at every clock"),
        ("model", "if self.sent_ones == 6: ", "if self.sent_ones == 5: ", "a 0 is stuffed after five 1s"),
        ("model", "                self.dp, self.dn, self.sent_ones = self.dp ^ 1, self.dn ^ 1, 0\n                ev.append(\"stuff\")",
         "                self.sent_ones = 0\n                ev.append(\"stuff\")", "the stuffed bit goes out as a 1"),
        ("model", "elif self.left == 0 and not held: ", "elif self.left == 0: ", "a held byte does not follow: the packet ends"),
        ("model", "elif self.left == 0 and not held: ", "elif self.left == 0 and not held and not self.sent_ones: ",
         "a packet does not end while 1s are counted"),
        ("model", "self.state, self.dp, self.dn = self.SE0, 0, 0", "self.state, self.dp, self.dn = self.SE0, 0, 1", "the end of a packet has D- high"),
        ("model", "self.out, self.left, self.held = self.hold, 8, False", "self.out, self.left, self.held = self.hold, 8, True",
         "the byte that follows stays held"),
        ("model", "self.out, self.left, self.held = self.hold, 8, False", "self.left, self.held = 8, False",
         "the byte that follows is the rest of the one before"),
        ("model", "bit, self.out, self.left = self.out & 1, self.out >> 1, self.left - 1", "bit, self.out, self.left = self.out >> 7, (self.out << 1) & M8, self.left - 1",
         "a byte goes out highest bit first"),
        ("model", "                if bit:\n                    self.sent_ones += 1\n", "                if not bit:\n                    self.sent_ones += 1\n",
         "a 1 goes out as a change of level"),
        ("model", "                    self.dp, self.dn, self.sent_ones = self.dp ^ 1, self.dn ^ 1, 0", "                    self.dp, self.dn = self.dp ^ 1, self.dn ^ 1",
         "a 0 bit does not clear the sender's count of 1s"),
        ("model", "                    self.dp, self.dn, self.sent_ones = self.dp ^ 1, self.dn ^ 1, 0", "                    self.dp, self.sent_ones = self.dp ^ 1, 0",
         "a 0 bit changes D+ alone"),
        ("model", "            self.state = self.SE0B\n", "            self.state, (self.dp, self.dn) = self.LAST, j\n", "both lines are low for one bit"),
        ("model", "self.state, (self.dp, self.dn) = self.LAST, j", "self.state = self.LAST", "no J after the end of a packet"),
        ("model", "self.state, (self.dp, self.dn) = self.LAST, j", "self.state, (self.dp, self.dn) = self.IDLE, j", "the pads go back without the bit of J"),
        ("model", "            self.state = self.IDLE\n            ev.append(\"idle\")", "            self.state = self.FIRST\n            ev.append(\"idle\")",
         "the unit keeps the pads after a packet"),
        # ON = 0
        ("model", "        if not self.cfg & isa.LINE_ON:\n", "        if not self.cfg & isa.LINE_ON and not self.sending():\n",
         "ON = 0 waits for the end of a packet that is going out"),
        ("model", "        if not self.cfg & isa.LINE_ON:\n", "        if not self.cfg & isa.LINE_LOW:\n", "LOW = 0 holds the unit in reset"),
        ("model", "            self.reset()\n            self.events = (\"off\",) if lost else ()\n", "            self.waits = self.ended = self.packet = False\n            self.state = self.IDLE\n            self.events = (\"off\",) if lost else ()\n",
         "ON = 0 keeps the phase and the counts"),
        ("model", "self.phase = 0                  # the bit clock", "self.phase = 1                  # the bit clock", "ON = 0 leaves the phase at 1"),
        ("model", "self.dp_was = self.dn_was = 0   # D+ and D- at the clock before", "self.dp_was = self.dn_was = 1   # D+ and D- at the clock before",
         "ON = 0 leaves both lines as seen high"),
        ("model", "self.hold, self.held = 0, False                         # what SEND writes", "self.hold, self.held = 0, self.cfg & isa.LINE_ON == 0                         # what SEND writes",
         "ON = 0 leaves HELD set"),
        ("isa", "LINE_DP, LINE_DN = 8, 9", "LINE_DP, LINE_DN = 9, 8", "D+ is pin 9 and D- pin 8"),
        ("isa", "LINE_ON = 1 ", "LINE_ON = 2 ", "ON is bit 1 of LINECFG"),
    ],
    "instructions": [
        ("model", "        if self.waits:\n            self._take = True\n            return self.byte\n", "        if self.waits and not self.ended:\n            self._take = True\n            return self.byte\n",
         "RECV goes to its label while a byte still waits"),
        ("model", "            self._take = True\n            return self.byte\n", "            return self.byte\n", "RECV does not take the byte it reads"),
        ("model", "            self._clear = True\n            return True\n", "            return True\n", "RECV does not take the end it reads"),
        ("model", "            self._take = True\n            return self.byte\n", "            self._take = self._clear = True\n            return self.byte\n",
         "a RECV that takes a byte takes the end too"),
        ("model", "        if self.held:\n            return False\n", "        if False:\n            return False\n", "SEND does not wait for the holding byte"),
        ("model", "self._load = byte & M8", "self._load = byte & 0x7F", "SEND loses bit 7 of its byte"),
        ("model", "got = self.line.recv() if self.line is not None else None", "got = self.line.recv() if self.line is not None else 0",
         "RECV in an engine without a unit reads a byte 0"),
        ("model", "            if got is None:                 # no byte waits and no packet has ended\n                return False\n",
         "            if got is None:                 # no byte waits and no packet has ended\n                got = 0\n", "RECV does not stall: it reads 0"),
        ("model", "            if got is True:                 # the packet has ended: to the label\n                nxt = arg\n",
         "            if got is True:                 # the packet has ended: to the label\n                nxt = arg & 0x7F\n", "the label of RECV reaches only the lower 128 words"),
        ("model", "            if got is True:                 # the packet has ended: to the label\n                nxt = arg\n",
         "            if got is True:                 # the packet has ended: to the label\n                nxt = arg\n                self.isr = 0\n", "a RECV that goes to its label clears ISR"),
        ("model", "            else:\n                self.isr = got\n", "            else:\n                self.osr = got\n", "RECV puts its byte in OSR"),
        ("model", "            else:\n                self.isr = got\n", "            else:\n                self.isr = got\n                nxt = arg\n",
         "a RECV that reads a byte goes to its label"),
        ("model", "if self.line is not None and not self.line.send(self.osr):", "if self.line is not None and not self.line.send(self.isr):", "SEND sends ISR"),
        ("model", "if self.line is not None and not self.line.send(self.osr):", "if self.line is None or not self.line.send(self.osr):",
         "SEND stalls in an engine without a unit"),
        ("model", "                return False                # the holding byte is still taken\n", "                return False                # the holding byte is still taken\n            self.osr = 0\n",
         "SEND clears OSR"),
        ("model", "byte, right = (self.isr, self.in_right) if arg & 1 else (self.osr, self.out_right)", "byte, right = (self.osr, self.out_right) if arg & 1 else (self.isr, self.in_right)",
         "CRCB OSR takes in ISR and CRCB ISR takes in OSR"),
        ("model", "byte, right = (self.isr, self.in_right) if arg & 1 else (self.osr, self.out_right)", "byte, right = (self.isr, self.out_right) if arg & 1 else (self.osr, self.out_right)",
         "CRCB ISR goes in the order of OUT_RIGHT"),
        ("model", "byte, right = (self.isr, self.in_right) if arg & 1 else (self.osr, self.out_right)", "byte, right = (self.isr, self.in_right) if arg & 2 else (self.osr, self.out_right)",
         "CRCB takes its source from bit 1"),
        ("model", "k = self.step if right else 7 - self.step ", "k = self.step ", "CRCB always starts with bit 0"),
        ("model", "k = self.step if right else 7 - self.step ", "k = 7 - self.step if right else self.step ", "CRCB takes the bits in the other order"),
        ("model", "            if self.step != 7:\n", "            if self.step != 6:\n", "CRCB takes in seven bits"),
        ("model", "            if self.step != 7:\n", "            if self.step < 7 and self.delay == 0 and False:\n", "CRCB takes in one bit"),
        ("model", "                self.step += 1\n                return None\n", "                self.step += 1\n                return False\n",
         "a CRCB with bits left stalls"),
        ("model", "                self.step += 1\n                return None\n", "                self.step += 2\n                return None\n",
         "CRCB takes in every second bit"),
        ("model", "self.crc = isa.crc_step(self.crc, self.poly, (byte >> k) & 1)", "self.crc = isa.crc_step(self.crc, self.poly, (byte >> k) & 1) if k else self.crc",
         "CRCB leaves out bit 0 of its byte"),
        ("isa", "JMPF, RECV, SEND, CRCB = range(14)", "JMPF, SEND, RECV, CRCB = range(14)", "RECV and SEND change opcodes"),
    ],
    "ticks": [
        ("model", "            self.stalled = False\n            return\n        self.stalled = not done", "            self.stalled = True\n            return\n        self.stalled = not done",
         "a CRCB with bits left shows STALLED"),
        ("model", "            self.stalled = False\n            return\n        self.stalled = not done", "            return\n        self.stalled = not done",
         "a CRCB with bits left keeps STALLED of the instruction before"),
        ("model", "            self.step = 0                 # whatever completed", "            pass                          # whatever completed",
         "the bit number stays after an instruction completes"),
        ("model", "        if done is None:                  # a CRCB that has bits left: no stall, and nothing else moves\n            self.stalled = False\n",
         "        if done is None:                  # a CRCB that has bits left: no stall, and nothing else moves\n            self.stalled = False\n            self.delay = isa.delay_of(word)\n",
         "a CRCB waits out its delay after every bit"),
    ],
    "clear": [
        ("model", "        self.delay = 0\n        self.step = 0  ", "        self.delay = 0\n        self.step = getattr(self, 'step', 0)  ",
         "CLR keeps the bit number of a CRCB under way"),
    ],
    "commands": [
        ("model", "self.line.div = val & 0xFFFF", "self.line.div = val & 0xFF", "LINEDIV loses INC"),
        ("model", "self.line.cfg = val & isa.LINE_BITS", "self.line.cfg = val & isa.LINE_ON", "LOW cannot be set"),
        ("model", "self.line.cfg = val & isa.LINE_BITS", "self.line.cfg = val & 7", "LINECFG has a third bit"),
        ("isa", "CFG2 = {\"POLYH\": 0, \"LINEDIV\": 1, \"LINECFG\": 2}", "CFG2 = {\"POLYH\": 0, \"LINEDIV\": 2, \"LINECFG\": 1}",
         "LINEDIV and LINECFG change places"),
        ("model", "self.line.div = val & 0xFFFF", "self.line.div = val & 0xFFFF\n            self.line.cfg = 0", "a LINEDIV write clears LINECFG"),
        ("model", "        elif reg == isa.CFG2[\"LINECFG\"] and self.line is not None:\n", "        elif reg == isa.CFG2[\"LINECFG\"] and self.line is not None and not self.run:\n",
         "LINECFG changes only while engine 0 is stopped"),
        ("model", "self.line.cfg = val & isa.LINE_BITS", "self.line.cfg = val & isa.LINE_BITS\n            self.line.phase = 0",
         "a LINECFG write sets the phase at its own edge"),
    ],
    "wiring": [
        ("model", "            return self.oe_r | 1 << (isa.LINE_DP - 8) | 1 << (isa.LINE_DN - 8)", "            return self.oe_r | 1 << (isa.LINE_DP - 8)",
         "the unit enables pad 8 alone while it sends"),
        ("model", "                    | self.line.dp << isa.LINE_DP | self.line.dn << isa.LINE_DN)", "                    | self.line.dp << isa.LINE_DP | self.line.dp << isa.LINE_DN)",
         "pad 9 shows the unit's D+"),
        ("model", "            return (self.out_r & ~(1 << isa.LINE_DP | 1 << isa.LINE_DN)", "            return (self.out_r & ~(1 << isa.LINE_DP)",
         "a 1 that an engine wrote to pin 9 shows while the unit sends"),
        ("model", "        if self.line is not None and self.line.sending():\n            return self.oe_r |", "        if self.line is not None and self.line.held:\n            return self.oe_r |",
         "the pads are the unit's while a byte is held"),
    ],
    "clock": [
        ("model", "            self.line.clock(inp)        # after engine 0", "            self.line.clock(self.pins.s1)        # after engine 0",
         "the unit reads the first synchronizer stage"),
        ("model", "            self.memory.clock(plan)\n            self.line.clock(inp)        # after engine 0: its RECV and SEND saw the unit as it was\n",
         "            self.memory.clock(plan)\n", "the unit does nothing in a clock"),
        ("model", """            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
            for src, dst in moves:
                dst.tx.append(src.rx.popleft())
            self.memory.clock(plan)
            self.line.clock(inp)        # after engine 0: its RECV and SEND saw the unit as it was
""", """            self.line.clock(inp)        # after engine 0: its RECV and SEND saw the unit as it was
            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
            for src, dst in moves:
                dst.tx.append(src.rx.popleft())
            self.memory.clock(plan)
""", "the unit has its part of the clock before engine 0"),
        ("model", "            self.trace.append((self.pins.out, self.pins.oe))", "            self.trace.append((self.pins.out_r, self.pins.oe))",
         "the trace shows the engines' levels on pins 8 and 9 while the unit sends"),
        ("model", "            self.line.clock(inp)        # after engine 0", "            self.line.clock(inp)\n            self.engines[0].stalled = self.engines[0].stalled and not self.line.waits        # after engine 0",
         "a byte that waits clears STALLED of engine 0"),
    ],
    "reset": [
        ("model", "self.div = 0                    # LINEDIV", "self.div = 0x0130               # LINEDIV", "LINEDIV is not 0 after reset"),
        ("model", "self.cfg = 0                    # LINECFG", "self.cfg = 1                    # LINECFG", "ON is 1 after reset"),
        ("model", "self.byte, self.waits, self.ended = 0, False, False     # what RECV reads", "self.byte, self.waits, self.ended = 0, False, True     # what RECV reads",
         "ENDED is 1 after reset"),
        ("model", "self.state, self.out, self.left, self.sent_ones = self.IDLE, 0, 0, 0", "self.state, self.out, self.left, self.sent_ones = self.LAST, 0, 0, 0",
         "the unit has the pads after reset"),
        ("model", "        self.delay = 0\n        self.step = 0  ", "        self.delay = 0\n        self.step = 1  ", "a CRCB after reset begins with its second bit"),
    ],
    "chips": [
        ("model", "self.line = self.pins.line = self.engines[0].line = Line()", "self.line = self.pins.line = self.engines[-1].line = Line()",
         "the last engine of a Chip has the unit"),
        ("model", "self.line = self.pins.line = self.engines[0].line = Line()", "self.line = self.pins.line = Line()\n        for e in self.engines:\n            e.line = self.line",
         "every engine of a Chip has the unit"),
    ],
}
# The parts that look at each file of the RTL. host_port.v is not in the lists: the proof host.sby of verification/formal
# and its own broken designs are for that file.
RTL = {"engine": ("reset", "clear", "ticks", "instructions"), "fifo8": ("fifo",), "usb_line": ("reset", "always", "line"),
       "project": ("wiring", "reset", "always", "clear", "ticks", "status", "commands", "links", "clock", "frame", "apart")}
# project.v's long parts, which take twenty minutes of one core between them. Each call of prove.py runs its parts in
# prove.py's order, so a fault would wait for all of them; here they come after the parts of seconds, in calls of their
# own, the shorter first.
LATER_ORDER = (("commands", "links"), ("frame",), ("status",), ("clock",))
LATER = {x for some in LATER_ORDER for x in some}
assert LATER <= set(RTL["project"])


MORE = {
    "chip": {
        "p24_fallback_reads_macro": ("project", "fallback ? ff_mem[pc[4:0]] : sram_dout[16*e +: 16];",
                                     "(fallback && pc[4:0] != 5'd7) ? ff_mem[pc[4:0]] : sram_dout[16*e +: 16];",
                                     "in fallback engine 0 still takes word 7 of each page from its macro"),
        "p25_copy_six_bits": ("project", "fallback ? ff_mem[pc[4:0]]", "fallback ? ff_mem[pc[4:0] & {5{pc[7:5] == 3'd0}}]",
                              "in fallback every word above 31 is the copy's word 0"),
        "p26_copy_missed": ("project", "if (load && (ptr[e] < 8'd32)) begin", "if (load && (ptr[e] < 8'd31)) begin",
                            "the copy misses word 31"),
        "p27_last_zero": ("project", "(start[e][15:8] == 8'd0) ? 8'd63 : start[e][15:8];", "start[e][15:8];",
                          "LAST 0 means word 0, not word 63"),
        "p28_polyh_kept": ("project", "                            polyh[eidx]  <= 16'd0;\n", "", "a POLY write keeps POLYH"),
        "p29_polyh_low": ("project", ".poly({polyh[e], poly[e]})", ".poly({poly[e], polyh[e]})", "POLYH and POLY change places"),
        "p30_cfg2_any_reg": ("project", "3'd6: if (reg_addr == 3'd0) begin // CFG2", "3'd6: if (reg_addr[1:0] == 2'd0) begin // CFG2",
                             "register 4 of the second bank writes POLYH too"),
        "p22_push_looks_at_reg": ("project", "cmd == 3'd3 && accept_push", "cmd == 3'd3 && reg_addr == 3'd0 && accept_push",
                                  "PUSH works only with 0 in the bits that name a config register"),
        "p23_prog_looks_at_reg": ("project", "sel && cmd == 3'd1 && !run[e]", "sel && cmd == 3'd1 && reg_addr == 3'd0 && !run[e]",
                                  "PROG works only with 0 in the bits that name a config register"),
    },
    "fifo": {
        "f18_reset_from_17": ("fifo8", "if (!rst_n || flush)", "if ((!rst_n || flush) && (wp - rp) <= 5'd16)",
                              "a reset does nothing when the pointers wake up more than 16 apart"),
    },
}


# Faults of the RTL's lists that the chip proof of verification/formal catches and that this proof has to pass: the
# chip's registers and pins and the model's fields do the same with them.
SAME_HERE = {
    "r05_read_at_pointer_write": "the macro reads at the edge of a pointer write and the read is dropped at that same "
                                 "edge, as every read under way is: nothing but the macro's REN differs, which the "
                                 "chip proof holds to the spec (F4_read) and the model does not have",
}


# And the other way round: faults that the proofs of verification/formal have to pass, because no pin can show them, and
# that this proof notices, because it compares wire with wire and register with field.
STRICTER_HERE = {
    **{n: "the part `reset` and the job of `line` for ON = 0 want every register of the unit to be that of a new Line"
       for n in ("n01_ones_sent_reset", "n02_bits_reset", "n03_byte_reset", "n04_hold_reset", "n05_sent_byte_reset",
                 "n06_levels_reset")},
}       # n07 passes here too: the sender's place in the end of a packet is no field of an idle Line (sender_state()).
        # And z16: engines 1 to 3 have 0 at WAITS, so their take is 0 in this chip, and the unit's is engine 0's.


def rtl_list(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "verification" / "formal" / f"mutants_{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.MUTANTS | MORE.get(name, {})


def lists():
    """{list: {name: (folder, file, text, other text, what is wrong, parts)}}"""
    model = [(part, *m) for some in (MODEL, MODEL_USB) for part, ms in some.items() for m in ms]
    out = {"model": {f"m{i:02d}": ("mockingbird", f"{f}.py", a, b, note, (part,))
                     for i, (part, f, a, b, note) in enumerate(model, 1)}}
    for name, key in (("engine", "engine"), ("chip", "project"), ("fifo", "fifo8"), ("line", "usb_line")):
        out[key] = {k: ("src", f"{f}.v", a, b, note, RTL[f]) for k, (f, a, b, note) in rtl_list(name).items() if f in RTL}
    return out


def run(job):
    """-> (name, verdict, the part that fails and where, what is wrong, seconds)"""
    key, (folder, file, old, new, note, parts) = job
    t = time.time()
    with tempfile.TemporaryDirectory(prefix="fault-") as tmp:
        copy = Path(tmp) / folder
        shutil.copytree(REPO / folder, copy, ignore=shutil.ignore_patterns("__pycache__"))
        text = (copy / file).read_text()
        if old not in text:
            return key, "ERROR", f"the text to edit is not in {folder}/{file}", note, 0
        (copy / file).write_text(text.replace(old, new, 1))
        where = ["--src", str(copy)] if folder == "src" else ["--model", tmp]
        if "instructions" in parts:
            rounds = [(parts, ["--quick"]), (parts, [])]
        elif folder == "src" and "frame" in parts:      # project.v: the parts of seconds, then the long ones one call after the other
            rounds = [([x for x in parts if x not in LATER], [])] + [(list(some), []) for some in LATER_ORDER]
        else:
            rounds = [(parts, [])]
        for some, quick in rounds:
            p = subprocess.run([sys.executable, "-B", str(HERE / "prove.py"), "--stop", "--jobs", "1", *where, *quick,
                                *(a for part in some for a in ("--only", part))], capture_output=True, text=True)
            if p.returncode:
                break
    failed = re.findall(r"^FAILS +(\w+) .*\n +(.*)", p.stdout, re.M)
    if p.returncode == 1 and failed:
        verdict, said = "noticed", f"{failed[0][0]}: {failed[0][1].split(': for example')[0][:100]}"
    elif p.returncode == 1 and "than this proof knows" in p.stderr:     # a register is gone: prove.py refuses to start
        verdict, said = "noticed", p.stderr.strip()[-100:]
    elif p.returncode == 0:
        verdict, said = "passes", ""
    else:
        verdict, said = "ERROR", (p.stdout + p.stderr).strip()[-200:]
    return key, verdict, said, note, round(time.time() - t)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*", help="faults or lists: model, engine, project, fifo8, usb_line")
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    groups = lists()
    every = {k: v for g in groups.values() for k, v in g.items()}
    names = [k for n in a.names for k in (groups[n] if n in groups else [n])] or list(every)
    unknown = [n for n in names if n not in every]
    if unknown:
        sys.exit(f"no such fault: {', '.join(unknown)}")
    wrong, count = 0, 0
    with ThreadPool(a.jobs) as pool:
        for key, verdict, where, note, secs in pool.imap_unordered(run, [(n, every[n]) for n in names]):
            harmless = (note.startswith("NOT A") or note.endswith("NOT A REAL BREAK") or key in SAME_HERE) and key not in STRICTER_HERE
            ok = verdict == ("passes" if harmless else "noticed")
            wrong, count = wrong + (not ok), count + 1
            print(f"{'' if ok else 'WRONG '}{key:26s} {verdict:8s} {secs:4d} s  {where}  | {note}", flush=True)
    print(f"{count} faults, {f'{wrong} NOT as expected' if wrong else 'all as expected'}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
