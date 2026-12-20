"""Pure power math. No Windows or UI calls, so it is easy to test."""

PARTS = ("cpu", "gpu", "base", "monitor", "psu_loss")


def component_watts(idle_w, max_w, load_pct):
    load = min(max(load_pct, 0), 100)
    return idle_w + load / 100 * (max_w - idle_w)


WHEN = {"pc": "While the PC is on", "screen": "While the screen is on", "heavy": "Under heavy load",
        "none": "Uses no power"}


def extra_watts(cfg, cpu_pct, gpu_pct, screen_on):
    """Your own parts (speakers, lamp, router...): {'x:<id>': watts}, by when each one draws power."""
    heavy = max(cpu_pct, gpu_pct) >= cfg.get("heavy_threshold", 50)
    out = {}
    for p in cfg.get("extra_parts", []):
        if p.get("hidden") or p.get("when") == "none":  # a mouse pad, a wired keyboard: shown, never counted
            continue
        on = {"pc": True, "screen": screen_on, "heavy": heavy}.get(p.get("when", "pc"), True)
        out["x:" + p["id"]] = float(p["watts"]) if on else 0.0
    return out


def breakdown(cfg, cpu_pct, gpu_pct, screen_on):
    """Wall watts split by part (built-in parts, then your own as 'x:<id>'). Sums to the outlet's total."""
    cpu = component_watts(cfg["cpu_idle_w"], cfg["cpu_max_w"], cpu_pct)
    gpu = component_watts(cfg["gpu_idle_w"], cfg["gpu_max_w"], gpu_pct)
    extra = extra_watts(cfg, cpu_pct, gpu_pct, screen_on)
    # Parts powered from inside the PC (case fans, RGB strips) also pass through the PSU.
    inside = sum(extra["x:" + p["id"]] for p in cfg.get("extra_parts", []) if p.get("psu") and "x:" + p["id"] in extra)
    dc = cpu + gpu + cfg["other_w"] + inside
    return {
        "cpu": cpu,
        "gpu": gpu,
        "base": cfg["other_w"],
        # The monitor has its own power brick, so it skips the PC's PSU.
        "monitor": cfg["monitor_w"] if screen_on else 0,
        "psu_loss": dc / cfg["psu_efficiency"] - dc,
    } | extra


def total_watts(cfg, cpu_pct, gpu_pct, screen_on):
    return sum(breakdown(cfg, cpu_pct, gpu_pct, screen_on).values())


def kwh(watts, seconds):
    return watts * seconds / 3_600_000


def cost(kwh_used, rate_per_kwh):
    return kwh_used * rate_per_kwh


def shift_month(dt, n, day):
    """dt moved n months, on `day` (clamped to the month's length, so day 31 lands on Feb 28)."""
    import calendar
    y, m = divmod(dt.month - 1 + n, 12)
    y += dt.year
    return dt.replace(year=y, month=m + 1, day=min(day, calendar.monthrange(y, m + 1)[1]))


def cycle_bounds(day, hhmm, now):
    """The billing cycle holding `now`: it starts every month on `day` at `hhmm` (e.g. "08:00")."""
    h, mi = (int(x) for x in hhmm.split(":"))
    start = shift_month(now.replace(hour=h, minute=mi, second=0, microsecond=0), 0, day)
    if start > now:
        start = shift_month(start, -1, day)
    return start, shift_month(start, 1, day)
