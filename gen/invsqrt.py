"""Build the invsqrt circuit: ``|x>|0> -> e^{2*pi*i/sqrt(x)} |x>|0>``.

The circuit mirrors, operation for operation, the integer model in
:mod:`gen.invsqrt_model` (same widths, same shift truncations), so the model's
``R`` prediction must equal the circuit's phase register bit for bit.  That is
checked by simulation in ``tests/test_invsqrt.py``; the final accuracy against
``1/sqrt(x)`` is checked independently by ``score.verify``.

Arithmetic (all unsigned fixed point, ``G = acc_frac`` bits below the point)::

    A := c2                      (QROM field, A is clean, so iadd == copy)
    P1 := trunc((c2 * v) >> vbits)
    B  := P1 + c1
    P2 := trunc((B * v) >> vbits)
    A  := A - c2 + P2 + c0       (= c0 + c1*v + c2*v**2 at scale G)

with ``v = m mod 2**vbits`` the polynomial variable, ``trunc`` the shifted
window of the product (low ``vbits`` bits dropped, carry from them ignored).
Then ``y = A >> (G - y_frac)`` is copied into the phase register ``R`` at bit
``pad`` and shifted right by ``sigma`` with classically controlled swaps.

Register budget (bits)::

    x 22 | f 11 | m 22 | coef w0+w1+w2 | A wA | B wB | P1 wP1 | P2 wP2 | R 41
    (+2 scratch for the flag chain)  ==  about 290 qubits
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import kickmix as km

from .invsqrt_model import MFRAC, X_BITS, Plan

ADDR_BITS = 9
DEG = 2
ACC_FRAC = 30  # fractional bits of the accumulator
Y_FRAC = 28  # the phase register holds y * 2**Y_FRAC
PHASE_BITS = 40  # bit j of the phase register is 2**(j - PHASE_BITS) turns
FIRST_PHASE_BIT = 2  # phase bits below this are under the 2**-24 tolerance


@dataclass(frozen=True)
class CircuitPlan:
    addr_bits: int = ADDR_BITS
    deg: int = DEG
    acc_frac: int = ACC_FRAC
    y_frac: int = Y_FRAC
    phase_bits: int = PHASE_BITS
    first_phase_bit: int = FIRST_PHASE_BIT

    @property
    def vbits(self) -> int:
        """Bits of ``m`` below the QROM address: the polynomial variable."""
        return MFRAC + 2 - self.addr_bits

    @property
    def name(self) -> str:
        return (
            f"invsqrt_a{self.addr_bits}_d{self.deg}_g{self.acc_frac}"
            f"_y{self.y_frac}_p{self.phase_bits}_f{self.first_phase_bit}"
        )


@dataclass(frozen=True)
class Layout:
    """Register widths implied by the coefficient table."""

    w2: int  # quadratic coefficient field (positive)
    w1: int  # linear coefficient field (two's complement)
    w0: int  # constant field
    wA: int  # accumulator
    wB: int
    wP1: int
    wP2: int

    @classmethod
    def of(cls, coef: np.ndarray, acc_frac: int) -> "Layout":
        c0 = int(coef[:, 0].max())
        c1 = int(-coef[:, 1].min())  # |c1| (c1 < 0)
        c2 = int(coef[:, 2].max())
        w2 = max(c2, 1).bit_length()
        w1 = max(c1, 1).bit_length() + 1  # two's complement
        w0 = max(c0, 1).bit_length() + 1
        wA = acc_frac + 1
        return cls(
            w2=w2,
            w1=w1,
            w0=w0,
            wA=wA,
            wB=w1,
            wP1=w2 + 1,
            wP2=w1 + 1,
        )

    @property
    def coef_width(self) -> int:
        return self.w2 + self.w1 + self.w0


def _plan(cp: CircuitPlan):
    """The classical :class:`Plan` that the circuit is a bit-exact implementation of."""
    return Plan(
        addr_bits=cp.addr_bits,
        deg=cp.deg,
        y_frac=cp.y_frac,
        acc_frac=cp.acc_frac,
        phase_bits=cp.phase_bits,
        first_phase_bit=cp.first_phase_bit,
    ).fit().debias()


def coefficient_table(cp: CircuitPlan) -> tuple[list[int], np.ndarray, Layout]:
    """QROM contents packed as ``c2 | |c1| << w2 | c0 << (w2 + wM)``."""
    model = _plan(cp)
    raw = model.coefficients()
    lay = model.layout()
    table = []
    for addr in range(model.n_regions):
        word = (
            (int(raw[addr, 2]) & ((1 << lay.w2) - 1))
            | ((-int(raw[addr, 1]) & ((1 << lay.wM) - 1)) << lay.w2)
            | ((int(raw[addr, 0]) & ((1 << lay.w0) - 1)) << (lay.w2 + lay.wM))
        )
        table.append(word)
    return table, raw, lay


def build(
    cp: CircuitPlan = CircuitPlan(), x_name: str = "x", debug: bool = False
) -> km.Circuit:
    table, _raw, lay = coefficient_table(cp)
    vbits = cp.vbits
    W = lay.wA

    b = km.CircuitBuilder()
    x = b.create_quantum_register(X_BITS, x_name)

    # ------------------------------------------------------------ exponent sigma
    f = b.alloc_qubits(11)
    p = b.alloc_qubits(1)
    run = b.alloc_qubits(1)
    b.x(run)
    for q in range(10, -1, -1):
        pair_or(b, x[2 * q], x[2 * q + 1], p)
        b.init_and(run, p, f[q])  # f[q] = "sigma == q"
        b.cx(f[q], run)  # run <- run and not p
        pair_or(b, x[2 * q], x[2 * q + 1], p, undo=True)

    # ---------------------------------------------------------------- m = x/4**s
    m = b.create_quantum_register(MFRAC + 2, "m") if debug else b.alloc_qubits(MFRAC + 2)
    for sigma in range(11):
        for i in range(MFRAC + 2):
            src = i + 2 * sigma - MFRAC
            if 0 <= src < X_BITS:
                b.cswap(f[sigma], x[src], m[i])

    # -------------------------------------------------------------- coefficients
    coef = b.alloc_qubits(lay.coef_width)
    cs2 = coef[0 : lay.w2]
    csM = coef[lay.w2 : lay.w2 + lay.wM]
    cs0 = coef[lay.w2 + lay.wM :]
    addr = m[vbits : vbits + cp.addr_bits]
    b.init_lookup(table=table, address=addr, target=coef)

    # ----------------------------------------------------------- Horner scheme
    #   t = |c1| - (c2 * v) >> vbits            (t > 0, wT bits)
    #   A = c0    - (t  * v) >> vbits           (A = y * 2**acc_frac)
    # Every intermediate stays non-negative, so no wrap-around can occur.
    v = m[0:vbits]
    t = b.alloc_qubits(lay.wT)
    A = b.create_quantum_register(lay.wA, "acc") if debug else b.alloc_qubits(lay.wA)

    b.iadd(csM, target=t)
    mul_into(b, cs2, v, t, vbits, undo=True)
    b.iadd(cs0, target=A)
    mul_into(b, t, v, A, vbits, undo=True)

    # --------------------------------------------------------------- phase bits
    ylo = cp.acc_frac - cp.y_frac
    n = lay.wA - ylo
    pad = cp.phase_bits + 1 - n
    R = (
        b.create_quantum_register(cp.phase_bits + 1, "R")
        if debug
        else b.alloc_qubits(cp.phase_bits + 1)
    )
    for i in range(n):
        b.cx(A[ylo + i], R[pad + i])
    for sigma in range(1, 11):
        for i in range(n):
            if pad + i - sigma >= cp.first_phase_bit:
                b.cswap(f[sigma], R[pad + i], R[pad + i - sigma])

    # ------------------------------------------------------------- phase kicks
    # Z rotations are diagonal, so they commute with the controlled swaps that
    # un-shift ``R`` below; applying them first phases the *normalised* value.
    for j in range(cp.first_phase_bit, cp.phase_bits):
        b.z_pow(R[j], 2.0 ** (j - cp.phase_bits + 1))

    # ---------------------------------------------------------------- uncompute
    # The kicks are diagonal, so they cannot change the computational basis state
    # and everything that produced it can be undone: un-shift, drop the copy into
    # ``R`` and then run the Horner chain backwards.  This leaves ``R`` clean.
    for sigma in range(10, 0, -1):
        for i in range(n - 1, -1, -1):
            if pad + i - sigma >= cp.first_phase_bit:
                b.cswap(f[sigma], R[pad + i], R[pad + i - sigma])
    for i in range(n - 1, -1, -1):
        b.cx(A[ylo + i], R[pad + i])
    mul_into(b, t, v, A, vbits)
    b.isub(cs0, target=A)
    mul_into(b, cs2, v, t, vbits)
    b.isub(csM, target=t)
    b.del_lookup(table=table, address=addr, target=coef)
    for name, reg in (("t", t), ("A", A), ("coef", coef)):
        if not debug or name != "A":
            b.free(reg)
    for sigma in range(10, -1, -1):
        for i in range(MFRAC + 2):
            src = i + 2 * sigma - MFRAC
            if 0 <= src < X_BITS:
                b.cswap(f[sigma], x[src], m[i])
    if not debug:
        b.free(m)
    for q in range(11):
        pair_or(b, x[2 * q], x[2 * q + 1], p)
        b.cx(f[q], run)
        b.del_and(run, p, f[q])
        pair_or(b, x[2 * q], x[2 * q + 1], p, undo=True)
    b.x(run)
    b.free(run)
    b.free(p)
    b.free(f)

    return b.finish_circuit()


def pair_or(b: km.CircuitBuilder, a, c, p, *, undo: bool = False) -> None:
    """``p <- a or c`` for a clean ``p`` (``a or c = not(not a and not c)``)."""
    if undo:
        b.x(p)
        b.x(a)
        b.x(c)
        b.del_and(a, c, p)
        b.x(c)
        b.x(a)
        return
    b.x(a)
    b.x(c)
    b.init_and(a, c, p)
    b.x(p)
    b.x(c)
    b.x(a)


def mul_into(
    b: km.CircuitBuilder, src, mult, target, low: int, *, undo: bool = False
) -> None:
    """``target +-= ((src * mult) >> low) mod 2**len(target)`` (shifted window).

    Each bit ``i`` of ``mult`` adds ``src`` shifted by ``i - low``; bits that would
    land below the window are dropped (that truncation is what the model models) and
    bits above it are dropped too, which is the modular reduction.
    """
    for i in range(len(mult)):
        j0 = max(0, low - i)
        if j0 >= len(src):
            continue
        dest = max(0, i - low)
        op = b.isub if undo else b.iadd
        op(src[j0:], target=target[dest:], control=mult[i])


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI helper
    import argparse
    import json
    import math

    from score.cost import BASELINES, cost_of, invsqrt_cost

    ap = argparse.ArgumentParser(description="build and cost the invsqrt circuit")
    ap.add_argument("--out", default=None, help="write the circuit to this .kmb file")
    ap.add_argument("--x-name", default="x")
    ap.add_argument("--skip-margin", action="store_true", help="skip the exhaustive check")
    args = ap.parse_args(argv)

    cp = CircuitPlan()
    circ = build(cp, x_name=args.x_name)
    cost = cost_of(circ)
    out = {
        "plan": cp.name,
        "layout": str(_plan(cp).layout()),
        "num_qubits": cost.num_qubits,
        "toffoli_like": cost.toffoli_like,
        "t_like": cost.t_like,
        "num_fine_rotations": cost.num_fine_rotations,
        "num_instructions": cost.num_instructions,
        "z_pow_levels": sorted(dict(cost.z_pow_by_level).items()),
    }
    if not args.skip_margin:
        from .invsqrt_model import exhaustive_margin

        worst, at, margin = exhaustive_margin(_plan(cp))
        c = invsqrt_cost(cost, math.pi * margin)
        # exact reference score: Q_ref * C_ref (the paper rounds 2,076,880 to 2.08e6)
        ref = BASELINES["invsqrt"]["num_qubits"] * BASELINES["invsqrt"]["c_published"]
        out |= {
            "worst_relative_error": worst,
            "worst_relative_error_log2": math.log2(worst),
            "worst_at_x": at,
            "phase_margin_turns": margin,
            "C": c,
            "score": cost.num_qubits * c,
            "ref_score": ref,
            "ratio": ref / (cost.num_qubits * c),
        }
    if args.out:
        circ.to_file(args.out)
        out["path"] = args.out
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
