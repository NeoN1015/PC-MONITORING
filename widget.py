"""A small desktop widget: live watts, the cycle's cost, today, temperatures and a sparkline.

Drawn with Pillow into one image (the same look as the dashboard), on a borderless window cut to the
chamfered card shape. Drag it anywhere; double-click opens the dashboard; right-click for options.
"""
import base64
import io
import threading
import time
import tkinter as tk
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import win32con
import win32gui
from PIL import Image, ImageChops, ImageDraw, ImageTk

from duck import duck_image
from livechart import spark
from scene3d import font, rgb

KEY = "#010203"  # the window's see-through colour, used to cut the corners
SIZES = {"Small": 0.82, "Medium": 1.0, "Large": 1.22}
ITEMS = {"cost": "Cycle cost", "today": "Today's cost", "session": "Current session", "load": "CPU and GPU load",
         "temps": "CPU and GPU temperature", "graph": "15-minute graph"}
DEFAULT = {"show": False, "x": None, "y": None, "size": "Medium", "opacity": 0.95, "pin": "top",
           "items": list(ITEMS)}


def render(data, opts, T):
    """data: watts, hot, cost, today, session, cpu, gpu, cpu_temp, gpu_temp, spark (list of W)."""
    s = opts.get("scale") or SIZES.get(opts.get("size"), 1.0)  # "scale": the AIO screen's high-res copy
    items = set(opts.get("items", ITEMS))
    W = round(280 * s)
    px = lambda v: round(v * s)
    rows = [("head", px(30)), ("big", px(62))]
    if {"today", "session"} & items:
        rows.append(("pair1", px(44)))
    if {"load", "temps"} & items:
        rows.append(("pair2", px(44)))
    if "graph" in items:
        rows.append(("graph", px(48)))
    H = sum(h for _, h in rows) + px(18)
    if opts.get("square") and H < W:  # the square AIO screen: the graph takes the spare height
        rows = [(k, h + W - H if k == "graph" else h) for k, h in rows]
        H = W
    img = Image.new("RGB", (W, H), rgb(KEY))
    d = ImageDraw.Draw(img)
    c = px(12)
    red = T["red"]
    d.polygon([(c, 0), (W - 1, 0), (W - 1, H - 1 - c), (W - 1 - c, H - 1), (0, H - 1), (0, c)],
              fill=rgb(T["card"]), outline=rgb(T["line"]))
    d.line([(0, c), (c, 0)], fill=rgb(red), width=3)
    pad = px(14)
    y = px(8)
    for kind, h in rows:
        if kind == "head":
            duck = duck_image(px(20), body=T["text"], ink=T["card"], eye=red)
            img.paste(duck, (pad, y + px(2)), duck)
            d.text((pad + px(26), y + px(12)), "NEON PC MONITOR", fill=rgb(T["text2"]), font=font("mono", px(10)),
                   anchor="lm")
            if data.get("hot"):
                d.rectangle((W - pad - px(58), y + px(5), W - pad, y + px(19)), fill=rgb(red))
                d.text((W - pad - px(29), y + px(12)), "HEAVY", fill=(255, 255, 255), font=font("mono", px(9)),
                       anchor="mm")
        elif kind == "big":
            d.text((pad, y + px(4)), "DRAWING NOW", fill=rgb(T["text2"]), font=font("mono", px(9)), anchor="lt")
            d.text((pad, y + px(16)), f"{data.get('watts', 0):.0f} W", fill=rgb(red if data.get("hot") else T["text"]),
                   font=font("display", px(40)), anchor="lt")
            if "cost" in items:
                d.text((W - pad, y + px(4)), "THIS CYCLE", fill=rgb(T["text2"]), font=font("mono", px(9)), anchor="rt")
                d.text((W - pad, y + px(16)), data.get("cost", "-"), fill=rgb(red), font=font("display", px(40)),
                       anchor="rt")
        elif kind in ("pair1", "pair2"):
            d.line([(pad, y), (W - pad, y)], fill=rgb(T["line"]))
            if kind == "pair1":
                cells = [("TODAY", data.get("today", "-"), "today"), ("SESSION", data.get("session", "-"), "session")]
            else:
                ct, gt = data.get("cpu_temp"), data.get("gpu_temp")
                # A missing sensor shows as "--°" so it reads as "no reading", not a hidden field.
                deg = lambda v: "" if "temps" not in items else (f" {v:.0f}°" if v is not None else " --°")
                ld = lambda v: f"{v:.0f}%" if "load" in items else ""
                cells = [("CPU", (ld(data.get("cpu", 0)) + deg(ct)).strip() or "-", "x"),
                         ("GPU", (ld(data.get("gpu", 0)) + deg(gt)).strip() or "-", "x")]
            col = (W - 2 * pad) / 2
            for i, (cap, val, key) in enumerate(cells):
                if key in ("today", "session") and key not in items:
                    continue
                x = pad + i * col
                d.text((x, y + px(9)), cap, fill=rgb(T["text2"]), font=font("mono", px(9)), anchor="lt")
                d.text((x, y + px(21)), val, fill=rgb(T["text"]), font=font("display", px(20)), anchor="lt")
        elif kind == "graph":
            sp = spark(W - 2 * pad, h - px(10), data.get("spark") or [], red, T["card"])
            img.paste(sp, (pad, y + px(6)))
        y += h
    return img


SCREEN_PORT = 47615  # the DF Space Station AIO-screen plugin reads the widget picture from here
_frame = {"png": b""}


def publish(img):
    """Keep the latest widget picture (cut corners made see-through) as a PNG data URL for the screen."""
    alpha = ImageChops.difference(img, Image.new("RGB", img.size, rgb(KEY))).convert("L").point(lambda v: 255 if v else 0)
    img = img.copy()
    img.putalpha(alpha)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    _frame["png"] = b"data:image/png;base64," + base64.b64encode(buf.getvalue())


class _Screen(BaseHTTPRequestHandler):
    def do_GET(self):
        body = _frame["png"]
        self.send_response(200 if body else 503)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Access-Control-Allow-Origin", "*")  # the plugin page runs from file://
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass  # the windowed exe has no stderr to log to


def serve_screen():
    """Local-only server for the AIO screen. A second copy of the app can't bind the port; that's fine."""
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", SCREEN_PORT), _Screen)
    except OSError:
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()


class DesktopWidget:
    def __init__(self, root, cfg, T, on_open, on_save, on_menu=None, on_quit=None):
        self.root, self.cfg, self.T = root, cfg, T
        self.on_open, self.on_save = on_open, on_save
        self.on_menu = on_menu
        self.on_quit = on_quit
        self.win = None
        self.moved_at = 0.0  # the app pauses its animation while you drag this
        self.data = {}
        self.photo = None

    @property
    def opts(self):
        return self.cfg.setdefault("widget", dict(DEFAULT))

    def apply(self):
        """Show, hide or restyle after a settings change."""
        if not self.opts.get("show"):
            self.destroy()
            return
        if self.win is None:
            self.build()
        self.win.attributes("-alpha", float(self.opts.get("opacity", 0.95)))
        self.win.attributes("-topmost", self.opts.get("pin") == "top")
        self.paint()
        if self.opts.get("pin") == "desktop":
            self.to_bottom()

    def build(self):
        w = self.win = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.configure(bg=KEY)
        w.attributes("-transparentcolor", KEY)
        w.attributes("-toolwindow", True)  # no taskbar button
        self.lbl = tk.Label(w, bd=0, bg=KEY)
        self.lbl.pack()
        x, y = self.opts.get("x"), self.opts.get("y")
        if x is None:
            x, y = self.root.winfo_screenwidth() - 330, 60
        w.geometry(f"+{x}+{y}")
        self.lbl.bind("<ButtonPress-1>", self.press)
        self.lbl.bind("<B1-Motion>", self.move)
        self.lbl.bind("<ButtonRelease-1>", self.release)
        self.lbl.bind("<Double-Button-1>", lambda e: self.on_open())
        menu = tk.Menu(w, tearoff=0)
        menu.add_command(label="Open dashboard", command=self.on_open)
        menu.add_command(label="Widget settings", command=lambda: self.on_menu and self.on_menu())
        menu.add_separator()
        menu.add_command(label="Hide widget", command=self.hide)
        if self.on_quit:
            menu.add_command(label="Quit NeoN PC Monitor", command=self.on_quit)
        self.lbl.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        if self.opts.get("pin") == "desktop":
            w.bind("<FocusIn>", lambda e: self.to_bottom())

    def to_bottom(self):
        """'On the desktop': stay under every other window."""
        if self.win:
            hwnd = int(self.win.wm_frame(), 16)
            win32gui.SetWindowPos(hwnd, win32con.HWND_BOTTOM, 0, 0, 0, 0,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)

    def press(self, e):
        self.grab = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def move(self, e):
        self.moved_at = time.perf_counter()
        self.win.geometry(f"+{e.x_root - self.grab[0]}+{e.y_root - self.grab[1]}")

    def release(self, e):
        self.opts["x"], self.opts["y"] = self.win.winfo_x(), self.win.winfo_y()
        self.on_save()

    def hide(self):
        self.opts["show"] = False
        self.on_save()
        self.destroy()

    def update(self, data):
        self.data = data
        self.paint()

    def paint(self):
        if self.win is None:
            return
        img = render(self.data, self.opts, self.T)
        self.photo = ImageTk.PhotoImage(img)
        self.lbl.configure(image=self.photo)
        if self.opts.get("pin") == "desktop":
            self.to_bottom()

    def destroy(self):
        if self.win is not None:
            self.win.destroy()
            self.win = None
