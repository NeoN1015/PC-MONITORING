# 12. Anomaly detection

The app learns what normal use of *this* PC looks like, then flags what doesn't fit: the PC on at 3 AM,
power far above usual for the time of day, an unusual mix of power, load and temperature, and crashes
(unexpected restarts). It's an LSTM autoencoder adapted from a friend's project [1] (used with permission),
plus a check of Windows' own crash log.

Code: [`anomaly.py`](../anomaly.py). UI: the Dashboard's **Anomalies** card, red marks on the Calendar and
History. Data: table `anomalies` (see [Data model](04-data-model.md)), model files in `model/`.

## 12.1 What you see

| Where | What |
|-------|------|
| Dashboard → Anomalies | Model status, a **Train now** button, the last 5 events with a plain sentence each |
| Calendar | A red square and count on days with events; dashed red lines on the day chart; the events above the sessions list |
| History → Bills | A red ▼ over each day bar and cycle bar that has events |

Event kinds:

| Kind | Meaning | Example text |
|------|---------|--------------|
| `crash` | Windows logged an unexpected restart (Kernel-Power event 41) | "PC stopped responding or lost power after 20:33; restarted at 20:37" |
| `schedule` | On when it's normally off, or power far above usual for that time | "PC on at 03:07, when it's normally off" · "Power 412 W at 16:01, usually under 160 W" |
| `point` | One reading the model couldn't reconstruct | "Unusual GPU temperature: 78 °C at 21:40" |
| `collective` | A few minutes in a row that don't look like your usual patterns | "Unusual pattern for a few minutes from 14:02 (…)" |

Crash flags work from day one. The model needs **14 days** of history; until then the card says
"Learning your normal · N days left". After that it trains by itself, and again every 7 days.

## 12.2 Pipeline

```mermaid
flowchart LR
  S[(samples)] --> F[features: watts, cpu, gpu,<br/>screen, GPU temp, hour & weekday sin/cos]
  F --> W[24-reading windows,<br/>broken at gaps]
  W --> T[train: Keras LSTM autoencoder<br/>separate process, low priority]
  T --> M[(model/: weights.npz, model.json)]
  M --> D[app: numpy LSTM forward pass<br/>every 60 s on the worker thread]
  W --> D
  D --> E[thresholds + schedule profile → events]
  K[Windows event log<br/>Kernel-Power 41] --> E
  E --> A[(anomalies)]
  A --> UI[card · calendar · history]
```

## 12.3 Features

Nine per reading (the friend's 8 meter features mapped onto a PC):

| Feature | Source | Scaling |
|---------|--------|---------|
| `watts` | estimated wall watts | min–max, fit on training data only |
| `cpu`, `gpu` | utilization % | min–max |
| `screen_on` | 0 / 1 | min–max |
| `gpu_temp` | °C, forward-filled (never filled from the future) | min–max |
| `hour_sin`, `hour_cos` | 2π·(hour + min/60)/24 | already −1…1 |
| `week_sin`, `week_cos` | 2π·weekday/7 (Monday = 0) | already −1…1 |

## 12.4 Model (the friend's Model_v3, unchanged)

Input (24, 9) → LSTM 64 → Dropout 0.1 → Dense 24 tanh → RepeatVector 24 → LSTM 64 (sequences) →
Dropout 0.1 → TimeDistributed Dense 9. Adam, MSE, input noise σ = 0.01 (denoising), last-step weight 5 and
second-last 2, 25 epochs, batch 256, early stopping (patience 5), learning rate halved on plateaus.

Windows are 24 consecutive readings (~2 min) and never span a gap longer than 3× the usual spacing, so a
window never mixes two sessions.

**Split.** Chronological. With 10+ days, the last 7 are validation; otherwise 80/20 with a 24-reading gap.
Two fixes to the original:

1. Validation is cut in half: one half for early stopping, the other half only for thresholds, so the
   thresholds aren't fit on data that also steered training.
2. No gap filling that looks ahead (the original interpolated across the split).

## 12.5 Thresholds (the friend's formula)

With *e* the last-step reconstruction MSE on the threshold half, and *r* its 12-reading rolling mean:

- point = max(1.5 · p99.99(*e*), 0.04)
- collective = min(max(1.4 · p99.9(*r*), 0.012), 0.35 · point)
- penalty = min(2 · collective, 0.75 · point)

## 12.6 Schedule profile

The week is cut into 672 slots of 15 min. For each slot: the share of weeks the PC was on in it
(on-probability), and the 95th percentile of watts. Both are widened by one slot each way, wrapping round
the week. A reading is flagged when:

- **off-hours:** the slot's on-probability is under 5 %, or
- **over-power:** watts > 1.35 × slot p95 + 10 W.

(The original counted readings above a power threshold; this PC only records while it's on, so weeks are
counted instead.)

## 12.7 Scoring in the app

The app never imports TensorFlow. Training saves plain arrays, and `anomaly.reconstruct` runs the same
LSTM in numpy (gates i, f, c, o in Keras order). The test suite checks it against Keras `predict`:
max difference 1.3 × 10⁻⁷. Scoring 30,000 windows takes ~3 s; a normal minute is ~12 windows, ~1 ms.

Every 60 s the worker thread: reads new crash events, scores readings since the last mark (`model/scored.txt`;
after a retrain it rescores the last 30 days), merges flagged readings less than 5 min apart into one event,
and saves new events. Events are never deleted.

## 12.8 Crashes

`crash_times` reads the System log for Kernel-Power event 41 (newest first, stops at the last check).
Each one becomes a `crash` event at the last reading within a day before the restart, so the Calendar shows
it on the right day. On this PC it found 10 unexpected restarts in 60 days (7 in the last 30).

## 12.9 Training

`python app.py --train --db <usage.db> --model <model dir>`, run from the project folder with Python and
TensorFlow installed. The exe doesn't include TensorFlow (it would add ~2 GB), so the app starts this
command with your installed Python, at below-normal priority and with no window. You can also run it yourself. Output goes to `model/train.log`; progress to `model/status.json`,
which the card reads. A failure is written there too, and the app doesn't retry it automatically; press
**Train now** to try again.

## 12.10 Evaluation

Not measured yet. Accuracy has to be judged on this PC's real history, which needs at least 14 days before
the first model. Generated test data was used only to check that the code runs (training, saving, scoring,
storing events), not to judge accuracy. Measured speed: training ~2 min on the Ryzen 7 7700 (CPU); scoring
a new minute ~5 ms.

## 12.11 Limits

- It flags *unusual*, not *wrong*: a new game or a late night is an anomaly until it becomes normal.
- Two weeks of data is a small sample; the weekly retrain makes it better over time.
- A crash flag says the PC stopped without shutting down; it doesn't say why (see
  [Troubleshooting](10-troubleshooting-and-limits.md)).

## References

[1] hedrickdocks, "LSTM-Autoencoder-for-Anomaly-Detection-in-Time-Series-data," GitHub repository.
[Online]. Available: https://github.com/hedrickdocks/LSTM-Autoencoder-for-Anomaly-Detection-in-Time-Series-data

More sources in the [research paper](11-research-paper.md), section III-H.
