"""A LIN bus for the tests of programs/lin_slave.s and lin_listen.s: a
master that sends headers, slaves that answer some of them, and the wire
that all of them and the chip share. Written by Claude; see
docs/ai-use.md. The frames' arithmetic is in mockingbird/framed.py."""
from mockingbird import framed


def response(ident, data, enhanced=True):
    """What the host pushes to programs/lin_slave.s for one response, and
    the bytes of the response."""
    pid = framed.lin_pid(ident)
    sent = [*data, framed.lin_checksum(data, pid if enhanced else None)]
    return [pid, len(sent) - 1, *sent], sent


def request(ident, count):
    """What the host pushes to programs/lin_listen.s for one frame whose
    response is count bytes, the checksum among them."""
    return [framed.lin_pid(ident), count - 1]


def header(ident, bit, break_bits=13, delimiter=1, space=0, pid=None):
    """A master's header as a line, a level per clock: the break, the
    delimiter, the sync byte and the protected identifier, each with one
    stop bit and space clocks more after the sync byte."""
    pid = framed.lin_pid(ident) if pid is None else pid
    return framed.line([("low", break_bits * bit), ("high", delimiter * bit), ("bytes", [0x55], space), ("bytes", [pid])], bit, stop=1)


def bytes_line(data, bit, space=0):
    """Bytes as a line, a start bit, eight bits and one stop bit each,
    with space clocks more after each."""
    return framed.line([("bytes", data, space)], bit, stop=1)


class Bus:
    """The wire, as a device for a bench. tx: the chip's output that pulls
    the bus low, or None for a chip that only listens; rx: its input.
    Everything else on the bus is a list of (clock, levels): from that
    clock on, the line of a master or another slave, a level per clock.
    The bus is low while anyone pulls it low. .wire is the bus on every
    clock; .others what it would be without the chip."""

    def __init__(self, tx, rx, traffic):
        self.tx, self.rx = tx, rx
        self.traffic = sorted(traffic, key=lambda item: item[0])
        self.wire, self.others = [], []

    def __call__(self, t, out, oe):
        level = 1
        for at, levels in self.traffic:
            if at <= t < at + len(levels):
                level &= levels[t - at]
        self.others.append(level)
        if self.tx is not None:
            level &= (out >> self.tx) & 1
        self.wire.append(level)
        return {self.rx: level}

    def read(self, bit, since=0):
        """The bus from clock since on, as mockingbird.framed.read gives
        it: breaks, bytes and errors."""
        return framed.read(self.wire[since:], bit)
