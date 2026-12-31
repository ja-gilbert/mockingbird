"""Run ordinary Python on unknown numbers. Written by Claude (docs/ai-use.md).

prove.py runs mockingbird/model.py, the file as it is, with an Int in place of
each register. An Int stands for every value the register can have: it holds a
formula of the solver (z3) and not a number, and arithmetic on it builds a
longer formula. A comparison gives a Bool. Python can follow only one side of
an `if`, so when an `if` depends on a Bool, explore() runs the function once
for each side that is possible and returns every path: the condition under
which Python takes it, and what the function did on it.

A formula has 64 bits and a Python integer has no width. So each Int carries
the smallest and the largest value it can have, every operation works out the
new bounds, and a result that might not fit in 64 bits is an error, never a
wrong answer. (The CRC register and its polynomial have 32 bits, and the model
shifts them left by up to 16.)
"""
import z3

W = 64
LOW, HIGH = -(1 << W - 1), (1 << W - 1) - 1


class TooWide(Exception):
    """A result might not fit in 64 bits."""


# ---- the paths of a function
class _Path:
    now = None      # the path that is being run

    def __init__(self, given, choices):
        self.choices, self.i, self.conds, self.other = choices, 0, [], []
        self.solver = z3.Solver()
        self.solver.add(given)


def decide(cond):
    """The value of a condition on this path, as Python's True or False. If both are possible, this run goes on
    with True and explore() runs the function again for False."""
    cond = z3.simplify(cond)
    if z3.is_true(cond) or z3.is_false(cond):
        return z3.is_true(cond)
    p = _Path.now
    if p is None:
        raise AssertionError("a condition on unknown numbers outside explore()")
    if p.i < len(p.choices):
        value = p.choices[p.i]
    else:                                   # a side counts as possible unless the solver shows that it is not
        yes = p.solver.check(cond) != z3.unsat
        no = p.solver.check(z3.Not(cond)) != z3.unsat
        if not yes and not no:
            raise AssertionError("a path that cannot happen was followed")
        value = yes
        if yes and no:
            p.other.append(p.choices[:p.i] + [False])
        p.choices = p.choices[:p.i] + [value]
    p.i += 1
    p.conds.append(cond if value else z3.Not(cond))
    p.solver.add(p.conds[-1])
    return value


def explore(run, given=z3.BoolVal(True)):
    """Every path of run() for the values that `given` allows, one after the other: (condition, what run() returned).
    The conditions together cover all of `given`; that is checked after the last one, not taken from decide()."""
    todo, conds = [[]], []
    while todo:
        p = _Path.now = _Path(given, todo.pop())
        try:
            result = run()
        finally:
            _Path.now = None
        conds.append(z3.And(p.conds))
        todo += p.other
        yield conds[-1], result
    s = z3.Solver()
    s.add(given, z3.Not(z3.Or(conds)))
    if s.check() != z3.unsat:
        raise AssertionError("the paths do not cover every case")


# ---- unknown numbers
def term(v):
    """The 64-bit formula of an Int, a Bool or a Python number."""
    if isinstance(v, Int):
        return v.t
    if isinstance(v, Bool):
        return z3.If(v.c, z3.BitVecVal(1, W), z3.BitVecVal(0, W))
    return z3.BitVecVal(int(v), W)


def bounds(v):
    return (v.lo, v.hi) if isinstance(v, Int) else (0, 1) if isinstance(v, Bool) else (int(v), int(v))


def number(t, lo, hi):
    """An Int with these bounds, or a Python number when the formula is a constant."""
    if lo < LOW or hi > HIGH:
        raise TooWide(f"{lo} to {hi}")
    t = z3.simplify(t)
    return t.as_signed_long() if z3.is_bv_value(t) else Int(t, lo, hi)


def condition(c):
    c = z3.simplify(c)
    return z3.is_true(c) if z3.is_true(c) or z3.is_false(c) else Bool(c)


def _ones(*values):
    """The smallest 2^k - 1 that no value exceeds, for values from 0 up; of a negative one, its bits."""
    return (1 << max((v if v >= 0 else ~v).bit_length() for v in values)) - 1


class Bool:
    def __init__(self, c):
        self.c = c

    def __bool__(self):
        return decide(self.c)

    def __index__(self):
        return int(bool(self))
    __int__ = __index__

    def __hash__(self):
        return hash(bool(self))

    def __format__(self, spec):
        return format(bool(self), spec)

    def __or__(self, other):
        return int(self) | other
    __ror__ = __or__

    def __eq__(self, other):
        return condition(term(self) == term(other))

    def __ne__(self, other):
        return condition(term(self) != term(other))


class Int:
    def __init__(self, t, lo, hi):
        self.t, self.lo, self.hi = t, lo, hi

    def __bool__(self):
        return decide(self.t != 0)

    def __index__(self):
        """Python needs the number itself (an index, a format): one path for each value it can have."""
        for k in range(self.lo, self.hi + 1):
            if decide(self.t == k):
                return k
        raise AssertionError("a value outside its bounds")
    __int__ = __index__

    def __hash__(self):
        return hash(int(self))

    def __format__(self, spec):
        return format(int(self), spec)

    def bit_length(self):
        assert self.lo >= 0
        k = 0
        while decide(self.t >= 1 << k):     # one path for each length
            k += 1
        return k

    def __invert__(self):
        return number(~self.t, -self.hi - 1, -self.lo - 1)

    # ---- a op b, for an Int and an Int or a Python number, in either order
    @staticmethod
    def add(a, b):
        (al, ah), (bl, bh) = bounds(a), bounds(b)
        return number(term(a) + term(b), al + bl, ah + bh)

    @staticmethod
    def sub(a, b):
        (al, ah), (bl, bh) = bounds(a), bounds(b)
        return number(term(a) - term(b), al - bh, ah - bl)

    @staticmethod
    def and_(a, b):
        (al, ah), (bl, bh) = bounds(a), bounds(b)
        most = [h for l, h in ((al, ah), (bl, bh)) if l >= 0]       # one side from 0 up is enough
        lo, hi = (0, min(most)) if most else (-_ones(al, bl) - 1, _ones(ah, bh))
        return number(term(a) & term(b), lo, hi)

    @staticmethod
    def or_(a, b, op=lambda x, y: x | y):
        (al, ah), (bl, bh) = bounds(a), bounds(b)
        m = _ones(al, ah, bl, bh)
        return number(op(term(a), term(b)), 0 if al >= 0 and bl >= 0 else -m - 1, m)

    @staticmethod
    def xor(a, b):
        return Int.or_(a, b, lambda x, y: x ^ y)

    @staticmethod
    def lshift(a, b):
        (al, ah), (bl, bh) = bounds(a), bounds(b)
        assert bl >= 0
        return number(term(a) << term(b), min(al << bl, al << bh), max(ah << bl, ah << bh))

    @staticmethod
    def rshift(a, b):
        (al, ah), (bl, bh) = bounds(a), bounds(b)
        assert bl >= 0
        return number(term(a) >> term(b), min(al >> bl, al >> bh), max(ah >> bl, ah >> bh))

    @staticmethod
    def mod(a, b):
        (al, ah), (bl, bh) = bounds(a), bounds(b)
        assert al >= 0 and bl >= 1
        return number(z3.URem(term(a), term(b)), 0, min(ah, bh - 1))


def _operators():
    for name in ("add", "sub", "and_", "or_", "xor", "lshift", "rshift", "mod"):
        f, n = getattr(Int, name), name.strip("_")
        setattr(Int, f"__{n}__", lambda a, b, f=f: f(a, b))
        setattr(Int, f"__r{n}__", lambda a, b, f=f: f(b, a))
    compare = {"eq": lambda x, y: x == y, "ne": lambda x, y: x != y, "lt": lambda x, y: x < y,
               "le": lambda x, y: x <= y, "gt": lambda x, y: x > y, "ge": lambda x, y: x >= y}
    for name, op in compare.items():
        setattr(Int, f"__{name}__", lambda a, b, op=op: condition(op(term(a), term(b))))


_operators()
