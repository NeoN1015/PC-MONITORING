<img src="images/banner.png" alt="Every watt, in pesos. NeoN PC Monitor for Windows, by NeoN" width="100%">

**NeoN PC Monitor** is a Windows app that estimates how much power a PC uses and what it costs. It shows live watts on a 3D model of my desk, tracks the electricity bill, and keeps a history of every session and app.

<p align="center"><img src="images/setup.gif" alt="The 3D desk turning, with live watts on each part" width="1000"></p>

> **The watts are estimates, not meter readings.** They're worked out from the wattages you enter and how hard the PC is working. See [limits](#limits).

**Contents:** [How it works](#how-it-works) · [The app](#the-app) · [Features](#features) · [Run it](#run-it) · [Architecture](#architecture) · [Power and cost](#power-and-cost) · [Database](#database) · [Anomaly detection](#anomaly-detection) · [Performance](#performance) · [Testing](#testing) · [Limits](#limits) · [Design](#design)

## How it works

<img src="images/how-it-works.png" alt="1. Read the PC. 2. Work out watts. 3. Save it all. 4. See the cost." width="100%">

A PC has no built-in power meter. A wall meter shows the total, but not why a month was expensive. This app answers two questions: **what is drawing power right now**, and **what made this month's bill higher**.

## The app

### Dashboard

The bill so far, live watts, each part's share, the last 15 minutes, and gaming compared with normal use.

<img src="images/dashboard.png" alt="Dashboard with the cycle cost, live watts, 3D desk and parts list" width="100%">

### Click a part to fly to it

The camera moves to the part and opens its load, temperature and energy.

<img src="images/part-gpu.png" alt="The camera zoomed in on the GPU, with its detail panel open" width="100%">

### Calendar

Each day shows its cost, energy and hours. Click one for its sessions, from power-on to shutdown.

<img src="images/calendar.png" alt="A month of daily costs, with one day's sessions and power chart" width="100%">

### Bills

One billing cycle at a time, split by part. Red marks show days with a crash or unusual use.

<img src="images/bills.png" alt="Cost per day and cost per billing cycle, stacked by part" width="100%">

### Apps

Like Digital Wellbeing on a phone: time in front, time open, and the energy each app caused.

<img src="images/apps.png" alt="Apps ranked by time, with time open and estimated energy" width="100%">

### Desktop widget

A small panel that stays on the desktop. You choose its size, position and contents.

<img src="images/widget.png" alt="Widget settings with a live preview" width="100%">

### Your own desk

Change the desk, keyboard, mouse and pad, or add your own parts from 29 models.

<img src="images/settings.png" alt="Desk settings: size, shape, legs, keyboard and colours" width="100%">

## Features

| | |
|---|---|
| **Live 3D desk** | Drawn in Python, with no game engine. Cable dots move faster as watts rise |
| **Billing cycles** | Starts on your own bill's day and time, with your own rate |
| **Your own parts** | Add a lamp, speakers or a router, and when each one draws power |
| **App tracking** | Time in front, time open and energy, by day, week or cycle |
| **Crash log** | Flags unexpected restarts recorded by Windows |
| **Anomaly detection** | An LSTM autoencoder that learns what's normal for this PC |
| **Temperatures** | GPU from the AMD driver. CPU through LibreHardwareMonitor |
| **Themes** | Dark, light or system, with your own accent and RGB colours |
| **Runs by itself** | The built app starts with Windows and keeps recording when the window is closed |
| **Private** | No account, telemetry or outside connections. Your history stays in one file on your PC |

## Run it

You need Windows and Python. I built and tested it on Windows 11 with Python 3.12.

```powershell
pip install -r requirements.txt
```

```powershell
python app.py
```

Then open **Settings → Parts** and enter your own parts' idle and full-load watts. The defaults are for my PC, and they affect the numbers more than anything else. Set your rate and billing day in **Settings → General**.

- **CPU temperature** is optional and needs [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) running.
- **GPU temperature** works on AMD cards only.
- **Training the anomaly model** is optional and needs `pip install tensorflow`.
- **To build the .exe**, see [Build and release](docs/08-build-and-release.md).

## Architecture

One process, three threads. Measuring must never pause, and a slow database query must never freeze the window.

```mermaid
flowchart LR
    W[Windows counters<br/>CPU, GPU, screen, apps] --> S
    A[AMD driver<br/>GPU temperature] --> S
    S[Sampler thread<br/>every 5 s] --> D[(usage.db<br/>SQLite)]
    S -->|latest reading| U[UI thread<br/>Tkinter and 3D scene]
    U -->|asks| K[Worker thread<br/>queries and anomaly scoring]
    K <--> D
    K -->|results| U
    U <-->|one day, or apps| D
    T[Training process<br/>TensorFlow] -->|model files| K
    D --> T
```

| File | Lines | What it does |
|---|---:|---|
| [`app.py`](app.py) | 2,380 | The window, every page, settings and the frame loop |
| [`scene3d.py`](scene3d.py) | 1,030 | The 3D desk: camera, models, clicking and glow |
| [`anomaly.py`](anomaly.py) | 490 | Training, scoring and crash detection |
| [`sampler.py`](sampler.py) | 440 | Reads the PC, saves readings, runs the database queries |
| [`widget.py`](widget.py) | 230 | The desktop widget |
| [`livechart.py`](livechart.py) | 130 | The live 15-minute chart |
| [`temps.py`](temps.py) | 110 | GPU and CPU temperatures |
| [`worker.py`](worker.py) | 80 | Background queries |
| [`power.py`](power.py) | 70 | The watts and billing-cycle math |
| [`duck.py`](duck.py) | 50 | The pixel duck |

**Built with** Python, Tkinter, Pillow, NumPy, Matplotlib, SQLite, psutil and pywin32. The 3D scene is projected and drawn on the CPU with Pillow, one image per frame.

The widget's picture is also served at `http://127.0.0.1:47615` so a cooler's screen can show it. The address only works on the same PC, but any program or web page open there can read that picture.

More: [architecture](docs/03-architecture.md) · [module reference](docs/06-module-reference.md) · [rendering](docs/07-rendering-and-performance.md)

## Power and cost

Power rises in a straight line between a part's idle and full-load watts:

```text
part watts = idle + load% × (full − idle)
DC         = CPU + GPU + board, RAM and fans
PSU loss   = DC ÷ efficiency − DC
wall watts = DC + PSU loss + monitors + your own parts
kWh        = watts × seconds ÷ 3,600,000
cost       = kWh × rate
```

**Example:** CPU at 14%, GPU at 2.7%, screen on.

| Part | Calculation | Watts |
|---|---|---:|
| CPU | 20 + 0.14 × 85 | 31.90 |
| GPU | 15 + 0.027 × 185 | 20.00 |
| Board, RAM, fans | constant | 35.00 |
| PSU loss | 86.90 ÷ 0.85 − 86.90 | 15.33 |
| Monitors | screen on | 25.00 |
| **At the wall** | | **127.23** |

An hour of that is 0.127 kWh, or about **₱1.53** at ₱12 per kWh.

**Per app:** only the CPU and GPU power *above idle* is shared out. CPU energy is split by each app's share of CPU time, and GPU energy by its share of 3D use. Monitors, idle power and PSU loss aren't charged to any app.

**Sessions:** a gap of more than 5 minutes between readings starts a new session. Sleep isn't counted as use.

Every formula: [Power and cost model](docs/05-power-and-cost-model.md)

## Database

Everything is in one SQLite file, saved after every reading, so a power cut loses only the last few seconds.

| Table | One row per | Holds |
|---|---|---|
| `samples` | reading, every 5 s | Load, screen, watts per part, temperatures |
| `app_usage` | app, per reading | Time in front, time open, CPU and GPU energy |
| `app_hours` | app, per hour | The same sums, kept in step by a trigger |
| `app_info` | app | Its name and icon path |
| `anomalies` | event | When, what kind and a plain explanation |

The app never deletes history. Old databases are upgraded when they're opened. Schema: [Data model](docs/04-data-model.md)

## Anomaly detection

It's built to catch use that doesn't fit, such as the PC running at 3 AM or drawing far more than usual for that hour.

| Kind | How it's found |
|---|---|
| **Crash** | Windows event Kernel-Power 41, an unexpected restart |
| **Schedule** | On when this PC is normally off, or far above the usual watts, in 15-minute slots across the week |
| **Point** | One reading the model can't rebuild well |
| **Collective** | A few minutes in a row that don't match the usual patterns |

The model is an LSTM autoencoder. It learns to rebuild 24 readings in a row (about 2 minutes) from 9 features, and a large rebuilding error means something unusual.

```text
Input 24×9 → LSTM 64 → Dropout → Dense 24 → Repeat 24 → LSTM 64 → Dropout → Dense 9
```

Training uses TensorFlow in its own low-priority process. The app scores new readings with a small NumPy version of the same network, so TensorFlow is never loaded while you use it. The two match to within 0.000001 in the tests.

**Status:** crash detection works now. The model needs 14 days of real history before its first training, so **its accuracy hasn't been measured yet**.

The method is adapted, with permission, from [hedrickdocks' LSTM autoencoder project](https://github.com/hedrickdocks/LSTM-Autoencoder-for-Anomaly-Detection-in-Time-Series-data). I changed the features to fit a PC, kept the threshold data separate from the data used to stop training, and added crash detection. Details: [Anomaly detection](docs/12-anomaly-detection.md)

## Performance

### Fixing a 1.6-second freeze

After a few days of use, the Apps page froze on every click. Timing the buttons on a copy of real data showed three causes:

1. **Too much adding up.** Every click summed the raw records again, from a table that had reached 621,000 rows. An hourly table with about 3,800 rows now holds the same totals, and a database trigger keeps it current.
2. **Too many widgets.** The list was rebuilt from hundreds of Tkinter widgets. It's now drawn on one canvas.
3. **Work on the UI thread.** The Bills and Calendar month queries moved to the worker thread.

| Action | Before | After |
|---|---:|---:|
| Show a whole billing cycle | 1,616 ms | 64 ms |
| Click an app | 1,451 ms | 42 ms |
| Sort by time open | 1,362 ms | 16 ms |
| Open History | 340 ms | 25 ms |
| Open Calendar | 190 ms | 86 ms |

These are the times until the page responds. Bills and the Calendar month fill in just after. The hourly totals matched the raw records for all 228 apps.

### Keeping the 3D smooth

| Change | Result |
|---|---|
| Drew outlines and solid shapes without blending | 23 → 11 ms per 3D frame |
| Redrew the live chart only when it changed | 12.5 → 8.6 ms per frame |
| Fixed the frame timing | 36 → 60 fps at the 60 fps setting |
| Paused drawing while the window is dragged | 75 → 1 frame drawn in a 1-second drag |

Measured on a Ryzen 7 7700. At 60 fps the app uses about 57% of one CPU core while the dashboard is in front. More: [Rendering and performance](docs/07-rendering-and-performance.md)

## Testing

```powershell
python test_power.py
```

20 groups of checks cover the power math, short months, sessions, app totals, all 29 models, the anomaly rules, database upgrades, first start and the NumPy model. They use temporary databases, so they never touch your history. The NumPy check is skipped if TensorFlow isn't installed.

[`verify_calcs.py`](verify_calcs.py) recalculates saved readings separately from the app's own code. More: [Testing](docs/09-testing.md)

## Limits

- **It isn't a meter.** Accuracy depends on the wattages you enter. Check them with a plug-in meter if you need a close figure.
- **Real chips aren't linear.** Boost clocks and voltage change the power at a given load.
- **GPU load means 3D load.** Video decoding and compute work aren't counted.
- **Changing your rate changes past costs too,** because the rate isn't saved with each reading.
- **The database grows** by about 1 MB per hour of use, and nothing is deleted.
- **Windows only.**

## Design

Near-black, one red, and a pixel duck. The headings are Bahnschrift and the small labels are Cascadia Mono.

| Background | Panel | Text | Muted | Red |
|---|---|---|---|---|
| `#0B0707` | `#140D0D` | `#F3ECE8` | `#A3938F` | `#E1252F` |

## Documentation

| | |
|---|---|
| [Overview](docs/01-overview.md) | [User guide](docs/02-user-guide.md) |
| [Architecture](docs/03-architecture.md) | [Data model](docs/04-data-model.md) |
| [Power and cost model](docs/05-power-and-cost-model.md) | [Module reference](docs/06-module-reference.md) |
| [Rendering and performance](docs/07-rendering-and-performance.md) | [Build and release](docs/08-build-and-release.md) |
| [Testing](docs/09-testing.md) | [Troubleshooting and limits](docs/10-troubleshooting-and-limits.md) |
| [Research paper, 22 references](docs/11-research-paper.md) | [Anomaly detection](docs/12-anomaly-detection.md) |

## Contact

Questions, or want to work together? Reach me through [my portfolio](https://neon1015.github.io/NEON_PORTFOLIO/).

<sub>The screenshots show my own PC and real history from December 2026. © 2026 NeoN. All rights reserved: please ask before reusing the code, design or images.</sub>
