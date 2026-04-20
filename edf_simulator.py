"""
edf_simulator.py
----------------
Computes the theoretical EDF schedule for a given task set.

Each task is described by its computation time C, relative deadline D, and
period T (all in seconds). The simulator runs a tick-level EDF schedule
over the hyperperiod (or a specified duration) and emits, per task, the
list of (start, end) intervals during which that task was executing.

The output is what the logic analyzer *would* capture on a perfect
scheduler with zero overhead, and serves as the reference against which
captured traces are compared.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import gcd
from typing import Iterable


@dataclass
class TaskSpec:
    """Static parameters for a periodic task."""
    name: str
    C: float   # computation time per job (seconds)
    D: float   # relative deadline (seconds)
    T: float   # period (seconds)
    phase: float = 0.0   # release phase of the first job (seconds)

    def utilization(self) -> float:
        return self.C / self.T


@dataclass
class _Job:
    """Runtime state of a single job (one release of a task)."""
    task: TaskSpec
    release: float        # absolute release time
    deadline: float       # absolute deadline
    remaining: float      # computation time left
    intervals: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class ScheduleResult:
    """Ideal schedule for each task, plus idle intervals."""
    intervals_by_task: dict[str, list[tuple[float, float]]]
    idle_intervals: list[tuple[float, float]]
    duration: float
    deadline_misses: list[tuple[str, float]]   # (task_name, missed_at_time)


def _lcm(a: int, b: int) -> int:
    return a * b // gcd(a, b)


def hyperperiod(tasks: Iterable[TaskSpec], tick_s: float) -> float:
    """Hyperperiod in seconds, computed in ticks to stay in integer math."""
    ticks = [max(1, round(t.T / tick_s)) for t in tasks]
    h = 1
    for n in ticks:
        h = _lcm(h, n)
    return h * tick_s


def simulate_edf(
    tasks: list[TaskSpec],
    duration: float | None = None,
    tick_s: float = 0.001,
) -> ScheduleResult:
    """
    Simulate an ideal (zero-overhead) EDF schedule.

    Tasks are scheduled at tick granularity `tick_s`. A tick is charged to
    whichever ready job has the earliest absolute deadline. Ties are broken
    by task name to keep output deterministic.

    If `duration` is None the simulation runs for the hyperperiod.
    """
    if duration is None:
        duration = hyperperiod(tasks, tick_s)

    n_ticks = round(duration / tick_s)

    # Active jobs, one entry per released-but-not-complete job.
    active: list[_Job] = []

    # Per-task "next release tick" bookkeeping.
    next_release = {t.name: round(t.phase / tick_s) for t in tasks}

    intervals_by_task: dict[str, list[tuple[float, float]]] = {
        t.name: [] for t in tasks
    }
    idle_intervals: list[tuple[float, float]] = []
    deadline_misses: list[tuple[str, float]] = []

    # Running-interval coalescing state:
    # `current` holds the task executing in the most recent tick(s).
    current_owner: str | None = None     # task name, or None for idle
    current_start_tick: int = 0

    def _close_interval(end_tick: int) -> None:
        if current_owner is None:
            idle_intervals.append(
                (current_start_tick * tick_s, end_tick * tick_s)
            )
        else:
            intervals_by_task[current_owner].append(
                (current_start_tick * tick_s, end_tick * tick_s)
            )

    for tick in range(n_ticks):
        now = tick * tick_s

        # 1. Release any jobs whose time has come.
        for t in tasks:
            rel_tick = next_release[t.name]
            if tick == rel_tick:
                active.append(
                    _Job(
                        task=t,
                        release=now,
                        deadline=now + t.D,
                        remaining=t.C,
                    )
                )
                next_release[t.name] = rel_tick + max(1, round(t.T / tick_s))

        # 2. Check for deadline misses among active jobs.
        for job in active:
            if job.remaining > 0 and now >= job.deadline:
                deadline_misses.append((job.task.name, now))

        # 3. Pick the ready job with the earliest deadline.
        #    Tie-break: match FreeRTOS's behavior of NOT preempting a running
        #    task when a newly-released task has an identical deadline. This
        #    mirrors how vListInsert places equal-valued new items AFTER
        #    existing ones, so the currently running task stays at list head.
        ready = [j for j in active if j.remaining > 0]
        if ready:
            # Find the minimum deadline.
            min_deadline = min(j.deadline for j in ready)
            tied = [j for j in ready if j.deadline == min_deadline]

            if len(tied) == 1:
                chosen = tied[0].task.name
            else:
                # Prefer to keep the currently running task if it's tied.
                if current_owner is not None and any(
                    j.task.name == current_owner for j in tied
                ):
                    chosen = current_owner
                else:
                    # No running task in the tie set - break ties by the
                    # order tasks were declared in the spec (earlier
                    # declarations win, approximating "first released").
                    tied.sort(
                        key=lambda j: next(
                            i for i, t in enumerate(tasks)
                            if t.name == j.task.name
                        )
                    )
                    chosen = tied[0].task.name
        else:
            chosen = None

        # 4. Coalesce: only record a boundary when owner changes.
        if tick == 0:
            current_owner = chosen
            current_start_tick = 0
        elif chosen != current_owner:
            _close_interval(tick)
            current_owner = chosen
            current_start_tick = tick

        # 5. Charge the tick to the chosen job.
        if chosen is not None:
            chosen_job = next(j for j in ready if j.task.name == chosen)
            chosen_job.remaining -= tick_s
            if chosen_job.remaining <= 1e-9:
                chosen_job.remaining = 0.0

    _close_interval(n_ticks)

    return ScheduleResult(
        intervals_by_task=intervals_by_task,
        idle_intervals=idle_intervals,
        duration=duration,
        deadline_misses=deadline_misses,
    )