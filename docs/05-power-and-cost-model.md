# 5. Power and cost model

How the app turns "CPU 14 %, GPU 3 %, screen on" into watts, kWh and money, and how it builds sessions,
billing cycles, per-app energy and temperatures. Every figure is an **estimate** from the wattages you enter;
the app has no wall meter. The formulas live in `power.py` (pure math, tested) and `sampler.py`.

← Back to [README](README.md)

---

## 5.1 Inputs measured every sample

| Input | Source | Notes |
|-------|--------|-------|
| CPU use % | `psutil.cpu_percent()` | Average over the time since the last call (the whole interval). |
| GPU use % | Windows counter `\GPU Engine(*engtype_3D)\Utilization Percentage`, summed over all processes, capped at 100 | The same number as Task Manager's *3D* graph. AMD consumer cards expose no simple power sensor, so load is the proxy. |
| Screen on | `GetLastInputInfo` idle time < Windows' *turn off display after* (AC) from `powercfg /q`; refreshed every 60 samples; 600 s if unreadable | A timeout of *never* means always on. |
| Interval | Monotonic time since the last sample, **capped at 3 × `sample_seconds`** | A sleep or hibernate isn't counted as uptime. |

## 5.2 Watts per part

For the CPU and the GPU, power rises linearly with load between your idle and full-load figures:

```
component_watts(idle, max, load%) = idle + clamp(load%, 0, 100) / 100 × (max − idle)
```

Then `power.breakdown(cfg, cpu%, gpu%, screen_on)` returns:

| Part | Formula |
|------|---------|
| `cpu` | `component_watts(cpu_idle_w, cpu_max_w, cpu%)` |
| `gpu` | `component_watts(gpu_idle_w, gpu_max_w, gpu%)` |
| `base` | `other_w` (constant: board, RAM, drives, fans) |
| `monitor` | `monitor_w` if the screen is on, else 0. Monitors have their own power bricks, so they skip the PC's PSU. |
| `psu_loss` | `DC ÷ psu_efficiency − DC`, where `DC = cpu + gpu + base + (custom parts marked "through the PSU")` |
| `x:<id>` | Each custom part: its `watts` when its condition holds, else 0 (§ 5.3) |

**Wall watts** = the sum of all of them (`samples.watts`).

### Worked example (a real reading)

Defaults: CPU 20→105 W, GPU 15→200 W, base 35 W, monitors 25 W, PSU 0.85. Reading: CPU 14 %, GPU 2.7 %,
screen on.

| Part | Calculation | Watts |
|------|-------------|------:|
| CPU | 20 + 0.14 × 85 | 31.90 |
| GPU | 15 + 0.027 × 185 | 20.00 |
| Base | | 35.00 |
| DC total | | 86.90 |
| PSU loss | 86.90 / 0.85 − 86.90 | 15.33 |
| Monitors | screen on | 25.00 |
| **Wall** | | **127.23** |

This matches the stored row exactly. Fully idle with the screen on: 70 W DC → 82.35 W → **107.35 W**.
Everything at 100 %: 340 W DC → 400 W → **425 W**.

## 5.3 Your own parts

`power.extra_watts(cfg, cpu%, gpu%, screen_on)`: for each part in `extra_parts` that isn't `hidden`:

| `when` | Draws its watts when… |
|--------|-----------------------|
| `pc` | always (the app only records while the PC is on) |
| `screen` | `screen_on` is true |
| `heavy` | `max(cpu%, gpu%) ≥ heavy_threshold` |
| `none` | never: a mouse pad or wired keyboard, drawn in 3D only, not stored in `extra` |

Stored per reading in `samples.extra` as JSON, e.g. `{"x:a1b2c3": 8.0}`. Parts with `psu: true` also
count toward PSU loss. Removing a part sets `hidden: true`; its past energy stays in the database.

## 5.4 Energy and money

```
kWh(row)  = watts × secs / 3,600,000
cost      = kWh × rate_per_kwh
```

Every total is a SQL `SUM` over rows in a time range (`sampler.totals`). One `totals()` row holds, in
order: key, uptime seconds, screen-on seconds, heavy-load seconds, kWh, kWh per part (`cpu, gpu, base,
monitor, psu_loss`), and heavy-load kWh.

Money is shown in your currency (`PHP` → `₱`) with two decimals. Example: 1 hour at 127 W = 0.127 kWh =
**₱1.52** at ₱12/kWh.

**Past readings are never recalculated.** If you change a wattage or the rate, new readings use the new
watts. Cost totals, though, use the *current* rate on all past kWh (the rate isn't stored per reading).

## 5.5 Heavy load

A reading is **heavy** when `cpu ≥ heavy_threshold` **or** `gpu ≥ heavy_threshold` (default 50 %). Heavy
readings:

- turn the *Drawing now* tile and the hot parts red;
- shade grey bands on the 15-minute chart;
- add to *Heavy load* time and the **Gaming vs idle** split.

Gaming vs idle, for the current cycle:

```
heavy kWh, heavy h      = totals over heavy readings
normal kWh, normal h    = the rest
ratio                   = (heavy kWh / heavy h) / (normal kWh / normal h)
"Gaming draws {ratio}x the power per hour: {heavy h / total h} of the time, {heavy kWh / total kWh} of the energy."
```

## 5.6 Billing cycle

`power.cycle_bounds(cycle_day, cycle_time, now)` returns the cycle containing `now`:

1. Take this month on `cycle_day` at `cycle_time`. If the month is shorter, use its last day
   (`shift_month` clamps: day 31 → 28 Feb, 30 Apr).
2. If that is after `now`, step back one month.
3. The cycle ends at the same day and time one month later (clamped the same way).

| cycle_day | cycle_time | now | Cycle |
|-----------|-----------|-----|-------|
| 15 | 08:00 | 16 Dec 14:00 | 15 Dec 08:00 → 15 Jan 08:00 |
| 15 | 08:00 | 15 Dec 07:59 | 15 Nov 08:00 → 15 Dec 08:00 |
| 31 | 00:00 | 10 Feb | 31 Jan → 28 Feb |

History → Bills steps through cycles; *vs cycle before* compares cost with the previous cycle.

## 5.7 Per-app energy

The idea: each sample, the CPU and GPU energy **above idle** is split between apps by their share of use.
Idle power, board/fans, monitors and PSU loss are not split (they'd be there with no app running).

Inputs (from one PDH query, `sampler.Counters.read`):

- **CPU share per process:** `\Process V2(*)\% Processor Time`, each process ÷ the sum of all processes
  (excluding `Idle` and `_Total`). Instance names are `name:pid`.
- **GPU use per process:** `\GPU Engine(*engtype_3D)\Utilization Percentage`, summed per `pid_N` instance.
- **Foreground app:** `GetForegroundWindow` → process; for UWP apps hosted in `ApplicationFrameHost`, the
  app inside.

`sampler.attribute(...)` for one sample of `secs` seconds:

```
cpu_dyn_w  = max(cpu_w − cpu_idle_w, 0)
gpu_dyn_w  = max(gpu_w − gpu_idle_w, 0)

app.cpu_wh += cpu_dyn_w × cpu_share(process) × secs / 3600      (summed over that app's processes)
app.gpu_wh += gpu_dyn_w × gpu_use(pid) / Σ gpu_use × secs / 3600
app.fg_secs += secs   if it is the foreground app and the screen is on
```

Processes are grouped by name, so all of Chrome's processes count as one app. The top 15 apps (those with
screen time first, then by energy) are written; the rest are summed into **Other**. The totals add up
exactly to the CPU and GPU energy above idle (a test checks this).

**Screen time** = `SUM(fg_secs)`. An app with energy but no screen time is listed as **BACKGROUND**.

Limits: a process's share of CPU *time* isn't exactly its share of CPU *power* (boost clocks, which cores),
and video with no keyboard/mouse input counts as screen off after the display timeout.

## 5.8 Sessions

A **session** is an unbroken stretch of readings: power-on (or wake) to shutdown (or sleep).

`sampler.sessions(con, start, end, threshold, gap=300)` walks the readings in time order and starts a new
session whenever two readings are more than **300 s** apart. Each session has: start (first reading's
time − its `secs`), end, seconds on, kWh, peak watts, heavy-load and screen-on seconds, and kWh per part.

- The **calendar's** session marks per day come from `session_starts` in SQL (a `LAG` window over `ts`),
  so a whole month stays fast.
- The **Current session** tile uses `worker.SessionTracker`, which reads only rows newer than the last
  call, merges them into the running session, and reports it only if the latest reading is within the gap.

## 5.9 Temperatures

| Reading | Source | Notes |
|---------|--------|-------|
| GPU edge °C | AMD ADL (`atiadlxx.dll`, installed with the Adrenalin driver): `ADL2_New_QueryPMLogData_Get`, sensor 8 | First active adapter that reports it. No admin rights needed. |
| GPU hotspot °C | Same call, sensor 27 | Shown in the GPU detail panel. Not stored in the DB. |
| CPU °C | WMI namespace `root\LibreHardwareMonitor` (or `root\OpenHardwareMonitor`), sensors of type Temperature under a CPU parent | Prefers *Tctl/Package*, then *CCD/Core*. Tried again every 60 s while missing. |

A Ryzen CPU's temperature sensor can only be read through a kernel driver, which this app doesn't install.
When LibreHardwareMonitor runs (as admin), its driver does the reading and the app picks it up.
The *Temperatures* tile turns red at **≥ 85 °C** (CPU) or **≥ 80 °C** (GPU).

## 5.10 The live chart's line

The 15-minute chart passes a **Catmull-Rom spline** through every reading (`app.smooth`, 6 points per
segment), clipped at 0 W. It flows smoothly but never invents a peak higher than a real reading. The newest
point eases toward the live wattage, so the line's head moves continuously between samples.

## 5.11 How accurate is it?

| Source of error | Effect |
|-----------------|--------|
| Your idle/max wattages | The biggest factor. Measure once with a wall meter at idle and under a full load, and enter those. |
| Linear load → watts | Real chips aren't linear (boost, voltage curves); mid-load is usually overestimated a little. |
| GPU 3D % as load | Video decode, compute and copy engines aren't counted. |
| Screen-on from input | A video watched without touching anything counts as screen off after the timeout. |
| Monitors as one constant | Brightness and content change real monitor draw. |
| PSU efficiency as one number | Real efficiency varies with load (lower at very low load). |

Treat totals as a good guide to *trends and proportions* (which part, which app, which day), and calibrate
the wattages if you need the bill figure to be close.

Next: [Module reference](06-module-reference.md).
