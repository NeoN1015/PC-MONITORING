"""The live power chart, drawn with Pillow each frame (a matplotlib redraw costs ~17 ms; this costs ~2 ms)."""
import math
import time
from datetime import datetime

from PIL import Image, ImageDraw, ImageTk

from scene3d import font, mix, rgb, rgba

SS = 2  # drawn at 2x, then halved: smooth lines


class LiveChart:
    def __init__(self, canvas, theme, window=900):
        self.cv = canvas
        self.T = theme
        self.window = window  # seconds shown
        self.item = canvas.create_image(0, 0, anchor="nw")
        self.photo = None
        self.data = None      # (times, watts) smoothed; times as epoch seconds
        self.raw = None
        self.heavy = []
        self.top = None
        self.head = None
        self.grad = None

    def set_data(self, t, w, raw_t, raw_w, heavy_spans):
        self.data, self.raw, self.heavy = (t, w), (raw_t, raw_w), heavy_spans
        if self.head is None and len(w):
            self.head = float(w[-1])

    def draw(self, live_watts, dt, color=None):
        T = self.T
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        if w < 60 or h < 40:
            return
        red = color or T["red"]
        now = time.time()
        L, R, TOP, B = 52, 10, 22, 22
        pw, ph = w - L - R, h - TOP - B
        x0 = now - self.window
        k = 1 - math.exp(-dt * 5)
        if self.head is not None:
            self.head += (live_watts - self.head) * k
        peak_w = max([live_watts] + (list(self.raw[1]) if self.raw else []))
        goal_top = max(peak_w * 1.3, 50)
        self.top = goal_top if self.top is None else self.top + (goal_top - self.top) * (1 - math.exp(-dt * 3))
        top = self.top
        # Skip the redraw when nothing would visibly move: same pixel of scroll, same line height, same data.
        sig = (w, h, red, T["card"], int(now / self.window * pw), round(self.head or 0, 1), round(top),
               id(self.data), id(self.heavy))
        if sig == getattr(self, "sig", None):
            return
        self.sig = sig

        img = Image.new("RGB", (w * SS, h * SS), rgb(T["card"]))
        d = ImageDraw.Draw(img, "RGBA")
        X = lambda t: (L + (t - x0) / self.window * pw) * SS
        Y = lambda v: (TOP + ph - v / top * ph) * SS
        mono = font("mono", 10 * SS)

        # Gridlines every round step, labels on the left.
        step = next(s for s in (10, 20, 25, 50, 100, 150, 200, 250, 500, 1000, 2000) if top / s <= 5)
        for v in range(0, int(top) + 1, step):
            y = Y(v)
            for x in range(L * SS, (w - R) * SS, 10 * SS):
                d.line((x, y, x + 4 * SS, y), fill=rgb(T["line"]), width=SS)
            d.text(((L - 8) * SS, y), f"{v} W", fill=rgb(T["text2"]), font=mono, anchor="rm")
        for m in range(0, self.window + 1, 180):  # a time label every 3 minutes
            t = now - (now % 180) - m
            if t >= x0:
                d.text((X(t), (h - 8) * SS), datetime.fromtimestamp(t).strftime("%H:%M"), fill=rgb(T["text2"]),
                       font=mono, anchor="mm")
        for a, b in self.heavy:  # heavy-load stretches, faintly shaded
            if b > x0:
                d.rectangle((X(max(a, x0)), TOP * SS, X(b), (TOP + ph) * SS), fill=rgba(T["ink"], 0.06))

        base = (TOP + ph) * SS
        if self.data is not None and len(self.data[0]) > 1:
            ts, ws = self.data
            pts = [(X(t), Y(v)) for t, v in zip(ts, ws) if t >= x0 - 30]
            if self.head is not None:
                pts.append((X(now), Y(self.head)))
            if len(pts) > 1:
                # Red gradient under the curve: a fading image, cut to the area below the line.
                if self.grad is None or self.grad[0] != (w, h, red, T["card"]):
                    g = Image.new("RGB", (1, h * SS))
                    for y in range(h * SS):
                        f = max(0.0, 1 - (y / SS - TOP) / ph) * T["fill_alpha"]
                        g.putpixel((0, y), rgb(mix(T["card"], red, f)))
                    self.grad = ((w, h, red, T["card"]), g.resize((w * SS, h * SS)))
                mask = Image.new("L", img.size, 0)
                ImageDraw.Draw(mask).polygon([(pts[0][0], base)] + pts + [(pts[-1][0], base)], fill=255)
                img.paste(self.grad[1], mask=mask)
                d.line(pts, fill=rgb(red), width=2 * SS, joint="curve")
            # Peak of the window: a square marker, a dashed drop line and a label that stays inside.
            rt, rw = self.raw
            inwin = [(t, v) for t, v in zip(rt, rw) if t >= x0]
            if inwin:
                pt, pv = max(inwin, key=lambda tv: tv[1])
                px, py = X(pt), Y(pv)
                for y in range(int(py), int(base), 6 * SS):
                    d.line((px, y, px, y + 3 * SS), fill=rgb(T["text2"]), width=SS)
                d.rectangle((px - 4 * SS, py - 4 * SS, px + 4 * SS, py + 4 * SS), fill=rgb(red),
                            outline=rgb(T["card"]), width=2 * SS)
                label = f"PEAK {pv:.0f} W"
                f = font("mono", 10 * SS)
                tw = d.textlength(label, font=f)
                lx = min(max(px - tw / 2 - 6 * SS, L * SS), (w - R) * SS - tw - 12 * SS)
                ly = py - 26 * SS if py - 26 * SS > 0 else py + 10 * SS
                d.rectangle((lx, ly, lx + tw + 12 * SS, ly + 18 * SS), fill=rgb(T["ink"]))
                d.text((lx + 6 * SS, ly + 9 * SS), label, fill=rgb(T["card"]), font=f, anchor="lm")
        img = img.reduce(SS)
        if self.photo is None or self.photo.width() != w or self.photo.height() != h:
            self.photo = ImageTk.PhotoImage(img)
            self.cv.itemconfigure(self.item, image=self.photo)
        else:
            self.photo.paste(img)


def spark(width, height, values, color, bg, line=None):
    """A small filled sparkline image (for the part detail panel and the widget)."""
    img = Image.new("RGB", (width * SS, height * SS), rgb(bg))
    if len(values) > 1:
        top = max(max(values) * 1.15, 1)
        n = len(values) - 1
        pts = [(i / n * width * SS, (height - v / top * (height - 2)) * SS) for i, v in enumerate(values)]
        d = ImageDraw.Draw(img)
        d.polygon(pts + [(width * SS, height * SS), (0, height * SS)], fill=rgb(mix(bg, color, 0.28)))
        d.line(pts, fill=rgb(line or color), width=2 * SS, joint="curve")
    return img.reduce(SS)
