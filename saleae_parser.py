"""
saleae_parser.py
----------------
Parses Saleae Logic 2 digital CSV exports.

Logic 2 exports digital data in one of two CSV shapes:

  * Long format (one row per edge, the usual default):
        Time [s], Channel 0, Channel 1, ...
        0.000000, 0, 0, ...
        0.003211, 1, 0, ...

  * Transition-only export (same shape, but only rows where something
    changes are present)

Both are a valid input; the parser just cares that the first column is a
monotonic timestamp in seconds and the remaining columns are 0/1 values.

For each probed channel it returns the list of (t_start, t_end) intervals
during which the line was HIGH - matching what our simulator produces for
the expected schedule.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass
class CaptureData:
    """Parsed logic-analyzer capture."""
    channels: dict[str, list[tuple[float, float]]]   # channel name -> HIGH intervals
    t_start: float
    t_end: float


def _sniff_float(s: str) -> float:
    """Robust float parsing for timestamp cells."""
    return float(s.strip())


def _sniff_bit(s: str) -> int:
    """Accept '0', '1', ' 0 ', '0.0', '1.0', 'True', 'False'."""
    s = s.strip().lower()
    if s in ("1", "1.0", "true", "high", "h"):
        return 1
    if s in ("0", "0.0", "false", "low", "l"):
        return 0
    # Fall back to float cast for weird locales.
    return 1 if float(s) >= 0.5 else 0


def _coalesce(
    intervals: list[tuple[float, float]],
    max_gap_s: float,
) -> list[tuple[float, float]]:
    """
    Merge intervals separated by a gap <= max_gap_s. The logic analyzer
    sometimes records tiny LOW blips during context switches; these are
    not real preemptions and should be treated as a single execution.
    """
    if not intervals:
        return []
    merged = [intervals[0]]
    for s, e in intervals[1:]:
        prev_s, prev_e = merged[-1]
        if s - prev_e <= max_gap_s:
            merged[-1] = (prev_s, e)
        else:
            merged.append((s, e))
    return merged


def parse_saleae_csv(
    path: str | Path,
    channel_map: dict[str, str],
    trigger_channel: str | None = None,
) -> CaptureData:
    """
    Parse a Saleae Logic 2 digital CSV export.

    Parameters
    ----------
    path : path to the CSV file.
    channel_map : maps the CSV column header (e.g. "Channel 0") to a
                  friendly task name (e.g. "tau_1"). Only columns listed
                  here are extracted.
    trigger_channel : if given, the timebase is shifted so t=0 aligns with
                      the first rising edge of that column. This makes the
                      captured schedule align with the simulator's t=0.
                      The trigger column is itself excluded from the output.
    """
    path = Path(path)
    with path.open(newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        header = [h.strip() for h in header]

        # Find the timestamp column and the data columns we care about.
        try:
            t_idx = header.index("Time [s]")
        except ValueError:
            # Saleae sometimes exports "Time(s)" or other variants.
            t_idx = 0

        col_indices: dict[str, int] = {}
        for csv_name, task_name in channel_map.items():
            if csv_name not in header:
                raise KeyError(
                    f"CSV column {csv_name!r} not found. "
                    f"Available columns: {header}"
                )
            col_indices[task_name] = header.index(csv_name)

        trigger_idx: int | None = None
        if trigger_channel is not None:
            if trigger_channel not in header:
                raise KeyError(
                    f"Trigger column {trigger_channel!r} not found. "
                    f"Available columns: {header}"
                )
            trigger_idx = header.index(trigger_channel)

        # Walk rows, tracking the last state of each channel. We record an
        # interval whenever a channel transitions HIGH -> LOW.
        prev_state: dict[str, int] = {name: 0 for name in col_indices}
        high_start: dict[str, float | None] = {name: None for name in col_indices}
        intervals: dict[str, list[tuple[float, float]]] = {
            name: [] for name in col_indices
        }

        trigger_t: float | None = None
        prev_trigger_state = 0

        first_t: float | None = None
        last_t = 0.0

        for row in reader:
            if not row:
                continue
            try:
                t = _sniff_float(row[t_idx])
            except ValueError:
                # Skip blank / comment rows.
                continue
            last_t = t
            if first_t is None:
                first_t = t

            # Handle trigger alignment.
            if trigger_idx is not None and trigger_t is None:
                trig_state = _sniff_bit(row[trigger_idx])
                if trig_state == 1 and prev_trigger_state == 0:
                    trigger_t = t
                prev_trigger_state = trig_state

            for name, idx in col_indices.items():
                state = _sniff_bit(row[idx])
                if state == 1 and prev_state[name] == 0:
                    high_start[name] = t
                elif state == 0 and prev_state[name] == 1 and high_start[name] is not None:
                    intervals[name].append((high_start[name], t))
                    high_start[name] = None
                prev_state[name] = state

        # Close any channel that was still HIGH at end of capture.
        for name in col_indices:
            if high_start[name] is not None:
                intervals[name].append((high_start[name], last_t))

    # Coalesce adjacent intervals separated by a gap smaller than the minimum
    # real preemption window. The logic analyzer often shows sub-millisecond
    # LOW blips during context switches (the task pin drops during the brief
    # moment another task is switched in for the tie-breaker check, then
    # bounces back). These are not real preemptions - they are artefacts of
    # the tick ISR. Merge anything separated by less than ~10 ms.
    _COALESCE_GAP_S = 0.010
    intervals = {
        name: _coalesce(ivs, _COALESCE_GAP_S)
        for name, ivs in intervals.items()
    }

    # Apply trigger alignment: shift everything so trigger_t becomes 0.
    if trigger_idx is not None:
        if trigger_t is None:
            raise RuntimeError(
                f"Trigger channel {trigger_channel!r} never went HIGH. "
                "Check your capture."
            )
        shift = trigger_t
        intervals = {
            name: [(s - shift, e - shift) for s, e in ivs]
            for name, ivs in intervals.items()
        }
        # Drop any interval that ends before t=0 (pre-trigger noise).
        intervals = {
            name: [(s, e) for s, e in ivs if e > 0]
            for name, ivs in intervals.items()
        }
        # Clip any interval that straddles t=0.
        intervals = {
            name: [(max(0.0, s), e) for s, e in ivs]
            for name, ivs in intervals.items()
        }
        t_start_out = 0.0
        t_end_out = last_t - shift
    else:
        t_start_out = first_t if first_t is not None else 0.0
        t_end_out = last_t

    return CaptureData(
        channels=intervals,
        t_start=t_start_out,
        t_end=t_end_out,
    )