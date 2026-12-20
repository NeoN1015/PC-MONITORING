"""Anomaly detection: an LSTM autoencoder learns what normal looks like for this PC, and flags readings it
can't reproduce, plus a weekly schedule (on at an unusual hour, power far above usual for the time) and
crashes from the Windows event log.

The method is a friend's home-energy anomaly detector (hedrickdocks/LSTM-Autoencoder-for-Anomaly-Detection-
in-Time-Series-data), adapted from per-appliance meter readings to this app's 5-second PC readings:
same model (Model_v3), denoising training, last-step weights, chronological split, threshold formula and
schedule profile. Two of its weaknesses are fixed here: no gap filling that looks into the future, and the
thresholds are calibrated on data the model was not early-stopped on.

Training needs TensorFlow and runs in its own process (`app.py --train`); the app itself scores new
readings with a small numpy copy of the network, so TensorFlow is never loaded into the running app.
"""
import json
import math
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

FEATURES = ["watts", "cpu", "gpu", "screen_on", "gpu_temp", "hour_sin", "hour_cos", "week_sin", "week_cos"]
STEPS = 24              # readings per window (2 minutes at 5 s)
COLLECTIVE = 12         # rolling window for collective anomalies
MIN_DAYS = 14           # history needed before the first training
RETRAIN_DAYS = 7
SLOT_MIN = 15           # schedule profile slot
OFF_PROB = 0.05         # a slot the PC is on in < 5 % of weeks counts as "normally off"
OVER_FACTOR, OVER_MARGIN_W = 1.35, 10.0
MERGE_SECS = 300        # flagged readings closer than this become one event


# ---- data ----
def load(con, since="0", until="9999"):
    """Readings as numpy arrays, oldest first."""
    rows = con.execute("SELECT ts, watts, cpu, gpu, screen_on, gpu_temp FROM samples "
                       "WHERE ts >= ? AND ts < ? ORDER BY ts", (since, until)).fetchall()
    if not rows:
        return None
    ts = np.array([r[0] for r in rows], dtype="datetime64[s]")
    cols = np.array([[r[1], r[2], r[3], r[4], np.nan if r[5] is None else r[5]] for r in rows], dtype=float)
    return ts, cols


def features(ts, cols, temp_fill=None):
    """(n, 9) feature rows: the five readings plus the friend's daily and weekly time encoding."""
    temp = cols[:, 4].copy()
    # forward fill only (never from the future); leading gaps take the training median
    fill = temp_fill if temp_fill is not None else (np.nanmedian(temp) if np.isfinite(temp).any() else 0.0)
    last = fill
    for i, v in enumerate(temp):
        if np.isfinite(v):
            last = v
        else:
            temp[i] = last
    secs = (ts - ts.astype("datetime64[D]")).astype(float)                      # since midnight
    dow = (ts.astype("datetime64[D]").astype(np.int64) + 3) % 7                    # Monday = 0
    week = dow * 86400 + secs
    t = np.column_stack([np.sin(2 * np.pi * secs / 86400), np.cos(2 * np.pi * secs / 86400),
                         np.sin(2 * np.pi * week / 604800), np.cos(2 * np.pi * week / 604800)])
    return np.column_stack([cols[:, :4], temp, t]), float(fill)


def spacing(ts):
    """Usual time between readings, and the largest gap a window may contain."""
    d = np.diff(ts).astype(float)
    usual = float(np.median(d)) if len(d) else 5.0
    return usual, 3 * usual


def windows(X, ts, max_gap, steps=STEPS):
    """Gap-aware windows: (m, steps, F) and the index of each window's last reading."""
    if len(X) < steps:
        return np.zeros((0, steps, X.shape[1])), np.zeros(0, int)
    ok = np.concatenate([[True], np.diff(ts).astype(float) <= max_gap])
    # a window ending at i is valid when none of its steps-1 internal joins is a gap
    bad = np.cumsum(~ok)
    end = np.arange(steps - 1, len(X))
    valid = end[(bad[end] - bad[end - steps + 1]) == 0]
    idx = valid[:, None] + np.arange(-steps + 1, 1)[None, :]
    return X[idx], valid


# ---- the network ----
def build_model(n_features, steps=STEPS):
    """The friend's Model_v3."""
    from tensorflow import keras
    from tensorflow.keras import layers
    inp = keras.Input(shape=(steps, n_features))
    x = layers.LSTM(64)(inp)
    x = layers.Dropout(0.10)(x)
    x = layers.Dense(24, activation="tanh")(x)
    x = layers.RepeatVector(steps)(x)
    x = layers.LSTM(64, return_sequences=True)(x)
    x = layers.Dropout(0.10)(x)
    out = layers.TimeDistributed(layers.Dense(n_features))(x)
    model = keras.Model(inp, out)
    model.compile(optimizer="adam", loss="mse")
    return model


def export_weights(model):
    """The trained weights as plain arrays, in layer order, for the numpy forward pass."""
    w = {}
    lstm = [l for l in model.layers if l.__class__.__name__ == "LSTM"]
    dense = [l for l in model.layers if l.__class__.__name__ == "Dense"]
    td = [l for l in model.layers if l.__class__.__name__ == "TimeDistributed"]
    for name, layer in (("enc", lstm[0]), ("dec", lstm[1])):
        w[name + "_k"], w[name + "_r"], w[name + "_b"] = [np.asarray(a) for a in layer.get_weights()]
    w["lat_k"], w["lat_b"] = [np.asarray(a) for a in dense[0].get_weights()]
    w["out_k"], w["out_b"] = [np.asarray(a) for a in td[0].get_weights()]
    return w


def _sig(x):
    return 1.0 / (1.0 + np.exp(-x))


def _lstm(x, k, r, b, sequences):
    """Keras LSTM (gates i, f, c, o; sigmoid and tanh) over x: (n, steps, F)."""
    n, steps, _ = x.shape
    u = r.shape[0]
    h = np.zeros((n, u), np.float32)
    c = np.zeros((n, u), np.float32)
    xk = x @ k + b
    out = np.empty((n, steps, u), np.float32) if sequences else None
    for t in range(steps):
        z = xk[:, t] + h @ r
        i, f, g, o = _sig(z[:, :u]), _sig(z[:, u:2 * u]), np.tanh(z[:, 2 * u:3 * u]), _sig(z[:, 3 * u:])
        c = f * c + i * g
        h = o * np.tanh(c)
        if sequences:
            out[:, t] = h
    return out if sequences else h


def reconstruct(w, x, chunk=8192):
    """The autoencoder's output for windows x (scaled), without TensorFlow."""
    out = []
    for s in range(0, len(x), chunk):
        xs = x[s:s + chunk].astype(np.float32)
        h = _lstm(xs, w["enc_k"], w["enc_r"], w["enc_b"], False)
        z = np.tanh(h @ w["lat_k"] + w["lat_b"])
        rep = np.repeat(z[:, None, :], xs.shape[1], axis=1)
        d = _lstm(rep, w["dec_k"], w["dec_r"], w["dec_b"], True)
        out.append(d @ w["out_k"] + w["out_b"])
    return np.concatenate(out) if out else np.zeros_like(x)


def point_errors(w, x):
    """The friend's point score: mean squared error of each window's last reading."""
    if len(x) == 0:
        return np.zeros(0)
    r = reconstruct(w, x)
    return np.mean((x[:, -1, :] - r[:, -1, :]) ** 2, axis=1)


# ---- thresholds and schedule ----
def rolling_mean(v, n=COLLECTIVE):
    """Mean of each value and the n-1 before it (NaN until there are n)."""
    out = np.full(len(v), np.nan)
    if len(v) >= n:
        c = np.cumsum(np.insert(v, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def calibrate(val_point_mse, collective_window=COLLECTIVE):
    """The friend's calibrate_thresholds_from_validation, formula unchanged."""
    roll = rolling_mean(np.asarray(val_point_mse, float), collective_window)
    roll = roll[np.isfinite(roll)]
    p9999 = float(np.percentile(val_point_mse, 99.99))
    p999r = float(np.percentile(roll, 99.9)) if len(roll) else p9999
    point = max(p9999 * 1.5, 0.04)
    collective = min(max(p999r * 1.4, 0.012), 0.35 * point)
    return {"point": point, "collective": collective, "penalty": min(collective * 2.0, point * 0.75),
            "window": collective_window, "p9999_point": p9999, "p999_rolling": p999r}


def slot_of(ts):
    secs = (ts - ts.astype("datetime64[D]")).astype(np.int64)
    dow = (ts.astype("datetime64[D]").astype(np.int64) + 3) % 7
    per_day = 1440 // SLOT_MIN
    return dow * per_day + secs // (SLOT_MIN * 60)


def fit_schedule(ts, watts):
    """The friend's schedule profile, adapted: readings only exist while the PC is on, so a slot's
    on-probability is the share of weeks the PC was on in it, not the share of readings above a threshold."""
    n = 7 * 1440 // SLOT_MIN
    slots = slot_of(ts)
    week = (ts.astype("datetime64[D]").astype(np.int64) + 3) // 7
    weeks = max(1, int(week.max() - week.min() + 1))
    on = np.zeros(n)
    for s in np.unique(slots):
        on[s] = len(np.unique(week[slots == s])) / weeks
    p95 = np.full(n, np.nan)
    for s in np.unique(slots):
        p95[s] = np.percentile(watts[slots == s], 95)
    # dilate by one slot each way, wrapping round the week (as the friend's profile does)
    on = np.maximum.reduce([on, np.roll(on, 1), np.roll(on, -1)])
    p95 = np.fmax.reduce([p95, np.roll(p95, 1), np.roll(p95, -1)])
    p95[~np.isfinite(p95)] = float(np.percentile(watts, 99))
    return {"on_prob": on.round(4).tolist(), "p95": p95.round(2).tolist(), "weeks": weeks}


def schedule_flags(ts, watts, profile):
    """(off-hours, over-power, usual p95) per reading."""
    s = slot_of(ts)
    on = np.asarray(profile["on_prob"])[s]
    p95 = np.asarray(profile["p95"])[s]
    off = on < OFF_PROB
    over = ~off & (watts > p95 * OVER_FACTOR + OVER_MARGIN_W)
    return off, over, p95


# ---- training (separate process; needs TensorFlow) ----
def split(ts, steps=STEPS):
    """The friend's chronological split: last 7 days are validation when there are 10+ days, else 80/20
    with a one-window gap. Returns (train rows, validation rows) as index arrays."""
    n = len(ts)
    if (ts[-1] - ts[0]) >= np.timedelta64(10, "D"):
        cut = ts[-1] - np.timedelta64(7, "D")
        tr = np.where(ts <= cut)[0]
        va = np.where(ts > cut)[0]
    else:
        k = int(n * 0.8)
        tr, va = np.arange(k), np.arange(min(n, k + steps), n)
    return tr, va


def history_days(con):
    a, b = con.execute("SELECT MIN(ts), MAX(ts) FROM samples").fetchone()
    if not a:
        return 0.0
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 86400


def train(con, out_dir, epochs=25, batch_size=256, log=print, seed=42):
    """Train on all history, calibrate, fit the schedule, and save the model to out_dir."""
    import tensorflow as tf
    from tensorflow import keras
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    status(out, state="training", step="reading history")
    ts, cols = load(con)
    tr, va = split(ts)
    X_all, temp_fill = features(ts[tr], cols[tr])
    lo, hi = X_all.min(0), X_all.max(0)
    span = np.where(hi > lo, hi - lo, 1.0)
    scale = lambda X: (X - lo) / span          # MinMax fit on training rows only
    usual, max_gap = spacing(ts)
    Xtr, _ = windows(scale(X_all), ts[tr], max_gap)
    Xv_all, _ = features(ts[va], cols[va], temp_fill)
    Xva, va_end = windows(scale(Xv_all), ts[va], max_gap)
    if len(Xtr) < 500 or len(Xva) < 200:
        raise RuntimeError(f"not enough continuous readings to train ({len(Xtr)} train, {len(Xva)} check windows)")
    # validation split in half: early stopping on one half, thresholds on the other
    half = len(Xva) // 2
    Xstop, Xcal = Xva[:half], Xva[half:]
    if len(Xtr) > 60000:  # the friend's stride: keep every window that changes, thin the steady ones
        moving = np.ptp(Xtr[:, :, 0], axis=1) > 0.03
        Xtr = np.concatenate([Xtr[moving], Xtr[~moving][::3]])
    rng = np.random.default_rng(seed)
    rng.shuffle(Xtr)
    tf.random.set_seed(seed)
    wts = np.ones((len(Xtr), STEPS), np.float32)
    wts[:, -2], wts[:, -1] = 2.0, 5.0
    wts /= wts[0].mean()
    model = build_model(len(FEATURES))
    noisy = Xtr + rng.normal(0.0, 0.01, size=Xtr.shape)

    class Progress(keras.callbacks.Callback):
        def on_epoch_end(self, epoch, logs=None):
            status(out, state="training", step=f"epoch {epoch + 1} of {epochs}", loss=float(logs["loss"]),
                   val_loss=float(logs.get("val_loss", 0)))
            log(f"epoch {epoch + 1}: loss {logs['loss']:.5f} val {logs.get('val_loss', 0):.5f}")

    vw = np.ones((len(Xstop), STEPS), np.float32)
    vw[:, -2], vw[:, -1] = 2.0, 5.0
    vw /= vw[0].mean()
    model.fit(noisy, Xtr, sample_weight=wts, epochs=epochs, batch_size=batch_size, shuffle=True, verbose=0,
              validation_data=(Xstop, Xstop, vw),
              callbacks=[keras.callbacks.EarlyStopping(monitor="val_loss", patience=5, restore_best_weights=True),
                         keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=2, min_lr=1e-5),
                         Progress()])
    w = export_weights(model)
    th = calibrate(point_errors(w, Xcal))
    sched = fit_schedule(ts[tr], cols[tr, 0])
    np.savez(out / "weights.npz", **w)
    meta = {"features": FEATURES, "steps": STEPS, "lo": lo.tolist(), "span": span.tolist(),
            "temp_fill": temp_fill, "usual_secs": usual, "max_gap": max_gap, "thresholds": th,
            "schedule": sched, "trained_at": datetime.now().isoformat(timespec="seconds"),
            "rows": int(len(ts)), "train_windows": int(len(Xtr)), "history_from": str(ts[0]),
            "history_to": str(ts[-1])}
    (out / "model.json").write_text(json.dumps(meta))
    (out / "scored.txt").unlink(missing_ok=True)  # rescore recent history with the new model
    status(out, state="ready", step="trained")
    return meta, model


def status(out_dir, **s):
    s["at"] = datetime.now().isoformat(timespec="seconds")
    Path(out_dir, "status.json").write_text(json.dumps(s))


def read_status(out_dir):
    try:
        return json.loads(Path(out_dir, "status.json").read_text())
    except (OSError, ValueError):
        return {}


# ---- scoring (in the app, numpy only) ----
class Detector:
    def __init__(self, out_dir):
        self.dir = Path(out_dir)
        self.meta = self.w = None
        self.mtime = None

    def load(self):
        """(Re)load the model if it changed on disk. True when a model is available."""
        p = self.dir / "model.json"
        try:
            m = p.stat().st_mtime
        except OSError:
            return False
        if m != self.mtime:
            self.meta = json.loads(p.read_text())
            with np.load(self.dir / "weights.npz") as z:
                self.w = {k: z[k] for k in z.files}
            self.mtime = m
        return True

    def score(self, ts, cols):
        """Per reading (only those that end a window): point error, rolling error, flags and schedule info."""
        m = self.meta
        X, _ = features(ts, cols, m["temp_fill"])
        Xs = (X - np.asarray(m["lo"])) / np.asarray(m["span"])
        W, end = windows(Xs, ts, m["max_gap"], m["steps"])
        err = point_errors(self.w, W)
        th = m["thresholds"]
        off, over, p95 = schedule_flags(ts[end], cols[end, 0], m["schedule"])
        penalty = np.where(off | over, th["penalty"], 0.0)
        roll = rolling_mean(np.maximum(err, penalty), th["window"])
        is_point = err > th["point"]
        is_coll = (roll > th["collective"]) & ~is_point
        return dict(end=end, err=err, roll=roll, point=is_point, collective=is_coll, off=off, over=over, p95=p95)


def events(ts, cols, sc, meta):
    """Turn flagged readings into a few events: (start, end, kind, score, detail)."""
    names = {"watts": "power", "cpu": "CPU load", "gpu": "GPU load", "screen_on": "screen", "gpu_temp": "GPU temperature"}
    out = []
    end = sc["end"]
    for i, j in enumerate(end):
        t, watts = ts[j], cols[j, 0]
        hhmm = str(t)[11:16]
        if sc["off"][i] and sc["collective"][i]:
            kind, score = "schedule", float(sc["roll"][i])
            detail = f"PC on at {hhmm}, when it's normally off"
        elif sc["over"][i] and sc["collective"][i]:
            kind, score = "schedule", float(sc["roll"][i])
            detail = f"Power {watts:.0f} W at {hhmm}, usually under {sc['p95'][i]:.0f} W"
        elif sc["point"][i]:
            kind, score = "point", float(sc["err"][i])
            what = max(range(5), key=lambda f: abs(cols[j, f] - _typical(meta, f)))
            detail = f"Unusual {names[FEATURES[what]]}: {_fmt(FEATURES[what], cols[j, what])} at {hhmm}"
        elif sc["collective"][i]:
            kind, score = "collective", float(sc["roll"][i])
            detail = f"Unusual pattern for a few minutes from {hhmm} ({watts:.0f} W, CPU {cols[j, 1]:.0f} %, GPU {cols[j, 2]:.0f} %)"
        else:
            continue
        if out and out[-1][2] == kind and (t - out[-1][1]).astype(float) <= MERGE_SECS:
            s, _, k, sc_, d = out[-1]
            out[-1] = (s, t, k, max(sc_, score), d)
        else:
            out.append((t, t, kind, score, detail))
    return out


def _typical(meta, f):
    return meta["lo"][f] + meta["span"][f] / 2


def _fmt(name, v):
    return {"watts": f"{v:.0f} W", "cpu": f"{v:.0f} %", "gpu": f"{v:.0f} %", "screen_on": "on" if v else "off",
            "gpu_temp": f"{v:.0f} °C"}[name]


def save_events(con, evs):
    """Store events; one that starts within MERGE_SECS of the last stored one of its kind extends it."""
    for s, e, kind, score, detail in evs:
        s, e = str(s), str(e)
        last = con.execute("SELECT rowid, end_ts, score FROM anomalies WHERE kind = ? ORDER BY ts DESC LIMIT 1",
                           (kind,)).fetchone()
        if last and last[1] <= s and (datetime.fromisoformat(s) - datetime.fromisoformat(last[1])).total_seconds() <= MERGE_SECS:
            con.execute("UPDATE anomalies SET end_ts = ?, score = ? WHERE rowid = ?", (e, max(score, last[2]), last[0]))
        else:
            con.execute("INSERT OR IGNORE INTO anomalies (ts, end_ts, kind, score, detail) VALUES (?, ?, ?, ?, ?)",
                        (s, e, kind, score, detail))
    con.commit()


def score_new(con, det, backfill_days=30):
    """Score readings since the last run (the last backfill_days after a new model). Returns events added."""
    if not det.load():
        return 0
    mark = det.dir / "scored.txt"
    try:
        since = mark.read_text().strip()
    except OSError:
        since = (datetime.now() - timedelta(days=backfill_days)).isoformat(timespec="seconds")
    # include one window plus a rolling window of context before 'since'
    ctx = (datetime.fromisoformat(since) - timedelta(seconds=det.meta["usual_secs"] * (STEPS + COLLECTIVE) * 3))
    data = load(con, ctx.isoformat(timespec="seconds"))
    if data is None:
        return 0
    ts, cols = data
    sc = det.score(ts, cols)
    keep = ts[sc["end"]] > np.datetime64(since)
    sc = {k: (v[keep] if isinstance(v, np.ndarray) and len(v) == len(keep) else v) for k, v in sc.items()}
    evs = events(ts, cols, sc, det.meta)
    save_events(con, evs)
    mark.write_text(str(ts[-1]))
    return len(evs)


# ---- crashes ----
def crash_times(since=None):
    """Boot times after an unexpected shutdown (Kernel-Power event 41), newest first."""
    import win32evtlog
    h = win32evtlog.OpenEventLog(None, "System")
    flags = win32evtlog.EVENTLOG_BACKWARDS_READ | win32evtlog.EVENTLOG_SEQUENTIAL_READ
    out = []
    try:
        while True:
            batch = win32evtlog.ReadEventLog(h, flags, 0)
            if not batch:
                break
            for ev in batch:
                t = datetime(*ev.TimeGenerated.timetuple()[:6])
                if since and t < since:
                    return out
                if ev.EventID & 0xFFFF == 41 and ev.SourceName == "Microsoft-Windows-Kernel-Power":
                    out.append(t)
    finally:
        win32evtlog.CloseEventLog(h)
    return out


def save_crashes(con, boots):
    """One 'crash' event per unexpected restart, placed at the last reading before it."""
    n = 0
    for boot in boots:
        b = boot.isoformat(timespec="seconds")
        last = con.execute("SELECT MAX(ts) FROM samples WHERE ts < ? AND ts > ?",
                           (b, (boot - timedelta(days=1)).isoformat(timespec="seconds"))).fetchone()[0]
        at = last or b
        detail = (f"PC stopped responding or lost power after {at[11:16]}; restarted at {b[11:16]}" if last
                  else f"Restarted at {b[11:16]} after an unexpected shutdown")
        n += con.execute("INSERT OR IGNORE INTO anomalies (ts, end_ts, kind, score, detail) VALUES (?, ?, 'crash', 1, ?)",
                         (at, b, detail)).rowcount
    con.commit()
    return n


def recent(con, limit=10):
    return con.execute("SELECT ts, end_ts, kind, score, detail FROM anomalies ORDER BY ts DESC LIMIT ?",
                       (limit,)).fetchall()


def per_key(con, start, end, keylen):
    """{'YYYY-MM-DD' (or hour/month prefix): number of anomalies}."""
    return dict(con.execute(f"SELECT substr(ts, 1, {keylen}), COUNT(*) FROM anomalies WHERE ts >= ? AND ts < ? "
                            "GROUP BY 1", (start, end)).fetchall())


if __name__ == "__main__":  # quick self-check of the pieces that need no model
    t0 = np.datetime64("2026-01-05T00:00:00")
    ts = t0 + np.arange(100) * np.timedelta64(5, "s")
    ts[50:] += np.timedelta64(60, "s")
    W, end = windows(np.zeros((100, 3)), ts, 15)
    assert end.min() == 23 and 50 + 23 in end and 49 + 23 not in end
    print("ok", math.isfinite(time.time()))
