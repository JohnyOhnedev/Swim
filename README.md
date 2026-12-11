# Swim Meet Pro

A modern **shadcn/ui** styled Python desktop application for timing swimming competitions, capturing sub-millisecond hardware touchpad finishes, managing rosters, and exporting official results to CSV and Excel (`.xlsx`).

## Highlights

- **Modern shadcn/ui Desktop Interface**: Powered by `pywebview` (Edge WebView2) with a crisp zinc/slate + aquatic-cyan design system, tabular-nums LED race scoreboard, segmented tabs, and modal dialogs.
- **Competition-Grade Timing**:
  - Live monotonic nanosecond-backed race clock (`00:00.000` display).
  - **Pool & Touchpad Live** view with lane cards (`Lane 1`–`Lane 8`), keyboard shortcuts (`Space` to Start/Pause, `R` to stamp selected swimmer, `1`–`8` for lane touches).
- **Hardware Touchpad Integration**:
  - **USB / Serial (`pyserial`)**: Auto-scans COM ports for Arduino, RS-232/USB timing hubs (`9600`–`115200` baud).
  - **Network UDP Gateway**: Listens on UDP port `5005` for ESP32 / Raspberry Pi / Ethernet pad controllers.
  - **Splash Lockout & Debounce**: Configurable start lockout window (default `2000ms`) and single-finish lock to prevent wave splashes from overwriting official times.
  - **Built-in Signal Simulator**: Test `START`, `RESET`, and `LANE:1`–`LANE:8` protocols (`START`, `LANE:3`, `L3`, `{"lane": 3}`).
- **Foolproof Time Entry & Auto-Rankings**:
  - Structured `MM : SS . cc` inputs + quick text entry (`28.45` or `1:05.32`), plus `DNS`, `DNF`, and `DQ` status tracking.
  - Automatic **Podium & Results** leaderboard grouped by Event and Category with tie handling and gap-to-leader calculation.
- **CSV & Styled Excel Export**:
  - Import/export full participant rosters and ranked leaderboards in `.csv` and `.xlsx` (styled headers, auto-sized columns, podium row colors).

## Project Structure

```text
Swim/
├── swim_timer_app.py         # pywebview desktop host & Python backend API
├── swim_storage.py           # Data model, time parser, rankings, CSV/Excel I/O
├── touchpad_interface.py     # Serial & UDP hardware touchpad listener
├── participants_template.csv # Sample competition roster loaded on first run
├── requirements.txt          # Python dependencies (pywebview, openpyxl, pyserial)
├── run_app.bat               # Windows one-click launcher
└── ui/
    ├── index.html            # shadcn/ui desktop layout
    ├── styles.css            # Design tokens & component styles
    └── app.js                # Frontend state, 60fps clock & API bindings
```

## Setup & Running

1. **Install Python 3.10+** (Windows)
2. **Install dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```
3. **Launch the app**:
   Double-click `run_app.bat` or run:
   ```powershell
   python swim_timer_app.py
   ```
