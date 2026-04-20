"""
self_test.py
------------
Sanity check for the edf_checker toolchain. Synthesises fake Saleae CSV
captures from the simulator's own output, optionally perturbing them to
simulate jitter, missing jobs, or overruns, and verifies that the
comparator flags exactly the issues we introduced.

Run:
    python self_test.py
"""

from __future__ import annotations

import csv
import random
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from comparator import compare, format_report
from edf_simulator import simulate_edf
from saleae_parser import parse_saleae_csv
from test_specs import TEST_CASES


def _synthesize_csv(
    path: Path,
    channel_map_reverse: dict[str, str],
    intervals_by_task: dict[str, list[tuple[float, float]]],
    duration: float,
    tick: float = 0.001,
) -> None:
    """
    Write a synthetic Saleae-style CSV.
    channel_map_reverse maps task_name -> CSV column header.
    """
    # Emit a transition-only CSV: the first row at t=0 (all LOW), then
    # one row per edge.
    columns = list(channel_map_reverse.values())

    edges: list[tuple[float, str, int]] = []
    for task_name, ivs in intervals_by_task.items():
        col = channel_map_reverse[task_name]
        for s, e in ivs:
            edges.append((s, col, 1))
            edges.append((e, col, 0))

    # Include an end-of-capture marker so the parser knows duration.
    edges.sort()

    state = {c: 0 for c in columns}
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Time [s]"] + columns)
        w.writerow([f"{0.0:.6f}"] + [state[c] for c in columns])
        for t, col, v in edges:
            state[col] = v
            w.writerow([f"{t:.6f}"] + [state[c] for c in columns])
        # Final row marks end of capture.
        w.writerow([f"{duration:.6f}"] + [state[c] for c in columns])


def _jitter_intervals(
    intervals: dict[str, list[tuple[float, float]]],
    max_jitter_s: float,
    seed: int,
) -> dict[str, list[tuple[float, float]]]:
    rng = random.Random(seed)
    out: dict[str, list[tuple[float, float]]] = {}
    for name, ivs in intervals.items():
        perturbed = []
        for s, e in ivs:
            ds = rng.uniform(-max_jitter_s, max_jitter_s)
            de = rng.uniform(-max_jitter_s, max_jitter_s)
            perturbed.append((max(0.0, s + ds), max(s + ds + 1e-3, e + de)))
        out[name] = perturbed
    return out


def _drop_some(
    intervals: dict[str, list[tuple[float, float]]],
    task_name: str,
    drop_count: int,
) -> dict[str, list[tuple[float, float]]]:
    out = {k: list(v) for k, v in intervals.items()}
    if task_name in out:
        # Drop the last N intervals to simulate tasks going silent.
        out[task_name] = out[task_name][:-drop_count] if drop_count else out[task_name]
    return out


def _check(label: str, condition: bool) -> bool:
    mark = "PASS" if condition else "FAIL"
    print(f"  [{mark}] {label}")
    return condition


def run_self_test() -> int:
    any_failed = False

    for test_key in ("liu_layland", "rm_infeasible"):
        spec = TEST_CASES[test_key]
        print(f"\n=== self-test: {test_key} ===")

        # Reverse the channel map (task -> column) for CSV synthesis.
        reverse_map = {v: k for k, v in spec.channel_map.items()}

        expected = simulate_edf(spec.tasks, duration=spec.window_s)

        with TemporaryDirectory() as td:
            tdp = Path(td)

            # --- 1. perfect capture -> must PASS with 5 ms tol ---------
            perfect_csv = tdp / "perfect.csv"
            _synthesize_csv(perfect_csv, reverse_map,
                            expected.intervals_by_task, spec.window_s)
            cap = parse_saleae_csv(perfect_csv,
                                    channel_map=spec.channel_map)
            rep = compare(expected.intervals_by_task, cap.channels,
                          tolerance_s=0.005, window_end=spec.window_s)
            any_failed |= not _check("perfect capture passes at 5 ms tol",
                                     rep.passed())

            # --- 2. small jitter (+/- 1.5 ms) -> must PASS at 5 ms tol
            # Jitter is applied to both start and end independently, so
            # worst-case duration error is 2 * max_jitter. Stay under half
            # the tolerance to guarantee a pass.
            jittered = _jitter_intervals(expected.intervals_by_task,
                                         max_jitter_s=0.0015, seed=1)
            jitter_csv = tdp / "jitter.csv"
            _synthesize_csv(jitter_csv, reverse_map, jittered, spec.window_s)
            cap = parse_saleae_csv(jitter_csv, channel_map=spec.channel_map)
            rep = compare(expected.intervals_by_task, cap.channels,
                          tolerance_s=0.005, window_end=spec.window_s)
            any_failed |= not _check(
                "small jitter passes at 5 ms tol", rep.passed())

            # --- 3. large jitter (+/- 100 ms) -> must FAIL at 5 ms ----
            heavy = _jitter_intervals(expected.intervals_by_task,
                                      max_jitter_s=0.1, seed=2)
            heavy_csv = tdp / "heavy.csv"
            _synthesize_csv(heavy_csv, reverse_map, heavy, spec.window_s)
            cap = parse_saleae_csv(heavy_csv, channel_map=spec.channel_map)
            rep = compare(expected.intervals_by_task, cap.channels,
                          tolerance_s=0.005, window_end=spec.window_s)
            any_failed |= not _check(
                "heavy jitter fails at 5 ms tol", not rep.passed())

            # --- 4. drop last 2 jobs of one task -> must FAIL ---------
            first_task = spec.tasks[0].name
            dropped = _drop_some(expected.intervals_by_task, first_task, 2)
            drop_csv = tdp / "drop.csv"
            _synthesize_csv(drop_csv, reverse_map, dropped, spec.window_s)
            cap = parse_saleae_csv(drop_csv, channel_map=spec.channel_map)
            rep = compare(expected.intervals_by_task, cap.channels,
                          tolerance_s=0.010, window_end=spec.window_s)
            any_failed |= not _check(
                f"dropped {first_task} jobs are flagged as missing",
                len(rep.tasks[first_task].missing) == 2)

    print("\n" + ("=" * 60))
    print("self-test OVERALL:", "FAIL" if any_failed else "PASS")
    return 1 if any_failed else 0


if __name__ == "__main__":
    sys.exit(run_self_test())
