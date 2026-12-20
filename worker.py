"""Database reads off the UI thread, so a long billing cycle never stutters the animation."""
import queue
import threading
import time
from datetime import datetime, timedelta

from sampler import connect, sessions


class Worker(threading.Thread):
    def __init__(self, db_path):
        super().__init__(daemon=True)
        self.db_path = db_path
        self.jobs = queue.Queue()
        self.done = queue.Queue()
        self.pending = set()

    def ask(self, key, fn, callback):
        """Run fn(con) on the worker; callback(result) later on the UI thread. One job per key at a time."""
        if key in self.pending:
            return
        self.pending.add(key)
        self.jobs.put((key, fn, callback))

    def run(self):
        while True:  # a failed open (e.g. the database busy at startup) must not leave the dashboard blank
            try:
                con = connect(self.db_path)
                break
            except Exception as e:
                print("worker: open failed, retrying:", repr(e))
                time.sleep(1)
        while True:
            key, fn, cb = self.jobs.get()
            try:
                res, err = fn(con), None
            except Exception as e:  # report on the UI thread rather than kill the worker
                res, err = None, e
            self.done.put((key, cb, res, err))

    def poll(self):
        """Call from the UI thread: deliver finished results."""
        while True:
            try:
                key, cb, res, err = self.done.get_nowait()
            except queue.Empty:
                return
            self.pending.discard(key)
            if err is None:
                cb(res)
            else:
                print("worker:", key, repr(err))


class SessionTracker:
    """The current power-on session, read incrementally: each call only reads rows newer than the last."""

    def __init__(self, gap=300):
        self.gap = gap
        self.cur = None
        self.last_ts = None

    def update(self, con, threshold, now=None):
        now = now or datetime.now()
        since = (self.last_ts + "~") if self.last_ts else (now - timedelta(hours=36)).isoformat(timespec="seconds")
        new = sessions(con, since, "9999", threshold, self.gap)
        row = con.execute("SELECT MAX(ts) FROM samples").fetchone()[0]
        if row:
            self.last_ts = max(self.last_ts or "", row)
        for s in new:
            if self.cur and (s["start"] - self.cur["end"]).total_seconds() <= self.gap:
                c = self.cur
                c["end"] = s["end"]
                for k in ("secs", "kwh", "heavy", "screen"):
                    c[k] += s[k]
                c["peak"] = max(c["peak"], s["peak"])
                c["parts"] = [a + b for a, b in zip(c["parts"], s["parts"])]
            else:
                self.cur = s
        if self.cur and (now - self.cur["end"]).total_seconds() < self.gap:
            return self.cur
        return None
