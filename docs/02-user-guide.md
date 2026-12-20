# 2. User guide

How to start NeoN PC Monitor and use every page and the desktop widget. Nothing
here needs Python: the app is a normal Windows program.

← Back to [README](README.md)

---

## 2.1 Starting and stopping

| Want to… | Do this |
|----------|---------|
| Open the app | Start Menu → **NeoN PC Monitor**, or double-click the widget, or run `NeoN PC Monitor\NeoN PC Monitor.exe`. |
| Open it when it's already running | Launch it again from anywhere. The running copy shows its window; a second copy never starts. |
| Hide the window | Click the window's **✕**. The window hides, but recording continues and the widget stays. |
| Quit completely | Settings → General → **Quit NeoN PC Monitor**, or right-click the widget → **Quit NeoN PC Monitor**. Recording stops until the next start. |
| Start with Windows | On by default. Settings → General → **Start with Windows**. |

On its first run, the exe adds a Start Menu shortcut and a startup shortcut (both with the duck icon) and
removes the old `PC Power Monitor.cmd` startup file from the Python-script days.

Recording starts when you **sign in** to Windows. Time on the sign-in screen is not counted.

## 2.2 Running in the background

Closing the window doesn't stop the app: it keeps recording, and the desktop widget keeps showing live
numbers. Reopen the window from the Start Menu (starting it again brings the running copy to the front) or
by double-clicking the widget. Quit from Settings → General or the widget's right-click menu.

> The taskbar readout of earlier builds was removed on 16 Dec 2026.

## 2.3 Window basics

- **Sidebar:** the duck and "NeoN", then the pages *Dashboard, Calendar, History, Widget, Settings*.
  The note at the bottom reminds you that figures are estimates.
- **Full screen without a title bar:** click the window's maximize button or press **F11**. Full screen
  opens on the monitor the window is on. Press **Esc** or **F11** to go back to a normal window.
- **Theme:** follows Windows light/dark by default and switches live when Windows does.

### Keyboard and mouse

| Key / action | Where | Effect |
|--------------|-------|--------|
| **F11** | anywhere | Toggle borderless full screen |
| **Esc** | anywhere | Close the part detail panel if one is open, otherwise leave full screen |
| **R** | Dashboard, edit mode | Turn the selected object 90° |
| Click a part | 3D setup or Parts list | Fly the camera to it and open its detail panel; click again to fly back |
| Drag | 3D setup | Rotate the view (yaw ±63°, tilt 14°–90°) |
| Scroll wheel | 3D setup | Zoom 0.6×–3× |
| Drag a thing | 3D setup, edit mode | Move it across the desk |

## 2.4 Dashboard

The top row has up to five **tiles**:

| Tile | Shows |
|------|-------|
| **Cycle cost so far** (red) | Money spent this billing cycle, and the cycle's dates (e.g. `DEC 15 08:00 → JAN 15 08:00`). |
| **Drawing now** | Live wall watts; CPU %, GPU %, screens on/off. Turns red under heavy load. |
| **Energy this cycle** | kWh this cycle; hours on and hours under heavy load. |
| **Current session** | How long the PC has been on since the last power-on, when it started and its kWh. |
| **Temperatures** | CPU and GPU °C. Red at ≥ 85 °C (CPU) or ≥ 80 °C (GPU). "CPU · N/A" means no CPU sensor is available (see [Troubleshooting](10-troubleshooting-and-limits.md)). |

Below the tiles are four **cards**:

### Setup (3D)

A live model of the desk. Labels (chips) float over each part with its live watts: *WALL*, *MONITORS*,
*CPU*, *BOARD·RAM·FANS*, *GPU*, *PSU*, plus one per custom part.

- **2D / 3D** buttons switch between the angled view and a top-down plan.
- **Fans spin faster** as load rises. **Cable dots** move faster as the device on that cable draws more.
- **Click a part** (in the scene or in the Parts card): the camera flies in, the other parts fade, and a
  **detail panel** opens with the model name, live watts, load and temperature, a 15-minute sparkline, this
  cycle's kWh and share of the total, and this session's kWh. **Reset view · Esc** closes it.
- **Edit layout:** click a thing and drag it across the desk; **Turn 90°** or **R** rotates it; the **Size**
  slider scales it; **Reset layout** puts everything back; **Done** leaves edit mode. Changes save as you go.
- With *Show the frame rate* on (Settings → Look), the card header shows `60 FPS · 8.6 MS`.

### Parts

One row per part: CPU, GPU, Board/RAM/fans, Monitors, PSU loss, then your own parts. Each row shows live
watts, a bar relative to the biggest part right now, and *cycle kWh · % of total*. Click a row to zoom the
3D view to that part. With more than five parts, the rows get more compact, and the list scrolls with the
mouse wheel. Parts set to *Uses no power* (a mouse pad) appear only in 3D, not here.

### Anomalies

What the app found unusual: crashes, the PC on when it's normally off, power far above usual for that time,
and patterns the model hasn't seen. The status line says whether it is still learning (it needs 14 days),
when the model was trained, or that training is running. **Train now** retrains it. The last five events
are listed with a short sentence each. See [Anomaly detection](12-anomaly-detection.md).

### Power · last 15 minutes

A smooth line of wall watts over the last 15 minutes, with the newest point easing toward the live value.
Grey bands mark heavy-load stretches. A pill marks the peak. The scale grows and shrinks smoothly.

### Gaming vs idle · Cycles

- **Gaming vs idle:** this cycle's energy split into heavy-load time (gaming) and normal/idle time, with
  hours and average watts for each, and a sentence like *"Gaming draws 2.4x the power per hour: 15% of the
  time, 30% of the energy this cycle."*
- **Cycles:** each of the last 12 billing cycles as a bar, in kWh. The dashboard keeps money to the one
  cycle-cost figure; per-cycle money is on History → Bills.

## 2.5 Calendar

A month grid (weeks start on Sunday). Each day shows its cost and *kWh · hours on*, and is shaded deeper the
more it cost. Small marks under the date count that day's sessions. The cycle start day carries a
*CYCLE* corner tag. A red square with a number marks days with anomalies. **Today**, **‹ Prev**,
**Next ›** move between months.

Click a day to see, on the right:

- Cost, energy, PC-on time and number of sessions.
- **Top apps:** the three apps in front the longest that day.
- A chart of the day's watts, 00–24 h, with each session shaded and numbered, and a dashed red line at
  each anomaly.
- The day's anomalies, above the sessions.
- One row per session: `#1 05:58 → 12:42`, duration, kWh, peak and average watts, heavy-load and
  screen-on time, its cost, and a bar showing how its energy split between parts.

## 2.6 History

Two views, chosen at the top: **Bills** and **Apps**.

### Bills

One billing cycle at a time; **‹ Prev / Next ›** step by cycle.

- **Cycle cost**, *In progress* or *Closed cycle*.
- Energy, PC on, Screen on, Heavy load, Sessions, Days with use, and **vs cycle before** (± %).
- **Cost per day:** bars stacked by part, on the **same scale every cycle** (the costliest day on record),
  so two cycles compare by eye.
- **Cost per cycle:** the last 12 cycles, current one highlighted, with their total.

### Apps (like Digital Wellbeing)

Choose **Day / Week / Cycle**; **‹ Prev / Next ›** step through them.

- **Screen time:** the total time an app was in front while the screen was on, with a bar chart by hour
  (Day) or by day (Week, Cycle) and a daily average.
- **Apps list:** icon, friendly name (e.g. *Brave Browser*), time in front, time open, estimated energy in
  kWh and a share bar. Sort by **Time** (in front), **Open** or **Energy**. Every app you had in front or
  open shows, however briefly; it scrolls. Background processes that were never in front or open show
  **BACKGROUND**, and only if they used 0.5 Wh or more.
- **Open time:** how long an app had a window on the taskbar, minimized or behind others included (Discord
  in the background, a game left open). Apps closed to the tray don't count. Recorded from 18 Dec 2026;
  older days show **NOT TRACKED**.
- **Click an app:** its own chart of time per hour/day, with total time, kWh and the average extra watts
  while it was in use.

Per-app energy is an estimate; see [Power and cost model](05-power-and-cost-model.md#57-per-app-energy).

## 2.7 Widget

A small card that floats on the desktop. Settings for it are on the **Widget** page, with a live preview:

| Setting | Options |
|---------|---------|
| Show the widget on the desktop | on / off |
| Size | Small (82 %), Medium, Large (122 %) |
| Where it sits | **On top** of other windows · **On the desktop** (behind windows) · **Normal window** |
| Opacity | 30 %–100 % |
| What it shows | Cycle cost, Today's cost, Current session, CPU and GPU load, CPU and GPU temperature, 15-minute graph |
| Move it back to the corner | Resets a widget you dragged off-screen |

On the widget itself: **drag** to move it, **double-click** to open the main window, **right-click** for
*Open*, *Widget settings* and *Hide*. A missing temperature shows as `--°`.

## 2.8 Settings

Five tabs.

### General

- **Appearance:** Match Windows / Light / Dark.
- **Your PC:** CPU model, GPU model, Monitors (names only, used in labels).
- **Wattages:** CPU idle, CPU full load, GPU idle, GPU full load, Board/RAM/drives/fans, Monitors.
- **PSU efficiency** (0–1, e.g. 0.85).
- **Electricity rate per kWh** and **Currency** (e.g. PHP shows ₱).
- **Billing cycle starts on day** (1–31) and **start time** (HH:MM, 24-hour).
- **Heavy load threshold** (%) and **Sample every** (seconds, minimum 2).
- **Start with Windows.**
- **Save settings.** Invalid values are rejected with a message. New values apply to new readings only;
  past readings keep the watts they were recorded with.
- An info panel on the right: where history is saved, how many readings and since when, the database size,
  what closing the window does, the Quit button, and where each temperature comes from.

### Parts

Your own parts. Each row: **Name**, **Watts**, **Draws power** (*While the PC is on* / *While the screen is
on* / *Under heavy load*), **Through the PSU** (tick for things powered from inside the case, like fans or
RGB strips), **3D model** and **Remove**. **+ Add a part**, then **Save parts**. Removing a part only hides it;
the energy it used stays in your history. The list scrolls when it is long.

- **Draws power** also has *Uses no power*, for things like a mouse pad or a wired keyboard: drawn in 3D,
  never counted.
- **3D model:** 29 models in five groups (Desk, Chargers & phone, Audio & network, Room, Other), e.g. keyboard, mouse pad, headset stand, mic, webcam, light bar, LED strip, phone + charger, wireless pad, controller charger, laptop charger, speakers, subwoofer, router, modem, switch, external drive, NAS, desk fan, air conditioner, printer, console, extra monitor, UPS. Picking one fills in its usual name, watts and power rule, unless you
  already typed your own.

### Setup

- **RGB colour** for fans, LED strips and keyboard: *Choose colour* or *Same as accent*.
- **Put everything back where it was:** resets the 3D layout.
- **Desk:** width (500–900), depth (180–320), shape (*Straight*, *L, wing left*, *L, wing right*, *Corner*),
  top (*Theme*, *Walnut*, *Oak*, *Black*, *White*, *Custom colour*), legs (*None*, *Four legs*, *Frame*,
  *Drawers*), leg height (60–160, drawn shortened so the desk still fits), *Monitor riser*, *Shelf behind*.
- **Keyboard, mouse & pad:** keyboard size (*Full*, *TKL*, *60 %*), *Keyboard RGB*, mouse pad size (*Small*,
  *Large*, *Desk-wide*) and style (*Lava* or *Plain colour*), and colours for the custom desk top, keyboard,
  mouse and plain pad. Every change shows in 3D at once.

### Dashboard

Tick which tiles and cards to show and order them with ↑ ↓. Cards fill the big slot first, then the tall
one on the right, then the bottom row.

### Look

- **Accent colour:** Portfolio red, Ember, Volt, Ice, Mint, Violet, or **Custom…**.
- **Frame rate:** 30 / 60 / 120 / 144 / **Unlimited**. Unlimited can use a whole CPU core while the
  Dashboard is in front. In the background the app caps itself at 30 fps.
- **3D quality:** *High* (smooth edges + glow), *Balanced* (glow), *Power saver* (neither).
- **Motion and texture:** fans spin faster under load, reduce motion (no camera glides), grain texture on
  the page, show the frame rate on the Setup card.

Next: [System architecture](03-architecture.md).
