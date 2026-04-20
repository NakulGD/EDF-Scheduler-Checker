"""
plotter.py
----------
Renders a side-by-side timeline comparing the expected EDF schedule to
what was actually captured on the logic analyzer.

Each task gets two adjacent lanes:

    tau_1  EXPECTED   ______|----|______|----|______
    tau_1  ACTUAL     ______|----|______|--|________  *  * <- annotations

Matched intervals render as hollow bars, out-of-tolerance ones as filled
yellow, missing as red, and unexpected extras as orange. Vertical dashed
lines mark each task's deadlines for quick visual alignment.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt

if TYPE_CHECKING:
    from comparator import OverallReport
    from edf_simulator import ScheduleResult, TaskSpec


# Color palette. Matched intervals use the task's assigned hue so that the
# "expected" and "actual" rows are visually paired.
_TASK_COLORS = [
    "#4C8BF5",   # blue
    "#E8B51C",   # yellow
    "#F24E4E",   # coral
    "#35A362",   # green
    "#9B59B6",   # purple
    "#E67E22",   # orange
]
_MISSING_COLOR = "#C0392B"
_EXTRA_COLOR   = "#F39C12"
_OOT_COLOR     = "#F1C40F"


def plot_comparison(
    tasks: list["TaskSpec"],
    expected: "ScheduleResult",
    actual_by_task: dict[str, list[tuple[float, float]]],
    report: "OverallReport",
    duration: float,
    out_path: str,
    title: str = "EDF schedule verification",
) -> None:
    """Write a PNG with one expected+actual lane pair per task."""
    fig, ax = plt.subplots(figsize=(13, 1.1 * len(tasks) * 2 + 1.5))

    y_labels: list[str] = []
    lane_height = 0.8
    lane_gap = 0.2
    lane_pitch = lane_height + lane_gap

    # Build lanes from bottom to top so the first task appears at top.
    for i, task in enumerate(reversed(tasks)):
        color = _TASK_COLORS[(len(tasks) - 1 - i) % len(_TASK_COLORS)]

        # Lane 0: ACTUAL (lower)
        # Lane 1: EXPECTED (upper)
        y_actual   = (2 * i) * lane_pitch
        y_expected = (2 * i + 1) * lane_pitch

        # --- expected intervals --------------------------------------
        for s, e in expected.intervals_by_task.get(task.name, []):
            if s >= duration:
                break
            ax.add_patch(mpatches.Rectangle(
                (s, y_expected), min(e, duration) - s, lane_height,
                facecolor=color, alpha=0.35, edgecolor=color, linewidth=1.2,
            ))

        # --- actual intervals with per-interval coloring -------------
        task_report = report.tasks.get(task.name)
        matched  = task_report.matched if task_report else []
        missing  = task_report.missing if task_report else []
        extra    = task_report.extra   if task_report else []

        for m in matched:
            s, e = m.actual
            fc = color if m.within_tol else _OOT_COLOR
            ax.add_patch(mpatches.Rectangle(
                (s, y_actual), e - s, lane_height,
                facecolor=fc, alpha=0.85, edgecolor="black", linewidth=0.6,
            ))
        for s, e in extra:
            ax.add_patch(mpatches.Rectangle(
                (s, y_actual), e - s, lane_height,
                facecolor=_EXTRA_COLOR, alpha=0.85,
                edgecolor="black", linewidth=0.6,
            ))
        # Missing intervals are drawn on the EXPECTED lane with a red hatch
        # so the reader's eye is drawn to the gap in the ACTUAL lane below.
        for s, e in missing:
            ax.add_patch(mpatches.Rectangle(
                (s, y_expected), min(e, duration) - s, lane_height,
                facecolor="none", edgecolor=_MISSING_COLOR,
                linewidth=1.5, hatch="///",
            ))

        # --- deadline markers ---------------------------------------
        y_center = y_actual + lane_height / 2
        t = task.phase
        while t < duration:
            # Release arrow (up)
            ax.annotate("", xy=(t, y_actual - 0.05),
                        xytext=(t, y_actual - 0.35),
                        arrowprops=dict(arrowstyle="->", color=color, lw=1))
            # Deadline arrow (down)
            dl = t + task.D
            if dl <= duration:
                ax.annotate("", xy=(dl, y_expected + lane_height + 0.05),
                            xytext=(dl, y_expected + lane_height + 0.35),
                            arrowprops=dict(arrowstyle="->",
                                            color=color, lw=1, alpha=0.6))
            t += task.T

        y_labels.append((y_actual + lane_height / 2,   f"{task.name}  actual"))
        y_labels.append((y_expected + lane_height / 2, f"{task.name}  expected"))

    ax.set_xlim(0, duration)
    ax.set_ylim(-1.0, 2 * len(tasks) * lane_pitch + 1.0)
    ax.set_xlabel("time (s)")
    ax.set_yticks([y for y, _ in y_labels])
    ax.set_yticklabels([lbl for _, lbl in y_labels], fontsize=9)
    ax.grid(axis="x", linestyle=":", alpha=0.4)
    ax.set_title(
        f"{title}   "
        f"(tolerance = {report.tolerance_s * 1000:.1f} ms, "
        f"{'PASS' if report.passed() else 'FAIL'})"
    )

    legend_patches = [
        mpatches.Patch(facecolor="#4C8BF5", alpha=0.35, label="expected run"),
        mpatches.Patch(facecolor="#4C8BF5", alpha=0.85, label="actual run (in tol)"),
        mpatches.Patch(facecolor=_OOT_COLOR, label="out of tolerance"),
        mpatches.Patch(facecolor="none", edgecolor=_MISSING_COLOR,
                       hatch="///", label="missing"),
        mpatches.Patch(facecolor=_EXTRA_COLOR, label="extra"),
    ]
    ax.legend(handles=legend_patches, loc="upper right",
              fontsize=8, framealpha=0.9)

    fig.tight_layout()
    fig.savefig(out_path, dpi=130)
    plt.close(fig)
