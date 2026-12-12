<div align="center">

<img src="https://capsule-render.vercel.app/api?type=wavy&color=0:0b1220,55:0e7490,100:06b6d4&height=180&section=header&text=Swim%20Meet%20Pro&fontSize=46&fontColor=ffffff&fontAlignY=34&desc=Competition%20timing%20%7C%20Touchpads%20%7C%20Splits%20%7C%20Records&descAlignY=56&descSize=15&animation=fadeIn" alt="Swim Meet Pro" width="100%"/>

[![Typing SVG](https://readme-typing-svg.demolab.com/?font=Fira+Code&weight=600&size=20&pause=900&color=0891B2&center=true&vCenter=true&width=640&lines=Hardware+touchpad+timing+%F0%9F%8F%8A;Splits+%E2%80%A2+Meet+records+%E2%80%A2+Team+standings;One-click+Windows+.exe+%E2%80%94+no+Python+needed)](https://github.com/JohnyOhnedev/Swim/releases/latest)

<a href="https://github.com/JohnyOhnedev/Swim/releases/latest"><img src="https://img.shields.io/github/v/release/JohnyOhnedev/Swim?style=for-the-badge&color=0891b2" alt="Latest release"/></a>
<a href="https://github.com/JohnyOhnedev/Swim/releases/latest"><img src="https://img.shields.io/github/downloads/JohnyOhnedev/Swim/total?style=for-the-badge&color=0b1220" alt="Downloads"/></a>
<img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+"/>
<img src="https://img.shields.io/badge/Platform-Windows-0078D6?style=for-the-badge&logo=windows&logoColor=white" alt="Windows"/>

<br/>

<img src="assets/app-screenshot.png" alt="Swim Meet Pro — timing-desk console" width="920"/>

### ▶ [Download SwimMeetPro.exe](https://github.com/JohnyOhnedev/Swim/releases/latest) — free, single file, no install

</div>

A Python desktop application for timing swimming competitions, capturing hardware touchpad finishes, managing rosters, and exporting official results to CSV, Excel (`.xlsx`), and printable HTML.

## Highlights

- **Official timing-desk interface**: Powered by `pywebview` (Edge WebView2) — a flat, squared, black/white timing-console design (black scoreboard fascia with a red LED clock, joined rectangular tabs for Swimmers · Live lanes · Results · Hardware, ruled tables, and real lane-rope colours identifying lanes 1–8). Colour is functional only (red = live), motion is limited to status changes, and swimmer actions appear contextually on selection. Views repaint only when their data changes, so polling stays cheap. Opening `ui/index.html` in a browser runs a self-contained demo preview with sample data.
- **Competition-Grade Timing**:
  - Live monotonic nanosecond-backed race clock (`00:00.000` display).
  - **Pool & Touchpad Live** view with lane cards (`Lane 1`–`Lane 8`), keyboard shortcuts (`Space` to Start/Pause, `R` to stamp selected swimmer, `1`–`8` for lane touches).
- **Hardware Touchpad Integration**:
  - **USB / Serial (`pyserial`)**: Auto-scans COM ports for Arduino, RS-232/USB timing hubs (`9600`–`115200` baud).
  - **Network UDP + TCP Gateways**: UDP (`5005`) and persistent-connection TCP (`5006`) listeners for ESP32 / Raspberry Pi / Ethernet pad controllers, including `SPLIT` packets.
  - **Splash Lockout & Debounce**: Configurable start lockout window (default `2000ms`) and single-finish lock to prevent wave splashes from overwriting official times.
  - **Built-in Signal Simulator**: Test `START`, `RESET`, and `LANE:1`–`LANE:8` protocols (`START`, `LANE:3`, `L3`, `{"lane": 3}`).
- **Foolproof Time Entry & Auto-Rankings**:
  - Structured `MM : SS . cc` inputs + quick text entry (`28.45` or `1:05.32`), plus `DNS`, `DNF`, and `DQ` status tracking.
  - Automatic **Results** leaderboard grouped by Event and Category with tie handling (tied places split championship points), gap-to-leader, and team standings.
  - Intermediate **splits** per lane (`Shift+1`–`Shift+0` or the Split button), **check-in** tracking, and **meet records** that flag new records automatically (`MR` badge, `-- new meet record!` on the touch).
- **Meet-day safety nets**:
  - **Undo/redo** (`Ctrl+Z` / `Ctrl+Shift+Z`) for every roster change, a persistent **audit log** (`swim_audit.log`), per-lane **calibration offsets** applied to hardware touches, **false-start recall**, and automatic roster backups before imports.
  - **Meet setup** (name, date, 25/50 m pool, 6/8/10 lanes) stored in `meet_data.json` and printed on official documents.
- **Exports for every desk**:
  - Rosters, ranked leaderboards and team standings in `.csv`/`.xlsx`; a lane-by-lane **heat sheet** workbook for pool-deck recording; and a standalone **official results HTML** document to print or PDF from any browser.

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

## How It Compares

| Capability | Swim Meet Pro | Omega ARES / Colorado Systems (pro timing) | Hy-Tek Meet Manager / SwimTopia (meet management) |
| --- | --- | --- | --- |
| Race clock + touchpad capture | ✅ Serial + UDP + TCP, simulator, splash lockout, lane offsets | ✅ Certified consoles, ISB/backup buttons | ➖ Via timing hardware / mobile timers |
| Finish times to centiseconds | ✅ + manual splits | ✅ (also reaction times, auto splits) | ✅ Manual/multiple-timer entry averages |
| Roster import/export (CSV/Excel) | ✅ (incl. real Excel time cells) | ✅ | ✅ |
| Ranked results, ties, gaps, team scoring, records | ✅ All, with tie-split points | ✅ | ✅ |
| Meet setup, heat sheets, printing | ✅ Meet name/pool/lanes, heat-sheet workbook, printable official results (no seeding draw) | ➖ | ✅ Core purpose of both |
| Undo, audit trail, false-start recall | ✅ | ✅ | ⚠️ Varies |
| Entries, payments, live web results, cloud sync | ❌ Local desktop app only | ❌ | ✅ SwimTopia; ➖ Meet Manager desktop |
| Cost / hardware needed | Free, works with DIY Arduino/ESP32 pads | Five-figure certified systems | Subscription/desktop licence |

**Known limitations:** no reaction-time measurement or backup-button adjudication (needs certified start hardware); no automatic seeding draw — events/categories remain free text (a typo creates a separate filter group); no relay-exchange (takeover) timing; no cloud/online entries or live web results. Physical serial hardware could not be tested in development; the UDP **and** TCP paths were verified end-to-end on loopback (including `SPLIT` packets), and the serial message parser by unit tests.

## Download (no Python needed)

Grab **`SwimMeetPro.exe`** from the [latest GitHub Release](https://github.com/JohnyOhnedev/Swim/releases/latest), put it in any folder, and double-click. Windows 10/11 with Microsoft Edge WebView2 (preinstalled on Windows 11) is all it needs. Your meet data (`swim_data.json`, `meet_data.json`, `swim_audit.log`) is created beside the exe, so keep the exe in a folder you won't delete. Windows SmartScreen may warn about an unsigned binary — choose **More info → Run anyway**.

To rebuild the exe yourself, run `build_exe.bat` (requires Python 3.10+, produces `dist\SwimMeetPro.exe`).

## Setup & Running (from source)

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

<div align="center">

<img src="https://raw.githubusercontent.com/JohnyOhnedev/JohnyOhnedev/main/dist/snake.svg" alt="Contribution snake"/>

<img src="https://capsule-render.vercel.app/api?type=wavy&color=0:06b6d4,55:0e7490,100:0b1220&height=100&section=footer&fontSize=13&fontColor=ffffff&animation=fadeIn&reversed=true" alt="" width="100%"/>

</div>
