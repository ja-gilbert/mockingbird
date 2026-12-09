"""The I2C target's read side, and the bus timing helper used on
programs/i2c_pump.s, both checked on hand-built controller waveforms. No model
and no program is involved, so these run whether or not the program exists."""
from mockingbird import i2c
from test_i2c_read import bus_times

# Clocks in each stretch of the hand-built waveform, all different so that no
# time can be mistaken for another. The controller moves SDA A clocks after SCL
# falls and B clocks before it rises, so SCL is low for A + B.
A, B, HIGH, HD_STA, SU_STA, SU_STO, BUF = 3, 4, 5, 6, 8, 9, 11

READ = ("S", 0xA0, 0x10, "S", 0xA1, "ack", "nack", "P")      # pointer write, repeated START, two bytes read


def controller(*ops):
    """What a controller pulls low on each clock, as (sda_low, scl_low) pairs.
    "S" is a START, or a repeated START inside a transaction. "P" is a STOP. A
    number is a byte written, with SDA released for the ACK bit. "ack" and
    "nack" are a byte read (SDA released for eight bits) and the answer to it."""
    wave, sda, busy = [(False, False)] * BUF, False, False
    for op in ops:
        if op == "S":
            if busy:                                 # SCL low, SDA released, SCL high, and only then the START
                wave += [(sda, True)] * A + [(False, True)] * B + [(False, False)] * SU_STA
            wave += [(True, False)] * HD_STA
            sda, busy = True, True
        elif op == "P":
            wave += [(sda, True)] * A + [(True, True)] * B + [(True, False)] * SU_STO + [(False, False)] * BUF
            sda, busy = False, False
        else:
            byte, last = (0xFF, op == "ack") if op in ("ack", "nack") else (op, False)
            for low in [not (byte >> k) & 1 for k in range(7, -1, -1)] + [last]:
                wave += [(sda, True)] * A + [(low, True)] * B + [(low, False)] * HIGH
                sda = low
    return wave


def play(target, wave):
    """-> (the bus after this waveform, what the target pulled low after each clock)."""
    bus, pulls = i2c.Bus(target), []
    for sda_low, scl_low in wave:
        bus.clock(sda_low, scl_low)
        pulls.append(bus._pull)
    return bus, pulls


def test_target_answers_a_read_after_a_repeated_start():
    target = i2c.Target(0x50, read=[0xC5, 0x3A])
    bus, _ = play(target, controller(*READ))
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, True), (0x10, True)],
                                            [(0xA1, True), (0xC5, True), (0x3A, False)]]
    assert target.data == [0x10]                     # the pointer byte; nothing from the read half


def test_target_moves_sda_only_while_scl_is_low():
    wave = controller(*READ)
    bus, pulls = play(i2c.Target(0x50, read=[0xC5, 0x3A]), wave)
    moves = [i for i in range(1, len(pulls)) if pulls[i][0] != pulls[i - 1][0]]
    assert len(moves) > 10                           # ACKs and data bits: it did drive the line
    for i in moves:                                  # decided at clock i, on the bus from clock i + 1
        assert not bus.scl[i] and not bus.scl[i + 1], i
    rises = [i for i in range(1, len(bus.scl)) if bus.scl[i] and not bus.scl[i - 1]]
    ack, nack = rises[36], rises[45]                 # ninth clock of each byte read; 9 + 9 + 1 + 9 clocks come first
    assert wave[ack][0] and not wave[nack][0]        # the controller ACKs the first byte and NACKs the second
    for i in (ack, nack):                            # the target has let go of SDA for the whole of both bits
        assert not any(sda_low for sda_low, _ in pulls[i - 1:i + HIGH]), i


def test_target_goes_on_after_an_ack_and_stops_after_a_nack():
    sent = [0xC5, 0x3A]
    bus, _ = play(i2c.Target(0x50, read=sent), controller("S", 0xA1, "ack", "ack", "ack", "nack", "P"))
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA1, True), (0xC5, True), (0x3A, True),
                                             (0xFF, True), (0xFF, False)]]         # 0xFF once the list is used up
    bus, _ = play(i2c.Target(0x50, read=sent), controller("S", 0xA1, "nack", "nack", "P", "S", 0xA1, "nack", "P"))
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA1, True), (0xC5, False), (0xFF, False)],   # silent after the NACK
                                            [(0xA1, True), (0xC5, False)]]         # and from the first byte again


def test_target_stretches_after_every_ack_of_a_read():
    """stretch = 5 is shorter than the controller's own SCL low (A + B = 7), so
    this fixed waveform is not disturbed by it and the pulls can be counted."""
    target = i2c.Target(0x50, stretch=5, read=[0xC5, 0x3A])
    bus, pulls = play(target, controller(*READ))
    holds, n = [], 0
    for _, scl_low in pulls + [(False, False)]:
        if scl_low:
            n += 1
        elif n:
            holds.append(n)
            n = 0
    assert holds == [5] * 4                          # its three ACKs and the controller's one; not after the NACK
    assert i2c.decode(bus.sda, bus.scl)[1] == [(0xA1, True), (0xC5, True), (0x3A, False)]


def test_target_without_read_bytes_ignores_a_read():
    for target in (i2c.Target(0x50), i2c.Target(0x50, stretch=60)):
        bus, pulls = play(target, controller("S", 0xA1, "nack", "P"))
        assert i2c.decode(bus.sda, bus.scl) == [[(0xA1, False), (0xFF, False)]]
        assert not any(sda_low or scl_low for sda_low, scl_low in pulls)


def test_bus_times_on_a_known_waveform():
    wave = controller(*READ, "S", 0xA0, "P")         # a second transaction, for the bus free time
    known = dict(low=A + B, high=HIGH, period=A + B + HIGH, su_dat=B,
                 hd_sta=HD_STA, su_sta=SU_STA, su_sto=SU_STO, buf=BUF)
    for target in (None, i2c.Target(0x50, read=[0xC5, 0x3A])):
        bus, _ = play(target, wave)
        assert bus_times(bus.sda, bus.scl) == known
    bus, _ = play(None, controller("S", 0xA0, "P"))
    assert set(bus_times(bus.sda, bus.scl)) == set(known) - {"su_sta", "buf"}   # only what occurred


# ---- a target that answers late (the delay argument)

# SCL is low for A + B = 7 clocks in the waveform above and a level reaches the
# bus 1 + delay clocks after the clock that showed the target SCL low. So 5 is
# the longest delay that leaves a full clock before SCL rises.
DELAYS = range(1, A + B - 1)
SENT = [0xC5, 0x3A]
READ_BUS = [[(0xA0, True), (0x10, True)], [(0xA1, True), (0xC5, True), (0x3A, False)]]


def test_a_late_target_pulls_the_same_levels_that_many_clocks_later():
    """With and without a stretch. The stretch itself is not delayed: what the
    target pulls on SCL is the same on every clock."""
    wave = controller(*READ)
    for stretch in (0, 5):                           # 5 leaves this waveform alone, as in the stretch test above
        _, prompt = play(i2c.Target(0x50, stretch, SENT), wave)
        sda = [sda_low for sda_low, _ in prompt]
        assert sum(sda[i] != sda[i - 1] for i in range(1, len(sda))) > 10      # it did drive the line
        for delay in DELAYS:
            _, late = play(i2c.Target(0x50, stretch, SENT, delay), wave)
            what = f"stretch {stretch}, delay {delay}"
            assert [scl_low for _, scl_low in late] == [scl_low for _, scl_low in prompt], what
            assert [sda_low for sda_low, _ in late] == [False] * delay + sda[:-delay], what
            assert not any(sda[-delay:]), what       # and nothing was still to come when the waveform ended


def test_a_late_target_is_read_the_same_and_moves_sda_only_while_scl_is_low():
    wave = controller(*READ)
    for stretch in (0, 5):
        for delay in DELAYS:
            target = i2c.Target(0x50, stretch, SENT, delay)
            bus, pulls = play(target, wave)
            what = f"stretch {stretch}, delay {delay}"
            assert i2c.decode(bus.sda, bus.scl) == READ_BUS, what
            assert target.data == [0x10], what       # the pointer byte; nothing from the read half
            moves = [i for i in range(1, len(pulls)) if pulls[i][0] != pulls[i - 1][0]]
            assert len(moves) > 10, what
            for i in moves:                          # returned at clock i, on the bus from clock i + 1
                assert not bus.scl[i] and not bus.scl[i + 1], f"{what}: SDA moves at clock {i + 1}"
