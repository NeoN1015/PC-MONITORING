# 9. Testing

What is tested automatically, how the calculations are rechecked against real data, and what is checked
by hand.

← Back to [README](README.md)

---

## 9.1 Unit tests: `test_power.py`

Run with `python test_power.py`. It uses plain `assert`, no framework, and an in-memory SQLite database
(`:memory:`), so it never touches your history. It ends with a line per group:

| Group (printed line) | What it proves |
|----------------------|----------------|
| all power tests passed | Eq. (1)–(4): idle and full-load totals, load clamped to 0–100 %, monitor off, kWh and cost |
| smooth curve tests passed | Catmull-Rom smoothing goes through every real point |
| billing cycle tests passed | Cycle boundaries, including short months and the exact boundary minute |
| session tests passed | Readings 300 s apart split into sessions; seconds and kWh add up |
| session count tests passed | SQL `session_starts` agrees with `sessions` |
| custom part and app usage tests passed | Custom parts in `breakdown`, `extra_totals` via `json_each`, app attribution adds up, top 15 + Other |
| 3D picking tests passed | `unproject(project(p)) == p`; point-in-polygon |
| easing tests passed | `ease_dt` reaches the same value at 30 and 144 fps |
| session tracker tests passed | The incremental `SessionTracker` equals a full re-read |
| app ranking tests passed | History → Apps sorts by time, open time and energy, not by name |
| open time tests passed | An open app gets the reading's seconds once (two windows, minimized), and is never folded into *Other* |
| GPU attribution tests passed | GPU energy is never lost: a GPU user with 0 % CPU, or one that has exited, is still counted |
| part repair tests passed | Old readings get their parts rebuilt only when they add up to the stored total |
| no-power part tests passed | A part set to *Uses no power* adds 0 W |
| 3D model and desk tests passed | All 29 models with every desk shape × leg style, riser, shelf, sizes and peripheral options draw without error |
| anomaly rule tests passed | Threshold formula, off-hours and over-power flags, windows break at gaps, a crash lands on the last reading once |
| numpy vs Keras test passed | The app's numpy LSTM matches Keras `predict` (max diff 1.3 × 10⁻⁷); skipped without TensorFlow |
| database upgrade race tests passed | Eight threads opening an old database at once don't crash each other |
| hourly app totals tests passed | `app_hours` is filled from old rows, kept in step by its trigger, and equal to the raw rows |
| first start defaults tests passed | Every setting the code reads has a built-in default, so a first start works without `config.json` |

## 9.2 Recheck against real data: `verify_calcs.py`

An independent recheck that doesn't reuse the app's own sums. Run it on a **copy** of the database, or
with the app closed:

```powershell
python verify_calcs.py . "NeoN PC Monitor\usage.db" "NeoN PC Monitor\config.json"
```

It recomputes every reading's watts by hand, compares Python sums with the SQL totals for the current cycle,
rebuilds the sessions, checks that per-app energy equals the energy above idle, and tests the billing-cycle
edge cases. Each line ends in `OK` or `MISMATCH`. The results from 16 Dec 2026 are in
[Research paper § V](11-research-paper.md#v-verification-of-the-calculations).

> Per-app GPU readings saved before the 16 Dec fix still show a small difference in this check. Those are
> old rows; readings saved since then match exactly.

## 9.3 UI checks (screenshot harness)

The UI was tested by driving the real `App` class against a copied database and saving screenshots of the
window (with `PrintWindow`), in both themes and at several sizes. These checks were done:

- every page and every Settings tab renders, with no errors;
- clicking a part card or a part in 3D flies the camera to it, and Esc returns;
- edit mode: dragging an object follows the mouse, and the layout persists after a restart;
- the Cycles tab shows its chart as soon as it's opened;
- full screen fills the monitor the window is on (tested on the left monitor);
- dragging a window: only about 1 frame drawn during a 1 s drag (was 75);
- performance mode logs frame times at 30 / 60 / Unlimited (results in [Rendering § 7.5](07-rendering-and-performance.md#75-measured-performance)).

These scripts live outside the project (they're throwaway). The approach: set `app.DB` and `app.CONFIG` to
copies, create `App()`, schedule actions with `root.after`, then capture and quit.

## 9.4 Static check

`python -m pyflakes *.py` must report no undefined names. Two unused imports in `test_power.py` are known
and harmless.

## 9.5 Before every release

1. `python test_power.py`: all *passed*.
2. `python verify_calcs.py …` on a copy: all *OK*.
3. Build (see [Build § 8.2](08-build-and-release.md#82-build-command)), swap, and check that the widget
   and the dashboard show live numbers.

Next: [Troubleshooting and limits](10-troubleshooting-and-limits.md).
