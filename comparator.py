"""
comparator.py
-------------
Compares an expected EDF schedule (from the simulator) against an actual
capture (from the Saleae parser) and produces a pass/fail report.

Three classes of discrepancy are reported:

  * Missing intervals  - expected the task to run but it didn't.
  * Extra intervals    - the task ran when it shouldn't have.
  * Misaligned edges   - the task ran at roughly the right time but with
                         timing error beyond tolerance.

Per-task jitter statistics (start-edge and duration deviation) are
collected for all matched intervals and reported alongside the diffs.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field


# A single matched pair (expected -> actual) plus its deviation.
@dataclass
class MatchedPair:
    expected: tuple[float, float]
    actual:   tuple[float, float]
    start_dev: float       # actual_start - expected_start (seconds)
    dur_dev:   float       # actual_duration - expected_duration (seconds)
    within_tol: bool


@dataclass
class TaskReport:
    name: str
    matched:  list[MatchedPair] = field(default_factory=list)
    missing:  list[tuple[float, float]] = field(default_factory=list)
    extra:    list[tuple[float, float]] = field(default_factory=list)

    def start_jitter_stats(self) -> dict[str, float]:
        devs = [abs(m.start_dev) for m in self.matched]
        if not devs:
            return {"count": 0, "mean": 0.0, "max": 0.0, "stdev": 0.0}
        return {
            "count": len(devs),
            "mean":  statistics.fmean(devs),
            "max":   max(devs),
            "stdev": statistics.pstdev(devs) if len(devs) > 1 else 0.0,
        }

    def duration_jitter_stats(self) -> dict[str, float]:
        devs = [abs(m.dur_dev) for m in self.matched]
        if not devs:
            return {"count": 0, "mean": 0.0, "max": 0.0, "stdev": 0.0}
        return {
            "count": len(devs),
            "mean":  statistics.fmean(devs),
            "max":   max(devs),
            "stdev": statistics.pstdev(devs) if len(devs) > 1 else 0.0,
        }

    def passed(self) -> bool:
        return (
            not self.missing
            and not self.extra
            and all(m.within_tol for m in self.matched)
        )


@dataclass
class OverallReport:
    tasks: dict[str, TaskReport]
    tolerance_s: float

    def passed(self) -> bool:
        return all(r.passed() for r in self.tasks.values())


def _compare_one_task(
    name: str,
    expected: list[tuple[float, float]],
    actual: list[tuple[float, float]],
    tol_s: float,
    window_end: float,
) -> TaskReport:
    """
    Greedy matcher: walks both sequences in parallel, pairing expected[i]
    with the first actual interval whose start is within `tol_s` of
    expected[i]'s start.

    Anything in `expected` that doesn't find a partner becomes a `missing`.
    Anything in `actual` that wasn't paired becomes an `extra`.
    """
    report = TaskReport(name=name)

    # Copy + sort defensively.
    exp = sorted(expected)
    act = sorted(actual)

    # Only consider expected intervals that fall inside the capture window.
    # An expected interval ending after the capture is truncated, not missing.
    exp = [(s, e) for s, e in exp if s < window_end]

    i = j = 0
    while i < len(exp) and j < len(act):
        es, ee = exp[i]
        as_, ae = act[j]

        if as_ < es - tol_s:
            # actual started well before any expected interval we're considering
            report.extra.append((as_, ae))
            j += 1
            continue

        if as_ > es + tol_s:
            # actual is too far after this expected -> expected is missing
            report.missing.append((es, ee))
            i += 1
            continue

        # Within tolerance of each other -> pair them up.
        start_dev = as_ - es
        dur_dev   = (ae - as_) - (ee - es)
        within = abs(start_dev) <= tol_s and abs(dur_dev) <= tol_s
        report.matched.append(
            MatchedPair(
                expected=(es, ee),
                actual=(as_, ae),
                start_dev=start_dev,
                dur_dev=dur_dev,
                within_tol=within,
            )
        )
        i += 1
        j += 1

    # Remaining expected -> missing. Remaining actual -> extra.
    while i < len(exp):
        report.missing.append(exp[i])
        i += 1
    while j < len(act):
        report.extra.append(act[j])
        j += 1

    return report


def compare(
    expected_by_task: dict[str, list[tuple[float, float]]],
    actual_by_task:   dict[str, list[tuple[float, float]]],
    tolerance_s: float,
    window_end: float,
) -> OverallReport:
    """
    Compare expected vs actual schedules for every task, using a uniform
    tolerance. Any task present in `expected` but missing from `actual`
    gets a report full of `missing` entries.
    """
    reports: dict[str, TaskReport] = {}
    for name, exp in expected_by_task.items():
        act = actual_by_task.get(name, [])
        reports[name] = _compare_one_task(
            name, exp, act, tolerance_s, window_end
        )

    # Surface any unexpected tasks (present in capture but not in spec).
    for name in actual_by_task:
        if name not in reports:
            rep = TaskReport(name=name)
            rep.extra = list(actual_by_task[name])
            reports[name] = rep

    return OverallReport(tasks=reports, tolerance_s=tolerance_s)


def format_report(report: OverallReport) -> str:
    """Return a human-readable, fixed-width text summary."""
    lines: list[str] = []
    lines.append("=" * 78)
    lines.append(
        f"EDF SCHEDULE VERIFICATION   "
        f"tolerance = {report.tolerance_s * 1000:.1f} ms   "
        f"overall = {'PASS' if report.passed() else 'FAIL'}"
    )
    lines.append("=" * 78)

    for name, task_report in report.tasks.items():
        verdict = "PASS" if task_report.passed() else "FAIL"
        lines.append("")
        lines.append(f"[{name}]  {verdict}")

        s_stats = task_report.start_jitter_stats()
        d_stats = task_report.duration_jitter_stats()
        lines.append(
            f"  matched jobs   : {s_stats['count']}"
            f"   missing : {len(task_report.missing)}"
            f"   extra : {len(task_report.extra)}"
        )
        if s_stats["count"]:
            lines.append(
                f"  start-edge jitter : "
                f"mean={s_stats['mean'] * 1000:6.2f} ms  "
                f"max={s_stats['max'] * 1000:6.2f} ms  "
                f"stdev={s_stats['stdev'] * 1000:6.2f} ms"
            )
            lines.append(
                f"  duration jitter   : "
                f"mean={d_stats['mean'] * 1000:6.2f} ms  "
                f"max={d_stats['max'] * 1000:6.2f} ms  "
                f"stdev={d_stats['stdev'] * 1000:6.2f} ms"
            )

        if task_report.missing:
            lines.append(f"  MISSING jobs (expected but not observed):")
            for s, e in task_report.missing[:5]:
                lines.append(f"      expected to run {s:7.3f} s -> {e:7.3f} s")
            if len(task_report.missing) > 5:
                lines.append(f"      ... and {len(task_report.missing) - 5} more")

        if task_report.extra:
            lines.append(f"  EXTRA jobs (observed but not expected):")
            for s, e in task_report.extra[:5]:
                lines.append(f"      observed {s:7.3f} s -> {e:7.3f} s")
            if len(task_report.extra) > 5:
                lines.append(f"      ... and {len(task_report.extra) - 5} more")

        out_of_tol = [m for m in task_report.matched if not m.within_tol]
        if out_of_tol:
            lines.append(f"  OUT-OF-TOLERANCE jobs:")
            for m in out_of_tol[:5]:
                lines.append(
                    f"      expected {m.expected[0]:7.3f} s "
                    f"-> observed {m.actual[0]:7.3f} s "
                    f"(dstart={m.start_dev * 1000:+7.2f} ms, "
                    f"ddur={m.dur_dev * 1000:+7.2f} ms)"
                )
            if len(out_of_tol) > 5:
                lines.append(f"      ... and {len(out_of_tol) - 5} more")

    lines.append("")
    lines.append("=" * 78)
    return "\n".join(lines)
