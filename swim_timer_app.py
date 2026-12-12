"""Swim Meet Pro — Modern shadcn/ui Desktop App (pywebview + Python backend)."""

from __future__ import annotations

import copy
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import webview

from swim_storage import (
    HAS_OPENPYXL,
    VALID_STATUSES,
    Participant,
    _is_record,
    compute_rankings,
    compute_team_points,
    export_csv,
    export_excel,
    export_heat_sheet,
    export_ranked_csv,
    export_ranked_excel,
    export_results_html,
    export_standings_csv,
    export_standings_excel,
    format_ms,
    format_ms_precise,
    import_csv,
    import_excel,
    load_json,
    load_meet,
    parse_time_input,
    save_json,
    save_meet,
)
from touchpad_interface import (
    HAS_PYSERIAL,
    TouchpadEvent,
    TouchpadManager,
    list_serial_ports,
)

APP_DIR = Path(__file__).resolve().parent
# Frozen (.exe) builds: bundled assets live in _MEIPASS, but user data must
# persist beside the executable — never in PyInstaller's temp extraction dir.
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
DATA_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else APP_DIR
UI_INDEX = BUNDLE_DIR / "ui" / "index.html"
DATA_FILE = DATA_DIR / "swim_data.json"
MEET_FILE = DATA_DIR / "meet_data.json"
AUDIT_FILE = DATA_DIR / "swim_audit.log"
TEMPLATE_FILE = BUNDLE_DIR / "participants_template.csv"


class SwimMeetApi:
    """Bridge exposed to the shadcn/ui webview frontend."""

    def __init__(self) -> None:
        self.window: Optional[webview.Window] = None
        self.participants: List[Participant] = []
        self.touchpad = TouchpadManager()
        self.logs: List[str] = []

        self._running = False
        self._start_perf_ns = 0
        self._accumulated_ns = 0
        self._lockout_ms = 2000
        self._overwrite_on_touch = False

        self._active_event = ""
        self._active_heat = 1
        self.meet: Dict[str, Any] = load_meet(MEET_FILE)
        self._undo_stack: List[List[Participant]] = []
        self._redo_stack: List[List[Participant]] = []
        self._load_initial_data()

    def _load_initial_data(self) -> None:
        if DATA_FILE.exists():
            try:
                self.participants = load_json(DATA_FILE)
            except Exception:
                # Don't silently start empty and overwrite the old file on next save.
                self.participants = []
                try:
                    DATA_FILE.replace(DATA_FILE.with_suffix(".broken.json"))
                except Exception:
                    pass
        elif TEMPLATE_FILE.exists():
            try:
                self.participants = import_csv(TEMPLATE_FILE)
                save_json(DATA_FILE, self.participants)
            except Exception:
                self.participants = []

        if self.participants:
            self._active_event = self.participants[0].event
            self._active_heat = self.participants[0].heat

    def _log(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"[{time.strftime('%Y-%m-%d')} {stamp}] {text}"
        self.logs.append(f"[{stamp}] {text}")
        if len(self.logs) > 200:
            self.logs = self.logs[-200:]
        try:  # persistent audit trail, survives restarts
            with AUDIT_FILE.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass

    def _elapsed_ns(self, at_ns: Optional[int] = None) -> int:
        if not self._running:
            return self._accumulated_ns
        ref = at_ns if at_ns is not None else time.perf_counter_ns()
        return self._accumulated_ns + max(0, ref - self._start_perf_ns)

    def _elapsed_ms(self, at_ns: Optional[int] = None) -> int:
        return self._elapsed_ns(at_ns) // 1_000_000

    def _build_state(self, lb_event: str = "All", lb_age: str = "All") -> Dict[str, Any]:
        ranked = compute_rankings(self.participants, lb_event, lb_age)
        rankings_payload = []
        for rank_str, p, gap_ms in ranked:
            gap_str = "-" if gap_ms is None else ("Leader" if gap_ms == 0 else f"+{gap_ms / 1000:.2f}s")
            rankings_payload.append(
                {
                    "rank": rank_str,
                    "event": p.event,
                    "age_group": p.age_group,
                    "bib": p.bib,
                    "name": p.name,
                    "team": p.team,
                    "heat": p.heat,
                    "lane": p.lane,
                    "formatted_time": p.formatted_time(),
                    "gap": gap_str,
                    "status": p.status,
                    "is_record": _is_record(p, self.meet),
                }
            )

        return {
            "participants": [
                {
                    "bib": p.bib,
                    "name": p.name,
                    "team": p.team,
                    "age_group": p.age_group,
                    "event": p.event,
                    "heat": p.heat,
                    "lane": p.lane,
                    "time_ms": p.time_ms,
                    "formatted_time": p.formatted_time(),
                    "status": p.status,
                    "splits": list(p.splits),
                    "splits_formatted": [format_ms(s) for s in p.splits],
                    "checked_in": p.checked_in,
                }
                for p in self.participants
            ],
            "meet": copy.deepcopy(self.meet),
            "standings": compute_team_points(self.participants),
            "undo_depth": len(self._undo_stack),
            "redo_depth": len(self._redo_stack),
            "rankings": rankings_payload,
            "running": self._running,
            "elapsed_ms": self._elapsed_ms(),
            "serial_connected": self.touchpad.serial_connected,
            "serial_label": self.touchpad.serial_label,
            "net_connected": self.touchpad.net_connected,
            "net_label": self.touchpad.net_label,
            "tcp_connected": self.touchpad.tcp_connected,
            "tcp_label": self.touchpad.tcp_label,
            "logs": self.logs,
        }

    # --- Undo / redo (roster snapshots) ---
    def _snapshot(self) -> None:
        self._undo_stack.append(copy.deepcopy(self.participants))
        if len(self._undo_stack) > 30:
            self._undo_stack = self._undo_stack[-30:]
        self._redo_stack.clear()

    def undo(self) -> Dict[str, Any]:
        if self._undo_stack:
            self._redo_stack.append(copy.deepcopy(self.participants))
            self.participants = self._undo_stack.pop()
            save_json(DATA_FILE, self.participants)
            self._log("Undo.")
        return self._build_state()

    def redo(self) -> Dict[str, Any]:
        if self._redo_stack:
            self._undo_stack.append(copy.deepcopy(self.participants))
            self.participants = self._redo_stack.pop()
            save_json(DATA_FILE, self.participants)
            self._log("Redo.")
        return self._build_state()

    def _record_note(self, p: Participant) -> str:
        if _is_record(p, self.meet):
            self._log(f"NEW MEET RECORD: {p.event} {p.age_group} — {p.name} {format_ms(p.time_ms or 0)}")
            return " — new meet record!"
        return ""

    def save_meet(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        meet = dict(self.meet)
        meet["name"] = str(payload.get("name") or "")[:80]
        meet["date"] = str(payload.get("date") or "")[:30]
        try:
            meet["pool_length_m"] = int(payload.get("pool_length_m") or 25)
            meet["lane_count"] = min(10, max(1, int(payload.get("lane_count") or 8)))
        except (TypeError, ValueError):
            return {"error": "Pool length and lane count must be numbers."}
        meet["require_checkin"] = bool(payload.get("require_checkin"))
        offsets = payload.get("lane_offsets_ms") or {}
        clean_offsets = {}
        if isinstance(offsets, dict):
            for k, v in offsets.items():
                try:
                    clean_offsets[str(int(k))] = int(v)
                except (TypeError, ValueError):
                    continue
        meet["lane_offsets_ms"] = clean_offsets
        records = []
        for rec in payload.get("records") or []:
            try:
                records.append({"event": str(rec.get("event") or ""), "category": str(rec.get("category") or ""),
                                "time_ms": int(rec.get("time_ms")), "holder": str(rec.get("holder") or "")})
            except (TypeError, ValueError, AttributeError):
                continue
        meet["records"] = [r for r in records if r["event"] and r["time_ms"] > 0]
        self.meet = meet
        save_meet(MEET_FILE, self.meet)
        self._log(f"Meet settings saved ({self.meet['name'] or 'unnamed meet'}).")
        return self._build_state()

    def false_start(self) -> Dict[str, Any]:
        """Recall the heat: stop and zero the clock (times in the heat are kept for the official to review)."""
        self._running = False
        self._accumulated_ns = 0
        self._log(f"FALSE START / RECALL — clock reset ({self._active_event} Heat {self._active_heat}).")
        return self._build_state()

    def set_checked_in(self, idx: int, value: bool) -> Dict[str, Any]:
        if 0 <= idx < len(self.participants):
            self._snapshot()
            self.participants[idx].checked_in = bool(value)
            save_json(DATA_FILE, self.participants)
        return self._build_state()

    def record_split(self, event_name: str, heat: int, lane: int, exact_ms: Optional[int] = None) -> Dict[str, Any]:
        ms = exact_ms if exact_ms is not None else self._elapsed_ms()
        if ms <= 0:
            return {"error": "Start the race clock before recording splits."}
        for p in self.participants:
            if p.event == event_name and p.heat == heat and p.lane == lane:
                if p.status == "Finished":
                    return {"error": f"Lane {lane} has already finished."}
                if p.splits and ms <= p.splits[-1]:
                    return {"error": f"Split for Lane {lane} is not after the previous split."}
                self._snapshot()
                p.splits.append(ms)
                save_json(DATA_FILE, self.participants)
                self._log(f"SPLIT Lane {lane} ({p.name}) -> {format_ms(ms)} (split {len(p.splits)})")
                return {"message": f"Lane {lane} split {format_ms(ms)} ({p.name}).", "state": self._build_state()}
        return {"error": f"No swimmer assigned to Lane {lane} in Heat {heat}."}

    def get_state(self, lb_event: str = "All", lb_age: str = "All") -> Dict[str, Any]:
        return self._build_state(lb_event, lb_age)

    def toggle_stopwatch(self) -> Dict[str, Any]:
        if self._running:
            self._accumulated_ns = self._elapsed_ns()
            self._running = False
        else:
            self._start_perf_ns = time.perf_counter_ns()
            self._running = True
        return self._build_state()

    def reset_stopwatch(self) -> Dict[str, Any]:
        self._running = False
        self._accumulated_ns = 0
        return self._build_state()

    def save_participant(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        bib = str(payload.get("bib") or "").strip()
        name = str(payload.get("name") or "").strip()
        if not bib or not name:
            return {"error": "Both Bib ID and Swimmer Name are required."}

        try:
            heat = max(1, int(payload.get("heat") or 1))
            lane = int(payload.get("lane") or 1)
        except (TypeError, ValueError):
            return {"error": "Heat and Lane must be valid numbers."}
        if not (1 <= lane <= 10):
            return {"error": "Lane must be between 1 and 10."}

        raw_time = str(payload.get("time_str") or "").strip()
        try:
            time_ms = parse_time_input(raw_time)
        except ValueError as exc:
            return {"error": str(exc)}

        status = str(payload.get("status") or "Pending")
        if status not in VALID_STATUSES:
            status = "Pending"
        if time_ms is not None and status == "Pending":
            status = "Finished"
        elif time_ms is None and status == "Finished":
            status = "Pending"

        p = Participant(
            bib=bib,
            name=name,
            team=str(payload.get("team") or "").strip(),
            age_group=str(payload.get("age_group") or "Open").strip() or "Open",
            event=str(payload.get("event") or "50m Freestyle").strip() or "50m Freestyle",
            heat=heat,
            lane=lane,
            time_ms=time_ms,
            status=status,
        )

        try:
            idx = int(payload.get("index")) if payload.get("index") is not None else None
        except (TypeError, ValueError):
            idx = None
        if idx is None or not (0 <= idx < len(self.participants)):
            idx = None

        if idx is not None:  # editing must not wipe splits / check-in state
            p.splits = list(self.participants[idx].splits)
            p.checked_in = self.participants[idx].checked_in

        # One swimmer per lane in a heat — reject double-booked lanes.
        for i, existing in enumerate(self.participants):
            if i != idx and existing.event == p.event and existing.heat == p.heat and existing.lane == p.lane:
                return {"error": f"Lane {p.lane} in Heat {p.heat} already has {existing.name} ({p.event})."}

        self._snapshot()
        if idx is not None:
            self.participants[idx] = p
            msg = f"Updated {p.name}."
        else:
            self.participants.append(p)
            msg = f"Added {p.name}."

        save_json(DATA_FILE, self.participants)
        return {"message": msg, "state": self._build_state()}

    def delete_participant(self, idx: int) -> Dict[str, Any]:
        if 0 <= idx < len(self.participants):
            self._snapshot()
            self.participants.pop(idx)
            save_json(DATA_FILE, self.participants)
        return self._build_state()

    def set_status(self, idx: int, status: str, clear_time: bool) -> Dict[str, Any]:
        if 0 <= idx < len(self.participants):
            self._snapshot()
            p = self.participants[idx]
            p.status = status
            if clear_time:
                p.time_ms = None
            save_json(DATA_FILE, self.participants)
        return self._build_state()

    def stamp_participant(self, idx: int) -> Dict[str, Any]:
        ms = self._elapsed_ms()
        if ms <= 0:
            return {"error": "Start the race clock before stamping a time."}
        if not (0 <= idx < len(self.participants)):
            return {"error": "Invalid swimmer selection."}
        self._snapshot()
        p = self.participants[idx]
        p.time_ms = ms
        p.status = "Finished"
        save_json(DATA_FILE, self.participants)
        return {"message": f"Stamped {format_ms(ms)} for {p.name}." + self._record_note(p), "state": self._build_state()}

    def record_lane_touch(
        self,
        event_name: str,
        heat: int,
        lane: int,
        exact_ms: Optional[int] = None,
        from_hardware: bool = False,
    ) -> Dict[str, Any]:
        self._active_event = event_name or self._active_event
        self._active_heat = heat or self._active_heat
        ms = exact_ms if exact_ms is not None else self._elapsed_ms()
        if ms <= 0 and not (from_hardware and self._running):
            return {"error": "Start the race clock before recording lane touches."}

        if from_hardware and ms < self._lockout_ms:
            self._log(f"Ignored Lane {lane} touch during {self._lockout_ms}ms start lockout.")
            return {"state": self._build_state(), "message": "Ignored during lockout."}

        for p in self.participants:
            if p.event == self._active_event and p.heat == self._active_heat and p.lane == lane:
                if from_hardware and p.status == "Finished" and not self._overwrite_on_touch:
                    self._log(f"Ignored duplicate touch on Lane {lane} (already finished).")
                    return {"state": self._build_state(), "message": "Duplicate ignored."}
                if from_hardware:
                    ms += int(self.meet.get("lane_offsets_ms", {}).get(str(lane), 0) or 0)
                self._snapshot()
                p.time_ms = ms
                p.status = "Finished"
                save_json(DATA_FILE, self.participants)
                return {
                    "message": f"Lane {lane} ({p.name}): {format_ms(ms)}" + self._record_note(p),
                    "state": self._build_state(),
                }
        return {"error": f"No swimmer assigned to Lane {lane} in Heat {self._active_heat}."}

    def reset_heat_times(self, event_name: str, heat: int) -> Dict[str, Any]:
        self._snapshot()
        for p in self.participants:
            if p.event == event_name and p.heat == heat:
                p.time_ms = None
                p.status = "Pending"
        save_json(DATA_FILE, self.participants)
        return self._build_state()

    # --- File Dialogs ---
    def _backup_data(self) -> None:
        """Keep a rolling .bak of the roster before an import replaces it."""
        if DATA_FILE.exists():
            try:
                shutil.copyfile(DATA_FILE, DATA_FILE.with_suffix(".bak.json"))
            except Exception:
                pass

    def _pick_open_file(self, file_types: tuple) -> Optional[Path]:
        if not self.window:
            return None
        res = self.window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=file_types)
        if res and len(res) > 0:
            return Path(res[0])
        return None

    def _pick_save_file(self, filename: str, file_types: tuple) -> Optional[Path]:
        if not self.window:
            return None
        res = self.window.create_file_dialog(webview.SAVE_DIALOG, save_filename=filename, file_types=file_types)
        if res:
            path_str = res[0] if isinstance(res, (list, tuple)) else res
            return Path(path_str)
        return None

    def import_csv_dialog(self) -> Dict[str, Any]:
        path = self._pick_open_file(("CSV files (*.csv)", "All files (*.*)"))
        if not path:
            return {}
        try:
            loaded = import_csv(path)
            if not loaded:
                return {"error": "No valid swimmer rows found in CSV."}
            self._backup_data()
            self._snapshot()
            self.participants = loaded
            save_json(DATA_FILE, self.participants)
            self._log(f"Imported {len(loaded)} swimmers from {path.name} (previous roster backed up).")
            return {"message": f"Imported {len(loaded)} swimmers from {path.name}.", "state": self._build_state()}
        except Exception as exc:
            return {"error": f"CSV import failed: {exc}"}

    def export_csv_dialog(self) -> Dict[str, Any]:
        path = self._pick_save_file("swim_results.csv", ("CSV files (*.csv)",))
        if not path:
            return {}
        try:
            export_csv(path, self.participants)
            return {"message": f"Exported {len(self.participants)} swimmers to {path.name}."}
        except Exception as exc:
            return {"error": f"CSV export failed: {exc}"}

    def import_excel_dialog(self) -> Dict[str, Any]:
        if not HAS_OPENPYXL:
            return {"error": "openpyxl is not installed."}
        path = self._pick_open_file(("Excel files (*.xlsx)",))
        if not path:
            return {}
        try:
            loaded = import_excel(path)
            if not loaded:
                return {"error": "No valid swimmer rows found in Excel file."}
            self._backup_data()
            self._snapshot()
            self.participants = loaded
            save_json(DATA_FILE, self.participants)
            self._log(f"Imported {len(loaded)} swimmers from {path.name} (previous roster backed up).")
            return {"message": f"Imported {len(loaded)} swimmers from {path.name}.", "state": self._build_state()}
        except Exception as exc:
            return {"error": f"Excel import failed: {exc}"}

    def export_excel_dialog(self) -> Dict[str, Any]:
        if not HAS_OPENPYXL:
            return {"error": "openpyxl is not installed."}
        path = self._pick_save_file("swim_results.xlsx", ("Excel files (*.xlsx)",))
        if not path:
            return {}
        try:
            export_excel(path, self.participants)
            return {"message": f"Exported styled Excel file {path.name}."}
        except Exception as exc:
            return {"error": f"Excel export failed: {exc}"}

    def export_ranked_csv_dialog(self, lb_event: str, lb_age: str) -> Dict[str, Any]:
        path = self._pick_save_file("swim_leaderboard.csv", ("CSV files (*.csv)",))
        if not path:
            return {}
        try:
            export_ranked_csv(path, self.participants, lb_event, lb_age)
            return {"message": f"Exported ranked CSV to {path.name}."}
        except Exception as exc:
            return {"error": f"Ranked CSV export failed: {exc}"}

    def export_ranked_excel_dialog(self, lb_event: str, lb_age: str) -> Dict[str, Any]:
        if not HAS_OPENPYXL:
            return {"error": "openpyxl is not installed."}
        path = self._pick_save_file("swim_leaderboard.xlsx", ("Excel files (*.xlsx)",))
        if not path:
            return {}
        try:
            export_ranked_excel(path, self.participants, lb_event, lb_age)
            return {"message": f"Exported ranked Excel to {path.name}."}
        except Exception as exc:
            return {"error": f"Ranked Excel export failed: {exc}"}

    def export_heat_sheet_dialog(self) -> Dict[str, Any]:
        if not HAS_OPENPYXL:
            return {"error": "openpyxl is not installed."}
        path = self._pick_save_file("heat_sheet.xlsx", ("Excel files (*.xlsx)",))
        if not path:
            return {}
        try:
            export_heat_sheet(path, self.participants, self.meet)
            self._log(f"Heat sheet exported to {path.name}.")
            return {"message": f"Heat sheet exported to {path.name}."}
        except Exception as exc:
            return {"error": f"Heat sheet export failed: {exc}"}

    def export_results_html_dialog(self, lb_event: str, lb_age: str) -> Dict[str, Any]:
        path = self._pick_save_file("official_results.html", ("HTML files (*.html)",))
        if not path:
            return {}
        try:
            export_results_html(path, self.participants, self.meet, lb_event, lb_age)
            self._log(f"Official results exported to {path.name}.")
            return {"message": f"Official results saved to {path.name} — open it in a browser to print."}
        except Exception as exc:
            return {"error": f"Results export failed: {exc}"}

    def export_standings_csv_dialog(self) -> Dict[str, Any]:
        path = self._pick_save_file("team_standings.csv", ("CSV files (*.csv)",))
        if not path:
            return {}
        try:
            export_standings_csv(path, self.participants)
            return {"message": f"Team standings exported to {path.name}."}
        except Exception as exc:
            return {"error": f"Standings export failed: {exc}"}

    def export_standings_excel_dialog(self) -> Dict[str, Any]:
        if not HAS_OPENPYXL:
            return {"error": "openpyxl is not installed."}
        path = self._pick_save_file("team_standings.xlsx", ("Excel files (*.xlsx)",))
        if not path:
            return {}
        try:
            export_standings_excel(path, self.participants)
            return {"message": f"Team standings exported to {path.name}."}
        except Exception as exc:
            return {"error": f"Standings export failed: {exc}"}

    # --- Hardware Touchpad ---
    def list_ports(self) -> List[str]:
        return list_serial_ports()

    def toggle_serial(self, port: str, baud: int) -> Dict[str, Any]:
        if self.touchpad.serial_connected:
            self.touchpad.disconnect_serial()
            self._log("Serial touchpad disconnected.")
        else:
            if not HAS_PYSERIAL:
                return {"error": "pyserial is not installed."}
            if not port or port == "No COM ports found":
                return {"error": "No valid COM port selected."}
            try:
                self.touchpad.connect_serial(port, int(baud))
                self._log(f"Connected Serial Touchpad on {port} @ {baud} baud.")
            except Exception as exc:
                return {"error": f"Could not open {port}: {exc}"}
        return {"state": self._build_state()}

    def toggle_udp(self, port: int) -> Dict[str, Any]:
        if self.touchpad.net_connected:
            self.touchpad.stop_network()
            self._log("UDP touchpad listener stopped.")
        else:
            try:
                self.touchpad.start_udp_listener(port=int(port))
                self._log(f"Listening for UDP touchpad packets on 0.0.0.0:{port}.")
            except Exception as exc:
                return {"error": f"Could not start UDP listener: {exc}"}
        return {"state": self._build_state()}

    def toggle_tcp(self, port: int) -> Dict[str, Any]:
        if self.touchpad.tcp_connected:
            self.touchpad.stop_tcp()
            self._log("TCP touchpad listener stopped.")
        else:
            try:
                self.touchpad.start_tcp_listener(port=int(port))
                self._log(f"Listening for TCP touchpad connections on 0.0.0.0:{port}.")
            except Exception as exc:
                return {"error": f"Could not start TCP listener: {exc}"}
        return {"state": self._build_state()}

    def update_pad_settings(self, lockout_ms: int, overwrite: bool) -> None:
        self._lockout_ms = max(0, int(lockout_ms))
        self._overwrite_on_touch = bool(overwrite)

    def simulate_signal(self, raw: str, event_name: str, heat: int) -> Dict[str, Any]:
        self._active_event = event_name or self._active_event
        self._active_heat = heat or self._active_heat
        self.touchpad.simulate_signal(raw)
        self._drain_events()
        return self._build_state()

    def poll_updates(self, event_name: str, heat: int, lb_event: str, lb_age: str) -> Dict[str, Any]:
        self._active_event = event_name or self._active_event
        self._active_heat = heat or self._active_heat
        changed = self._drain_events()
        if not changed:
            return {"changed": False}
        return {"changed": True, "state": self._build_state(lb_event, lb_age)}

    def _drain_events(self) -> bool:
        changed = False
        while not self.touchpad.events.empty():
            ev: TouchpadEvent = self.touchpad.events.get_nowait()
            changed = True
            if ev.kind == "ERROR":
                self._log(f"ERROR ({ev.source}): {ev.raw_message}")
            elif ev.kind == "START":
                if not self._running:
                    self._accumulated_ns = 0
                    self._start_perf_ns = ev.timestamp_ns
                    self._running = True
                self._log(f"START GUN from {ev.source} ({ev.raw_message})")
            elif ev.kind == "RESET":
                self._running = False
                self._accumulated_ns = 0
                self._log(f"RESET from {ev.source}")
            elif ev.kind == "SPLIT" and ev.lane is not None:
                ms = self._elapsed_ms(ev.timestamp_ns)
                self._log(f"SPLIT Lane {ev.lane} from {ev.source} -> {format_ms_precise(ms)}")
                res = self.record_split(self._active_event, self._active_heat, ev.lane, exact_ms=ms)
                if res.get("error"):
                    self._log(f"Split NOT recorded: {res['error']}")
            elif ev.kind == "TOUCH" and ev.lane is not None:
                ms = self._elapsed_ms(ev.timestamp_ns)
                self._log(f"TOUCH Lane {ev.lane} from {ev.source} -> {format_ms_precise(ms)}")
                res = self.record_lane_touch(
                    self._active_event,
                    self._active_heat,
                    ev.lane,
                    exact_ms=ms,
                    from_hardware=True,
                )
                if res.get("error"):
                    self._log(f"Lane {ev.lane} touch NOT recorded: {res['error']}")
            else:
                self._log(f"RAW ({ev.source}): {ev.raw_message}")
        return changed

    def shutdown(self) -> None:
        self.touchpad.shutdown()


def main() -> None:
    api = SwimMeetApi()
    window = webview.create_window(
        "Swim Meet Pro — Competition Timer & Touchpad System",
        url=UI_INDEX.as_uri(),
        js_api=api,
        width=1260,
        height=820,
        min_size=(980, 650),
    )
    api.window = window
    try:
        webview.start()
    finally:
        api.shutdown()


if __name__ == "__main__":
    main()
