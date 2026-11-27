"""Bit-exact integer model of the invsqrt pipeline.

Design
------
``x`` is a 22-bit integer in ``[1, 3133452]``.  Write ``s = floor(log4 x)`` and
``m = x / 4**s in [1, 4)``, so ``1/sqrt(x) = 2**-s / sqrt(m)``.

* ``m`` is carried as an integer ``M = m * 2**20`` (22 bits: 2 integer, 20 fractional).
* The seed for ``y ~ 1/sqrt(m)`` is a piecewise quadratic in the
  ``vbits = 22 - addr_bits`` bits of ``M`` below the address (the top ``addr_bits``
  bits of ``M`` select the region).  Coefficients live in a QROM.
* The phase register is ``R = (y << (phase_bits - y_frac)) >> s``; the circuit
  phases bit ``j`` of ``R`` by ``2**(j - phase_bits)`` turns.

Everything is integer arithmetic with the *same* widths and the *same* shift
truncations as :mod:`gen.invsqrt`, so this module predicts the circuit's phase
register exactly; ``tests/test_invsqrt.py`` checks that by simulation, and
``score.verify`` independently checks the circuit against the true ``1/sqrt(x)``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

X_BITS = 22
MAX_X = 3 * (2**10 - 2) ** 2  # 3_133_452
MFRAC = 20  # fractional bits of M = m * 2**MFRAC, m in [1,4)


@dataclass(frozen=True)
class Layout:
    """Register widths implied by the coefficient table (shared with the circuit)."""

    w2: int  # quadratic coefficient field (positive)
    wM: int  # |linear coefficient| field (positive)
    w0: int  # constant field
    wT: int  # running value t = |c1| - c2*v
    wA: int  # accumulator, ends holding y * 2**acc_frac

    @classmethod
    def of(cls, coef: np.ndarray, acc_frac: int) -> "Layout":
        c0 = int(coef[:, 0].max())
        c1 = int(-coef[:, 1].min())  # |c1|; the fitted linear term is negative
        c2 = int(coef[:, 2].max())
        wM = max(c1, 1).bit_length()
        return cls(
            w2=max(c2, 1).bit_length(),
            wM=wM,
            w0=max(c0, 1).bit_length(),
            wT=wM,
            wA=acc_frac + 1,
        )

    @property
    def coef_width(self) -> int:
        return self.w2 + self.wM + self.w0


def mul_window(src: int, mult: int, low: int, width: int) -> int:
    """``((src * mult) >> low) mod 2**width`` with the circuit's truncations.

    Bit ``i`` of ``mult`` adds ``src`` shifted by ``i - low``; bits that would land
    below the window are dropped (``src >> (low - i)``) and so are the bits above
    it, exactly like :func:`gen.invsqrt.mul_into`.
    """
    if mult < 0:
        raise ValueError("mul_window expects an unsigned multiplier")
    out = 0
    for i in range(max(mult.bit_length(), 1)):
        if not (mult >> i) & 1:
            continue
        j0 = max(0, low - i)
        out += (src >> j0) << max(0, i - low)
    return out & ((1 << width) - 1)


@dataclass
class Plan:
    addr_bits: int = 9
    deg: int = 2
    y_frac: int = 28
    acc_frac: int = 28  # fractional bits of the accumulator
    phase_bits: int = 40
    first_phase_bit: int = 2  # phase bits below this index are not applied

    # /- filled in by fit()
    coeffs: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    valid: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=bool))

    @property
    def n_regions(self) -> int:
        return 1 << self.addr_bits

    @property
    def vbits(self) -> int:
        return MFRAC + 2 - self.addr_bits

    @property
    def name(self) -> str:
        return (
            f"a{self.addr_bits}_d{self.deg}_y{self.y_frac}"
            f"_p{self.phase_bits}_f{self.first_phase_bit}"
        )

    def fit(self) -> "Plan":
        """Per-region quadratic fit of 1/sqrt(m), as float coefficients.

        Two candidates per region - a relative-weighted least-squares fit and a
        degree-2 Chebyshev interpolant (a near-minimax fit) - and the better of
        the two is kept.  Everything is evaluated on the exactly reachable
        ``v`` grid, so the reported error is the true error for a float evaluator.
        """
        nb = self.addr_bits - 2  # fractional address bits
        h = 1.0 / (1 << nb)  # region width in m
        nv = 1 << self.vbits
        vbar = np.arange(nv) / nv
        n = self.n_regions
        coef = np.zeros((n, self.deg + 1))
        valid = np.zeros(n, dtype=bool)
        for addr in range(n):
            r = addr >> nb
            if r < 1:  # unreachable: m >= 1
                continue
            valid[addr] = True
            m = r + (addr & ((1 << nb) - 1)) * h + vbar * h
            f = 1.0 / np.sqrt(m)
            cands = []
            A = np.vander(vbar, self.deg + 1, increasing=True)
            w = 1.0 / f
            c, *_ = np.linalg.lstsq(A * w[:, None], f * w, rcond=None)
            cands.append(c)
            if self.deg == 2:
                ch = np.polynomial.chebyshev.Chebyshev.interpolate(
                    lambda u: 1.0 / np.sqrt(r + (addr & ((1 << nb) - 1)) * h + (u + 1.0) * 0.5 * h),
                    self.deg,
                    domain=[0.0, 1.0],
                )
                cands.append(np.polynomial.chebyshev.cheb2poly(ch.coef)[::-1]
                             if False else ch.convert(kind=np.polynomial.Polynomial).coef)
            best = None
            for c in cands:
                err = np.max(np.abs(np.polyval(c[::-1], vbar) - f) / f)
                if best is None or err < best[0]:
                    best = (err, c)
            coef[addr] = best[1]
        coef[~valid] = coef[valid][0]
        self.coeffs = coef
        self.valid = valid
        return self

    def debias(self) -> "Plan":
        """Shift each region's constant term by its mean error.

        The windowed multipliers truncate, so every product is biased low; adding
        the measured mean error to ``c0`` (a classical constant, i.e. free) turns
        that one-sided error into a two-sided one and roughly halves the worst case.
        """
        if not self.coeffs.size:
            self.fit()
        lay = self.layout()
        xs = np.arange(1, MAX_X + 1, dtype=np.int64)
        R = phase_register_many(self, xs)
        R = (R >> self.first_phase_bit) << self.first_phase_bit
        e = np.frexp(xs.astype(np.float64))[1] - 1
        s = e // 2
        addr = ((xs << MFRAC) >> (2 * s)) >> self.vbits
        y_model = (R << s) >> (self.phase_bits - self.y_frac)  # undo shift + truncation
        y_ideal = (1.0 / np.sqrt(xs)) * np.exp2(self.y_frac + s)
        delta = np.zeros(self.n_regions)
        for a in range(self.n_regions):
            msk = addr == a
            if msk.any():
                delta[a] = np.mean(y_ideal[msk] - y_model[msk])
        coefs = self.coefficients().astype(np.int64)
        coefs[:, 0] += np.round(delta * (1 << (self.acc_frac - self.y_frac))).astype(np.int64)
        self.coeffs = coefs.astype(np.float64) / float(1 << self.acc_frac)
        return self

    def coefficients(self) -> np.ndarray:
        """Coefficient table as integer words at scale ``acc_frac`` (may be negative)."""
        return np.vectorize(lambda c: int(round(float(c) * (1 << self.acc_frac))))(
            self.coeffs
        ).astype(object)

    def layout(self) -> Layout:
        return Layout.of(
            np.array(self.coefficients().tolist(), dtype=float), self.acc_frac
        )


def leading_zero_pairs(x: int) -> int:
    """``s = floor(log4 x)``, so that ``x / 4**s in [1, 4)``."""
    return (x.bit_length() - 1) // 2


def m_register(x: int) -> tuple[int, int]:
    """``(M, s)`` with ``M = x * 2**MFRAC / 4**s`` and ``m = x / 4**s in [1, 4)``."""
    s = leading_zero_pairs(x)
    M = (x << MFRAC) >> (2 * s)
    assert (1 << MFRAC) <= M < (1 << (MFRAC + 2)), (x, s, M)
    return M, s


def phase_register(p: Plan, x: int) -> int:
    """Integer ``R`` with ``phase = R * 2**-phase_bits`` turns (exact model)."""
    if not p.coeffs.size:
        p.fit()
    return phase_register_from_m(p, *m_register(x))


def phase_register_from_m(p: Plan, M: int, s: int) -> int:
    """``phase_register`` for an already normalised ``(M, s)``."""
    lay = p.layout()
    vbits = p.vbits
    addr = M >> vbits
    v = M & ((1 << vbits) - 1)

    c = p.coefficients()
    c0 = int(c[addr, 0]) & ((1 << lay.w0) - 1)
    cM = -int(c[addr, 1]) & ((1 << lay.wM) - 1)  # |c1|, the fitted c1 is negative
    c2 = int(c[addr, 2]) & ((1 << lay.w2) - 1)

    # exact mirror of gen.invsqrt.build; every intermediate stays non-negative
    t = cM
    t -= mul_window(c2, v, vbits, lay.wT)
    A = c0
    A -= mul_window(t, v, vbits, lay.wA)
    assert 0 <= t < (1 << lay.wT), (M, t)  # no wrap-around anywhere
    assert 0 < A < (1 << lay.wA), (M, A)

    y = A >> (p.acc_frac - p.y_frac)
    return (y << (p.phase_bits - p.y_frac)) >> s


def relative_error(p: Plan, x: int) -> float:
    approx = phase_register(p, x) * 2.0**-p.phase_bits
    exact = 1.0 / math.sqrt(x)
    return abs(approx - exact) / exact


def worst_relative_error(p: Plan, xs=None) -> tuple[float, int]:
    if xs is None:
        xs = range(1, MAX_X + 1)
    worst, worst_x = 0.0, 1
    for x in xs:
        e = relative_error(p, x)
        if e > worst:
            worst, worst_x = e, x
    return worst, worst_x


def phase_register_many(p: Plan, xs: np.ndarray | None = None) -> np.ndarray:
    """Vectorised :func:`phase_register` over an array of inputs (numpy int64)."""
    if not p.coeffs.size:
        p.fit()
    lay = p.layout()
    vbits = p.vbits
    if xs is None:
        xs = np.arange(1, MAX_X + 1, dtype=np.int64)
    xs = np.asarray(xs, dtype=np.int64)

    e = np.frexp(xs.astype(np.float64))[1] - 1  # floor(log2 x)
    s = e // 2  # floor(log4 x)
    M = (xs << MFRAC) >> (2 * s)

    addr = M >> vbits
    v = M & ((1 << vbits) - 1)
    c = p.coefficients()
    c0 = np.array([int(c[a, 0]) for a in range(p.n_regions)], dtype=np.int64)
    cM = np.array([-int(c[a, 1]) for a in range(p.n_regions)], dtype=np.int64)
    c2 = np.array([int(c[a, 2]) for a in range(p.n_regions)], dtype=np.int64)

    def mw(src: np.ndarray, mult: np.ndarray, width: int) -> np.ndarray:
        out = np.zeros_like(src)
        for i in range(max(int(mult.max()).bit_length(), 1)):
            keep = (mult >> i) & 1
            j0 = max(0, vbits - i)
            term = (src >> j0) << max(0, i - vbits)
            out += np.where(keep.astype(bool), term, 0)
        return out % (1 << width)

    t = cM[addr] - mw(c2[addr], v, lay.wT)
    assert (t >= 0).all() and (t < (1 << lay.wT)).all()
    A = c0[addr] - mw(np.mod(t, 1 << lay.wT), v, lay.wA)
    assert (A > 0).all() and (A < (1 << lay.wA)).all(), A.min()
    y = A >> (p.acc_frac - p.y_frac)
    return (y << (p.phase_bits - p.y_frac)) >> s


def exhaustive_margin(p: Plan) -> tuple[float, int, float]:
    """``(worst relative error, argmax, min_x(tolerance - error))`` over every input.

    ``tolerance(x) = 2**-24 / sqrt(x)`` turns is the metric's accuracy bar, so
    the third value is the phase-error budget left for rotation synthesis.
    """
    xs = np.arange(1, MAX_X + 1, dtype=np.int64)
    R = phase_register_many(p, xs)
    R = (R >> p.first_phase_bit) << p.first_phase_bit
    approx = R * 2.0**-p.phase_bits  # turns; the metric wants 1/sqrt(x) turns
    exact = 1.0 / np.sqrt(xs)
    err = np.abs(approx - exact)
    rel = err / exact
    i = int(np.argmax(rel))
    tol = 2.0**-24 * exact
    margin = float((tol - err).min())
    return float(rel[i]), int(xs[i]), margin
