"""Swim Meet Pro — Modern shadcn/ui Desktop App (pywebview + Python backend)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import webview

from swim_storage import (
    HAS_OPENPYXL,
    Participant,
    compute_rankings,
    export_csv,
    export_excel,
    export_ranked_csv,
    export_ranked_excel,
    format_ms,
    format_ms_precise,
    import_csv,
    import_excel,
    load_json,
    parse_time_input,
    save_json,
)
from touchpad_interface import (
    HAS_PYSERIAL,
    TouchpadEvent,
    TouchpadManager,
    list_serial_ports,
)

APP_DIR = Path(__file__).resolve().parent
UI_INDEX = APP_DIR / "ui" / "index.html"
DATA_FILE = APP_DIR / "swim_data.json"
TEMPLATE_FILE = APP_DIR / "participants_template.csv"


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
        self._load_initial_data()

    def _load_initial_data(self) -> None:
        if DATA_FILE.exists():
            try:
                self.participants = load_json(DATA_FILE)
            except Exception:
                self.participants = []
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
        self.logs.append(f"[{stamp}] {text}")
        if len(self.logs) > 200:
            self.logs = self.logs[-200:]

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
                }
                for p in self.participants
            ],
            "rankings": rankings_payload,
            "running": self._running,
            "elapsed_ms": self._elapsed_ms(),
            "serial_connected": self.touchpad.serial_connected,
            "serial_label": self.touchpad.serial_label,
            "net_connected": self.touchpad.net_connected,
            "net_label": self.touchpad.net_label,
            "logs": self.logs,
        }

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
            lane = max(1, int(payload.get("lane") or 1))
        except (TypeError, ValueError):
            return {"error": "Heat and Lane must be valid numbers."}

        raw_time = str(payload.get("time_str") or "").strip()
        try:
            time_ms = parse_time_input(raw_time)
        except ValueError as exc:
            return {"error": str(exc)}

        status = str(payload.get("status") or "Pending")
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

        idx = payload.get("index")
        if idx is not None and 0 <= int(idx) < len(self.participants):
            self.participants[int(idx)] = p
            msg = f"Updated {p.name}."
        else:
            self.participants.append(p)
            msg = f"Added {p.name}."

        save_json(DATA_FILE, self.participants)
        return {"message": msg, "state": self._build_state()}

    def delete_participant(self, idx: int) -> Dict[str, Any]:
        if 0 <= idx < len(self.participants):
            self.participants.pop(idx)
            save_json(DATA_FILE, self.participants)
        return self._build_state()

    def set_status(self, idx: int, status: str, clear_time: bool) -> Dict[str, Any]:
        if 0 <= idx < len(self.participants):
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
        p = self.participants[idx]
        p.time_ms = ms
        p.status = "Finished"
        save_json(DATA_FILE, self.participants)
        return {"message": f"Stamped {format_ms(ms)} for {p.name}.", "state": self._build_state()}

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
                p.time_ms = ms
                p.status = "Finished"
                save_json(DATA_FILE, self.participants)
                return {
                    "message": f"Lane {lane} ({p.name}): {format_ms(ms)}",
                    "state": self._build_state(),
                }
        return {"error": f"No swimmer assigned to Lane {lane} in Heat {self._active_heat}."}

    def reset_heat_times(self, event_name: str, heat: int) -> Dict[str, Any]:
        for p in self.participants:
            if p.event == event_name and p.heat == heat:
                p.time_ms = None
                p.status = "Pending"
        save_json(DATA_FILE, self.participants)
        return self._build_state()

    # --- File Dialogs ---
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
            self.participants = loaded
            save_json(DATA_FILE, self.participants)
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
            self.participants = loaded
            save_json(DATA_FILE, self.participants)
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
            elif ev.kind == "TOUCH" and ev.lane is not None:
                ms = self._elapsed_ms(ev.timestamp_ns)
                self._log(f"TOUCH Lane {ev.lane} from {ev.source} -> {format_ms_precise(ms)}")
                self.record_lane_touch(
                    self._active_event,
                    self._active_heat,
                    ev.lane,
                    exact_ms=ms,
                    from_hardware=True,
                )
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
