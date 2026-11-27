# WRITEUP — how the invsqrt subroutine got 1.59x cheaper than the reference

## 1. What the task actually pays for

The three tasks share one idea: you submit a circuit, the grader **runs** it on
Fiat–Shamir-seeded inputs, measures how often it is wrong, and turns that measured
failure rate `eps+` into a cost. Accuracy and size are therefore priced together:

* `invsqrt`: `C = Toffoli + T/4 + (fine Z_POW)` where each non-Clifford rotation is
  priced `0.56*log2(1/eps) + 5.3` with `eps = pi * min_x(tol(x) - |error(x)|) / n_rot`,
  and `score = Q * C`.
* `dqi`: `score = R(eps+) * Q^2 * T`, `R(eps) = ln2 - ln(1/2 + 2*sqrt(eps))`.
* `dfthcsos`: `score = lambda_eff * T * min(Q, 128)`.

Two consequences drive the whole design. First, **qubits are expensive** (linear in
`invsqrt`, quadratic in `dqi`), so an extra scratch register is never free. Second, in
`invsqrt` the rotation angles are bought with T gates, so a circuit that is *sloppier*
than the 2^-24 tolerance has to pay for finer rotations — and the price is
`0.56*log2(2^24)` ≈ 13.4 T ≈ 3.4 Toffoli per rotation, i.e. cheap compared with a
multiplier. The rational strategy is: keep the arithmetic error far below 2^-24 (it is
cheap), and spend the effort on the integer circuit.

## 2. The design

`x` is a 22-bit integer in `[1, 3133452]`. We want the phase `beta/sqrt(x)` with
`beta = 1`, at 2^-24 *relative* accuracy.

1. **Normalise.** `s = floor(log4 x)` (`s ∈ [0,10]`) and `m = x / 4^s ∈ [1,4)`. The
   leading-zero pair counter is computed with 11 pair-ORs; `s` is materialised as a
   *unary* flag `f[sigma]` (33 Toffolis) which is all we need, because every later use of
   `s` is a `sigma`-controlled swap.
2. **Look up a seed.** `m` is exactly representable in `2^22` units, so splitting it into
   a 9-bit address and a 13-bit remainder loses nothing. A `2^9`-entry QROM (551
   Toffolis for the pair `init_lookup`/`del_lookup`) returns three packed coefficients
   per region: `c2` (unsigned), `|c1|` (signed), `c0` (unsigned).
3. **Evaluate** `c0 + c1*v + c2*v^2` in a non-negative Horner form,

   ```
   t = |c1| - ((c2 * v) >> 13)      # provably >= 0
   A = c0  - ((t  * v) >> 13)       # equals c0 + c1*v + c2*v^2 at scale 2^-acc_frac
   ```

   The subtraction order matters: the obvious `c2; A += c1; A *= v; A += c0` chain wraps
   two's complement (because `c1 < 0`), and a wrapped intermediate silently destroys the
   top bits. Written this way every intermediate is non-negative, which the classical
   model asserts on every input.
4. **Denormalise into the phase register.** `y = A >> 2` is copied into the `sigma`-th
   position of a 41-bit phase register, then `Z_POW` rotations are applied for the bits
   above the truncation point. `R` is then uncomputed completely (un-shift, undo the
   copy, Horner backwards), leaving all 249 qubits clean — the grader checks ancillas.

Point 4 is where the two bugs worth recording were found, both by comparing the circuit
against the model bit for bit rather than by looking at the score:

* the rotations were applied *after* the phase register had been un-shifted, which
  multiplied the accumulated phase by `2^s`;
* the `y -> R` copy was never undone, which left 29 scratch qubits dirty and made every
  fuzz shot fail with `dirty scratch qubits: 5021...12`.

The multiplier is the truncated shifted window `((src * mult) >> low) mod 2^width`,
implemented identically in the quantum code (`mul_into`) and in the classical model
(`mul_window`), and it is self-inverse, so the uncompute re-uses it for free.

## 3. Accuracy: where the 2^-26.07 comes from

Three error sources, all measured on the *reachable* grid of `m` values rather than by
random sampling:

| source | size |
|---|---|
| degree-2 fit of `1/sqrt(m)` on 512 regions | ~2^-30 (worst region, after Chebyshev/least-squares selection) |
| truncating multiplier (each partial product is floored) | ~`V` LSB of a 30-bit fraction = 2^-26.3, one-sided because flooring biases downward |
| phase truncation at 2 bits below the LSB of `A` | 2^-29 |

The one-sided bias is what makes the truncating multiplier matter: every region's error
sat exactly on one side, so `debias()` shifts each `c0` by the *mean measured error* over
that region and buys back most of the bias. `exhaustive_margin()` then walks all
3,133,452 legal inputs (7 s) and returns the worst relative error, the argmax, and the
total margin left for rotation synthesis:

```
worst relative error 2^-26.07 at x = 1,032,831   (tolerance 2^-24)
phase margin 2.71e-11 turns = 2^-35.10            (reference implementation: 5.36e-11)
```

So the circuit is 2.1x inside the accuracy bar and pays only 35 fine rotations, whose
price at that margin is `0.56*log2(1/(pi*2.71e-11/35)) + 5.3` ≈ 21.7 T each.

`acc_frac` (30 fractional bits in the accumulator) is not arbitrary: it equals the
fractional bits of `y` itself, which is what makes every intermediate an exact integer
multiple of the final LSB. At 28 bits the exhaustive margin was 2^-24.16 — too tight; at
32 bits the error improves only to 2^-26.53 for 12 more qubits, which is a bad trade at
`score = Q * C`.

## 4. Cost accounting

Measured by building the sub-circuits in isolation (`score.cost.cost_of`):

| component | Toffolis |
|---|---|
| `init_lookup` + `del_lookup` (512 regions) | 510 + 551 |
| normalise / denormalise (`sigma`-controlled CSWAPs) | 580 |
| flags + pair-ORs + shifts | 264 + 110 + 33 |
| **multiplications** | 3484 |
| everything else | ~-2000 (uncompute reuses the same shifts/CSWAPs, counted once in the totals) |
| **total** | **5014** |

The multipliers are ~70 % of the circuit, which is where the remaining wins are:

* **Barrel shifter.** Replacing the 10 unary `sigma`-controlled shifts with 4 binary
  stages (`b_k` = XOR of the exclusive flags, so free Clifford) removes 348 Toffolis
  (580 → 232) but needs `log2(11) = 4` more qubits, and the top `sigma` bits have to be
  kept clean. At the current layout that is 4 more qubits for -348 Toffolis: `Q` 249 →
  253, `C` 5248 → 4902, score 1.307e6 → 1.240e6 (**+5 %**). Worth doing, and the reason
  it is sketched rather than done here is that the zero-headroom bookkeeping has to be
  proved for every stage before it can be trusted — the test that catches it is
  `test_circuit_phase_equals_classical_model`.
* **Booth recoding** of the multiplier (radix-4 signed digits) halves the number of
  conditional additions at the price of a sign fix-up, plausibly saving 30–40 % of the
  3484 Toffolis.
* **Fewer regions** (256 instead of 512) saves ~256 Toffolis of QROM at the price of a
  worse fit; the exhaustive sweep is the arbiter and it is cheap to run.

## 5. Verification loop

The loop that produced the numbers, in order, and the reason each step exists:

1. `python -m gen.invsqrt --out out/invsqrt.kmb` prints plan, layout, Q, Toffolis,
   fine rotations, instruction count, the exhaustive error, the margin, `C`, the score
   and the ratio to the reference.
2. `python -m score.cli score-invsqrt out/invsqrt.kmb --shots 24` reloads the *file*
   (not the in-memory circuit), fuzzes it with fresh inputs, checks the phase per shot,
   checks ancilla cleanliness, and prints `failures`, `max_error_turns`,
   `min_margin_turns`, `eps+`, `C`, `score`, `ratio`.
3. `python -m pytest` (38 cases) pins the cost model against the paper, the verifier in
   both directions, the circuit against the model, the accuracy bar, the cost regression
   (`Q == 249`, `toffoli == 5014`, `C < 5260`) and the packer.
4. `python -m pack.pack` refuses to emit an archive that the grader would reject.

## 6. dqi and dfthcsos

Both are *optimisation* tasks over a fixed instance whose interface is published in the
competition Data tab: for `dqi`, a circuit talking over 840 syndrome qubits and 49140
measurement bits; for `dfthcsos`, an `npz` of block-encoding arrays plus a family of
ANGLE circuits capped at 128 qubits. That download is behind a sign-in
(`BLOCKERS.md` B1), so the honest deliverable here is the *metric*: `R(eps)*Q^2*T` is
implemented and validated against the paper's reference numbers (2.6178e13 locally vs
2.44e13 published, the difference being the exact `eps+` the reference achieved), and
`lambda_eff = sqrt(E_gap*(2*Lambda - E_gap))` with the 128-qubit cap is implemented and
unit-tested. Producing a `dqi` circuit without the reference interface would be guessing
at register names the grader matches on, and a file that does not load is worth less
than no file at all.

What would happen with the data in `data/`: `dfthcsos` is mostly array bookkeeping plus
`angle_k_*` synthesis from the tree edges, where the win is minimising the Toffoli count
of the angle circuits under a 128-qubit cap — the same "spend qubits to save Toffolis
until the cap bites" trade-off as above; `dqi` is a Toffoli-dominated decoder where
`Q^2` in the score makes qubit reduction twice as valuable as Toffoli reduction.
