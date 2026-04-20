"""
demo.py
-------
End-to-end smoke test of the CLI tool. Synthesises a realistic jittered
capture and runs verify_edf.py against it.
"""

from __future__ import annotations

import random
import subprocess
import sys
from pathlib import Path

from edf_simulator import simulate_edf
from self_test import _synthesize_csv
from test_specs import TEST_CASES


def main() -> int:
    spec = TEST_CASES["liu_layland"]
    reverse_map = {v: k for k, v in spec.channel_map.items()}
    expected = simulate_edf(spec.tasks, duration=spec.window_s)

    # Realistic perturbation: +/- 2 ms jitter (well within 20 ms tolerance).
    rng = random.Random(42)
    perturbed = {}
    for name, ivs in expected.intervals_by_task.items():
        perturbed[name] = [
            (s + rng.uniform(-0.002, 0.002),
             e + rng.uniform(-0.002, 0.002))
            for s, e in ivs
        ]

    out_csv = Path("demo_capture.csv")
    _synthesize_csv(out_csv, reverse_map, perturbed, spec.window_s)
    print(f"synthesised demo capture -> {out_csv}")
    print()

    result = subprocess.run(
        [sys.executable, "verify_edf.py",
         "liu_layland", str(out_csv),
         "--tolerance", "20",
         "--plot", "demo_plot.png"],
        cwd=Path(__file__).parent,
    )
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
