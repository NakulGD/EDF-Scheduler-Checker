"""
test_specs.py
-------------
Machine-readable definitions of the same EDF test cases compiled into
main.c. Each spec lists the tasks (C, D, T, phase) so the simulator can
produce the expected schedule, plus the GPIO/channel mapping so the
captured CSV can be interpreted correctly.

Keep this file in sync with the EDF_TEST_CASE ids in main.c.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from edf_simulator import TaskSpec


@dataclass
class TestCaseSpec:
    name: str
    description: str
    tasks: list[TaskSpec]
    # Map CSV column header (from Saleae) -> task name in the spec.
    channel_map: dict[str, str] = field(default_factory=dict)
    # Suggested observation window (seconds); None = hyperperiod.
    window_s: float | None = None


# Default Saleae column names - adjust if your export uses different headers.
# Saleae Logic 2 exports digital channels as "Channel 0", "Channel 1", ...
# The mapping below assumes the main.c pin assignments:
#       PIN_TAU_1 = GPIO 2 -> Channel 2
#       PIN_TAU_2 = GPIO 4 -> Channel 4
#       PIN_TAU_3 = GPIO 5 -> Channel 5
#       PIN_IDLE  = GPIO 3 -> Channel 3
# Edit the left-hand strings if your Saleae CSV uses different headers.

TEST_CASES: dict[str, TestCaseSpec] = {

    "liu_layland": TestCaseSpec(
        name="TEST_LIU_LAYLAND",
        description="Classic Liu & Layland 3-task set, U = 0.917",
        tasks=[
            TaskSpec(name="Task 1", C=2.0, D=4.0, T=6.0, phase=0.0),
            TaskSpec(name="Task 2", C=2.0, D=5.0, T=8.0, phase=0.0),
            TaskSpec(name="Task 3", C=3.0, D=7.0, T=9.0, phase=0.0),
        ],
        channel_map={
            "Task 1": "Task 1",
            "Task 2": "Task 2",
            "Task 3": "Task 3",
        },
        window_s=72.0,   # hyperperiod = lcm(6,8,9) = 72
    ),

    "rm_infeasible": TestCaseSpec(
        name="TEST_RM_INFEASIBLE",
        description="RM-infeasible but EDF-feasible 2-task set, U = 0.971",
        tasks=[
            TaskSpec(name="tau_A", C=2.0, D=5.0, T=5.0, phase=0.0),
            TaskSpec(name="tau_B", C=4.0, D=7.0, T=7.0, phase=0.0),
        ],
        channel_map={
            "Channel 2": "tau_A",
            "Channel 4": "tau_B",
        },
        window_s=35.0,   # hyperperiod = 35
    ),

    "admission": TestCaseSpec(
        name="TEST_ADMISSION",
        description="Admission control: middle task rejected",
        tasks=[
            TaskSpec(name="tau_X", C=3.0, D=5.0, T=5.0, phase=0.0),
            TaskSpec(name="tau_Z", C=1.0, D=5.0, T=5.0, phase=0.0),
        ],
        channel_map={
            "Channel 2": "tau_X",
            "Channel 5": "tau_Z",
        },
        window_s=30.0,
    ),

    "late_preempt": TestCaseSpec(
        name="TEST_LATE_PREEMPT",
        description="Late-arriving earlier-deadline task preempts a long job",
        tasks=[
            # tau_long is admitted at t=0 and has a very late deadline.
            TaskSpec(name="tau_long",  C=5.0, D=20.0, T=20.0, phase=0.0),
            # tau_short is admitted at t=2s; its deadline (t=7s) is earlier
            # than tau_long's (t=20s), so it preempts.
            TaskSpec(name="tau_short", C=1.0, D=5.0,  T=5.0,  phase=2.0),
        ],
        channel_map={
            "Channel 2": "tau_long",
            "Channel 4": "tau_short",
        },
        window_s=30.0,
    ),

    # TEST_DYNAMIC and TEST_OVERRUN are harder to validate via pure schedule
    # matching - overrun deliberately violates the declared budget, and the
    # dynamic test changes the task set mid-run. They remain in main.c for
    # manual/visual inspection; not included here by design.
}
