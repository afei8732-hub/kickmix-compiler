#!/usr/bin/env bash
# Reproducible CPU-only environment for kickmix-compiler.
#
#   bash scripts/setup_env.sh
#
# Creates ./.venv, fetches the pinned Qualtran/kickmix source, builds the
# kickmix pybind11 extension with 4 parallel jobs and installs it into the venv.
# Needs: uv, git, a C++20 compiler. No network access is needed after the clone.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"

QUATRAN_REPO="${QUATRAN_REPO:-https://github.com/quantumlib/Qualtran.git}"
QUATRAN_COMMIT="${QUATRAN_COMMIT:-f559b12af459e7e97e6c6c382434431c03b903c9}"
VENDOR="$HERE/vendor/Qualtran"
JOBS="${JOBS:-4}"   # the host is shared: never use more than 4 of 8 cores

echo "== 1/4 venv"
if [ ! -d .venv ]; then
  uv venv --python "${PYTHON_VERSION:-3.13}" .venv
fi
uv pip install --python .venv/bin/python "pybind11==2.12.0" setuptools wheel numpy pytest

echo "== 2/4 fetch Qualtran @ $QUATRAN_COMMIT"
if [ ! -d "$VENDOR/.git" ]; then
  mkdir -p vendor
  git clone --filter=blob:none --sparse "$QUATRAN_REPO" "$VENDOR"
fi
git -C "$VENDOR" sparse-checkout set kickmix docs/kickmix
git -C "$VENDOR" fetch --depth 1 origin "$QUATRAN_COMMIT" 2>/dev/null || true
git -C "$VENDOR" checkout -q "$QUATRAN_COMMIT"

echo "== 3/4 build the kickmix extension (this takes ~4-10 min on 4 cores)"
SP="$(ls -d "$HERE"/.venv/lib/python*/site-packages)"
if ! ls "$SP"/kickmix*.so >/dev/null 2>&1; then
  ( cd "$VENDOR/kickmix" && MAX_JOBS="$JOBS" "$HERE/.venv/bin/python" setup.py build_ext --inplace )
  cp "$VENDOR"/kickmix/kickmix*.so "$SP"/
fi

echo "== 4/4 sanity check"
.venv/bin/python - <<'PY'
import kickmix as km
c = km.Circuit("""
    X q0
    CCX q0 q1 q2
    Z_POW q2 0.25
""")
s = c.operation_statistics()
print("kickmix ok:", km.__file__)
print("  num_qubits:", c.num_qubits, "toffoli-like:", s.num_toffoli_like, "t-like:", s.num_t_like)
PY
echo "environment ready -> $HERE/.venv/bin/python"
