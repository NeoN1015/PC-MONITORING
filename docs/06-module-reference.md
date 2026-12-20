# 6. Module reference

Every source file: what it's for, its classes and functions, their inputs and outputs, and who calls them.
Read [Architecture](03-architecture.md) first for how the modules fit together. Line counts are approximate.

← Back to [README](README.md)

---

## 6.1 `power.py`: power and cycle math (~70 lines)

Pure functions with no Windows or UI calls, so they're easy to test.

| Name | Signature | Returns | Used by |
|------|-----------|---------|---------|
| `PARTS` | tuple | `("cpu", "gpu", "base", "monitor", "psu_loss")`: the built-in parts, in DB column order | everywhere |
| `WHEN` | dict | Custom part conditions → labels: `pc`, `screen`, `heavy` | Settings → Parts |
| `component_watts` | `(idle_w, max_w, load_pct)` | `idle + clamp(load,0,100)/100 × (max − idle)` | `breakdown` |
| `extra_watts` | `(cfg, cpu_pct, gpu_pct, screen_on)` | `{"x:<id>": watts}` for visible custom parts | `breakdown` |
| `breakdown` | `(cfg, cpu_pct, gpu_pct, screen_on)` | `{part: watts}`, built-in + custom; sums to wall watts | Sampler, tests |
| `total_watts` | same | `sum(breakdown(...))` | tests |
| `kwh` | `(watts, seconds)` | `watts × seconds / 3,600,000` | tests |
| `cost` | `(kwh, rate)` | `kwh × rate` | `App.peso` |
| `shift_month` | `(dt, n, day)` | `dt` moved `n` months onto `day`, clamped to the month's length | `cycle_bounds` |
| `cycle_bounds` | `(day, "HH:MM", now)` | `(start, end)` of the billing cycle containing `now` | `App.cycle` |

Formulas explained: [Power and cost model](05-power-and-cost-model.md).

## 6.2 `sampler.py`: measurement and queries (~330 lines)

### Constants

| Name | Value |
|------|-------|
| `GPU_COUNTER` | `\GPU Engine(*engtype_3D)\Utilization Percentage` |
| `PROC_COUNTER` | `\Process V2(*)\% Processor Time` (instances `name:pid`) |

### Schema

| Name | Purpose |
|------|---------|
| `connect(db_path)` | Opens SQLite, creates/migrates `samples`, `app_usage`, `app_info` and their indexes, commits, returns the connection. Called once per thread. See [Data model § 4.6](04-data-model.md#46-schema-upgrades). |

### Measuring

| Name | Purpose |
|------|---------|
| `class Counters` | One long-lived PDH query. `read()` → `(gpu_total_%, {pid: gpu_%}, {pid: (name, cpu_share)})`. Each read covers the whole time since the previous one. Falls back to no per-process CPU on Windows builds without `Process V2`. |
| `gpu_load()` | One-off GPU % (1 s sample). Kept for compatibility; the sampler uses `Counters`. |
| `foreground_pid()` | PID of the window in front; resolves UWP apps hosted in `ApplicationFrameHost`. |
| `app_title(path)` | An exe's *FileDescription* ("Google Chrome") or None. |
| `attribute(procs, gpu_by_pid, fg_pid, fg_secs, cpu_dyn_w, gpu_dyn_w, secs, keep=15)` | Splits CPU/GPU energy above idle between apps → `{app: [fg_secs, cpu_wh, gpu_wh]}`, top `keep` + `Other`. GPU use by a process with no name (it exited) goes to `Other`, so nothing is lost. |
| `repair_parts(con, cfg)` | One-time fill of per-part columns for old readings saved before those columns existed; only when the rebuilt parts add up to the stored total. Called at the start of `Sampler.run`. |
| `idle_seconds()` | Seconds since the last keyboard/mouse input. |
| `display_timeout_seconds()` | Windows *turn off display* timeout on AC from `powercfg` (0 = never, 600 on failure). |
| `class Sampler(Thread)` | The sampler thread. `cfg` is the shared settings dict; `latest` is the newest reading (dict: `cpu, gpu, screen_on, watts, parts, fg, cpu_temp, gpu_temp, gpu_hotspot`); `stop_event` stops it. `run()` first calls `repair_parts`, then loops: read counters → `breakdown` → temps → insert `samples` → `attribute` → insert `app_usage`/`app_info` → commit → wait for the rest of the interval. |

### Queries (all take a connection and ISO time strings, `start <= ts < end`)

| Name | Returns | Used by |
|------|---------|---------|
| `totals(con, threshold, start, end="9999", keylen=None)` | Rows `(key, up_s, screen_s, heavy_s, kWh, kWh×5 parts, heavy_kWh)`; `keylen` 7/10/13 groups by month/day/hour, None = one row | Dashboard, Calendar, History |
| `recent(con, since)` | `(ts, watts, cpu, gpu)` rows | (legacy) |
| `sessions(con, start, end, threshold, gap=300)` | List of session dicts | Calendar day view, `SessionTracker`, tests |
| `session_starts(con, start, end, gap=300)` | `{"YYYY-MM-DD": n}` via SQL `LAG` | Calendar grid, History |
| `extra_totals(con, start, end)` | `{"x:<id>": kWh}` via `json_each` | Parts card |
| `app_totals(con, start, end, order="energy", limit=50)` | `[(app, title, path, front_s, kWh)]` | History → Apps, Calendar top apps |
| `screen_time(con, start, end, keylen)` | `{prefix: front_s}` | History → Apps chart |
| `app_daily(con, app, start, end, keylen=10)` | `{prefix: (front_s, kWh)}` | History → Apps detail |

> Sorted by column 4 (time in front) or 5 (energy). Before 16 Dec 2026 it sorted by title/path by mistake;
> see [Troubleshooting § 10.3](10-troubleshooting-and-limits.md#103-known-bugs-and-fixed-ones).

## 6.3 `worker.py`: background queries (~75 lines)

| Name | Purpose |
|------|---------|
| `class Worker(Thread)` | `ask(key, fn, callback)` queues `fn(con)` unless a job with that key is already pending. `run()` executes jobs on its own connection; exceptions are caught and reported. `poll()` (UI thread) delivers results by calling `callback(result)`. |
| `class SessionTracker(gap=300)` | `update(con, threshold, now=None)` → the current session dict or None. Reads only rows newer than the last call (the first call looks back 36 h), merges them into the running session, and returns it if the latest reading is within `gap` seconds. |

## 6.4 `temps.py`: temperatures (~110 lines)

| Name | Purpose |
|------|---------|
| `class AmdGpu` | Loads `atiadlxx.dll`, creates an ADL2 context (with a malloc callback whose buffers are kept alive), finds the first active adapter reporting the edge sensor. `read()` → `(edge °C, hotspot °C or None)` or None. |
| `EDGE, HOTSPOT` | ADL PM-log sensor indexes 8 and 27. |
| `class HwMonitorCpu` | Connects to WMI `root\LibreHardwareMonitor` or `root\OpenHardwareMonitor` (retries every 60 s). `read()` → CPU °C, preferring Tctl/Package, then CCD/Core; None if unavailable. Calls `CoInitialize` because it runs on the sampler thread. |
| `class Temps` | `read()` → `{"cpu_temp", "gpu_temp", "gpu_hotspot"}`. |

## 6.5 `scene3d.py`: the 3D desk (~1030 lines)

### Helpers

| Name | Purpose |
|------|---------|
| `mix(a, b, t)` | Blend two `#rrggbb` colours. |
| `rgb(c)` (cached), `rgba(c, a)` | Hex → tuples. |
| `circle(c, axis, r, n, phase)` | Points of a circle in a plane (fans, rings). |
| `font(kind, px)` | Cached Pillow font: `display` = Bahnschrift SemiBold Condensed, `mono` = Consolas. |
| `inside(x, y, pts)` | Point in polygon (even-odd), for picking. |
| `class Raster` | `begin(bg, ss, bloom)`, `poly`, `line`, `rect`, `text`, `finish(strength)`. Draws into a supersampled image plus a quarter-size glow layer, records every polygon in `hits` as `(obj, tag, points)`. |

### Constants

| Name | Meaning |
|------|---------|
| `CASE`, `CX`, `BACK`, `FANS`, `CASE_WIRES` | Case geometry (desk units ≈ mm) |
| `ANCHORS` | Each object's pivot: `strip, acer, msi, case, desk` |
| `PLUGS` | Where each device's cable plugs in |
| `CHIPS` | The floating labels: `(part, object, 3D point, title, screen offset)` |
| `SPOTS` | 20 default positions for custom parts, clear of the case and monitors |
| `MODELS` | `key -> (label, group, default watts, default when)`; each key draws with `Scene.m_<key>` |
| `GROUPS` | Model groups, in menu order |
| `DESK`, `PERIPHERALS` | Defaults for `cfg["desk"]` and `cfg["peripherals"]` (the original desk) |
| `MATERIALS`, `SHAPES`, `LEGS`, `KEYBOARDS`, `PADS` | Desk and peripheral options |
| `DESK_BACK`, `WING`, `RISER_H`, `LEG_DRAW` | Desk back edge (−167), L-wing depth, riser height, how much leg height is drawn (0.4) |
| `FOCUS_VIEW` | Camera `(yaw, pitch)` used when flying to each part |
| `QUALITY` | `High` = (2× supersampling, bloom), `Balanced` = (1×, bloom), `Power saver` = (1×, none) |

### `class Scene(canvas, theme, cfg, on_pick, on_layout)`

| Method | Purpose |
|--------|---------|
| `view(name)` | `"3D"` (yaw −0.5, pitch 0.58) or `"2D"` (top-down). |
| `focus_on(tag)` | Fly to a part; the same tag again, or None, flies back. |
| `pick(x, y, objects=False)` | The part tag (or object, in edit mode) under a screen point, front-most first. |
| `press / drag / release / motion / wheel` | Mouse input: click (< 5 px movement) → `on_pick(tag)`; drag rotates, or moves the selected object in edit mode (clamped to the desk); wheel zooms 0.6–3×; hover tints and sets the cursor. |
| `rotate_selected()` | +90° on the selected object; calls `on_layout`. |
| `anchor(obj)`, `set_obj(obj)`, `world(x,y,z)` | Per-object layout transform: move `(dx, dy)`, rotate `rot`, scale about the anchor. |
| `project(x, y, z)` → `(X, Y, depth)` | World → screen, including camera focus/zoom. |
| `unproject(X, Y)` → `(x, y)` | Screen → point on the desk top (z = 0), for dragging. |
| `turn`, `facing`, `shade` | Rotate normals, back-face test, light a face by its normal. |
| `box`, `fan`, `wire` | Primitives: a lit box (optional screen panel), a spinning RGB fan, a cable with moving dots. |
| `desk`, `deskpad`, `acer`, `msi`, `strip`, `case`, `duck`, `extra` | The models. `duck` draws the NeoN duck on the pump screen. |
| `chip(...)` | A floating watts label with a leader line. |
| `routed(i, outlet, plug)` | A cable path along the back of the desk. |
| `draw(parts, hot, total, screen_on, load, dt)` → ms | Renders one frame (see [Rendering](07-rendering-and-performance.md)). |
| `overlays(img)` | Fade non-focused parts, hover tint, red outline on the edit selection. |

## 6.5b `anomaly.py`: anomaly detection (~490 lines)

See [Anomaly detection](12-anomaly-detection.md) for the method.

| Function | Does |
|----------|------|
| `load(con, since, until)` | Readings as `(ts datetime64[s], [watts, cpu, gpu, screen_on, gpu_temp])` |
| `features(ts, cols, temp_fill)` | The 9 features; forward fill only |
| `windows(X, ts, max_gap)` | 24-reading windows that never cross a gap |
| `build_model(n)`, `export_weights(model)` | Keras Model_v3 (training only); its weights as arrays |
| `reconstruct(w, x)`, `point_errors` | numpy LSTM forward pass; last-step MSE |
| `calibrate(e)` | Point, collective and penalty thresholds |
| `fit_schedule(ts, watts)`, `schedule_flags` | Weekly 15-min profile; off-hours and over-power flags |
| `train(con, out_dir)` | Split, scale, train, calibrate, save `model/` |
| `class Detector(out_dir)` | Loads the model (again when it changes); `.score(ts, cols)` |
| `events`, `save_events`, `score_new` | Flagged readings → merged events → table; incremental scoring |
| `crash_times(since)`, `save_crashes` | Kernel-Power 41 from the System log → `crash` events |
| `recent(con, n)`, `per_key(con, start, end, keylen)` | Queries for the card, Calendar and History |
| `status`, `read_status`, `history_days` | Training progress file; days of history |

## 6.6 `livechart.py`: live chart (~130 lines)

| Name | Purpose |
|------|---------|
| `class LiveChart(canvas, theme, window=900)` | `set_data(t, w, raw_t, raw_w, heavy_spans)` (epoch seconds; smoothed + raw series + heavy stretches). `draw(live_watts, dt, color)` eases the line's head and the scale, and redraws **only if** the scroll pixel, head, scale or data changed. Draws at 2× with gridlines, W labels, HH:MM labels every 3 min, heavy shading, a gradient fill, the line and a peak pill. |
| `spark(width, height, values, color, bg, line)` | A small filled sparkline image (detail panel, widget). |

## 6.7 `widget.py`: desktop widget (~180 lines)

| Name | Purpose |
|------|---------|
| `KEY` | `#010203`, the see-through colour that cuts the corners |
| `SIZES` | Small 0.82, Medium 1.0, Large 1.22 |
| `ITEMS` | The six things it can show |
| `DEFAULT` | Default `widget` settings |
| `render(data, opts, T)` | The card as a Pillow image: duck + "NEON PC MONITOR", watts, cycle cost, today/session, CPU/GPU load + temps, sparkline. |
| `class DesktopWidget(root, cfg, T, on_open, on_save, on_menu, on_quit)` | `apply()` shows/hides/restyles; `build()` makes the borderless window and binds drag, double-click, right-click; `to_bottom()` keeps it under other windows (*On the desktop*); `update(data)` + `paint()` redraw; `moved_at` lets the app pause animation while you drag it. |

## 6.8 Removed: `taskbar.py`

The taskbar readout (`TaskbarStrip`) was removed on 16 Dec 2026 at the user's request. Quitting moved to
Settings → General and the widget's right-click menu.

## 6.9 `duck.py`: the logo (~50 lines)

| Name | Purpose |
|------|---------|
| `INK`, `BODY`, `EYE` | The duck's pixels, copied from the portfolio's `Ornament.jsx` SVG paths. |
| `rects(path)`, `LAYERS` | Parse `Mx yhw` runs into `(x, y, width)` rows. |
| `draw_duck(cv, x, y, px, body, ink, eye)` | Draw on a Tk canvas (sidebar). |
| `duck_image(size, body, ink, eye)` | Square RGBA image with crisp pixels (widget, icons). |
| `write_ico(path)` | Multi-size `.ico` (16–256 px). |

## 6.10 `app.py`: the application (~2340 lines)

### Module level

| Name | Purpose |
|------|---------|
| `FROZEN`, `HERE`, `CONFIG`, `DB` | Running as exe? Data folder and file paths. |
| `SHOW_EVENT`, `APP_ID` | `PCPowerMonitor.Show`, `NeoN.PCPowerMonitor`. |
| `PROGRAMS`, `STARTUP`, `OLD_STARTUP` | Start Menu paths; `NeoN PC Monitor.lnk` (exe) or the legacy `.cmd` (script). |
| `shortcut(path, target, args)` | Creates a `.lnk` with the duck icon and the app's AppUserModelID. |
| `install()` | Exe's first run: Start Menu + Startup shortcuts (unless `.no-autostart`), removes the old `.cmd`. |
| `THEMES`, `T`, `set_theme(dark, accent)` | Palette dicts; `T` is the live theme; `set_theme` applies dark/light and the accent, and styles matplotlib. |
| `LABELS`, `TEXT_KEYS`, `TILES`, `CARDS`, `ACCENTS`, `FPS`, `DEFAULTS` | Settings labels, dashboard pieces, accent presets, frame-rate options, default config. |
| `EMPTY`, `HEAVY_KWH` | An empty `totals()` row; index of heavy kWh in it. |
| `windows_is_dark()` | Reads `AppsUseLightTheme`. |
| `grain_image(base, amp)` | The page's film-grain texture. |
| `hm(secs)` | `"3h 05m"`. |
| `smooth(x, y, n=6)` | Catmull-Rom smoothing for the live chart. |
| `ease`, `ease_dt(cur, target, dt, rate=8)` | Easing; `ease_dt` is frame-rate independent. |
| `exe_icon(path, bg, size)` | An exe's icon as a Pillow image (Apps list). |
| `class Card(tk.Canvas)` | The chamfered panel with the red notch; `.body`, `cap()`, `label()`. |

### `class App`, grouped

| Area | Methods |
|------|---------|
| **Lifecycle** | `__init__` (config, threads, window, bindings, strip, widget, loops), `watch_show`, `show`, `quit`, `save_cfg`, `dark_wanted`, `cycle` |
| **Shell** | `build_ui` (rebuilds everything on theme/layout change), `build_sidebar`, `draw_icon`, `select`, `header`, `tabs`, `button`, `summary_card`, `chart`, `sym`, `peso`, `period` |
| **Dashboard** | `visible_list`, `build_dashboard`, `tile` + `tile_money/now/energy/session/temps`, `card_setup`, `toggle_edit`, `set_scale`, `reset_layout`, `card_parts`, `card_trace`, `card_compare`, `show_compare`, `part_list`, `build_parts`, `pick_part`, `part_title`, `fill_detail`, `part_subtitle`, `build_gaming`, `draw_gaming`, `paint_split`, `past_cycles`, `draw_cycles` |
| **Background data** | `job_fast` (today, session, 16-min trace), `job_slow` (cycle, extras, cycles), `job_cycles` / `got_cycles` (Cycles tab, fetched at once when opened), `got_fast`, `got_slow`, `draw_dashboard_fast`, `draw_dashboard_slow`, `apply_trace` |
| **Calendar** | `build_calendar`, `cal_shift`, `cal_today`, `cal_first`, `draw_calendar`, `paint_calendar`, `cal_click`, `draw_day`, `paint_parts_bar` |
| **History** | `build_history`, `show_hist`, `set_app_range`, `set_app_sort`, `app_bounds`, `icon_for`, `draw_apps`, `select_app`, `draw_app_detail`, `range_keys`, `range_ticks`, `draw_screen_time`, `shift`, `draw_history`, `stacked` |
| **Controls** | `check`, `entry`, `choice`, `section` |
| **Widget page** | `build_widget_page`, `widget_opts`, `set_widget`, `set_widget_item`, `reset_widget_pos`, `widget_data`, `paint_widget_preview` |
| **Settings** | `build_settings`, `show_settings`, `settings_general/parts/setup/dashboard/look`, `add_part`, `remove_part`, `save_parts`, `pick_rgb`, `dash_toggle`, `dash_move`, `pick_accent`, `set_cfg`, `set_theme_choice`, `draw_settings`, `save` (validates), `toggle_autostart` |
| **Loops** | `draw_current`, `visible`, `hot`, `refresh` (2 s), `frame` (per frame), `focused`, `full_screen`, `on_move` |

### Validation in `App.save`

| Field | Rule |
|-------|------|
| Numeric fields | Must parse as numbers |
| `psu_efficiency` | 0 < x ≤ 1 |
| `sample_seconds` | ≥ 2 |
| `cycle_day` | whole number 1–31 |
| `cycle_time` | `HH:MM`, 00–23 : 00–59 |

Part watts (`save_parts`) must be numbers ≥ 0.

### Anomaly parts of `App`

`card_anomalies`, `paint_anomalies`, `anomaly_row` (one event, also used in the Calendar day view),
`train_now` (starts `--train` at below-normal priority, no window), `job_anom` (worker: crashes, scoring,
status) and `got_anom` (UI: repaint, and start the first or weekly training). `settings_desk`, `set_sub`,
`pick_sub_colour` (Settings → Setup → Desk), `model_defaults` (fills a part's name and watts from its model).
Module level: `scrollable(parent, bg)`, `MODEL_LABEL` / `MODEL_KEY`.

### Entry point (`if __name__ == "__main__"`)

With `--train [--db PATH] [--model DIR]`: train the anomaly model, write `model/train.log`, exit (before the
single-instance check, so it runs beside the app). Otherwise: DPI awareness → AppUserModelID → single-instance mutex (or signal the running copy and exit) → `install()`
when frozen → `App().root.mainloop()`. See [Architecture § 3.4](03-architecture.md#34-startup-sequence).

Next: [Rendering and performance](07-rendering-and-performance.md).
