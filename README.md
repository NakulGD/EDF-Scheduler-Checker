# EDF Schedule Checker

A small tool that compares a FreeRTOS EDF scheduler capture (exported from
Saleae Logic 2 as CSV) against the theoretical ideal schedule for the same
task set, and reports pass/fail with jitter statistics and a diff plot.

The expected schedule is computed by an EDF simulator that runs at 1 ms
tick granularity over the hyperperiod. Each captured HIGH interval on a
probed channel is greedily matched to the nearest expected interval within
a configurable tolerance. Anything that doesn't match is flagged as missing,
extra, or out-of-tolerance.

## Files

| File                 | Purpose                                             |
|----------------------|-----------------------------------------------------|
| `edf_simulator.py`   | Pure-Python EDF simulator producing expected traces |
| `saleae_parser.py`   | Parses Saleae Logic 2 CSV exports                   |
| `comparator.py`      | Matches actual vs expected intervals                |
| `plotter.py`         | Renders side-by-side comparison plots (matplotlib)  |
| `test_specs.py`      | Ground-truth task parameters (mirrors `main.c`)     |
| `verify_edf.py`      | CLI entry point                                     |
| `self_test.py`       | Self-test that exercises the whole toolchain        |

## Usage

### 1. Capture the waveform

In Saleae Logic 2, capture the GPIOs assigned in `main.c`:

- Channel 2 -> tau_1 (PIN_TAU_1 = GPIO 2)
- Channel 4 -> tau_2 (PIN_TAU_2 = GPIO 4)
- Channel 5 -> tau_3 (PIN_TAU_3 = GPIO 5)
- Channel 3 -> idle  (PIN_IDLE  = GPIO 3)

Add a trigger pin in `main.c` as described in the testing notes and wire
it to a free channel. The script aligns t=0 to the first rising edge of
that channel.

Export the capture: **File -> Export Data -> CSV**, default settings.

### 2. Run the checker

    python verify_edf.py liu_layland capture.csv

For a different tolerance (e.g. 10 ms):

    python verify_edf.py liu_layland capture.csv --tolerance 10

With trigger alignment (assuming Channel 6 is the trigger pin):

    python verify_edf.py liu_layland capture.csv --trigger "Channel 6"

List available test cases:

    python verify_edf.py --list

### 3. Interpret the output

A successful run prints something like:

    [tau_1]  PASS
      matched jobs   : 12   missing : 0   extra : 0
      start-edge jitter : mean=  1.01 ms  max=  1.89 ms  stdev=  0.43 ms
      duration jitter   : mean=  1.32 ms  max=  3.22 ms  stdev=  1.05 ms

The jitter numbers are the expected by-product of the kernel's critical
sections (mentioned in the textbook as "slight overall delay due to
inaccurate tick count"). On a Pico at 1 kHz tick rate, a few milliseconds
of jitter is normal and does not indicate a scheduling bug.

Failures print which jobs went missing, which jobs ran unexpectedly, and
which matched but exceeded tolerance. The plot shows the same data
visually: red hatched boxes are missing jobs, orange boxes are extras,
and yellow boxes are out-of-tolerance matches.

### 4. Self-test

    python self_test.py

Generates synthetic perfect, jittered, and deliberately-broken captures
and verifies the comparator flags exactly the issues that were introduced.
Useful after modifying any of the checker modules.

## Tolerance recommendations

- **1-5 ms**: tight. Will flag every critical-section-induced delay.
  Only use if you've instrumented the kernel to reduce tick jitter.
- **10-30 ms**: reasonable default for a stock FreeRTOS + Pico setup.
- **50-100 ms**: lenient. Useful for sanity checks while you're still
  debugging and want to ignore small timing artefacts.

## Notes on specific test cases

- **liu_layland** and **rm_infeasible** produce repeating periodic patterns
  and are the easiest to validate automatically.
- **admission** only schedules the tasks that were accepted (tau_X and
  tau_Z); tau_Y never appears.
- **late_preempt** has a phase offset on tau_short - the spec models this
  by giving tau_short `phase=2.0`.
- **TEST_DYNAMIC** and **TEST_OVERRUN** are intentionally not covered here -
  they involve run-time changes or deliberate budget violations that don't
  have a simple ideal trace to compare against. Inspect those visually.
