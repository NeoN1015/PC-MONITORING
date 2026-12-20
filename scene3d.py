"""A live 3D model of NeoN's desk, drawn with Pillow into one image per frame.

Acer SA222Q on its stand (webcam on top), MSI MAG 245F on a white arm, keyboard and mouse on the lava pad,
and the darkFlash dual-chamber case: glass panels, RGB fans that spin faster under load, the ASUS Radeon,
the AIO pump screen and white RAM. Power runs from the strip to each device along cables whose dots move
faster as that device draws more.

The whole scene is one antialiased image (drawn at 2x, then halved) with a bloom pass for the lights, shown
through a single PhotoImage, so a frame costs one paste instead of hundreds of canvas items.
Click a part (or its card) and the camera flies to it; scroll to zoom; drag to rotate.
In edit mode, drag things across the desk, R turns the selected thing 90 degrees.
"""
import math
import time
from functools import lru_cache

from duck import LAYERS as DUCK
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageTk


def mix(a, b, t):
    """Blend two #rrggbb colours: t=0 gives a, t=1 gives b."""
    pa, pb = rgb(a), rgb(b)
    t = min(max(t, 0), 1)
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb))


@lru_cache(4096)
def rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def rgba(c, a=None):
    return rgb(c) if a is None else rgb(c) + (round(255 * a),)


def circle(c, axis, r, n=22, phase=0.0):
    """Points of a circle of radius r around c, in the plane facing along `axis` ('x', 'y' or 'z')."""
    cx, cy, cz = c
    out = []
    for i in range(n):
        a = phase + 2 * math.pi * i / n
        u, v = r * math.cos(a), r * math.sin(a)
        out.append((cx, cy + u, cz + v) if axis == "x" else (cx + u, cy, cz + v) if axis == "y" else (cx + u, cy + v, cz))
    return out


FONT_FILES = {"display": ("bahnschrift.ttf", "SemiBold Condensed"), "mono": ("consola.ttf", None)}


@lru_cache(64)
def font(kind, px):
    name, var = FONT_FILES[kind]
    f = ImageFont.truetype(name, max(px, 6))
    if var:
        f.set_variation_by_name(var)
    return f


def inside(x, y, pts):
    """Point in polygon (flat [x0, y0, x1, y1, ...]), even-odd rule."""
    n, hit = len(pts) // 2, False
    j = n - 1
    for i in range(n):
        xi, yi, xj, yj = pts[2 * i], pts[2 * i + 1], pts[2 * j], pts[2 * j + 1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            hit = not hit
        j = i
    return hit


class Raster:
    """The few drawing calls the scene needs, into a supersampled Pillow image plus a small glow layer."""

    def begin(self, bg, ss, bloom):
        self.ss = ss
        self.img = bg.copy()
        self.d = ImageDraw.Draw(self.img)               # opaque: plain fills, no blending
        self.da = ImageDraw.Draw(self.img, "RGBA")      # translucent: glass, mesh, sheen
        self.bloom = bloom
        if bloom:
            w, h = bg.size
            self.gs = 0.25  # the glow layer is a quarter of the output size
            self.glow = Image.new("RGB", (max(w // ss // 4, 1), max(h // ss // 4, 1)))
            self.gd = ImageDraw.Draw(self.glow)
        self.hits = []
        self.obj = self.tag = None

    def _pts(self, pts, f):
        return [(pts[i] * f, pts[i + 1] * f) for i in range(0, len(pts), 2)]

    def poly(self, pts, fill=None, outline=None, width=1, alpha=None, glow=False, hit=True):
        P = self._pts(pts, self.ss)
        if fill:
            (self.da if alpha else self.d).polygon(P, fill=rgba(fill, alpha))
        if outline:  # as a line: Pillow's thick polygon outline allocates a full-size mask every call
            (self.da if alpha else self.d).line(P + P[:1], fill=rgba(outline, alpha), width=max(1, round(width * self.ss)))
        if glow and self.bloom:
            G = self._pts(pts, self.gs)
            if fill:
                self.gd.polygon(G, fill=rgb(glow if isinstance(glow, str) else fill))
            else:
                self.gd.line(G + G[:1], fill=rgb(glow if isinstance(glow, str) else outline), width=1)
        if hit and self.obj:
            self.hits.append((self.obj, self.tag, pts))

    def line(self, pts, fill, width=1, alpha=None, glow=False):
        (self.da if alpha else self.d).line(self._pts(pts, self.ss), fill=rgba(fill, alpha), width=max(1, round(width * self.ss)),
                    joint="curve" if len(pts) > 4 else None)
        if glow and self.bloom:
            self.gd.line(self._pts(pts, self.gs), fill=rgb(fill), width=max(1, round(width * self.gs * 1.6)))

    def rect(self, x0, y0, x1, y1, fill, glow=False):
        s = self.ss
        self.d.rectangle((x0 * s, y0 * s, x1 * s, y1 * s), fill=rgb(fill))
        if glow and self.bloom:
            g = self.gs
            self.gd.rectangle((x0 * g, y0 * g, x1 * g, y1 * g), fill=rgb(fill))

    def text(self, x, y, txt, fill, kind, px, anchor="lm"):
        self.d.text((x * self.ss, y * self.ss), txt, fill=rgb(fill), font=font(kind, round(px * self.ss)), anchor=anchor)

    def finish(self, strength):
        img = self.img.reduce(self.ss) if self.ss > 1 else self.img
        if self.bloom:
            g = self.glow.filter(ImageFilter.GaussianBlur(2.2)).point(lambda v: int(v * strength))
            img = ImageChops.add(img, g.resize(img.size, Image.BILINEAR))
        return img


# Real-world colours of the setup (the same in light and dark theme).
BLACK, BEZEL, WHITE_ARM, RAM_WHITE = "#121010", "#1b1818", "#e9e6e2", "#ece8e4"
PAD_BLUE, PAD_LAVA, PUMP_SCREEN = "#1f3d72", "#f08a2c", "#1d3f93"

# The case: darkFlash dual chamber, x 165..315, y -95..15 (front glass faces the viewer at +y), z 0..125.
CASE = (165, 315, -95, 15, 0, 125)
CX, BACK = 240, -95
# Fans: centre, the wall they sit on ('left', 'right', 'bottom'), radius.
FANS = [((166, -45, 88), "left", 21),
        ((314, -40, 38), "right", 20), ((314, -40, 88), "right", 20),
        ((197, -35, 2), "bottom", 17), ((240, -35, 2), "bottom", 17), ((283, -35, 2), "bottom", 17)]
CASE_WIRES = [  # inside the case, from the PSU chamber
    ("cpu", [(CX - 40, BACK + 29, 30), (CX - 48, BACK + 29, 30), (CX - 48, BACK + 29, 112), (CX - 28, BACK + 29, 112)]),
    ("gpu", [(CX + 15, BACK + 29, 30), (CX + 15, BACK + 29, 44)]),
]
# The things on the desk: id -> anchor (x, y) where it stands by default, and where its power cable plugs in.
ANCHORS = {"strip": (95, -150), "acer": (-262, -112), "msi": (-40, -118), "case": (240, -40), "desk": (-20, 35)}
PLUGS = {"acer": (-262, -122, 1), "msi": (-40, -128, 1), "case": (240, -96, 1)}
# Labels: part, object it sits on, anchor (x, y, z), title, offset of the chip from the anchor (px at scale 1)
CHIPS = [
    ("mains", "strip", (95, -150, 7), "WALL", (55, -45)),
    ("monitor", "msi", (-40, -110, 118), "MONITORS", (-60, -24)),
    ("cpu", "case", (CX - 15, BACK + 40, 104), "CPU", (-110, -40)),
    ("base", "case", (CX + 30, BACK + 33, 107), "BOARD·RAM·FANS", (40, -48)),
    ("gpu", "case", (CX + 50, BACK + 70, 52), "GPU", (100, -20)),
    ("psu_loss", "case", (CX - 15, BACK + 12, 20), "PSU", (120, 45)),
]
# Where a custom part stands until you move it: the first six as before, then along the desk's free edges.
SPOTS = [(-175, 45), (130, 48), (-320, 30), (-150, -150), (20, -160), (-230, 50),
         (160, -150), (-300, -60), (300, 45), (-110, -60), (100, -60), (-320, -140), (320, -150),
         (-60, 50), (60, 50), (200, 48), (-250, -20), (240, -150), (-200, -150), (20, -60)]
# Models for your own parts: key -> (label, group, default watts, default "when" from power.WHEN).
MODELS = {
    "keyboard": ("Keyboard", "Desk", 2, "pc"), "mouse": ("Mouse", "Desk", 1, "pc"),
    "mousepad": ("Mouse pad", "Desk", 0, "none"), "headset": ("Headset", "Desk", 2, "pc"),
    "headset_stand": ("Headset stand (RGB)", "Desk", 3, "pc"), "mic": ("Microphone", "Desk", 2, "pc"),
    "webcam": ("Webcam", "Desk", 2, "pc"), "lamp": ("Desk lamp", "Desk", 8, "screen"),
    "lightbar": ("Monitor light bar", "Desk", 5, "screen"), "ledstrip": ("LED strip", "Desk", 6, "pc"),
    "phone": ("Phone + charger", "Chargers & phone", 10, "pc"),
    "wireless_pad": ("Wireless charging pad", "Chargers & phone", 8, "pc"),
    "controller": ("Controller charger", "Chargers & phone", 5, "pc"),
    "laptop_charger": ("Laptop charger", "Chargers & phone", 45, "pc"),
    "speaker": ("Speakers", "Audio & network", 8, "pc"), "subwoofer": ("Subwoofer", "Audio & network", 20, "pc"),
    "router": ("Router", "Audio & network", 10, "pc"), "modem": ("Modem", "Audio & network", 8, "pc"),
    "switch": ("Network switch", "Audio & network", 5, "pc"),
    "ext_drive": ("External drive", "Audio & network", 5, "pc"), "nas": ("NAS", "Audio & network", 25, "pc"),
    "fan": ("Desk fan", "Room", 30, "pc"), "aircon": ("Air conditioner", "Room", 900, "pc"),
    "printer": ("Printer", "Room", 3, "pc"), "console": ("Game console", "Room", 15, "pc"),
    "monitor2": ("Extra monitor", "Room", 25, "screen"), "ups": ("UPS", "Room", 10, "pc"),
    "pc": ("Second PC", "Other", 150, "pc"), "box": ("Other device", "Other", 5, "pc"),
}
GROUPS = ("Desk", "Chargers & phone", "Audio & network", "Room", "Other")
# The desk and what's on it; the defaults draw the original desk.
DESK = {"width": 680, "depth": 230, "shape": "Straight", "material": "Theme", "color": "#6b4a32",
        "legs": "None", "height": 100, "riser": False, "shelf": False}
MATERIALS = {"Theme": None, "Walnut": "#5a3c28", "Oak": "#a87b4f", "Black": "#1c1a1a", "White": "#e6e2dd",
             "Custom colour": None}
SHAPES = ("Straight", "L, wing left", "L, wing right", "Corner")
LEGS = ("None", "Four legs", "Frame", "Drawers")
PERIPHERALS = {"keyboard": "Full", "kb_color": "#121010", "kb_rgb": True, "mouse_color": "#121010",
               "pad": "Large", "pad_style": "Lava", "pad_color": "#1f3d72"}
KEYBOARDS = {"Full": 90, "TKL": 76, "60 %": 60}
PADS = {"Small": (110, 60), "Large": (230, 80), "Desk-wide": (520, 86)}
DESK_BACK, WING, RISER_H, LEG_DRAW = -167, 150, 14, 0.4
# Camera for each part when you click it: (yaw, pitch).
FOCUS_VIEW = {"cpu": (-0.22, 0.42), "gpu": (-0.22, 0.36), "base": (-0.25, 0.45), "psu_loss": (-0.15, 0.32),
              "monitor": (0.12, 0.3), "mains": (0.0, 0.95)}
QUALITY = {"High": (2, True), "Balanced": (1, True), "Power saver": (1, False)}


class Scene:
    VIEWS = {"3D": (-0.5, 0.58), "2D": (0.0, math.pi / 2)}

    def __init__(self, canvas, theme, cfg=None, on_pick=None, on_layout=None):
        self.cv = canvas
        self.T = theme
        self.cfg = cfg if cfg is not None else {}
        self.on_pick = on_pick or (lambda tag: None)
        self.on_layout = on_layout or (lambda: None)
        self.yaw, self.pitch = self.VIEWS["3D"]
        self.goal = self.home = self.VIEWS["3D"]
        self.t = self.spin = 0.0
        self.bg_src = None        # the page texture (Pillow image) behind the scene
        self.bg_cache = None
        self.R = Raster()
        self.photo = None
        self.item = canvas.create_image(0, 0, anchor="nw")
        self.size = (0, 0)
        self.k = 1.0
        self.C = self.F = None     # canvas anchor and focus point (screen), eased
        self.Z, self.W = 1.0, 1.0  # focus zoom and wheel zoom
        self.focus = self.hover = None
        self.blend = 0.0           # 0 = whole desk, 1 = flown in to the focused part
        self.hits = []
        self.edit = False
        self.sel = None
        self.press_at = None
        self.xf = None
        self.lift = 0              # monitors stand on the riser when there is one
        self.last = time.perf_counter()
        canvas.bind("<ButtonPress-1>", self.press)
        canvas.bind("<B1-Motion>", self.drag)
        canvas.bind("<ButtonRelease-1>", self.release)
        canvas.bind("<Motion>", self.motion)
        canvas.bind("<Leave>", lambda e: setattr(self, "hover", None))
        canvas.bind("<MouseWheel>", self.wheel)

    # ---- settings the app may change ----
    @property
    def layout(self):
        return self.cfg.setdefault("layout", {})

    def extras(self):
        return [p for p in self.cfg.get("extra_parts", []) if not p.get("hidden")]

    def desk_cfg(self):
        return DESK | (self.cfg.get("desk") or {})

    def desk_front(self, d=None):
        d = d or self.desk_cfg()
        return DESK_BACK + d["depth"] + (WING if d["shape"] != "Straight" else 0)

    def view(self, name):
        self.home = self.goal = self.VIEWS[name]

    def focus_on(self, tag):
        """Fly to a part (None flies back to the whole desk)."""
        if tag == self.focus:
            tag = None
        self.focus = tag
        self.goal = (FOCUS_VIEW.get(tag, (-0.3, 0.5)) if tag else self.home)
        if self.cfg.get("reduce_motion"):
            self.yaw, self.pitch = self.goal

    # ---- input ----
    def pick(self, x, y, objects=False):
        for obj, tag, pts in reversed(self.hits):
            if (obj if objects else tag) and not (objects and obj == "chip") and inside(x, y, pts):
                return obj if objects else tag
        return None

    def press(self, e):
        self.press_at = (e.x, e.y, self.yaw, self.pitch)
        self.drag_obj = None
        if self.edit:
            obj = self.pick(e.x, e.y, objects=True)
            if obj:
                self.sel = obj
                lay = self.layout.setdefault(obj, {"dx": 0, "dy": 0, "rot": 0, "scale": 1})
                self.drag_obj = (obj, self.unproject(e.x, e.y), lay["dx"], lay["dy"])

    def drag(self, e):
        if self.press_at is None:  # a drag can arrive without its press (e.g. the press landed before a rebuild)
            return self.press(e)
        if self.drag_obj:
            obj, (wx, wy), dx, dy = self.drag_obj
            nx, ny = self.unproject(e.x, e.y)
            lay = self.layout[obj]
            ax, ay = self.anchor(obj)
            d = self.desk_cfg()
            half = d["width"] / 2 - 10
            lay["dx"] = max(-half, min(half, ax + dx + nx - wx)) - ax
            lay["dy"] = max(DESK_BACK + 7, min(self.desk_front(d) - 3, ay + dy + ny - wy)) - ay
            return
        x0, y0, yaw, pitch = self.press_at
        # shortcut: yaw is limited to +-63 degrees so the painter's sort (back to front) stays right; free spin needs a z-buffer.
        self.yaw = max(-1.1, min(1.1, yaw + (e.x - x0) * 0.008))
        self.pitch = max(0.25, min(math.pi / 2, pitch + (e.y - y0) * 0.006))
        self.goal = (self.yaw, self.pitch)
        if not self.focus:
            self.home = self.goal

    def release(self, e):
        if self.press_at and abs(e.x - self.press_at[0]) + abs(e.y - self.press_at[1]) < 5 and not self.edit:
            self.on_pick(self.pick(e.x, e.y))
        if self.drag_obj:
            self.on_layout()
        self.press_at = self.drag_obj = None

    def motion(self, e):
        tag = None if self.edit else self.pick(e.x, e.y)
        if tag != self.hover:
            self.hover = tag
            self.cv.configure(cursor="hand2" if tag else "")
        if self.edit:
            self.cv.configure(cursor="fleur" if self.pick(e.x, e.y, objects=True) else "")

    def wheel(self, e):
        self.W = max(0.6, min(3.0, self.W * (1.12 if e.delta > 0 else 1 / 1.12)))

    def rotate_selected(self):
        if self.sel:
            lay = self.layout.setdefault(self.sel, {"dx": 0, "dy": 0, "rot": 0, "scale": 1})
            lay["rot"] = (lay["rot"] + 90) % 360
            self.on_layout()

    # ---- projection ----
    def anchor(self, obj):
        if obj in ANCHORS:
            return ANCHORS[obj]
        for i, p in enumerate(self.extras()):
            if "x:" + p["id"] == obj:
                return SPOTS[i % len(SPOTS)]
        return (0, 0)

    def set_obj(self, obj):
        """Draw what follows as part of `obj`, moved, turned and scaled as the layout says."""
        self.R.obj = obj
        self.lift = RISER_H if obj in ("acer", "msi") and self.desk_cfg()["riser"] else 0
        lay = self.layout.get(obj)
        if obj is None or not lay:
            self.xf = None
            return
        ax, ay = self.anchor(obj)
        r = math.radians(lay.get("rot", 0))
        self.xf = (ax, ay, lay.get("dx", 0), lay.get("dy", 0), math.cos(r), math.sin(r), lay.get("scale", 1))

    def world(self, x, y, z):
        if self.xf:
            ax, ay, dx, dy, c, s, sc = self.xf
            ux, uy = (x - ax) * sc, (y - ay) * sc
            return ax + dx + ux * c - uy * s, ay + dy + ux * s + uy * c, z * sc + self.lift
        return x, y, z + self.lift

    def project(self, x, y, z):
        if self.xf or self.lift:
            x, y, z = self.world(x, y, z)
        rx, ry = x * self.c - y * self.s, x * self.s + y * self.c
        fx, fy = self.cx + rx * self.k, self.cy + (ry * self.sp - z * self.cp) * self.k
        return self.C[0] + (fx - self.F[0]) * self.Zd, self.C[1] + (fy - self.F[1]) * self.Zd, ry * self.cp + z * self.sp

    def unproject(self, X, Y):
        """Screen point -> (x, y) on the desk top (z = 0)."""
        fx, fy = self.F[0] + (X - self.C[0]) / self.Zd, self.F[1] + (Y - self.C[1]) / self.Zd
        rx, ry = (fx - self.cx) / self.k, (fy - self.cy) / (self.k * max(self.sp, 1e-3))
        return rx * self.c + ry * self.s, -rx * self.s + ry * self.c

    def flat(self, pts):
        out = []
        for p in pts:
            out += self.project(*p)[:2]
        return out

    def turn(self, n):
        if self.xf:
            c, s = self.xf[4], self.xf[5]
            return n[0] * c - n[1] * s, n[0] * s + n[1] * c, n[2]
        return n

    def facing(self, n):
        n = self.turn(n)
        return (n[0] * self.s + n[1] * self.c) * self.cp + n[2] * self.sp > 0.001

    def shade(self, col, n):
        n = self.turn(n)
        rn = (n[0] * self.c - n[1] * self.s, n[0] * self.s + n[1] * self.c, n[2])
        lum = 0.42 + 0.58 * max(0.0, rn[0] * -0.35 + rn[1] * 0.45 + rn[2] * 0.82)
        return mix("#000000", col, lum)

    # ---- primitives ----
    def box(self, x, y, z0, w, d, h, col, glow=False, screen=None, edge=True, tag=...):
        """A solid box. screen=(colour, inset) paints a lit panel on its front (+y) face."""
        R = self.R
        old = R.tag
        if tag is not ...:
            R.tag = tag
        x0, x1, y0, y1, z1 = x - w / 2, x + w / 2, y - d / 2, y + d / 2, z0 + h
        faces = [((0, 0, 1), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
                 ((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
                 ((0, 1, 0), [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]),
                 ((-1, 0, 0), [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]),
                 ((1, 0, 0), [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)])]
        for n, pts in faces:
            if self.facing(n):
                R.poly(self.flat(pts), fill=self.shade(col, n),
                       outline=mix(col, "#ffffff", 0.2) if edge and n[2] else None)
        if screen and self.facing((0, 1, 0)):
            sc, i = screen
            R.poly(self.flat([(x0 + i, y1 + 0.1, z0 + i), (x1 - i, y1 + 0.1, z0 + i),
                              (x1 - i, y1 + 0.1, z1 - i), (x0 + i, y1 + 0.1, z1 - i)]), fill=sc,
                   glow=sc != "#0a0a0a")
        if glow:
            R.poly(self.flat(faces[0][1]), outline=self.T["red_hi"], width=2, glow=True)
        R.tag = old

    def fan(self, c, axis, r, heat):
        """An RGB ring fan; blades turn with self.spin, the ring brightens with heat (0..1)."""
        R, led = self.R, self.rgb
        ring = mix(mix(led, "#000000", 0.75), mix(led, "#ffffff", 0.25), 0.45 + 0.55 * heat)
        R.poly(self.flat(circle(c, axis, r * 1.12)), outline=mix(ring, BLACK, 0.4), width=3)
        R.poly(self.flat(circle(c, axis, r)), fill=ring, glow=True)
        R.poly(self.flat(circle(c, axis, r * 0.8)), fill=mix(ring, BLACK, 0.55))
        for i in range(5):
            a = self.spin + i * 2 * math.pi / 5
            tip = circle(c, axis, r * 0.78, n=1, phase=a)[0]
            base = circle(c, axis, r * 0.3, n=1, phase=a - 0.5)[0]
            R.line(self.flat([base, tip]), fill=mix(ring, "#ffffff", 0.15), width=2)
        R.poly(self.flat(circle(c, axis, r * 0.3, n=12)), fill=BLACK, outline=ring)

    def wire(self, pts, col, watts, max_w, width=2):
        share = min(watts / max_w, 1) if max_w else 0
        line = self.flat(pts)
        self.R.line(line, fill=mix(self.T["page"], col, 0.25 + 0.3 * share), width=width + 4)
        self.R.line(line, fill=col, width=width, glow=share > 0.05)
        # Moving dots: more watts, faster flow.
        lens = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        total = sum(lens) or 1
        n = max(2, int(total / 40))
        for k in range(n):
            d = (self.t * (20 + 170 * share) + k * total / n) % total
            for i, L in enumerate(lens):
                if d <= L:
                    a, b = pts[i], pts[i + 1]
                    f = d / L if L else 0
                    sx, sy, _ = self.project(*(a[j] + (b[j] - a[j]) * f for j in range(3)))
                    self.R.rect(sx - 2, sy - 2, sx + 2, sy + 2, fill=self.T["text"])
                    break
                d -= L

    # ---- the setup ----
    def desk(self):
        T, R, d = self.T, self.R, self.desk_cfg()
        R.tag = None
        col = (d["color"] if d["material"] == "Custom colour" else MATERIALS.get(d["material"])) or T["slab3d"]
        W, D = d["width"], d["depth"]
        H = d["height"] * LEG_DRAW if d["legs"] != "None" else 0  # stylized short so the desk still fits
        slabs = [(0, DESK_BACK + D / 2, W, D)]
        ww = 220
        if d["shape"] in ("L, wing left", "Corner"):
            slabs.append((-W / 2 + ww / 2, DESK_BACK + D + WING / 2, ww, WING))
        elif d["shape"] == "L, wing right":
            slabs.append((W / 2 - ww / 2, DESK_BACK + D + WING / 2, ww, WING))
        if H:
            for cx, cy, w, dd in slabs:
                self.legs(cx, cy, w, dd, d["legs"], H, col)
        if d["shelf"]:  # behind the monitors, drawn first
            for sx in (-W / 2 + 26, W / 2 - 26):
                self.box(sx, DESK_BACK + 12, 0, 6, 6, 140, "#2c2828")
            self.box(0, DESK_BACK + 12, 140, W - 40, 22, 4, col)
        for cx, cy, w, dd in slabs:
            self.box(cx, cy, -12, w, dd, 12, col, tag=None)
        if d["shape"] == "Corner":  # fill the inside corner with a diagonal
            x0, y0 = -W / 2 + ww, DESK_BACK + D
            tri = [(x0, y0, 0), (x0 + 150, y0, 0), (x0, y0 + 150, 0)]
            R.poly(self.flat(tri), fill=self.shade(col, (0, 0, 1)))
            front = [(x0 + 150, y0, 0), (x0, y0 + 150, 0), (x0, y0 + 150, -12), (x0 + 150, y0, -12)]
            if self.facing((0.7, 0.7, 0)):
                R.poly(self.flat(front), fill=self.shade(col, (0.7, 0.7, 0)))
        if d["riser"]:
            self.box(-125, -125, 0, 410, 56, RISER_H, mix(col, "#000000", 0.25))

    def legs(self, cx, cy, w, dd, style, H, col):
        metal = "#2a2626"
        z0 = -12 - H
        if style == "Four legs":
            for sy in (-1, 1):  # back pair first
                for sx in (-1, 1):
                    self.box(cx + sx * (w / 2 - 18), cy + sy * (dd / 2 - 18), z0, 10, 10, H, metal)
        elif style == "Frame":
            self.box(cx, cy - dd / 2 + 22, -12 - 34, w - 50, 6, 22, metal)
            for sx in (-1, 1):
                self.box(cx + sx * (w / 2 - 22), cy, z0, 8, dd - 30, H, metal)
        elif style == "Drawers":
            for sy in (-1, 1):
                self.box(cx + w / 2 - 18, cy + sy * (dd / 2 - 18), z0, 10, 10, H, metal)
            x0 = cx - w / 2 + 75
            self.box(x0, cy, z0, 130, dd - 20, H, mix(col, "#000000", 0.15))
            yf = cy + (dd - 20) / 2 + 0.2
            if self.facing((0, 1, 0)):
                for k in range(1, 3):
                    z = z0 + H * k / 3
                    self.R.line(self.flat([(x0 - 58, yf, z), (x0 + 58, yf, z)]), fill=mix(col, "#000000", 0.5), width=2)
                for k in range(3):
                    z = z0 + H * (k + 0.5) / 3
                    self.R.line(self.flat([(x0 - 10, yf, z), (x0 + 10, yf, z)]), fill="#9a918e", width=2)

    def deskpad(self, hot):
        R = self.R
        R.tag = None
        P = PERIPHERALS | (self.cfg.get("peripherals") or {})
        pw, pd = PADS.get(P["pad"], PADS["Large"])
        lava = P["pad_style"] == "Lava"
        self.box(-10, 20, 0, pw, pd, 1, PAD_BLUE if lava else P["pad_color"], edge=False)
        if lava:  # lava mousepad with orange cracks, stretched to the pad's size
            fx, fy = pw / 230, pd / 80
            for path in ([(-120, -15), (-90, 5), (-95, 30), (-60, 55)], [(30, -18), (55, 10), (95, 15), (88, 55)],
                         [(-40, 58), (-10, 35), (20, 45)]):
                R.line(self.flat([(-10 + (x + 10) * fx, 20 + (y - 20) * fy, 1.2) for x, y in path]), fill=PAD_LAVA,
                       width=2, glow=True)
        kw = KEYBOARDS.get(P["keyboard"], 90)
        kx = -105 + kw / 2
        self.box(kx, 15, 1, kw, 30, 4, P["kb_color"])                    # keyboard
        if P["kb_rgb"]:
            key = self.rgb if not hot else mix(self.rgb, "#ffffff", 0.3)
            for i in range(5):                                          # backlit key rows
                y = 4 + i * 5.5
                R.line(self.flat([(-101, y, 5.2), (-109 + kw, y, 5.2)]), fill=key, width=2, glow=True)
        self.box(68, 25, 1, 13, 21, 5, P["mouse_color"])                # mouse
        if P["kb_rgb"]:
            p = self.project(68, 20, 6.2)
            R.rect(p[0] - 2, p[1] - 2, p[0] + 2, p[1] + 2, fill=self.rgb, glow=True)

    def acer(self, lit):
        self.R.tag = "monitor"
        self.box(-262, -112, 0, 50, 26, 3, BEZEL)                       # base
        self.box(-262, -116, 3, 8, 6, 34, BEZEL)                        # neck
        self.box(-262, -110, 30, 122, 5, 72, BEZEL, screen=("#8e1018" if lit else "#0a0a0a", 3))
        self.box(-262, -112, 102, 26, 9, 8, "#2a2a2c")                  # webcam

    def msi(self, lit):
        self.R.tag = "monitor"
        self.box(70, -140, 0, 10, 14, 6, WHITE_ARM)                     # arm clamp
        self.box(70, -140, 6, 6, 6, 62, WHITE_ARM)                      # pole
        self.box(18, -138, 62, 104, 6, 5, WHITE_ARM)                    # arm
        self.box(-40, -122, 50, 10, 16, 20, WHITE_ARM)                  # VESA mount
        self.box(-40, -112, 36, 140, 5, 82, BEZEL, screen=("#1c2127" if lit else "#0a0a0a", 3))

    def strip(self):
        self.R.tag = "mains"
        self.box(95, -150, 0, 46, 14, 7, "#d8d4d0")
        p = self.project(76, -143, 7.2)
        self.R.rect(p[0] - 2, p[1] - 2, p[0] + 2, p[1] + 2, fill=self.T["red_hi"], glow=True)  # its switch light

    def case(self, parts, hot, heat, max_w):
        T, R = self.T, self.R
        x0, x1, y0, y1, z0, z1 = CASE
        walls = {"back": ((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
                 "front": ((0, 1, 0), [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]),
                 "left": ((-1, 0, 0), [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]),
                 "right": ((1, 0, 0), [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)])}
        bottom = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]
        top = [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
        interior = mix(BLACK, self.rgb, 0.06 + 0.1 * heat)
        axis = {"left": "x", "right": "x", "bottom": "z"}

        # 1. Walls facing away and the floor of the case, with their fans.
        R.tag = "base"
        for name, (n, pts) in walls.items():
            if not self.facing(n):
                R.poly(self.flat(pts), fill=interior)
        R.poly(self.flat(bottom), fill=interior)
        for c, wall, r in FANS:
            if wall == "bottom" or not self.facing(walls[wall][0]):
                self.fan(c, axis[wall], r, heat)

        # 2. The build: PSU behind the tray, board, GPU, AIO pump with its screen, white RAM, cables.
        self.box(CX - 15, BACK + 12, 2, 80, 22, 34, "#1a1616", tag="psu_loss")
        self.box(CX, BACK + 26, 4, 140, 3, 116, "#141111", edge=False, tag="base")   # motherboard tray
        self.box(CX, BACK + 28, 38, 112, 1, 78, "#221c1b", edge=False, tag="base")   # board PCB
        for p, pts in CASE_WIRES:
            self.wire(pts, self.rgb if p == "cpu" else T["text"], parts.get(p, 0), max_w, width=2)
        self.box(CX - 5, BACK + 51, 42, 128, 44, 16, "#3a3535", glow="gpu" in hot, tag="gpu")  # ASUS Radeon
        self.box(CX - 5, BACK + 51, 58, 90, 30, 1, "#8f8a88", edge=False, tag="gpu")          # silver backplate
        self.box(CX - 5, BACK + 73.5, 48, 124, 1, 2, self.rgb, tag="gpu")                     # edge light
        R.tag = "base"
        for i in range(4):
            self.box(CX + 22 + i * 5, BACK + 33, 75, 2.5, 8, 32, RAM_WHITE)
        self.box(CX - 15, BACK + 36, 78, 26, 12, 26, "#0e0e10", glow="cpu" in hot, screen=(PUMP_SCREEN, 3), tag="cpu")
        self.duck(CX - 24.5, BACK + 42.2, 100.5, 0.9)  # NeoN's duck on the pump's LCD

        # 3. Fans on walls that face us, then the glass and the black frame, then the LED strips.
        R.tag = "base"
        for c, wall, r in FANS:
            if wall != "bottom" and self.facing(walls[wall][0]):
                self.fan(c, axis[wall], r, heat)
        R.tag = None
        for name, (n, pts) in walls.items():
            if self.facing(n):
                if name == "back":
                    R.poly(self.flat(pts), fill=self.shade(BLACK, n))
                else:  # clear glass: a faint tint, two diagonal reflections and the black frame
                    p0, p1, p2, p3 = pts
                    at = lambda a, b, f: tuple(a[j] + (b[j] - a[j]) * f for j in range(3))
                    R.poly(self.flat(pts), fill="#ffffff", alpha=0.035, hit=False)
                    sheen = mix(T["page"], "#ffffff", 0.4)
                    for f in (0.12, 0.2):
                        R.line(self.flat([at(p3, p2, f + 0.18), at(p0, p1, f)]), fill=sheen, alpha=0.6)
                    R.poly(self.flat(pts), outline=BLACK, width=3, hit=False)
        if self.facing((0, 0, 1)):  # mesh top
            R.poly(self.flat(top), fill=BLACK, alpha=0.6, outline=BLACK, width=3, hit=False)
        glow = mix(self.rgb, mix(self.rgb, "#ffffff", 0.3), heat)
        for a, b in (((x0, y1, 3), (x1, y1, 3)), ((x0, y0, 3), (x0, y1, 3)), ((x1, y0, 3), (x1, y1, 3)),
                     ((x0 + 6, y1, z1 - 3), (x1 - 6, y1, z1 - 3))):
            R.line(self.flat([a, b]), fill=mix(BLACK, glow, 0.45), width=6)
            R.line(self.flat([a, b]), fill=glow, width=2, glow=True)

    def duck(self, x0, y, z0, px):
        """The pixel duck on a screen facing +y: top-left at (x0, z0), each duck pixel px units."""
        if not self.facing((0, 1, 0)):
            return
        cols = {"body": "#f3ece8", "ink": "#0b0707", "eye": self.rgb}
        for layer, rows in DUCK:
            for rx, ry, rw in rows:
                xa, xb, za, zb = x0 + (rx - 1) * px, x0 + (rx - 1 + rw) * px, z0 - (ry - 1) * px, z0 - ry * px
                self.R.poly(self.flat([(xa, y, za), (xb, y, za), (xb, y, zb), (xa, y, zb)]), fill=cols[layer],
                            glow=layer == "eye", hit=False)

    def extra(self, p, i, watts):
        """A custom part: a model of its kind, standing on its spot. Parts that use no power can't be picked."""
        self.R.tag = "x:" + p["id"] if p.get("when") != "none" else None
        x, y = SPOTS[i % len(SPOTS)]
        on = watts > 0
        led = self.rgb if on else "#333333"
        top = getattr(self, "m_" + p.get("model", "box"), self.m_box)(x, y, on, led)
        return (x, y, top + 4)

    def dot(self, x, y, z, col, glow, r=1.6):
        q = self.project(x, y, z)
        self.R.rect(q[0] - r, q[1] - r, q[0] + r, q[1] + r, fill=col, glow=glow)

    # ---- models for your own parts: each draws at (x, y) on the desk and returns its height ----
    def m_box(self, x, y, on, led):
        self.box(x, y, 0, 34, 24, 20, "#2a2626")
        self.dot(x + 10, y + 12.2, 14, led, on, 2)
        return 22

    def m_speaker(self, x, y, on, led):
        self.box(x, y, 0, 22, 20, 44, BLACK)
        for z, r in ((30, 7), (13, 5)):
            self.R.poly(self.flat(circle((x, y + 10.2, z), "y", r)), fill="#2c2828", outline="#555050")
        return 46

    def m_router(self, x, y, on, led):
        self.box(x, y, 0, 44, 26, 7, "#1d1b1b")
        for dx in (-16, 16):
            self.R.line(self.flat([(x + dx, y - 12, 7), (x + dx, y - 12, 34)]), fill="#2c2828", width=3)
        for j in range(4):
            self.dot(x - 12 + j * 8, y + 13.2, 4, led, on, 1.5)
        return 34

    def m_lamp(self, x, y, on, led):
        self.box(x, y, 0, 24, 24, 3, BLACK)
        self.box(x, y, 3, 4, 4, 50, "#2c2828")
        self.box(x + 10, y, 50, 30, 14, 8, BLACK)
        if on:
            self.R.poly(self.flat([(x - 3, y - 7, 50), (x + 23, y - 7, 50), (x + 23, y + 7, 50), (x - 3, y + 7, 50)]),
                        fill="#fff1d6", glow=True)
        return 60

    def m_fan(self, x, y, on, led):
        self.box(x, y, 0, 26, 20, 4, "#2c2828")
        self.box(x, y, 4, 5, 5, 30, "#2c2828")
        self.fan((x, y, 46), "y", 16, 0.6 if on else 0)
        return 64

    def m_pc(self, x, y, on, led):
        self.box(x, y, 0, 40, 70, 90, "#151313")
        self.R.line(self.flat([(x - 20.2, y + 30, 8), (x - 20.2, y + 30, 82)]), fill=led, width=2, glow=on)
        return 92

    def m_keyboard(self, x, y, on, led):
        self.box(x, y, 0, 90, 30, 4, BLACK)
        if on:
            for k in range(5):
                self.R.line(self.flat([(x - 41, y - 11 + k * 5.5, 4.2), (x + 41, y - 11 + k * 5.5, 4.2)]), fill=led,
                            width=2, glow=True)
        return 5

    def m_mouse(self, x, y, on, led):
        self.box(x, y, 0, 13, 21, 5, BLACK)
        self.dot(x, y - 5, 5.2, led, on)
        return 6

    def m_mousepad(self, x, y, on, led):
        self.box(x, y, 0, 110, 60, 1, "#1d1b1b", edge=False)
        return 1

    def m_headset(self, x, y, on, led):
        for sx in (-13, 13):
            self.box(x + sx, y, 0, 7, 16, 18, BLACK)
        self.R.line(self.flat([(x - 13, y, 18), (x - 9, y, 30), (x, y, 34), (x + 9, y, 30), (x + 13, y, 18)]),
                    fill="#2c2828", width=4)
        self.dot(x + 16.7, y, 9, led, on)
        return 34

    def m_headset_stand(self, x, y, on, led):
        self.box(x, y, 0, 30, 24, 3, BLACK)
        if on:
            self.R.poly(self.flat([(x - 15, y - 12, 3.1), (x + 15, y - 12, 3.1), (x + 15, y + 12, 3.1),
                                   (x - 15, y + 12, 3.1)]), outline=led, width=2, glow=True)
        self.box(x, y, 3, 5, 5, 44, "#2c2828")
        self.box(x, y, 47, 24, 6, 3, BLACK)
        for sx in (-14, 14):
            self.box(x + sx, y, 22, 7, 16, 18, BLACK)
        self.R.line(self.flat([(x - 14, y, 40), (x - 8, y, 48), (x + 8, y, 48), (x + 14, y, 40)]), fill="#2c2828", width=4)
        return 52

    def m_mic(self, x, y, on, led):
        self.box(x, y, 0, 18, 18, 3, BLACK)
        self.box(x, y, 3, 3, 3, 26, "#2c2828")
        self.box(x, y, 29, 11, 11, 20, "#1d1b1b")
        for k in range(3):
            self.R.line(self.flat([(x - 4, y + 5.7, 34 + k * 4), (x + 4, y + 5.7, 34 + k * 4)]), fill="#3a3535")
        self.dot(x, y + 5.7, 31, led, on)
        return 50

    def m_webcam(self, x, y, on, led):
        for dx, dy in ((-7, 6), (7, 6), (0, -7)):
            self.R.line(self.flat([(x + dx, y + dy, 0), (x, y, 12)]), fill="#2c2828", width=2)
        self.box(x, y, 12, 22, 10, 9, "#1d1b1b")
        self.R.poly(self.flat(circle((x, y + 5.2, 16.5), "y", 3)), fill="#0b0b0d", outline="#3a3535")
        self.dot(x + 7, y + 5.2, 19, "#ff3b30" if on else "#333333", on, 1.2)
        return 21

    def m_lightbar(self, x, y, on, led):
        self.box(x, y, 0, 8, 10, 4, "#2c2828")
        self.box(x, y, 4, 4, 4, 60, "#2c2828")
        self.box(x, y + 4, 64, 60, 8, 4, BLACK)
        if on:
            self.R.line(self.flat([(x - 28, y + 8.2, 64), (x + 28, y + 8.2, 64)]), fill="#fff1d6", width=3, glow=True)
        return 68

    def m_ledstrip(self, x, y, on, led):
        self.box(x, y, 0, 140, 4, 1, "#1d1b1b", edge=False)
        self.R.line(self.flat([(x - 69, y, 1.2), (x + 69, y, 1.2)]), fill=led if on else "#333333", width=3, glow=on)
        return 2

    def m_phone(self, x, y, on, led):
        self.box(x - 24, y - 6, 0, 10, 8, 12, WHITE_ARM)                # charger brick
        self.R.line(self.flat([(x - 24, y - 2, 1), (x - 14, y, 1), (x - 2, y, 1)]), fill="#d8d4d0", width=2)
        self.box(x + 6, y, 0, 16, 32, 2, "#141214")                     # phone, face up
        if on:
            self.R.poly(self.flat([(x - 0.5, y - 14, 2.1), (x + 12.5, y - 14, 2.1), (x + 12.5, y + 14, 2.1),
                                   (x - 0.5, y + 14, 2.1)]), fill="#24304a", glow=True)
            self.dot(x + 6, y, 2.2, "#19c37d", True, 1.4)               # charging
        return 14

    def m_wireless_pad(self, x, y, on, led):
        self.R.poly(self.flat(circle((x, y, 0.1), "z", 15)), fill=mix(BLACK, "#000000", 0.4))
        self.R.poly(self.flat(circle((x, y, 2), "z", 14)), fill=BLACK, outline=led if on else "#2c2828",
                    width=2, glow=on)
        return 4

    def m_controller(self, x, y, on, led):
        self.box(x, y, 0, 36, 16, 6, BLACK)
        for sx in (-9, 9):
            self.box(x + sx, y, 6, 14, 10, 9, "#1d1b1b")
            self.dot(x + sx, y + 8.2, 3, "#19c37d" if on else "#333333", on, 1.2)
        return 16

    def m_laptop_charger(self, x, y, on, led):
        self.box(x, y, 0, 26, 13, 8, "#1d1b1b")
        self.R.line(self.flat([(x + 13, y, 3), (x + 30, y + 4, 1)]), fill="#2c2828", width=2)
        self.dot(x - 8, y + 6.7, 5, "#19c37d" if on else "#333333", on, 1.2)
        return 9

    def m_subwoofer(self, x, y, on, led):
        self.box(x, y, 0, 40, 40, 40, BLACK)
        self.R.poly(self.flat(circle((x, y + 20.2, 20), "y", 14)), fill="#2c2828", outline="#555050")
        self.R.poly(self.flat(circle((x, y + 20.3, 20), "y", 5)), fill="#1d1b1b")
        return 42

    def m_modem(self, x, y, on, led):
        self.box(x, y, 0, 12, 30, 40, "#1d1b1b")
        for k in range(4):
            self.dot(x, y + 15.2, 34 - k * 7, led, on, 1.3)
        return 42

    def m_switch(self, x, y, on, led):
        self.box(x, y, 0, 44, 20, 6, "#1d1b1b")
        for k in range(5):
            self.dot(x - 16 + k * 8, y + 10.2, 3, led, on, 1.2)
        return 8

    def m_ext_drive(self, x, y, on, led):
        self.box(x, y, 0, 16, 22, 4, "#1d1b1b")
        self.dot(x, y + 11.2, 2, led, on, 1.2)
        return 6

    def m_nas(self, x, y, on, led):
        self.box(x, y, 0, 30, 30, 34, BLACK)
        for k in range(2):
            z = 10 + k * 13
            self.R.line(self.flat([(x - 11, y + 15.2, z), (x + 7, y + 15.2, z)]), fill="#3a3535", width=3)
            self.dot(x + 11, y + 15.2, z, led, on, 1.3)
        return 36

    def m_aircon(self, x, y, on, led):
        self.box(x, y, 0, 40, 36, 70, "#e6e2dd")                        # portable unit
        for k in range(4):
            z = 46 + k * 5
            self.R.line(self.flat([(x - 14, y + 18.2, z), (x + 14, y + 18.2, z)]), fill="#b5afaa", width=2)
        self.dot(x, y + 18.2, 30, "#3d8bff" if on else "#999999", on, 2)
        return 72

    def m_printer(self, x, y, on, led):
        self.box(x, y, 0, 52, 38, 20, "#1d1b1b")
        self.box(x, y - 14, 20, 40, 8, 12, "#2c2828")                  # paper
        self.R.line(self.flat([(x - 18, y + 19.2, 12), (x + 18, y + 19.2, 12)]), fill="#3a3535", width=3)
        self.dot(x + 21, y + 19.2, 16, "#19c37d" if on else "#333333", on, 1.3)
        return 32

    def m_console(self, x, y, on, led):
        for sx, col in ((-6, WHITE_ARM), (6, WHITE_ARM)):
            self.box(x + sx, y, 0, 5, 40, 48, col)
        self.box(x, y, 0, 7, 36, 44, BLACK)
        self.R.line(self.flat([(x - 3.6, y + 18.2, 4), (x - 3.6, y + 18.2, 40)]), fill="#3d8bff" if on else "#333333",
                    width=2, glow=on)
        return 48

    def m_monitor2(self, x, y, on, led):
        self.box(x, y, 0, 30, 16, 2, BEZEL)
        self.box(x, y - 4, 2, 5, 5, 26, BEZEL)
        self.box(x, y, 22, 80, 4, 46, BEZEL, screen=("#1c2127" if on else "#0a0a0a", 3))
        return 68

    def m_ups(self, x, y, on, led):
        self.box(x, y, 0, 18, 34, 30, BLACK)
        if on:
            self.R.poly(self.flat([(x - 5, y + 17.2, 20), (x + 5, y + 17.2, 20), (x + 5, y + 17.2, 25),
                                   (x - 5, y + 17.2, 25)]), fill="#19c37d", glow=True)
        return 32

    def chip(self, part, ax, ay, title, dx, dy, watts, hot):
        T, R = self.T, self.R
        cx, cy = ax + dx * self.k, ay + dy * self.k
        text = f"{watts:.0f} W"
        border = T["red"] if part in hot else T["line"]
        wbox = max(len(title) * 7, len(text) * 9) + 18
        R.tag = part
        R.line([ax, ay, cx, cy], fill=border)
        R.rect(ax - 2, ay - 2, ax + 2, ay + 2, fill=border)
        R.poly([cx - wbox / 2, cy - 16, cx + wbox / 2 - 6, cy - 16, cx + wbox / 2, cy - 10,
                cx + wbox / 2, cy + 16, cx - wbox / 2, cy + 16], fill=T["card"], outline=border)
        R.text(cx - wbox / 2 + 8, cy - 7, title, T["text2"], "mono", 9)
        R.text(cx - wbox / 2 + 8, cy + 6, text, T["red"] if part in hot else T["text"], "display", 15)

    def routed(self, i, outlet, plug):
        """A cable from the strip along the back of the desk to a device's plug."""
        yl = outlet[1] + 8 + i * 5
        return [outlet, (outlet[0], yl, 1), (plug[0], yl, 1), plug]

    # ---- frame ----
    def ease(self, rate, dt):
        return 1.0 if self.cfg.get("reduce_motion") else 1 - math.exp(-rate * dt)

    def draw(self, parts, hot, total, screen_on=True, load=0.0, dt=None):
        """parts: live watts per part (custom parts as 'x:<id>'); hot: parts under heavy load;
        total: wall watts; load: 0..100 (max of CPU/GPU). Returns the frame time in ms."""
        now = time.perf_counter()
        dt = min(now - self.last, 0.25) if dt is None else dt
        self.last = now
        cv, T, R = self.cv, self.T, self.R
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 50 or h < 50:
            return 0.0
        self.rgb = self.cfg.get("rgb") or T["red"]
        self.t += dt
        heat = min(max(load, 0) / 100, 1)
        if self.cfg.get("fan_spin", True):
            self.spin += dt * (2 + 14 * heat)  # fans speed up with load
        a = self.ease(9, dt)
        self.yaw += (self.goal[0] - self.yaw) * a
        self.pitch += (self.goal[1] - self.pitch) * a

        # Fit the desk plus the monitors and their labels to the canvas, at any tilt.
        self.c, self.s = math.cos(self.yaw), math.sin(self.yaw)
        self.cp, self.sp = math.cos(self.pitch), math.sin(self.pitch)
        d = self.desk_cfg()
        legs = min(d["height"] * LEG_DRAW, 24) if d["legs"] != "None" else 0  # the view may crop long legs
        top = 144 if d["shelf"] else 128 + (RISER_H if d["riser"] else 0)
        up = -DESK_BACK * self.sp + top * self.cp
        down = (self.desk_front(d) + 42) * self.sp + (12 + legs) * self.cp
        self.k = min(w / max(760, d["width"] + 80), (h - 80) / (up + down))
        self.cx, self.cy = w / 2 - 10 * self.k, h / 2 + ((up - down) * self.k + 60) / 2

        # Camera: fly toward the focused part, judged from where it was drawn last frame.
        home = (w / 2, h / 2)
        if self.C is None or (w, h) != self.size:
            self.C, self.F = home, home
        goal_C, goal_F, goal_Z = home, home, 1.0
        if self.focus:
            pts = [(x, y) for obj, tag, p in self.hits if tag == self.focus and obj != "chip"
                   for x, y in zip(p[::2], p[1::2])]
            if pts:
                # back into unzoomed screen space
                xs = [self.F[0] + (x - self.C[0]) / self.Zd for x, _ in pts]
                ys = [self.F[1] + (y - self.C[1]) / self.Zd for _, y in pts]
                bw, bh = max(max(xs) - min(xs), 8), max(max(ys) - min(ys), 8)
                goal_F = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
                goal_Z = max(1.0, min(w * 0.42 / bw, h * 0.5 / bh, 3.2))
                goal_C = (w * 0.37, h * 0.5)  # the detail panel covers the right side
        a = self.ease(6, dt)
        self.C = tuple(c + (g - c) * a for c, g in zip(self.C, goal_C))
        self.F = tuple(c + (g - c) * a for c, g in zip(self.F, goal_F))
        self.Z += (goal_Z - self.Z) * a
        self.blend += ((1.0 if self.focus else 0.0) - self.blend) * a
        self.Zd = self.Z * self.W

        # Background: the page texture at this size (cached).
        ss, bloom = QUALITY.get(self.cfg.get("quality", "High"), (2, True))
        if (w, h) != self.size or not self.bg_cache or self.bg_cache[0] != (w, h, ss):
            src = self.bg_src or Image.new("RGB", (w, h), rgb(T["page"]))
            bg = src.crop((0, 0, w, h)) if src.width >= w and src.height >= h else src.resize((w, h))
            self.bg_cache = ((w, h, ss), bg.resize((w * ss, h * ss), Image.NEAREST) if ss > 1 else bg)
            self.size = (w, h)
        R.begin(self.bg_cache[1], ss, bloom)

        max_w = max(total, 1)
        pc = total - parts.get("monitor", 0) - sum(v for k, v in parts.items() if k.startswith("x:"))
        self.set_obj(None)
        self.desk()

        # Cables on the desk top, from the strip to each device, then everything back to front.
        self.set_obj("strip")
        outlet = [self.world(95 - 14 + i * 9, -150 + 7, 1) for i in range(4)]
        wall = self.world(95, -175, 1), self.world(95, -150, 1)
        self.set_obj(None)
        cables = [(wall_path, "mains", total) for wall_path in [list(wall)]]
        for i, (obj, part, watts) in enumerate((("case", "pc", pc), ("msi", "monitor", parts.get("monitor", 0)),
                                                ("acer", "monitor", parts.get("monitor", 0)))):
            self.set_obj(obj)
            plug = self.world(*PLUGS[obj])
            self.set_obj(None)
            cables.append((self.routed(i, outlet[i], plug), part, watts))
        extras = self.extras()
        tops = {}
        for i, p in enumerate(extras):
            if p.get("when") == "none":  # no cable for things that use no power
                continue
            obj = "x:" + p["id"]
            self.set_obj(obj)
            sx, sy = SPOTS[i % len(SPOTS)]
            plug = self.world(sx, sy - 12, 1)
            self.set_obj(None)
            cables.append((self.routed(3 + i, outlet[3], plug), obj, parts.get(obj, 0)))
        ink = {"mains": mix(self.rgb, "#ffffff", 0.25), "pc": self.rgb, "monitor": T["text2"]}
        R.obj = None
        for path, part, watts in cables:
            self.wire(path, ink.get(part, T["text2"]), watts, max_w)

        things = [("strip", self.strip), ("acer", lambda: self.acer(screen_on)), ("msi", lambda: self.msi(screen_on)),
                  ("case", lambda: self.case(parts, hot, heat, max_w)), ("desk", lambda: self.deskpad("cpu" in hot))]
        for i, p in enumerate(extras):
            obj = "x:" + p["id"]
            things.append((obj, lambda p=p, i=i, obj=obj: tops.__setitem__(obj, self.extra(p, i, parts.get(obj, 0)))))

        def depth(obj):
            self.set_obj(obj)
            d = self.project(*self.anchor(obj), 0)[2]
            self.set_obj(None)
            return d
        things.sort(key=lambda t: depth(t[0]))
        for obj, fn in things:
            self.set_obj(obj)
            fn()
        # Labels last, on top of everything.
        R.obj = "chip"
        solo = self.focus if self.blend > 0.3 else None
        for part, obj, (x, y, z), title, (dx, dy) in CHIPS:
            if solo and part != solo:
                continue
            self.set_obj(obj)
            ax, ay, _ = self.project(x, y, z)
            R.obj = "chip"
            watts = total if part == "mains" else parts.get(part, 0)
            self.chip(part, ax, ay, title, dx, dy, watts, hot)
        for p in extras:
            obj = "x:" + p["id"]
            if obj in tops and (not solo or solo == obj) and p.get("when") != "none":
                self.set_obj(obj)
                ax, ay, _ = self.project(*tops[obj])
                R.obj = "chip"
                self.chip(obj, ax, ay, p["name"].upper()[:18], 0, -42, parts.get(obj, 0), hot)
        self.set_obj(None)
        self.hits = R.hits

        img = R.finish(0.5 if sum(rgb(T["page"])) > 384 else 0.9)  # softer bloom on the light theme
        img = self.overlays(img)
        if self.photo is None or self.photo.width() != w or self.photo.height() != h:
            self.photo = ImageTk.PhotoImage(img)
            cv.itemconfigure(self.item, image=self.photo)
        else:
            self.photo.paste(img)
        return (time.perf_counter() - now) * 1000

    def overlays(self, img):
        """Fade everything but the focused part; tint the part under the mouse; mark the selected thing."""
        T = self.T
        if self.focus and self.blend > 0.02:
            mask = Image.new("L", img.size, 0)
            md = ImageDraw.Draw(mask)
            for obj, tag, p in self.hits:
                if tag == self.focus:
                    md.polygon(list(zip(p[::2], p[1::2])), fill=255)
            faded = Image.blend(img, Image.new("RGB", img.size, rgb(T["page"])), 0.62 * self.blend)
            img = Image.composite(img, faded, mask)
        if self.hover or (self.edit and self.sel):
            d = ImageDraw.Draw(img, "RGBA")
            for obj, tag, p in self.hits:
                if self.edit and obj == self.sel:
                    d.polygon(list(zip(p[::2], p[1::2])), outline=rgb(T["red_hi"]), width=1)
                elif not self.edit and tag == self.hover and tag != self.focus and obj != "chip":
                    d.polygon(list(zip(p[::2], p[1::2])), fill=rgba(T["red"], 0.16))
        return img
