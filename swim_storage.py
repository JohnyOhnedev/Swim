"""Data model, time formatting, and CSV/Excel/JSON persistence for the Swim Timer app."""

from __future__ import annotations

import csv
import datetime
import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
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
    splits: List[int] = field(default_factory=list)  # intermediate cumulative times (ms)
    checked_in: bool = False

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
    """Parse a user-entered time string (MM:SS.cc or SS.cc) into milliseconds.

    Returns None for empty strings; raises ValueError on invalid format.
    """
    text = raw.strip()
    if not text or text in ("--:--.--", "-"):
        return None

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

    if seconds >= 60:
        raise ValueError("Seconds must be less than 60.")

    return (minutes * 60 + seconds) * 1000 + ms_part


def _time_value_to_ms(val: object) -> Optional[int]:
    """Convert an imported time cell (time/datetime/timedelta/float/str) to ms."""
    if isinstance(val, datetime.timedelta):
        return int(val.total_seconds() * 1000)
    if isinstance(val, (datetime.datetime, datetime.time)):
        return ((val.hour * 60 + val.minute) * 60 + val.second) * 1000 + val.microsecond // 1000
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        # Excel stores durations as a fraction of a day (28.45s ~= 0.000329)
        if 0 < val < 1:
            return int(round(val * 86_400_000))
        return parse_time_input(str(val))
    return parse_time_input(str(val))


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
            time_ms = _time_value_to_ms(raw_time)
        except ValueError:
            time_ms = None

    if time_ms is not None and status == "Pending":
        status = "Finished"

    splits: List[int] = []
    raw_splits = lowered.get("splits") or ""
    for piece in str(raw_splits).split(";"):
        piece = piece.strip()
        if not piece:
            continue
        try:
            v = _time_value_to_ms(piece)
        except ValueError:
            continue
        if v is not None:
            splits.append(v)

    checked_raw = str(lowered.get("checked_in") or lowered.get("checkedin") or "").strip().lower()
    checked_in = checked_raw in ("1", "true", "yes", "y", "checked", "x")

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
        splits=splits,
        checked_in=checked_in,
    )


def load_json(path: Path) -> List[Participant]:
    """Load participants, tolerating unknown/missing fields from older files."""
    data = json.loads(path.read_text(encoding="utf-8"))
    names = {f.name for f in fields(Participant)}
    out: List[Participant] = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        clean = {k: v for k, v in item.items() if k in names}
        clean.setdefault("bib", "")
        clean.setdefault("name", "Unknown")
        p = Participant(**clean)
        if p.status not in VALID_STATUSES:
            p.status = "Finished" if p.time_ms is not None else "Pending"
        out.append(p)
    return out


def save_json(path: Path, participants: Iterable[Participant]) -> None:
    """Save participants atomically (temp file + rename) so a crash can't corrupt data."""
    payload = [asdict(p) for p in participants]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)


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
    fieldnames = ["bib", "name", "team", "age_group", "event", "heat", "lane", "time", "time_ms", "status", "splits", "checked_in"]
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
                    "splits": ";".join(format_ms(s) for s in p.splits),
                    "checked_in": "1" if p.checked_in else "",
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
    headers = ["Bib", "Name", "Team", "Age Group", "Event", "Heat", "Lane", "Time", "Time (ms)", "Status", "Splits", "Checked In"]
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
                "; ".join(format_ms(s) for s in p.splits),
                "Yes" if p.checked_in else "",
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

    finished = [p for p in filtered if p.time_ms is not None and p.status not in ("DNS", "DNF", "DQ")]
    finished_ids = {id(p) for p in finished}
    others = [p for p in filtered if id(p) not in finished_ids]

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


POINTS_TABLE = [9, 7, 6, 5, 4, 3, 2, 1]  # places 1-8, standard championship scoring


def compute_team_points(participants: Iterable[Participant]) -> List[dict]:
    """Team standings from final places; tied places split the points they span."""
    ranked = compute_rankings(participants, "All", "All")
    teams: dict[str, dict] = {}
    i = 0
    finished = [(r, p) for r, p, _ in ranked if r != "-"]
    while i < len(finished):
        rank_str, p = finished[i]
        j = i
        tied = []
        while j < len(finished) and finished[j][0] == rank_str and finished[j][1].event == p.event and finished[j][1].age_group == p.age_group:
            tied.append(finished[j][1])
            j += 1
        rank_num = int(rank_str)
        span = POINTS_TABLE[rank_num - 1:rank_num - 1 + len(tied)]
        pts_each = sum(span) / len(tied) if tied else 0.0
        for tp in tied:
            row = teams.setdefault(tp.team or "—", {"team": tp.team or "—", "points": 0.0, "gold": 0, "silver": 0, "bronze": 0})
            row["points"] += pts_each
            if rank_num == 1:
                row["gold"] += 1
            elif rank_num == 2:
                row["silver"] += 1
            elif rank_num == 3:
                row["bronze"] += 1
        i = j
    return sorted(teams.values(), key=lambda r: (-r["points"], -r["gold"], -r["silver"], -r["bronze"], r["team"]))


# --- Meet metadata (name/date/pool/records/offsets) ---------------------------

def default_meet() -> dict:
    return {"name": "", "date": "", "pool_length_m": 25, "lane_count": 8,
            "require_checkin": False, "lane_offsets_ms": {}, "records": []}


def load_meet(path: Path) -> dict:
    meet = default_meet()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                meet.update({k: v for k, v in data.items() if k in meet})
        except Exception:
            pass
    return meet


def save_meet(path: Path, meet: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(meet, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def export_standings_csv(path: Path, participants: Iterable[Participant]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["Place", "Team", "Points", "Gold", "Silver", "Bronze"])
        for i, r in enumerate(compute_team_points(participants), 1):
            w.writerow([i, r["team"], f'{r["points"]:g}', r["gold"], r["silver"], r["bronze"]])


def export_standings_excel(path: Path, participants: Iterable[Participant]) -> None:
    if not HAS_OPENPYXL:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Team Standings"
    ws.append(["Place", "Team", "Points", "Gold", "Silver", "Bronze"])
    for i, r in enumerate(compute_team_points(participants), 1):
        ws.append([i, r["team"], r["points"], r["gold"], r["silver"], r["bronze"]])
    _style_worksheet(ws)
    wb.save(path)


def export_heat_sheet(path: Path, participants: Iterable[Participant], meet: dict) -> None:
    """Lane-by-lane start list officials write times/splits on at the pool deck."""
    if not HAS_OPENPYXL:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Heat Sheet"
    title = meet.get("name") or "Heat Sheet"
    ws.append([title])
    ws.append([f"Pool {meet.get('pool_length_m', 25)}m · {meet.get('date', '')}"])
    ws.append([])
    ws.append(["Event", "Heat", "Lane", "Bib", "Swimmer", "Team", "Category", "Time", "Splits", "DQ / Notes"])
    rows = sorted(participants, key=lambda p: (p.event, p.age_group, p.heat, p.lane))
    for p in rows:
        ws.append([p.event, p.heat, p.lane, p.bib, p.name, p.team, p.age_group, "", "", ""])
    _style_worksheet(ws)
    wb.save(path)


def _is_record(p: Participant, meet: dict) -> bool:
    if p.time_ms is None:
        return False
    for rec in meet.get("records", []):
        if rec.get("event") == p.event and rec.get("category") == p.age_group:
            try:
                if p.time_ms < int(rec.get("time_ms")):
                    return True
            except (TypeError, ValueError):
                pass
    return False


def export_results_html(path: Path, participants: Iterable[Participant], meet: dict,
                        event_filter: str = "All", age_group_filter: str = "All") -> None:
    """Standalone printable official results document (open in any browser, Ctrl+P)."""
    import html as _html

    ranked = compute_rankings(participants, event_filter, age_group_filter)
    esc = _html.escape
    groups: dict[tuple, list] = {}
    for rank_str, p, gap_ms in ranked:
        groups.setdefault((p.event, p.age_group), []).append((rank_str, p, gap_ms))
    parts = [f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Official Results — {esc(meet.get('name') or 'Swim Meet')}</title>
<style>body{{font-family:Arial,sans-serif;margin:40px;color:#111}}h1{{font-size:20px;letter-spacing:.1em;text-transform:uppercase;border-bottom:3px solid #111;padding-bottom:8px}}
.meta{{color:#555;font-size:12px;margin-bottom:24px}}h2{{font-size:13px;letter-spacing:.08em;text-transform:uppercase;margin-top:28px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}td,th{{border-bottom:1px solid #ccc;padding:6px 8px;text-align:left}}
th{{border-bottom:2px solid #111;font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:#555}}
.rec{{font-size:10px;border:1px solid #c01807;color:#c01807;padding:1px 5px;margin-left:6px}}@media print{{body{{margin:12mm}}}}</style></head><body>
<h1>Official Results — {esc(meet.get('name') or 'Swim Meet')}</h1>
<div class="meta">{esc(str(meet.get('date','')))} · Pool {esc(str(meet.get('pool_length_m',25)))}m · Generated {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}</div>"""]
    for (event, cat), rows in groups.items():
        parts.append(f"<h2>{esc(event)} — {esc(cat)}</h2><table><tr><th>Place</th><th>Swimmer</th><th>Team</th><th>Heat/Lane</th><th>Time</th><th>Gap</th><th>Status</th></tr>")
        for rank_str, p, gap_ms in rows:
            gap = "-" if gap_ms is None else ("Leader" if gap_ms == 0 else f"+{gap_ms/1000:.2f}s")
            rec = ' <span class="rec">RECORD</span>' if _is_record(p, meet) else ""
            parts.append(f"<tr><td>{esc(rank_str)}</td><td><b>{esc(p.name)}</b>{rec}</td><td>{esc(p.team)}</td><td>H{p.heat}/L{p.lane}</td><td><b>{esc(p.formatted_time())}</b></td><td>{esc(gap)}</td><td>{esc(p.status)}</td></tr>")
        parts.append("</table>")
    parts.append("</body></html>")
    path.write_text("\n".join(parts), encoding="utf-8")
