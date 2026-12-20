# 1. Overview

NeoN PC Monitor is a Windows desktop app that estimates how much electricity one home PC uses and what it
costs. It reads CPU load, GPU load and whether the screen is on every few seconds, turns them into watts
using the wattages you enter for each part, and saves every reading to a local SQLite database. From that
history it shows the live draw, the cost of the current billing cycle, a calendar of power-on sessions, bills
per cycle, and which apps you used and how much energy they caused.

← Back to [README](README.md)

---

## 1.1 What problem it solves

A desktop PC has no built-in power meter. A wall meter tells you the total, but not *why* a month was
expensive. This app answers two questions:

1. **Right now:** how many watts is the PC drawing, and which part is drawing them? (A one-second glance,
   for example while gaming.)
2. **This month:** what will the electricity bill for this PC be, and what made it higher or lower?

Every number is an **estimate** built from the wattages you type in, not a measurement from a meter. The app
says so in its sidebar and never presents figures as meter readings.

## 1.2 Feature list

| Area | What it does |
|------|--------------|
| **Dashboard** | Tiles: cycle cost, drawing now, energy this cycle, current session, temperatures. Cards: a live 3D model of the desk, the parts list, a 15-minute power chart, gaming vs idle, past cycles. |
| **3D setup** | A drawn model of the real desk: two monitors, keyboard pad, the dual-chamber case with spinning RGB fans, the GPU, the AIO pump screen (showing the NeoN duck) and power cables whose dots move faster as watts rise. Click a part to fly the camera to it and open a detail panel. Edit mode lets you drag, turn and resize things. |
| **Calendar** | A month grid where each day shows cost and kWh, shaded by spend. Clicking a day shows its sessions (power-on to shutdown), a day chart and its top 3 apps. |
| **History → Bills** | One billing cycle at a time: cost, energy, PC-on time, screen-on time, heavy-load time, sessions, change vs the previous cycle, a cost-per-day chart, and cost per cycle for the last 12 cycles. |
| **History → Apps** | Like a phone's Digital Wellbeing: screen time per day or hour, and each app's time in front and estimated energy, by Day, Week or Cycle. |
| **Desktop widget** | A small floating card with watts, cycle cost, today, session, load, temperatures and a sparkline. Size, opacity, position and contents are configurable. |
| **Temperatures** | GPU edge and hotspot temperature from AMD's driver. CPU temperature when LibreHardwareMonitor is running. |
| **Your own parts** | Add speakers, a lamp, a router, extra fans… with watts and when they draw power. They get their own card, history and 3D model. |
| **Customization** | Light/dark/system theme, accent colour, RGB colour, frame rate (30/60/120/144/Unlimited), 3D quality, which tiles and cards show and in what order, motion and grain options. |
| **Runs on its own** | Starts with Windows, keeps recording while the window is closed, and saves every reading immediately so a restart or power cut loses at most a few seconds. |

## 1.3 The PC it was built for

The default wattages and the 3D model match the owner's setup:

| Part | Model | Default idle → full load |
|------|-------|--------------------------|
| CPU | AMD Ryzen 7 7700 | 20 W → 105 W |
| GPU | ASUS Radeon RX 9060 XT | 15 W → 200 W |
| Board, RAM, drives, fans | – | 35 W (constant) |
| Monitors | MSI MAG 245F + Acer SA222Q | 25 W while the screen is on |
| PSU | – | 85 % efficient |
| Case | darkFlash dual-chamber | (drawn in 3D) |

Electricity rate default: **₱12.00 per kWh**, currency PHP. All of these are editable in Settings.

## 1.4 Design principles

These shape every screen:

1. **Money first.** Every view leads with cost; kWh, hours and load support it.
2. **Honest estimates.** Figures are labelled as estimates and never dressed as meter readings.
3. **Glanceable live, readable history.** The live view answers in one second; history answers
   "why is this month higher".
4. **Never lose data.** Nothing in the app deletes history. Removing a custom part only hides it.

The look follows the owner's portfolio (NeoN): near-black `#0b0707`, warm white `#f3ece8`, red `#e1252f`
(light theme `#f6f3ef` / `#141111` / `#c8141f`), sharp chamfered panels on a film-grain texture, condensed
Bahnschrift headings and Cascadia Mono labels. The pixel duck logo is the same drawing as the portfolio's.

## 1.5 Glossary

| Term | Meaning |
|------|---------|
| **Sample / reading** | One row in the `samples` table: load, screen state and estimated watts over the last few seconds. |
| **Sample interval** | How often a reading is taken (`sample_seconds`, default 5 s, minimum 2 s). |
| **Heavy load** | CPU or GPU use at or above `heavy_threshold` (default 50 %). Shown in red. |
| **Session** | An unbroken stretch of readings: from power-on (or wake) to shutdown (or sleep). A gap longer than 5 minutes starts a new session. |
| **Billing cycle** | The month the bill covers. It starts on `cycle_day` at `cycle_time` and runs to the same moment the next month. Day 31 falls on a short month's last day. |
| **PSU loss** | Power lost as heat inside the power supply: `DC watts ÷ efficiency − DC watts`. |
| **Wall watts / total** | Everything the PC setup pulls from the outlet: parts + PSU loss + monitors + your own parts. |
| **Extra / custom part** | A part you added yourself; stored as `x:<id>` in readings. |
| **Foreground app** | The program whose window is in front; it earns screen time. |
| **Frame** | One redraw of the 3D scene and charts (up to 30–144 per second, or unlimited). |
| **Tick / refresh** | The 2-second data update of tiles and widget. |

## 1.6 Where things are

```
pc-power-monitor/
├── NeoN PC Monitor/          ← the installed app (run this)
│   ├── NeoN PC Monitor.exe
│   ├── _internal/            ← bundled Python and libraries
│   ├── usage.db              ← your history (never delete)
│   ├── config.json           ← your settings
│   └── duck.ico
├── app.py  sampler.py  power.py  worker.py  scene3d.py  livechart.py
├── widget.py  temps.py  duck.py      ← source code
├── test_power.py             ← tests
├── docs/                     ← this documentation
├── usage.db, config.json     ← old backup from before the .exe (stopped 2026-12-16 13:51)
```

Next: [User guide](02-user-guide.md).
