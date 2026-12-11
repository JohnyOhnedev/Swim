"""Data model, time formatting, and CSV/Excel/JSON persistence for the Swim Timer app."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

try:
    import openpyxl  # type: ignore
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore

    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

VALID_STATUSES = ("Pending", "Finished", "DNS", "DNF", "DQ")

_TIME_PATTERN = re.compile(r"^\s*(?:(\d+):)?(\d{1,2})(?:\.(\d{1,3}))?\s*$")


@dataclass
class Participant:
    """Represents a single participant entry in a swimming competition."""

    bib: str
    name: str
    team: str = ""
    age_group: str = "Open"
    event: str = "50m Freestyle"
    heat: int = 1
    lane: int = 1
    time_ms: Optional[int] = None
    status: str = "Pending"

    def formatted_time(self) -> str:
        """Return the participant's time formatted as MM:SS.cc, or status/dash."""
        if self.status in ("DNS", "DNF", "DQ"):
            return self.status
        if self.time_ms is None:
            return "--:--.--"
        return format_ms(self.time_ms)


def format_ms(ms: int) -> str:
    """Format milliseconds as MM:SS.cc (centiseconds, FINA/World Aquatics display)."""
    if ms < 0:
        ms = 0
    total_cs = ms // 10
    cs = total_cs % 100
    total_sec = total_cs // 100
    sec = total_sec % 60
    minutes = total_sec // 60
    return f"{minutes:02d}:{sec:02d}.{cs:02d}"


def format_ms_precise(ms: int) -> str:
    """Format milliseconds as MM:SS.mmm (thousandths precision)."""
    if ms < 0:
        ms = 0
    milli = ms % 1000
    total_sec = ms // 1000
    sec = total_sec % 60
    minutes = total_sec // 60
    return f"{minutes:02d}:{sec:02d}.{milli:03d}"


def parse_time_input(raw: str) -> Optional[int]:
    """Parse a user-entered time string (MM:SS.cc, SS.cc, or raw ms) into milliseconds.

    Returns None for empty strings; raises ValueError on invalid format.
    """
    text = raw.strip()
    if not text or text in ("--:--.--", "-"):
        return None

    # Allow pure integer milliseconds if >= 1000 and no punctuation
    if text.isdigit() and len(text) >= 4:
        return int(text)

    match = _TIME_PATTERN.match(text)
    if not match:
        raise ValueError(
            f"Invalid time '{raw}'. Use MM:SS.cc (e.g. 01:05.32) or SS.cc (e.g. 28.45)."
        )

    minutes = int(match.group(1) or 0)
    seconds = int(match.group(2))
    frac_str = match.group(3) or "0"
    if len(frac_str) == 1:
        ms_part = int(frac_str) * 100
    elif len(frac_str) == 2:
        ms_part = int(frac_str) * 10
    else:
        ms_part = int(frac_str[:3])

    if match.group(1) is not None and seconds >= 60:
        raise ValueError("Seconds must be less than 60 when minutes are specified.")

    return (minutes * 60 + seconds) * 1000 + ms_part


def _safe_int(val: object, default: int = 1) -> int:
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def _normalize_row(row: dict) -> Optional[Participant]:
    """Convert a flexible dict row (from CSV/Excel) into a Participant."""
    lowered = {str(k).strip().lower().replace(" ", "_"): v for k, v in row.items() if k is not None}

    name = str(
        lowered.get("name")
        or lowered.get("participant")
        or lowered.get("swimmer")
        or lowered.get("full_name")
        or ""
    ).strip()
    if not name:
        return None

    bib = str(lowered.get("bib") or lowered.get("id") or lowered.get("number") or "").strip()
    team = str(lowered.get("team") or lowered.get("club") or lowered.get("school") or "").strip()
    age_group = str(
        lowered.get("age_group") or lowered.get("category") or lowered.get("division") or "Open"
    ).strip() or "Open"
    event = str(lowered.get("event") or lowered.get("stroke") or lowered.get("race") or "50m Freestyle").strip() or "50m Freestyle"
    heat = _safe_int(lowered.get("heat"), 1)
    lane = _safe_int(lowered.get("lane"), 1)

    raw_status = str(lowered.get("status") or "").strip()
    status = raw_status if raw_status in VALID_STATUSES else "Pending"

    time_ms: Optional[int] = None
    raw_ms = lowered.get("time_ms")
    raw_time = lowered.get("time") or lowered.get("result")
    if raw_ms is not None and str(raw_ms).strip() != "":
        time_ms = _safe_int(raw_ms, -1)
        if time_ms < 0:
            time_ms = None
    elif raw_time is not None and str(raw_time).strip() != "":
        try:
            time_ms = parse_time_input(str(raw_time))
        except ValueError:
            time_ms = None

    if time_ms is not None and status == "Pending":
        status = "Finished"

    return Participant(
        bib=bib,
        name=name,
        team=team,
        age_group=age_group,
        event=event,
        heat=heat,
        lane=lane,
        time_ms=time_ms,
        status=status,
    )


def load_json(path: Path) -> List[Participant]:
    """Load participants from a JSON state file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Participant(**item) for item in data]


def save_json(path: Path, participants: Iterable[Participant]) -> None:
    """Save participants to a JSON state file."""
    payload = [asdict(p) for p in participants]
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def import_csv(path: Path) -> List[Participant]:
    """Import participants from a CSV file."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        items: List[Participant] = []
        for idx, row in enumerate(reader, start=1):
            p = _normalize_row(row)
            if p is not None:
                if not p.bib:
                    p.bib = str(idx)
                items.append(p)
        return items


def export_csv(path: Path, participants: Iterable[Participant]) -> None:
    """Export participants to a CSV file."""
    fieldnames = ["bib", "name", "team", "age_group", "event", "heat", "lane", "time", "time_ms", "status"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for p in participants:
            writer.writerow(
                {
                    "bib": p.bib,
                    "name": p.name,
                    "team": p.team,
                    "age_group": p.age_group,
                    "event": p.event,
                    "heat": p.heat,
                    "lane": p.lane,
                    "time": p.formatted_time(),
                    "time_ms": "" if p.time_ms is None else p.time_ms,
                    "status": p.status,
                }
            )


def import_excel(path: Path) -> List[Participant]:
    """Import participants from an .xlsx Excel file (requires openpyxl)."""
    if not HAS_OPENPYXL:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        return []

    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    items: List[Participant] = []
    for idx, values in enumerate(rows[1:], start=1):
        row_dict = {headers[i]: values[i] for i in range(min(len(headers), len(values)))}
        p = _normalize_row(row_dict)
        if p is not None:
            if not p.bib:
                p.bib = str(idx)
            items.append(p)
    return items


def _style_worksheet(ws) -> None:
    """Apply pool-themed header styling and auto-fit column widths."""
    header_fill = PatternFill(start_color="0A2E5C", end_color="0A2E5C", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val_len = len(str(cell.value or ""))
            if val_len > max_len:
                max_len = val_len
        ws.column_dimensions[col_letter].width = max(max_len + 4, 10)


def export_excel(path: Path, participants: Iterable[Participant]) -> None:
    """Export participants to a styled .xlsx Excel file (requires openpyxl)."""
    if not HAS_OPENPYXL:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Swimmers & Times"
    headers = ["Bib", "Name", "Team", "Age Group", "Event", "Heat", "Lane", "Time", "Time (ms)", "Status"]
    ws.append(headers)

    for p in participants:
        ws.append(
            [
                p.bib,
                p.name,
                p.team,
                p.age_group,
                p.event,
                p.heat,
                p.lane,
                p.formatted_time(),
                "" if p.time_ms is None else p.time_ms,
                p.status,
            ]
        )
    _style_worksheet(ws)
    wb.save(path)


def export_ranked_csv(
    path: Path,
    participants: Iterable[Participant],
    event_filter: str = "All",
    age_group_filter: str = "All",
) -> None:
    """Export ranked leaderboard to CSV."""
    ranked = compute_rankings(participants, event_filter, age_group_filter)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Rank", "Event", "Age Group", "Bib", "Name", "Team", "Heat", "Lane", "Time", "Gap", "Status"])
        for rank_str, p, gap_ms in ranked:
            gap_str = "-" if gap_ms is None else ("0.00s" if gap_ms == 0 else f"+{gap_ms / 1000:.2f}s")
            writer.writerow(
                [rank_str, p.event, p.age_group, p.bib, p.name, p.team, p.heat, p.lane, p.formatted_time(), gap_str, p.status]
            )


def export_ranked_excel(
    path: Path,
    participants: Iterable[Participant],
    event_filter: str = "All",
    age_group_filter: str = "All",
) -> None:
    """Export ranked leaderboard to a styled .xlsx Excel file."""
    if not HAS_OPENPYXL:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")

    ranked = compute_rankings(participants, event_filter, age_group_filter)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Leaderboard"
    ws.append(["Rank", "Event", "Age Group", "Bib", "Name", "Team", "Heat", "Lane", "Time", "Gap", "Status"])

    podium_fills = {
        "1": PatternFill(start_color="FFF3BF", end_color="FFF3BF", fill_type="solid"),
        "2": PatternFill(start_color="E9ECEF", end_color="E9ECEF", fill_type="solid"),
        "3": PatternFill(start_color="FFE8CC", end_color="FFE8CC", fill_type="solid"),
    }

    for rank_str, p, gap_ms in ranked:
        gap_str = "-" if gap_ms is None else ("0.00s" if gap_ms == 0 else f"+{gap_ms / 1000:.2f}s")
        ws.append(
            [rank_str, p.event, p.age_group, p.bib, p.name, p.team, p.heat, p.lane, p.formatted_time(), gap_str, p.status]
        )
        if rank_str in podium_fills:
            for cell in ws[ws.max_row]:
                cell.fill = podium_fills[rank_str]

    _style_worksheet(ws)
    wb.save(path)


def compute_rankings(
    participants: Iterable[Participant],
    event_filter: str = "All",
    age_group_filter: str = "All",
) -> List[Tuple[str, Participant, Optional[int]]]:
    """Return sorted (rank_display, participant, gap_ms) tuples for the leaderboard."""
    filtered = [
        p
        for p in participants
        if (event_filter == "All" or p.event == event_filter)
        and (age_group_filter == "All" or p.age_group == age_group_filter)
    ]

    finished = [p for p in filtered if p.status == "Finished" and p.time_ms is not None]
    others = [p for p in filtered if p not in finished]

    # Sort finished by (event, age_group, time_ms)
    finished.sort(key=lambda p: (p.event, p.age_group, p.time_ms or 0))
    others.sort(key=lambda p: (p.event, p.age_group, p.heat, p.lane, p.name))

    results: List[Tuple[str, Participant, Optional[int]]] = []
    group_ranks: dict[Tuple[str, str], int] = {}
    group_best: dict[Tuple[str, str], int] = {}
    group_prev_time: dict[Tuple[str, str], int] = {}
    group_prev_rank: dict[Tuple[str, str], int] = {}

    for p in finished:
        key = (p.event, p.age_group)
        count = group_ranks.get(key, 0) + 1
        group_ranks[key] = count

        t_ms = p.time_ms or 0
        if key not in group_best:
            group_best[key] = t_ms

        # Handle ties with identical rank
        if group_prev_time.get(key) == t_ms:
            rank_num = group_prev_rank[key]
        else:
            rank_num = count
            group_prev_time[key] = t_ms
            group_prev_rank[key] = rank_num

        gap = t_ms - group_best[key]
        results.append((str(rank_num), p, gap))

    for p in others:
        results.append(("-", p, None))

    return results
