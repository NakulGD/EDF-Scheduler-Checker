#!/usr/bin/env python3
"""
verify_edf.py
-------------
Command-line driver: pick a test case, feed it a Saleae CSV export,
get a pass/fail summary and a diff plot.

Usage:
    python verify_edf.py <test_case> <capture.csv> [options]

Examples:
    python verify_edf.py liu_layland capture.csv
    python verify_edf.py rm_infeasible capture.csv --tolerance 20
    python verify_edf.py liu_layland capture.csv --trigger "Channel 6"

Options:
    --tolerance MS       Timing tolerance in milliseconds (default 50).
    --trigger COL        Saleae column name whose first rising edge is t=0.
                         If omitted, the CSV's own t=0 is used.
    --window S           Override the observation window (seconds).
    --plot PATH          Where to write the comparison plot
                         (default: <test_case>_diff.png in cwd).
    --no-plot            Skip plot generation.
    --list               Print available test cases and exit.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from comparator import compare, format_report
from edf_simulator import simulate_edf
from plotter import plot_comparison
from saleae_parser import parse_saleae_csv
from test_specs import TEST_CASES


def _list_tests() -> None:
    print("Available test cases:")
    for key, spec in TEST_CASES.items():
        print(f"  {key:20s} {spec.description}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verify a FreeRTOS EDF capture against the ideal schedule.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("test_case", nargs="?", help="Test case id (see --list).")
    ap.add_argument("csv",       nargs="?", help="Path to Saleae CSV export.")
    ap.add_argument("--tolerance", type=float, default=50.0,
                    help="Timing tolerance in milliseconds (default 50).")
    ap.add_argument("--trigger", default=None,
                    help="CSV column name whose first rising edge is t=0.")
    ap.add_argument("--offset", type=float, default=0.0,
                    help="Shift captured intervals by this many seconds "
                         "(positive = earlier). Useful when you forgot the "
                         "trigger pin and need to realign manually.")
    ap.add_argument("--auto-offset", action="store_true",
                    help="Auto-align by shifting so the first observed "
                         "interval starts at its first expected start time.")
    ap.add_argument("--window", type=float, default=None,
                    help="Observation window in seconds "
                         "(default: hyperperiod from the spec).")
    ap.add_argument("--plot", default=None,
                    help="Output path for the comparison plot.")
    ap.add_argument("--no-plot", action="store_true",
                    help="Skip plot generation.")
    ap.add_argument("--list", action="store_true",
                    help="List available test cases and exit.")
    args = ap.parse_args(argv)

    if args.list or args.test_case is None:
        _list_tests()
        return 0 if args.list else 2

    if args.csv is None:
        ap.error("missing csv argument")

    if args.test_case not in TEST_CASES:
        print(f"Unknown test case {args.test_case!r}", file=sys.stderr)
        _list_tests()
        return 2

    spec = TEST_CASES[args.test_case]
    window = args.window if args.window is not None else spec.window_s
    tol_s = args.tolerance / 1000.0

    # --- expected schedule ---------------------------------------------
    print(f"[1/3] simulating ideal schedule for {spec.name}...")
    expected = simulate_edf(spec.tasks, duration=window)
    total_expected_intervals = sum(
        len(v) for v in expected.intervals_by_task.values()
    )
    print(f"      {total_expected_intervals} expected intervals across "
          f"{len(spec.tasks)} tasks over {window:.1f} s")

    # --- actual capture ------------------------------------------------
    print(f"[2/3] parsing capture {args.csv}...")
    capture = parse_saleae_csv(
        args.csv,
        channel_map=spec.channel_map,
        trigger_channel=args.trigger,
    )
    total_actual_intervals = sum(len(v) for v in capture.channels.values())
    print(f"      captured {total_actual_intervals} HIGH intervals, "
          f"t = [{capture.t_start:.3f}, {capture.t_end:.3f}] s")

    # --- optional re-alignment ----------------------------------------
    shift = args.offset
    if args.auto_offset:
        # Find the earliest observed interval across all probed channels,
        # then find the earliest expected interval across all tasks, and
        # compute the shift that would align them.
        earliest_observed = min(
            (ivs[0][0] for ivs in capture.channels.values() if ivs),
            default=None,
        )
        earliest_expected = min(
            (ivs[0][0] for ivs in expected.intervals_by_task.values() if ivs),
            default=None,
        )
        if earliest_observed is not None and earliest_expected is not None:
            shift = earliest_observed - earliest_expected
            print(f"      auto-offset computed: {shift * 1000:.1f} ms "
                  f"(earliest observed {earliest_observed:.3f} s -> "
                  f"expected {earliest_expected:.3f} s)")

    if shift != 0.0:
        print(f"      shifting captured intervals by -{shift * 1000:.1f} ms")
        capture.channels = {
            name: [(max(0.0, s - shift), max(0.0, e - shift)) for s, e in ivs]
            for name, ivs in capture.channels.items()
        }

    # --- compare + report ---------------------------------------------
    print(f"[3/3] comparing (tolerance = {args.tolerance:.1f} ms)...")
    report = compare(
        expected_by_task=expected.intervals_by_task,
        actual_by_task=capture.channels,
        tolerance_s=tol_s,
        window_end=min(window, capture.t_end),
    )

    print()
    print(format_report(report))

    # --- plot ---------------------------------------------------------
    if not args.no_plot:
        out_plot = args.plot or f"{args.test_case}_diff.png"
        print(f"writing plot -> {out_plot}")
        plot_comparison(
            tasks=spec.tasks,
            expected=expected,
            actual_by_task=capture.channels,
            report=report,
            duration=min(window, capture.t_end),
            out_path=out_plot,
            title=spec.name,
        )

    return 0 if report.passed() else 1


if __name__ == "__main__":
    raise SystemExit(main())