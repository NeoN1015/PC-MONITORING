# 3. System architecture

NeoN PC Monitor is one Windows process with three threads: a **sampler** that measures the PC and writes
to SQLite every few seconds, a **worker** that runs the dashboard's database queries, and the **UI thread**
(Tkinter) that draws the window and the widget. They share one database file and one
settings dictionary. This page shows how the pieces fit, how data flows, and the order things happen in.

All diagrams are Mermaid; they render in Obsidian and on GitHub.

← Back to [README](README.md)

---

## 3.1 Context: the app and what it talks to

```mermaid
flowchart LR
    user([You])
    subgraph Windows
        pdh[Performance counters<br/>GPU Engine 3D, Process V2]
        psutil[psutil<br/>CPU %]
        input[Last input time<br/>GetLastInputInfo]
        powercfg[powercfg<br/>display timeout]
        fg[Foreground window<br/>GetForegroundWindow]
        startup[Start Menu + Startup<br/>shortcuts]
    end
    adl[AMD driver<br/>atiadlxx.dll]
    lhm[LibreHardwareMonitor<br/>WMI, optional]

    app[[NeoN PC Monitor.exe]]
    db[(usage.db<br/>SQLite)]
    cfg[/config.json/]

    pdh --> app
    psutil --> app
    input --> app
    powercfg --> app
    fg --> app
    adl -->|GPU °C| app
    lhm -.->|CPU °C| app
    app -->|first run| startup
    app <--> db
    app <--> cfg
    user <-->|window, widget| app
```

Everything stays on the PC. The app makes no outside connections and has no account or telemetry. It does serve one
picture on `http://127.0.0.1:47615`, a local-only address, so a cooler-screen plugin can show the widget. Any program or
web page open on the same PC could read that picture.

## 3.2 Containers: threads, stores and windows

```mermaid
flowchart TB
    subgraph proc["NeoN PC Monitor.exe (one process)"]
        direction TB
        subgraph sampler_t["Sampler thread · sampler.Sampler"]
            counters[Counters<br/>PDH query]
            temps[Temps<br/>AmdGpu + HwMonitorCpu]
            power[power.breakdown]
            attr[attribute<br/>per-app energy]
        end
        subgraph worker_t["Worker thread · worker.Worker"]
            jobs[job_fast / job_slow]
            tracker[SessionTracker]
        end
        subgraph ui_t["UI thread · app.App (Tkinter mainloop)"]
            refresh[refresh every 2 s]
            frame[frame loop 30–144 fps / unlimited]
            pages[Pages: Dashboard · Calendar · History · Widget · Settings]
            scene[scene3d.Scene]
            chart[livechart.LiveChart]
            widget[widget.DesktopWidget]
        end
        latest{{sampler.latest<br/>dict in memory}}
        cfgd{{cfg dict<br/>shared, edited in place}}
    end
    db[(usage.db)]
    cfgf[/config.json/]

    counters --> power --> attr
    temps --> latest
    power --> latest
    sampler_t -->|INSERT + COMMIT every sample| db
    worker_t -->|SELECT| db
    jobs -->|results via queue| refresh
    ui_t -->|SELECT for Calendar day, History apps| db
    latest -->|read| refresh
    latest -->|read| frame
    cfgd --- sampler_t
    cfgd --- ui_t
    ui_t -->|save_cfg| cfgf
    refresh --> widget
    refresh --> pages
    frame --> scene
    frame --> chart
```

| Thread | Code | Owns | Talks to the others through |
|--------|------|------|------------------------------|
| **Sampler** | `sampler.Sampler.run` | Its own SQLite connection, the PDH counter query, the temperature readers | Writes rows to `usage.db`; replaces `self.latest` (a dict) after each sample |
| **Worker** | `worker.Worker.run` | Its own SQLite connection | A job queue in, a result queue out; `poll()` delivers results on the UI thread |
| **UI** | `app.App` + Tk `mainloop` | All windows and widgets; a third SQLite connection for Calendar/History | Reads `sampler.latest`, asks the worker, edits the shared `cfg` dict |

Why three threads: sampling must never pause (or readings would have gaps), and database queries over a long
cycle must never stall the animation. SQLite handles the three connections; the sampler writes readings and the worker writes anomaly events.

## 3.3 Components and files

```mermaid
flowchart LR
    app[app.py<br/>App, pages, settings,<br/>install, single instance]
    sampler[sampler.py<br/>Sampler, Counters, queries]
    power[power.py<br/>watts and cycle math]
    worker[worker.py<br/>Worker, SessionTracker]
    temps[temps.py<br/>AmdGpu, HwMonitorCpu]
    scene[scene3d.py<br/>Scene, Raster]
    live[livechart.py<br/>LiveChart, spark]
    widget[widget.py<br/>render, DesktopWidget]
    duck[duck.py<br/>logo pixels, .ico]

    app --> sampler
    app --> power
    app --> worker
    app --> scene
    app --> live
    app --> widget
    app --> duck
    sampler --> power
    sampler -.->|lazy import| temps
    worker --> sampler
    scene --> duck
    live --> scene
    widget --> scene
    widget --> live
    widget --> duck
```

| File | Lines | Role |
|------|-------|------|
| `app.py` | ~2380 | Entry point. Themes, the `App` class (every page, settings, refresh and frame loops), full screen, install/shortcuts, single-instance guard. |
| `sampler.py` | ~440 | The sampler thread, Windows counters, foreground app, per-app attribution, DB schema (`connect`) and all read queries. |
| `power.py` | ~70 | Pure math: watts per part, extra parts, kWh, cost, billing-cycle bounds. No Windows calls. |
| `worker.py` | ~80 | Background query thread and the incremental current-session tracker. |
| `temps.py` | ~110 | GPU temperature from AMD ADL; CPU temperature from LibreHardwareMonitor WMI. |
| `scene3d.py` | ~1020 | The 3D desk: projection, camera, picking, edit mode, the Pillow rasterizer with bloom. |
| `livechart.py` | ~130 | The live 15-minute chart and the sparkline helper. |
| `widget.py` | ~230 | Renders the widget card and manages its borderless window. |
| `duck.py` | ~50 | The NeoN pixel duck: draws it and writes `duck.ico`. |
| `test_power.py` | ~290 | Assertion tests (see [Testing](09-testing.md)). |

Details of every function: [Module reference](06-module-reference.md).

## 3.4 Startup sequence

```mermaid
sequenceDiagram
    autonumber
    participant W as Windows
    participant M as main (app.py)
    participant I as install()
    participant A as App.__init__
    participant S as Sampler thread
    participant K as Worker thread

    W->>M: start exe (Startup shortcut, Start Menu or click)
    M->>M: SetProcessDpiAwareness(1)
    M->>M: SetCurrentProcessExplicitAppUserModelID("NeoN.PCPowerMonitor")
    M->>M: CreateMutex("PCPowerMonitor.SingleInstance")
    alt another copy already running
        M->>W: SetEvent("PCPowerMonitor.Show")
        M-->>W: exit (the running copy shows its window)
    else first copy
        M->>I: (exe only) Start Menu + Startup shortcuts, remove old .cmd
        M->>A: App()
        A->>A: load config.json over DEFAULTS
        A->>A: timeBeginPeriod(1)
        A->>S: start (connect DB, migrate schema)
        A->>K: start
        A->>A: build window, sidebar, all five pages
        A->>A: DesktopWidget.apply()
        A->>A: refresh(), frame(), watch_show()
        A->>A: Tk mainloop
    end
```

Key points:

- **Single instance:** two copies would count every reading twice. The named mutex
  `PCPowerMonitor.SingleInstance` stops a second copy, and the named event `PCPowerMonitor.Show` tells the
  first copy to bring its window forward (checked every 300 ms by `watch_show`).
- **Taskbar identity:** the AppUserModelID gives the app its own taskbar button with the duck icon instead
  of grouping under Python.
- **DPI awareness** makes window coordinates real pixels, which full screen and the widget need.

## 3.5 Data flow: one sample (sampler thread)

Every `sample_seconds` (default 5 s):

```mermaid
sequenceDiagram
    participant S as Sampler
    participant P as PDH counters
    participant U as psutil
    participant B as power.breakdown
    participant T as Temps
    participant D as usage.db

    S->>P: CollectQueryData → GPU 3D % total, GPU % per PID, CPU share per process
    S->>U: cpu_percent()
    S->>S: screen_on = idle_seconds() < display timeout
    S->>B: breakdown(cfg, cpu, gpu, screen_on)
    B-->>S: {cpu, gpu, base, monitor, psu_loss, x:<id>…} watts
    S->>T: read() → cpu_temp, gpu_temp, gpu_hotspot
    S->>S: secs = min(time since last sample, 3 × interval)
    S->>D: INSERT INTO samples
    S->>S: foreground_pid(); attribute() → per-app [fg_secs, cpu_wh, gpu_wh]
    S->>D: INSERT INTO app_usage (top 15 apps + Other)
    S->>D: INSERT app_info for apps seen the first time (exe path, friendly name)
    S->>D: COMMIT
    S->>S: latest = {...}   (read by the UI thread)
```

The `secs` cap means a sleep or hibernate is not counted as uptime. Formulas are in
[Power and cost model](05-power-and-cost-model.md).

## 3.6 Data flow: the 2-second refresh (UI thread)

```mermaid
sequenceDiagram
    participant R as App.refresh (every 2 s)
    participant K as Worker
    participant D as usage.db
    participant UI as Tiles, Parts, widget

    R->>K: ask("fast", job_fast)   today totals, current session, 16-min trace
    alt every 5th tick (10 s)
        R->>K: ask("slow", job_slow)   cycle totals, extra-part totals, past cycles
    end
    K->>D: SELECT …
    R->>UI: update from sampler.latest (watts, load, temps, part bars)
    R->>UI: widget card
    Note over R: every 3rd tick: Windows theme changed? rebuild UI
    Note over R: every 30th tick: redraw Calendar/History if open
    K-->>R: results on the queue
    R->>R: frame() calls worker.poll() → got_fast / got_slow → redraw tiles, chart data
```

A key is only queued once at a time (`Worker.pending`), so a slow query can't pile up.

## 3.7 Data flow: one frame (UI thread)

```mermaid
flowchart TD
    start([frame]) --> moving{window or widget<br/>dragged in last 0.3 s?}
    moving -- yes --> wait30[[after 30 ms]]
    moving -- no --> poll[worker.poll: deliver results]
    poll --> vis{window visible<br/>and on Dashboard?}
    vis -- no --> wait200[[after 200 ms]]
    vis -- yes --> s3d[Scene.draw: 3D desk]
    s3d --> bars[ease part bars, redraw changed ones]
    bars --> split[Gaming vs idle bar]
    split --> lc[LiveChart.draw: skipped if nothing changed]
    lc --> fps{fps setting}
    fps -- "0 = Unlimited" --> cap{window in front?}
    fps -- "30…144" --> cap
    cap -- no --> c30[cap at 30 fps]
    cap -- yes --> pace[deadline pacing: next_frame += 1/fps]
    c30 --> pace
    pace --> again[[after delay]]
```

Details and timings: [Rendering and performance](07-rendering-and-performance.md).

## 3.8 Windows and their owners

| Window | Created by | Kind |
|--------|-----------|------|
| Main window | `App.__init__` (`tk.Tk`) | Normal window; ✕ hides it (`withdraw`); F11/maximize → borderless full screen on the current monitor |
| Desktop widget | `DesktopWidget.build` | Borderless `Toplevel`, tool window, `-transparentcolor` for cut corners; topmost, bottom-most or normal |
| Colour pickers | `tkinter.colorchooser` | Standard dialog |

## 3.9 State and persistence

| State | Where | Lifetime |
|-------|-------|----------|
| Every reading | `usage.db` → `samples` | Forever (the app never deletes) |
| Per-app use | `usage.db` → `app_usage`, `app_info` | Forever |
| Settings, layout, widget, parts | `config.json` (written by `save_cfg`) | Until changed |
| Latest reading | `Sampler.latest` (memory) | Replaced each sample |
| Dashboard query results | `App.dash` (memory) | Replaced each refresh |
| Current session | `SessionTracker.cur` (memory) | Rebuilt from the DB on start |
| "Start with Windows turned off" | `.no-autostart` file next to the exe | Until turned back on |
| Program icon | `duck.ico` next to the exe (written on start) | Rewritten each start |

Schema and keys: [Data model](04-data-model.md).

## 3.10 Design decisions

| Decision | Why |
|----------|-----|
| Tkinter + Pillow, not a web view or game engine | Ships in one folder with Python, starts fast, no GPU dependency. The 3D scene is drawn by Pillow into one image per frame, which is far cheaper than hundreds of canvas items. |
| SQLite, commit per sample | Nothing is lost on shutdown or power cut; one file is easy to back up. |
| Estimate from load × wattage | AMD consumer GPUs and Ryzen CPUs expose no easy wall-power reading; this works without admin rights or drivers. |
| Sampler and worker threads | Sampling cadence and UI smoothness never depend on each other. |
| Painter's sort instead of a z-buffer | Simple and fast in pure Python; rotation is limited to ±63° yaw so the sort stays correct. |
| Data next to the exe | The app is self-contained in one folder; moving the folder moves the history with it. |
| Anomaly training in its own process | TensorFlow uses ~500 MB and minutes of CPU. The app starts `NeoN PC Monitor.exe --train` at below-normal priority and never imports TensorFlow itself; it scores every 60 s on the worker thread with a numpy copy of the LSTM (~1 ms a minute). See [Anomaly detection](12-anomaly-detection.md). |

Next: [Data model](04-data-model.md).
