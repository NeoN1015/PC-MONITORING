# 7. Rendering and performance

How the 3D desk and the live chart are drawn, how the frame loop is paced, and what each frame costs. The
short version: each frame is drawn by Pillow into one image and shown through one Tk `PhotoImage`, which
is about 20× cheaper than moving hundreds of canvas items. Anything that doesn't visibly change isn't
redrawn.

← Back to [README](README.md)

---

## 7.1 The frame pipeline

```mermaid
flowchart LR
    A[Scene.draw] --> B[camera ease<br/>yaw, pitch, focus, zoom]
    B --> C[Raster.begin<br/>copy cached background]
    C --> D[desk, cables]
    D --> E[objects sorted<br/>back to front]
    E --> F[labels chips]
    F --> G[Raster.finish<br/>reduce 2× → 1×<br/>blur glow, add]
    G --> H[overlays<br/>focus fade, hover, selection]
    H --> I[PhotoImage.paste]
```

| Step | What happens |
|------|--------------|
| **Camera** | `yaw` and `pitch` ease toward the goal view; when a part is focused, the focus point `F`, screen anchor `C` and zoom `Z` ease toward that part's bounding box from the previous frame. Zoom is capped at 3.2×, and the part sits at 37 % of the width so the detail panel doesn't cover it. |
| **Fit** | Scale `k` fits the desk, monitors and labels to the canvas at any tilt. |
| **Background** | The page's grain texture is cropped to the canvas size and upscaled to the supersampled size once, then cached until the size or quality changes. |
| **Drawing** | `Raster` has two `ImageDraw` handles: plain (opaque fills, no blending) and RGBA (glass, mesh, sheen). Outlines are drawn with `line()`, because `polygon(width>1)` allocates a full-size mask on every call. Glowing things (LEDs, fans, screens, hot parts) are also drawn into a **quarter-size glow layer**. |
| **Order** | Objects are sorted by the depth of their anchor (painter's algorithm). Yaw is limited to ±63° so that order stays right without a z-buffer. |
| **Hits** | Every polygon is recorded as `(object, part tag, points)`, used for click-picking, hover and the camera's focus box. |
| **Finish** | `reduce(2)` halves the 2× image (antialiasing). The glow layer is blurred (Gaussian r 2.2), scaled by strength (0.9 dark theme, 0.5 light) and added with `ImageChops.add`. |
| **Overlays** | Focus: everything but the focused part is blended 62 % toward the page colour. Hover: a 16 % red tint. Edit mode: a red outline on the selected object. |
| **Show** | One persistent `PhotoImage`, updated with `.paste()`; recreated only when the size changes. |

### Quality settings

| Setting | Supersampling | Glow |
|---------|---------------|------|
| High | 2× | yes |
| Balanced | 1× | yes |
| Power saver | 1× | no |

### Projection

```
rx = x·cos(yaw) − y·sin(yaw)
ry = x·sin(yaw) + y·cos(yaw)
fx = cx + rx·k
fy = cy + (ry·sin(pitch) − z·cos(pitch))·k
screen = C + (f − F) × (Z × wheel_zoom)
depth  = ry·cos(pitch) + z·sin(pitch)
```

`unproject` inverts this for points on the desk top (z = 0), which is how dragging an object in edit mode
follows the mouse exactly. A test checks `unproject(project(p)) == p`.

Per-object layout (edit mode) is applied first in `world()`: scale and rotate about the object's anchor,
then move by `(dx, dy)`. Face normals are rotated the same way so lighting and back-face culling stay right.

## 7.2 Motion

All animation is **time-based**, not frame-based, so it looks the same at 30 fps and 144 fps:

```
a = 1 − exp(−rate × dt)        value += (target − value) × a
```

| Motion | Rate |
|--------|------|
| Camera yaw/pitch | 9 |
| Camera focus, zoom, fade | 6 |
| Part bars, gaming split (`ease_dt`) | 8 |
| Live chart head | 5; scale 3 |
| Fan spin | `2 + 14 × load` rad/s (if *fans spin faster* is on) |

*Reduce motion* makes the camera jump straight to its goal.

## 7.3 The live chart

`LiveChart.draw` is called every frame but returns early unless something visible changed:

```
signature = (size, colour, theme card colour,
             pixel the chart has scrolled to,   ← int(now / window × plot width)
             head watts rounded to 0.1, scale top rounded,
             id(data), id(heavy spans))
```

The 15-minute window scrolls about one pixel every 1.6 s, so most frames skip the redraw. When it does
draw: a 2× image with dashed gridlines, W labels, HH:MM every 3 minutes, heavy-load bands, a red gradient
under the line (a cached gradient image masked by the area polygon), the line, and a peak square with a
dashed drop line and a pill.

## 7.4 The frame loop

`App.frame` (see the flowchart in [Architecture § 3.7](03-architecture.md#37-data-flow-one-frame-ui-thread)):

1. **Dragging?** If the main window or the widget moved in the last 0.3 s, skip this frame and check
   again in 30 ms. Window dragging stays smooth even on Unlimited.
2. `worker.poll()` delivers finished background queries.
3. If the window isn't visible or isn't on the Dashboard: check again in 200 ms (no drawing).
4. Draw: 3D scene, part bars (only rows whose value changed), gaming bar (only if it moved), live chart
   (only if changed).
5. **Pacing:**
   - frame-rate setting (`fps`, 0 = Unlimited);
   - **if the window isn't in front**, cap at 30 fps;
   - fixed rate: deadline pacing (`next_frame += 1/fps`, sleep until then) so timer rounding doesn't add
     up; Unlimited: 1 ms.

`timeBeginPeriod(1)` at start gives Windows timers 1 ms resolution; without it, frame delays round to
about 15 ms steps and 60 fps becomes ~40.

## 7.5 Measured performance

On a 330-day test history, Ryzen 7 7700, dashboard at 1480 × 960, quality High:

| Setting | Frame time (median) | Achieved | CPU (of one core) |
|---------|--------------------:|---------:|------------------:|
| 60 fps | 8.6 ms | 60 fps | 57 % |
| 30 fps | 9.0 ms | 30 fps | 33 % |
| Unlimited | 8.7 ms | ~100 fps | 97 % |

The Ryzen 7 7700 has 16 threads, so one full core is about 6 % of the whole CPU.

### Optimization history

| Change | Before → after |
|--------|----------------|
| Canvas items → one Pillow image per frame | Old canvas scene 11.3 ms + matplotlib live chart 17 ms per frame (laggy at 10 fps) |
| Outlines via `line()`, opaque shapes without RGBA blending | 3D frame 23 ms → 11 ms |
| Database queries moved to a worker thread; incremental current session | No UI stalls on refresh |
| Deadline frame pacing + `timeBeginPeriod(1)` | 60 fps setting: 36 → 60 fps achieved |
| Live chart redraws only when changed | Frame 12.5 → 8.6 ms; 60 fps CPU 78 % → 57 % |
| Pause rendering while a window is dragged | 75 → 1 frame drawn during a 1 s drag |
| 30 fps cap when the window isn't in front | A game in front no longer competes with Unlimited |

### Where a frame's time goes now (approximate)

| Work | ms |
|------|---:|
| Polygons and lines (≈ 200 polygons, 380 lines) | 2.5 |
| Glow: upscale + add | 1.7 |
| Supersample reduce | 0.6 |
| Text (≈ 26 labels) | 0.6 |
| Projection math (Python) | 1.5 |
| PhotoImage paste + Tk | 1.5 |

Ideas not done yet: cache rendered label text; render static geometry once when the camera is still; draw
the glow at a lower rate.

## 7.6 Other windows

- **Widget:** a Pillow image re-rendered every 2 s.
- **Calendar and History** use matplotlib and are drawn when opened, when you navigate, and every 60 s
  while open.

Next: [Build and release](08-build-and-release.md).
