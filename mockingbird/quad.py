"""An incremental encoder for programs/quadrature.s, and the host's side.
Written by Claude; see docs/ai-use.md.

An encoder's place is counted here in quarters of a period of its
outputs: at place q, A is high where q is 1 or 2 more than a multiple of
4, and B where it is 2 or 3 more. Forward is the direction in which A
changes first. The program counts the edges of A, so its position is
(q + 1) // 2, from a start at q = 0."""


def levels(q):
    """-> (A, B) at place q."""
    return int(q % 4 in (1, 2)), int(q % 4 in (2, 3))


def position(q):
    """What the program has counted at place q, from a start at q = 0."""
    return (q + 1) // 2


def lines(steps, quarter, start=0, lead=100, tail=100):
    """An encoder that starts at place `start` and goes on by each of
    steps, +1 or -1 quarters, one every `quarter` clocks -> (A, B, places):
    a level per clock for each output, and the place on every clock."""
    q, a, b, places = start, [], [], []

    def hold(clocks):
        a.extend([levels(q)[0]] * clocks), b.extend([levels(q)[1]] * clocks), places.extend([q] * clocks)

    hold(lead)
    for step in steps:
        q += step
        hold(quarter)
    hold(tail)
    return a, b, places


def reports(places):
    """The bytes the program pushes for these places, from a start at the
    first: the position, modulo 256, after every change of it."""
    out, was = [], position(places[0])
    for q in places:
        now = position(q)
        if now != was:
            assert abs(now - was) == 1
            out.append((now - position(places[0])) % 256)
            was = now
    return out


def follow(popped, count=0, last=0):
    """A host's longer count: the popped bytes' differences, each taken
    as the shorter way round, added to count. last is the byte before the
    first of these. -> (count, last)."""
    for byte in popped:
        count += (byte - last + 128) % 256 - 128
        last = byte
    return count, last
