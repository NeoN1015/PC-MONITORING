# 10. Troubleshooting and limits

Common problems and their fixes, the known limits of the estimate, and bugs that were found and fixed.

← Back to [README](README.md)

---

## 10.1 Problems and fixes

| Problem | Cause | Fix |
|---------|-------|-----|
| **CPU temperature shows `--°` or "CPU · N/A"** | Windows has no standard CPU temperature for Ryzen | Install and run **LibreHardwareMonitor** (it needs to be running, usually as administrator). The app finds it within 60 s. |
| "It says it's running but I can't find it" | The window is closed (it keeps recording), or open on the other monitor | Double-click the widget, or start it again from the Start Menu, which brings the window to the front |
| Numbers seem too high or low | The idle/max watts in Settings → Parts are guesses | Calibrate with a plug-in meter: set idle at the desktop, max under a game. See [Power model](05-power-and-cost-model.md) |
| High CPU use from the app | Frame rate set to **Unlimited** (uses a full core while the window is in front) | Settings → Look → 60 fps or 30 fps, or quality *Balanced* / *Power saver* |
| Full screen opened on the wrong monitor | Fixed on 16 Dec 2026 (old builds used Tk's full-screen mode) | Update to the current build |
| Lag while dragging the window | Fixed on 16 Dec 2026: drawing pauses while a window moves | Update |
| No readings while the PC was on | It records only while you're signed in and it's running; it starts with Windows only after sign-in | Leave *Start with Windows* on |
| History → Apps is out of order | Bug fixed on 16 Dec 2026 (see §10.3) | Update |
| Cycles chart empty | Bug fixed on 16 Dec 2026 (see §10.3) | Update |
| Anomalies card says "Learning · N days left" | The model needs 14 days of history | Wait; crash flags already work |
| Anomalies card says "Training failed" | See `model\train.log` next to the exe | Press **Train now** to retry |
| A **crash** event | Windows logged an unexpected restart (Kernel-Power 41): a freeze followed by a forced restart, a power cut, or a hardware fault | If it repeats: update the BIOS, run Windows Memory Diagnostic (`mdsched`), try with memory overclock (EXPO) off, and check the PSU. The app only reports it; it can't tell the cause. |
| An anomaly for something you did on purpose | It flags *unusual*, not *wrong* | Ignore it; once it becomes your habit, the weekly retrain learns it |

## 10.2 Limits of the estimate

- **It's an estimate, not a meter.** Every watt comes from your entered idle and max wattages and the
  CPU/GPU load. Expect roughly ±10–20 % unless calibrated.
- **Linear in load.** Real CPUs use more power per % near full load (boost clocks).
- **GPU:** only the 3D engine's load is used; video decode and compute work aren't counted.
- **Disk, RAM, network and fans** are a constant in *Board, RAM, fans*.
- **PSU efficiency** is one fixed number; real PSUs vary with load.
- **Per-app energy** only splits the CPU and GPU power *above idle*. Idle, monitors and PSU loss aren't
  charged to any app.
- **Sleep and shut-down** aren't counted. A gap between readings counts as at most 3× the sample interval of uptime.
- **The monitors** count as on when Windows hasn't turned the display off; brightness isn't measured.

For the research background and sources see the [Research paper](11-research-paper.md).

## 10.3 Known bugs (and fixed ones)

| Bug | Status |
|-----|--------|
| History → Apps and Calendar's top apps sorted by title/path, not time or energy (`app_totals` used `ORDER BY 2/3`) | **Fixed** 16 Dec 2026, with a test |
| GPU energy of a process with 0 % CPU in a reading was dropped from per-app totals | **Fixed** 16 Dec 2026, with a test |
| Readings saved before per-part columns existed showed 0 for every part (Parts card under-counted 4.6 % this cycle) | **Fixed** 16 Dec 2026: rebuilt once at start, only when exact |
| Cycles tab stayed empty until the next background refresh | **Fixed** 16 Dec 2026 |
| With an auto-hide taskbar, the hidden readout's 2 px edge caught clicks and opened the app | **Gone**: the taskbar readout was removed 16 Dec 2026 |

No open bugs are known.

## 10.4 Where to look when something's wrong

1. Is it running? Look for `NeoN PC Monitor.exe` in Task Manager.
2. Is it recording? The newest row in `usage.db` should be under 10 s old:
   `SELECT MAX(ts) FROM samples;`
3. Do the numbers add up? Run `verify_calcs.py` on a copy ([Testing § 9.2](09-testing.md#92-recheck-against-real-data-verify_calcspy)).

Next: [Research paper](11-research-paper.md).
