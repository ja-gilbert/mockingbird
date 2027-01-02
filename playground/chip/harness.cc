// The chip for the browser: src/*.v compiled by Verilator, a clock, and the
// other end of the SPI host port. Written by Claude; see docs/ai-use.md.
//
// The page does not reach into the chip. Programs, settings and bytes go in
// as 24-bit frames on HOST_CS, HOST_SCK and HOST_MOSI, as fast as
// docs/isa-v0.md allows, one frame every 196 clocks, and answers come back on
// HOST_MISO. Read from the inside are only the picture of the engines (word,
// registers, stalled) and whether they all stand still, and only `dead` of
// chip/sram.v is set from there.
#include "Vchip.h"
#include "Vchip___024root.h"
#include "verilated.h"
#include <cstdint>

#define EXPORT extern "C" __attribute__((used, visibility("default")))
#define IMPORT(name) extern "C" __attribute__((import_module("page"), import_name(#name)))

IMPORT(pins) uint32_t page_pins(uint32_t out, uint32_t oe);   // the chip moved a pin -> levels from outside
IMPORT(frame) int32_t page_frame();                           // the next frame for the host port, or -1
IMPORT(reply) void page_reply(uint32_t miso);                 // the 24 bits that came back

static const int ENGINES = 4, WORDS = 256, CHANGES = 1 << 16;
static const int CS = 1 << 5, SCK = 1 << 6, MOSI = 1 << 7;

static VerilatedContext *context;
static Vchip *chip;

static struct {
    uint32_t engine[ENGINES][8];          // pc, x, y, isr, osr, stalled, run, 0
    uint32_t visits[ENGINES][WORDS];      // clocks spent at each word since the page last cleared them
    uint32_t change[CHANGES][2];          // a ring: clock, then wires (see wires())
    uint32_t changes;                     // how many were ever written
    uint32_t clock;
    uint32_t outside;                     // levels from outside: bits 0 to 4 and 8 to 15
    uint32_t into, out_of;                // the chip's ports at the last clock edge, for the comparison with the RTL:
                                          // uio_in ui_in, and uio_oe uio_out uo_out, a byte each
    uint32_t busy;                        // the last clock in which something went on: a frame, a level from outside, an
                                          // engine that runs and is not stalled, or an X that counts in a WAIT with LIMIT
} s;

static uint32_t last_out, last_oe, last_wires;
static int phase;                         // clock within a frame, or below 0: clocks since the last look for one
static uint32_t mosi, miso;
static uint32_t last_x;
static uint32_t host;                     // the levels of CS, SCK and MOSI

#define G(e, name) chip->rootp->tt_um_ja_gilbert_mockingbird__DOT__g__BRA__##e##__KET____DOT__##name
#define CORE(e, name) G(e, core__DOT__##name)
#define EACH(do) do(0) do(1) do(2) do(3)

// A pad that the chip drives has the chip's level, any other the level from outside.
static uint32_t pads() {
    return (chip->uio_out & chip->uio_oe) | ((s.outside >> 8) & ~chip->uio_oe & 0xFF);
}

// Bits 0 to 6 outputs, 8 to 15 pads, 16 to 20 inputs, 24 to 31 pad enables.
static uint32_t wires() {
    return (chip->uo_out & 0x7F) | pads() << 8 | (s.outside & 0x1F) << 16 | (uint32_t)chip->uio_oe << 24;
}

static void note() {
    uint32_t w = wires();
    if (w == last_wires && s.changes) return;
    last_wires = w;
    uint32_t *c = s.change[s.changes++ % CHANGES];
    c[0] = s.clock;
    c[1] = w;
}

static void drive() {
    chip->ui_in = (s.outside & 0x1F) | host;
    chip->uio_in = pads();
}

static void edge() {
    chip->clk = 0;
    chip->eval();
    chip->clk = 1;
    chip->eval();
}

EXPORT void *state() { return &s; }

EXPORT void boot(uint32_t seed) {
    context = new VerilatedContext;
    context->randReset(seed ? 2 : 0);     // memories and registers wake up with noise in them, as on a chip; seed 0: with 0
    context->randSeed(seed);
    chip = new Vchip(context);
    s.outside = 0;
    host = CS;
    phase = -32;
    chip->ena = 1;
    chip->rst_n = 0;
    drive();
    for (int i = 0; i < 10; i++) edge();
    chip->rst_n = 1;
    last_out = last_oe = 0;
    note();
}

EXPORT void outside(uint32_t levels) {
    s.outside = levels;
    s.busy = s.clock;
    note();
}

EXPORT void dead(uint32_t mask) {
#define DEAD(e) G(e, sram__DOT__dead) = mask >> e & 1;
    EACH(DEAD)
}

// One clock of the host's side, before the clock edge.
static void port() {
    if (phase < 0) {
        int look = phase;                 // an idle host looks for work every 32 clocks
        phase = phase == -1 ? -32 : phase + 1;
        if (look != -32) return;
        int32_t next = page_frame();
        if (next < 0) return;
        mosi = next;
        miso = 0;
        phase = 0;
    }
    if (phase == 0) host = mosi >> 23 & 1 ? MOSI : 0;                  // CS falls, the first bit is out
    else if (phase >= 4 && phase <= 188 && phase % 8 == 4) {           // SCK rises
        miso = miso << 1 | chip->uo_out >> 7;
        host |= SCK;
    } else if (phase >= 8 && phase <= 184 && phase % 8 == 0)           // SCK falls, the next bit is out
        host = mosi >> (23 - phase / 8) & 1 ? MOSI : 0;
    else if (phase == 192) host = CS;
    if (++phase == 196) {
        phase = -32;
        page_reply(miso);
    }
}

// n clocks.
EXPORT void run(uint32_t n) {
    while (n--) {
        port();
        drive();
        edge();
        s.clock++;
        s.into = chip->uio_in << 8 | chip->ui_in;
        s.out_of = (uint32_t)chip->uio_oe << 16 | chip->uio_out << 8 | chip->uo_out;
#define VISIT(e) s.visits[e][CORE(e, pc)]++;
        EACH(VISIT)
#define AWAKE(e) | ((chip->rootp->tt_um_ja_gilbert_mockingbird__DOT__run[e]) & !CORE(e, stalled))
#define COUNT(e) | (uint32_t)CORE(e, x) << 8 * e
        uint32_t x = 0 EACH(COUNT);
        if ((phase >= 0) | (x != last_x) EACH(AWAKE)) s.busy = s.clock;
        last_x = x;
        uint32_t out = (chip->uo_out & 0x7F) | chip->uio_out << 8, oe = chip->uio_oe;
        if (out != last_out || oe != last_oe) {
            last_out = out;
            last_oe = oe;
            s.outside = page_pins(out, oe);
            note();
        }
    }
#define LOOK(e) { uint32_t *v = s.engine[e]; \
    v[0] = CORE(e, pc); v[1] = CORE(e, x); v[2] = CORE(e, y); v[3] = CORE(e, isr); v[4] = CORE(e, osr); \
    v[5] = CORE(e, stalled); v[6] = chip->rootp->tt_um_ja_gilbert_mockingbird__DOT__run[e]; }
    EACH(LOOK)
}
