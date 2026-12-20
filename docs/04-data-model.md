# 4. Data model

Everything the app knows is kept in two files next to the exe: **`usage.db`**, a SQLite database that holds
every reading and per-app use, and **`config.json`**, which holds your settings. This page documents every
table, column and setting key, how the schema upgrades itself, and how to query the data yourself.

← Back to [README](README.md)

---

## 4.1 Files

| File | Location (installed app) | Written by | Contents |
|------|--------------------------|-----------|----------|
| `usage.db` | `NeoN PC Monitor\usage.db` | Sampler thread, every sample | All history |
| `config.json` | `NeoN PC Monitor\config.json` | `App.save_cfg` when you change something | Settings |
| `duck.ico` | `NeoN PC Monitor\duck.ico` | `duck.write_ico` on each start | Window icon |
| `.no-autostart` | `NeoN PC Monitor\.no-autostart` | Settings, when you turn off *Start with Windows* | Empty marker |
| `model/weights.npz`, `model/model.json` | `NeoN PC Monitor\model\` | The `--train` process | Trained anomaly model: LSTM weights; scaling, thresholds, schedule profile, training date |
| `model/status.json`, `model/train.log` | same | The `--train` process | Training progress or error; full training output |
| `model/scored.txt` | same | Worker thread | Time of the last reading scored for anomalies |

The paths come from `HERE` in `app.py`: the exe's folder when running as the exe, the source folder when
running `app.py` directly. **Don't run `app.py` directly** alongside the exe: it would read and write the
project-root copy instead.

**Backup:** copy `usage.db` while the app is closed (Settings → General → Quit), or use
SQLite's online backup. History is never deleted by the app.

## 4.2 Entity diagram

```mermaid
erDiagram
    samples {
        TEXT ts "local time ISO, e.g. 2026-12-16T14:29:50"
        REAL secs "seconds this reading covers"
        REAL cpu "CPU use %"
        REAL gpu "GPU 3D use %"
        INTEGER screen_on "1 or 0"
        REAL watts "total wall watts"
        REAL cpu_w
        REAL gpu_w
        REAL base_w
        REAL monitor_w
        REAL psu_loss_w
        TEXT extra "JSON of custom parts, or NULL"
        REAL cpu_temp "°C or NULL"
        REAL gpu_temp "°C or NULL"
    }
    app_usage {
        TEXT ts "same ts as the samples row"
        TEXT app "process name, or Other"
        REAL fg_secs "seconds in front, screen on"
        REAL cpu_wh "CPU energy above idle"
        REAL gpu_wh "GPU energy above idle"
    }
    app_info {
        TEXT app PK "process name"
        TEXT path "exe path or NULL"
        TEXT title "friendly name or NULL"
    }
    samples ||--o{ app_usage : "same ts"
    app_info ||--o{ app_usage : "app"
```

There are no foreign keys in SQL; the links are by value (`ts`, `app`).

## 4.3 Table `samples`

One row per reading, every `sample_seconds` (default 5 s), about 17,000 rows per day of uptime.

| Column | Type | Meaning |
|--------|------|---------|
| `ts` | TEXT NOT NULL | Local time when the reading was taken, ISO 8601 to the second (`datetime.now().isoformat(timespec="seconds")`). Sorts as text. |
| `secs` | REAL NOT NULL | Seconds this reading stands for: time since the previous reading, capped at 3 × the interval (so sleep isn't counted). |
| `cpu` | REAL NOT NULL | CPU use %, from `psutil.cpu_percent()` over the interval. |
| `gpu` | REAL NOT NULL | GPU 3D engine use %, summed over processes (same as Task Manager's 3D graph), capped at 100. |
| `screen_on` | INTEGER NOT NULL | 1 if there was input within the Windows *turn off display* timeout (or the timeout is *never*). |
| `watts` | REAL NOT NULL | Estimated total wall watts = sum of all part columns and custom parts. |
| `cpu_w`, `gpu_w`, `base_w`, `monitor_w`, `psu_loss_w` | REAL NOT NULL DEFAULT 0 | Watts per built-in part (`power.PARTS`). |
| `extra` | TEXT | JSON object of custom parts' watts, e.g. `{"x:spk": 8.0}`, or NULL when you have none. |
| `cpu_temp` | REAL | CPU °C from LibreHardwareMonitor, or NULL. |
| `gpu_temp` | REAL | GPU edge °C from AMD's driver, or NULL. |

Index: `samples_ts ON samples(ts)`.

**Energy** of a row is `watts × secs / 3,600,000` kWh; every total in the app is a `SUM` of that.

## 4.4 Table `app_usage`

Per-app use, written with each sample: the top 15 apps by energy (apps in front first) plus one `Other` row
for the rest. Apps with nothing to record are skipped.

| Column | Type | Meaning |
|--------|------|---------|
| `ts` | TEXT NOT NULL | Same timestamp as the `samples` row. |
| `app` | TEXT NOT NULL | Process name without `.exe` (from the `Process V2` counter), e.g. `brave`, or `Other`. |
| `fg_secs` | REAL NOT NULL | Seconds this app's window was in front **while the screen was on**. |
| `open_secs` | REAL NOT NULL DEFAULT 0 | Seconds it had a taskbar window (visible, titled, not a tool window, not cloaked), minimized included. Added 18 Dec 2026; older rows are 0. |
| `cpu_wh` | REAL NOT NULL | Wh of the CPU's power above idle, by the app's share of CPU time. |
| `gpu_wh` | REAL NOT NULL | Wh of the GPU's power above idle, by the app's share of GPU 3D use. |

Index: `app_usage_ts ON app_usage(ts)`. How the shares are computed:
[Power and cost model § 5.7](05-power-and-cost-model.md#57-per-app-energy).

**Table `app_hours`** holds the same sums per hour and app (`ts` is the hour, `YYYY-MM-DDTHH`). It is filled once from `app_usage`, then a trigger keeps it in step. History > Apps reads it so that long ranges open quickly. Billing cycles that don't start on the hour read `app_usage` directly.

## 4.5 Table `app_info`

Written once per app, the first time it shows up in `app_usage`.

| Column | Type | Meaning |
|--------|------|---------|
| `app` | TEXT PRIMARY KEY | Process name, as in `app_usage.app`. |
| `path` | TEXT | Full path of the exe, or NULL if Windows wouldn't say (protected processes). Used to show the app's icon. |
| `title` | TEXT | The exe's *FileDescription*, e.g. *Brave Browser*, *Microsoft Defender Antimalware Service*, or NULL. |

### Table `anomalies`

One row per event, written by `anomaly.save_events` / `save_crashes`. Never deleted.

| Column | Type | Meaning |
|--------|------|---------|
| `ts` | TEXT | Start, local ISO time |
| `end_ts` | TEXT | End (same as `ts` for one reading) |
| `kind` | TEXT | `crash`, `schedule`, `point`, `collective` |
| `score` | REAL | How far over its threshold (1.0 for crashes) |
| `detail` | TEXT | The sentence shown in the app |

`UNIQUE (ts, kind)`, so rescoring never doubles an event.

## 4.6 Schema upgrades

`sampler.connect()` runs on every start and on every thread's connection. It:

1. Creates `samples` with the original six columns if missing.
2. Adds any missing part column (`<part>_w REAL NOT NULL DEFAULT 0`) and `extra`, `cpu_temp`, `gpu_temp`
   with `ALTER TABLE … ADD COLUMN`. Old rows keep their values; new columns are 0 or NULL for them.
3. Creates the indexes and the `app_usage` and `app_info` tables if missing.

No migration ever rewrites or deletes rows.

## 4.7 `config.json`

Loaded as `DEFAULTS | file contents` (`App.__init__`); keys not in the file fall back to the defaults below.
The sampler reads the same dict, so saved wattages apply from the next reading.

### Your PC and the bill (Settings → General)

| Key | Type | Default in the shipped config | Meaning |
|-----|------|-------------------------------|---------|
| `cpu_name` | string | `Ryzen 7 7700` | Label only |
| `gpu_name` | string | `RX 9060 XT` | Label only |
| `monitor_name` | string | `MSI MAG 245F + Acer SA222Q` | Label only |
| `cpu_idle_w` | number | 20 | CPU watts at 0 % |
| `cpu_max_w` | number | 105 | CPU watts at 100 % |
| `gpu_idle_w` | number | 15 | GPU watts at 0 % |
| `gpu_max_w` | number | 200 | GPU watts at 100 % |
| `other_w` | number | 35 | Board, RAM, drives, fans (constant) |
| `monitor_w` | number | 25 | Both monitors while the screen is on |
| `psu_efficiency` | number 0–1 | 0.85 | PSU efficiency |
| `rate_per_kwh` | number | 12.0 | Price per kWh |
| `currency` | string | `PHP` | `PHP` shows `₱`; anything else is shown as typed |
| `cycle_day` | int 1–31 | 1 (yours: 6) | Billing cycle start day |
| `cycle_time` | `HH:MM` | `00:00` | Billing cycle start time |
| `heavy_threshold` | number % | 50 | Heavy load when CPU or GPU ≥ this |
| `sample_seconds` | number ≥ 2 | 5 | Reading interval |

The wattage keys have no code default: they must be in `config.json` (they are, from first setup).

### Look and motion (Settings → Look, Setup)

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `theme` | `system` / `light` / `dark` | `system` | Appearance |
| `accent` | `#rrggbb` or null | null (portfolio red) | Accent colour |
| `rgb` | `#rrggbb` or null | null (accent) | 3D fans, LED strips, keyboard |
| `fps` | 0, 30, 60, 120, 144 | 60 | Frame rate; 0 = Unlimited |
| `quality` | `High` / `Balanced` / `Power saver` | `High` | 3D supersampling and glow |
| `fan_spin` | bool | true | Fans speed up with load |
| `reduce_motion` | bool | false | Camera jumps instead of gliding |
| `grain` | bool | true | Page grain texture |
| `show_fps` | bool | false | FPS/ms on the Setup card |

### Layout and parts

| Key | Shape | Meaning |
|-----|-------|---------|
| `dashboard` | `{"tiles": [[key, shown], …], "cards": [[key, shown], …]}` | Order and visibility. Tile keys: `money`, `now`, `energy`, `session`, `temps`. Card keys: `setup`, `parts`, `trace`, `compare`, `anomalies`. |
| `layout` | `{object: {"dx", "dy", "rot", "scale"}}` | 3D edit-mode offsets. Objects: `acer`, `msi`, `case`, `strip`, `desk`, `x:<id>`. `dx`/`dy` in desk units (≈ mm), `rot` in degrees (0/90/180/270). |
| `extra_parts` | list of objects | Your own parts (below) |
| `desk` | `{"width", "depth", "shape", "material", "color", "legs", "height", "riser", "shelf"}` | The 3D desk; missing keys use `scene3d.DESK` (the original desk) |
| `peripherals` | `{"keyboard", "kb_color", "kb_rgb", "mouse_color", "pad", "pad_style", "pad_color"}` | Keyboard, mouse and pad; defaults in `scene3d.PERIPHERALS` |
| `strip_offset` | int px | Unused since the taskbar readout was removed; may remain in older files |
| `widget` | object | Widget settings (below) |

`extra_parts` item:

```json
{"id": "a1b2c3", "name": "Speakers", "watts": 8, "when": "screen", "psu": false, "model": "speaker", "hidden": false}
```

| Field | Values |
|-------|--------|
| `id` | 6 hex chars, permanent; readings store it as `x:<id>` |
| `when` | `pc` (while the PC is on), `screen` (while the screen is on), `heavy` (under heavy load), `none` (uses no power: 3D only) |
| `psu` | true if powered from inside the PC (adds to PSU loss) |
| `model` | a key of `scene3d.MODELS`: `keyboard`, `mouse`, `mousepad`, `headset`, `headset_stand`, `mic`, `webcam`, `lamp`, `lightbar`, `ledstrip`, `phone`, `wireless_pad`, `controller`, `laptop_charger`, `speaker`, `subwoofer`, `router`, `modem`, `switch`, `ext_drive`, `nas`, `fan`, `aircon`, `printer`, `console`, `monitor2`, `ups`, `pc`, `box` |
| `hidden` | true after *Remove*; history keeps its energy |

`widget` object:

| Field | Values | Default |
|-------|--------|---------|
| `show` | bool | false |
| `x`, `y` | screen px or null (corner) | null |
| `size` | `Small`, `Medium`, `Large` | `Medium` |
| `opacity` | 0.3–1.0 | 0.95 |
| `pin` | `top`, `desktop`, `normal` | `top` |
| `items` | subset of `cost`, `today`, `session`, `load`, `temps`, `graph` | all |

## 4.8 Querying the data yourself

Any SQLite tool works (DB Browser for SQLite, `sqlite3`, Python). Open a copy, or open read-only, so you
never lock the live file for long.

```sql
-- kWh and cost per day this month (rate 12/kWh)
SELECT substr(ts,1,10) AS day,
       ROUND(SUM(watts*secs)/3600000.0, 3) AS kwh,
       ROUND(SUM(watts*secs)/3600000.0*12, 2) AS cost
FROM samples WHERE ts >= '2026-12-01' GROUP BY day ORDER BY day;

-- Hours under heavy load per day (threshold 50 %)
SELECT substr(ts,1,10), ROUND(SUM(CASE WHEN cpu>=50 OR gpu>=50 THEN secs END)/3600.0, 2)
FROM samples GROUP BY 1;

-- Top apps by screen time this week
SELECT COALESCE(i.title, u.app), ROUND(SUM(fg_secs)/3600.0, 2) AS hours, ROUND(SUM(cpu_wh+gpu_wh)/1000, 3) AS kwh
FROM app_usage u LEFT JOIN app_info i USING (app)
WHERE ts >= '2026-12-13' GROUP BY u.app ORDER BY hours DESC LIMIT 10;

-- Energy per custom part
SELECT j.key, SUM(j.value*secs)/3600000.0 FROM samples, json_each(samples.extra) j GROUP BY j.key;
```

Next: [Power and cost model](05-power-and-cost-model.md).
