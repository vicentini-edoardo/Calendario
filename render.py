#!/usr/bin/env python3
"""Render a 600x800 greyscale weather + calendar screen for a Kindle 4."""
import json, sys, time, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
import requests, icalendar, recurring_ical_events
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
import os
# Config comes from the KINDLE_CONFIG env var (GitHub secret) or a local config.json
CFG = json.loads(os.environ["KINDLE_CONFIG"]) if os.environ.get("KINDLE_CONFIG") else json.loads((HERE / "config.json").read_text())
TZ = ZoneInfo(CFG["timezone"])
TOP = 0   # no blank strip: in screensaver mode the Kindle status bar is not drawn
W, H = 600, 800 - TOP
FONT_CANDIDATES = [
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
]
def font(size, bold=False):
    for reg, bld in FONT_CANDIDATES:
        p = bld if bold else reg
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    raise RuntimeError("No usable font found")

GIORNI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
GIORNI_LUNGHI = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"]
MESI = ["", "Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno", "Luglio",
        "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"]

def wmo(code):
    """(descrizione, icona) from WMO weather code."""
    if code == 0: return "Sereno", "sun"
    if code in (1, 2): return "Poco nuvoloso", "partly"
    if code == 3: return "Nuvoloso", "cloud"
    if code in (45, 48): return "Nebbia", "fog"
    if code in (51, 53, 55, 56, 57): return "Pioviggine", "rain"
    if code in (61, 63, 65, 66, 67, 80, 81, 82): return "Pioggia", "rain"
    if code in (71, 73, 75, 77, 85, 86): return "Neve", "snow"
    if code in (95, 96, 99): return "Temporale", "storm"
    return "Variabile", "cloud"

def icon(d, kind, cx, cy, s):
    """Simple black line icons, s = half size."""
    def cloud(ox=0, oy=0, k=1.0):
        r = s * 0.45 * k
        d.ellipse([cx+ox-s*0.9*k, cy+oy-r*0.4, cx+ox-s*0.1*k, cy+oy+r*1.2], fill=0)
        d.ellipse([cx+ox-s*0.5*k, cy+oy-r*1.2, cx+ox+s*0.5*k, cy+oy+r*0.6+r*0.4], fill=0)
        d.ellipse([cx+ox+s*0.0*k, cy+oy-r*0.5, cx+ox+s*0.9*k, cy+oy+r*1.2], fill=0)
        d.rectangle([cx+ox-s*0.6*k, cy+oy+r*0.3, cx+ox+s*0.6*k, cy+oy+r*1.2], fill=0)
    def sun(ox=0, oy=0, k=1.0):
        r = s*0.45*k
        d.ellipse([cx+ox-r, cy+oy-r, cx+ox+r, cy+oy+r], outline=0, width=max(2, int(s/9)))
        import math
        for a in range(0, 360, 45):
            x1 = cx+ox+math.cos(math.radians(a))*r*1.4; y1 = cy+oy+math.sin(math.radians(a))*r*1.4
            x2 = cx+ox+math.cos(math.radians(a))*r*1.9; y2 = cy+oy+math.sin(math.radians(a))*r*1.9
            d.line([x1, y1, x2, y2], fill=0, width=max(2, int(s/10)))
    if kind == "sun": sun()
    elif kind == "partly": sun(-s*0.35, -s*0.3, 0.8); cloud(s*0.1, s*0.15, 0.85)
    elif kind == "cloud": cloud(0, -s*0.1)
    elif kind == "fog":
        for i in range(4): d.line([cx-s*0.8, cy-s*0.5+i*s*0.35, cx+s*0.8, cy-s*0.5+i*s*0.35], fill=0, width=max(2, int(s/9)))
    elif kind in ("rain", "storm", "snow"):
        cloud(0, -s*0.4)
        for i in range(3):
            x = cx - s*0.5 + i*s*0.5
            if kind == "snow":
                d.text((x-4, cy+s*0.35), "*", font=font(int(s*0.7), True), fill=0)
            else:
                d.line([x+s*0.15, cy+s*0.35, x-s*0.05, cy+s*0.8], fill=0, width=max(2, int(s/9)))
        if kind == "storm":
            d.polygon([(cx+s*0.1, cy+s*0.2), (cx-s*0.2, cy+s*0.75), (cx, cy+s*0.65), (cx-s*0.1, cy+s*1.05), (cx+s*0.3, cy+s*0.5), (cx+s*0.1, cy+s*0.55)], fill=0)

def fetch_weather():
    r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=30, params={
        "latitude": CFG["lat"], "longitude": CFG["lon"], "timezone": CFG["timezone"],
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum",
        "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code",
        "forecast_days": 9})   # the last pre-rendered slot is 7 days ahead and also needs its "tomorrow"
    r.raise_for_status()
    return r.json()

def get_weather(tries=4, pause=30):
    """Open-Meteo often times out from GitHub's runners (about 1 run in 7), so try a few times."""
    for i in range(tries):
        try:
            return fetch_weather()
        except requests.RequestException:
            if i == tries - 1: raise
            time.sleep(pause)

def get_events(start, end):
    out = []
    for cal_cfg in CFG["calendars"]:
        r = requests.get(cal_cfg["url"], timeout=30)
        r.raise_for_status()
        cal = icalendar.Calendar.from_ical(r.content)
        for ev in recurring_ical_events.of(cal).between(start, end):
            s = ev["DTSTART"].dt; e = ev.get("DTEND")
            e = e.dt if e else s
            allday = not isinstance(s, dt.datetime)
            if not allday:
                s = s.astimezone(TZ)
                e = e.astimezone(TZ)
            out.append({"start": s, "end": e, "allday": allday, "prio": cal_cfg.get("priority", False),
                        "title": str(ev.get("SUMMARY", "(senza titolo)"))})
    out.sort(key=lambda x: (dt.datetime.combine(x["start"], dt.time(), TZ) if x["allday"] else x["start"]))
    return out

def wrap(d, text, f, maxw, maxlines):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= maxw: cur = t
        else: lines.append(cur); cur = w
    if cur: lines.append(cur)
    if len(lines) > maxlines:
        lines = lines[:maxlines]; lines[-1] = fit(d, lines[-1] + "…", f, maxw)
    return lines

BANDS = [("Notte", 0, 6, 3), ("Mattina", 6, 12, 9), ("Pomeriggio", 12, 18, 15), ("Sera", 18, 24, 21)]
def band_stats(wx, day):
    h = wx["hourly"]; res = []
    for name, a, b, mid in BANDS:
        idx = [i for i, t in enumerate(h["time"]) if t.startswith(day.isoformat()) and a <= int(t[11:13]) < b]
        temps = [h["temperature_2m"][i] for i in idx]
        res.append({"name": name, "a": a, "b": b,
                    "tmin": min(temps), "tmax": max(temps),
                    "pp": max(h["precipitation_probability"][i] or 0 for i in idx),
                    "mm": sum(h["precipitation"][i] or 0 for i in idx),
                    "code": max((h["weather_code"][i] for i in idx), key=lambda c: (c >= 51, c))})
    return res

def event_days(ev):
    s = ev["start"] if ev["allday"] else ev["start"].date()
    e = ev["end"] if ev["allday"] else ev["end"].date()
    if ev["allday"] or e > s: e = e - dt.timedelta(days=1) if (ev["allday"] or ev["end"].time() == dt.time(0)) else e
    d = s
    while d <= max(s, e):
        yield d; d += dt.timedelta(days=1)

def fit(d, text, f, maxw):
    if d.textlength(text, font=f) <= maxw: return text
    while text and d.textlength(text + "…", font=f) > maxw: text = text[:-1]
    return text + "…"

SLOTS_AHEAD = 28   # pre-render 7 days of 6h slots: if GitHub stops updating, the Kindle keeps using the last good data

def slot_starts(now):
    """Start of the current 6h slot and of the next SLOTS_AHEAD ones (local wall time)."""
    first = now.replace(hour=now.hour // 6 * 6, minute=0, second=0, microsecond=0)
    return [first + dt.timedelta(hours=6 * i) for i in range(SLOTS_AHEAD + 1)]

def slot_id(when):
    return f"{when:%Y%m%d}-{when.hour // 6}"

def get_data(slots):
    """Weather and events, or exit: a failed run publishes nothing, so the last good images stay online."""
    start = slots[0].date() - dt.timedelta(days=7)   # the grid starts on Monday of the current week
    horizon = slots[-1].date() + dt.timedelta(days=60)
    try:
        wx = get_weather()
        events = get_events(dt.datetime.combine(start, dt.time(), TZ), dt.datetime.combine(horizon, dt.time(), TZ))
    except Exception as ex:
        # only the error type: the message can contain the private calendar URL and Actions logs are public
        sys.exit(f"fetch failed ({type(ex).__name__}), nothing published")
    return wx, events

STALE_AFTER = dt.timedelta(hours=24)
MESI_BREVI = ["", "gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]

def num(x):
    return f"{x:.1f}".replace(".", ",")

def trange(lo, hi):
    lo, hi = round(lo), round(hi)
    return f"{lo}°" if lo == hi else f"{lo}°/{hi}°"

def upcoming(events, today):
    """(label, title) of the regular events still to come: one row per event, however many days it lasts."""
    rows = []
    for ev in events:
        days = list(event_days(ev)); a, b = days[0], days[-1]
        if b < today: continue
        if a < b and a <= today: label = "Fino a oggi" if b == today else f"Fino al {b.day}/{b.month}"
        elif a < b: label = f"{a.day}/{a.month}–{b.day}/{b.month}"
        elif a == today: label = "Oggi"
        elif a == today + dt.timedelta(days=1): label = "Domani"
        else: label = f"{GIORNI[a.weekday()].capitalize()} {a.day}/{a.month}"
        t = "" if ev["allday"] else ev["start"].strftime("%H:%M") + "  "
        # by day; within a day timed events first, then all-day ones, then those already under way
        rows.append(((max(a, today), a < today, ev["allday"], t), label, t + ev["title"]))
    return [r[1:] for r in sorted(rows, key=lambda r: r[0])]

def draw_screen(when, now, wx, events):
    """Screen for the slot starting at `when`, generated at `now`."""
    today = when.date()
    img = Image.new("L", (W, H), 255); d = ImageDraw.Draw(img)
    # Header
    d.text((24, 14), f"{GIORNI_LUNGHI[today.weekday()]} {today.day} {MESI[today.month]}", font=font(34, True), fill=0)
    d.text((W-24, 24), f"agg. {now.day}/{now.month} {now:%H:%M}", font=font(22), fill=90, anchor="ra")
    d.line([24, 62, W-24, 62], fill=0, width=3)

    y = 70
    # this image was rendered long before its slot: it is only on screen because nothing newer got through
    if when - now > STALE_AFTER:
        d.rectangle([0, 61, W, 97], fill=0)
        d.text((W/2, 80), f"DATI FERMI AL {now.day}/{now.month} · CONTROLLA IL WIFI", font=font(21, True), fill=255, anchor="mm")
        y = 106

    # Lunch (priority calendar); at the weekend, Monday's
    lunch_day = today
    while lunch_day.weekday() >= 5: lunch_day += dt.timedelta(days=1)
    lunch = [e for e in events if e["prio"] and lunch_day in set(event_days(e))]
    lab = "PRANZO OGGI" if lunch_day == today else f"PRANZO {GIORNI[lunch_day.weekday()].upper()} {lunch_day.day}/{lunch_day.month}"
    tw = int(d.textlength(lab, font=font(17, True))) + 24
    if lunch:
        BH = 124
        d.rounded_rectangle([24, y, W-24, y+BH], radius=10, outline=0, width=4)
        d.rounded_rectangle([24, y, 24+tw, y+28], radius=10, fill=0)
        d.rectangle([24, y+14, 24+tw, y+28], fill=0)
        d.text((36, y+4), lab, font=font(17, True), fill=255)
        txt = lunch[0]["title"].replace("Comedor:", "").strip()
        parts = [p.strip() for p in txt.split(" / ")]
        dishes = [("1° " if k == 0 else "2° ") + p for k, p in enumerate(parts[:2])]
        size, step, ly = 19, 24, y + 36
        if sum(len(wrap(d, p, font(size, True), W-72, 2)) for p in dishes) > 3: size, step, ly = 17, 21, y + 32
        for p in dishes:
            for ln in wrap(d, p, font(size, True), W-72, 2):
                d.text((38, ly), ln, font=font(size, True), fill=0); ly += step
            ly += 4
        y += BH + 10
    else:
        d.rounded_rectangle([24, y, 24+tw, y+28], radius=8, fill=0)
        d.text((36, y+4), lab, font=font(17, True), fill=255)
        d.text((24+tw+12, y+3), "Nessun menù", font=font(20), fill=70)
        y += 42

    # Weather: today
    # forecast for the middle of the slot: the image is shown for 6 hours and may be generated well before
    hly = wx["hourly"]; dly = wx["daily"]
    h = hly["time"].index(f"{today.isoformat()}T{BANDS[when.hour // 6][3]:02d}:00")
    di = dly["time"].index(today.isoformat())
    desc, ic = wmo(hly["weather_code"][h])
    icon(d, ic, 70, y+36, 39)
    d.text((135, y-10), f"{round(hly['temperature_2m'][h])}°", font=font(76, True), fill=0)
    band = BANDS[when.hour // 6]
    d.text((26, y+80), f"Previsto {band[0].lower()}, ore {band[3]}", font=font(18, True), fill=0)
    d.text((290, y), f"{CFG['city']} · {desc}", font=font(22, True), fill=0)
    d.text((290, y+30), f"Min {round(dly['temperature_2m_min'][di])}°   Max {round(dly['temperature_2m_max'][di])}°", font=font(30, True), fill=0)
    mm = dly["precipitation_sum"][di]
    d.text((290, y+78), f"Pioggia oggi {dly['precipitation_probability_max'][di]}%" + (f" · {num(mm)} mm" if mm >= 0.1 else ""), font=font(20), fill=0)
    y += 110
    bands = band_stats(wx, today)
    cols = [dict(bd, label=bd["name"], sub=f"{bd['a']}–{bd['b']}") for bd in bands]
    tom = dt.date.fromisoformat(dly["time"][di+1])
    cols.append({"label": "Domani", "sub": GIORNI[tom.weekday()] + f" {tom.day}/{tom.month}", "a": -1, "b": -1, "tom": True,
                    "tmin": dly["temperature_2m_min"][di+1], "tmax": dly["temperature_2m_max"][di+1],
                    "pp": dly["precipitation_probability_max"][di+1], "mm": dly["precipitation_sum"][di+1],
                    "code": dly["weather_code"][di+1]})
    n = len(cols); cw = (W-40)/n
    d.line([24, y, W-24, y], fill=170, width=1)
    for i, bd in enumerate(cols):
        x0 = 20 + cw*i; cx = x0 + cw/2
        if i: d.line([x0, y+6, x0, y+164], fill=200, width=1)
        now_in = bd["a"] <= when.hour < bd["b"]
        if now_in or bd.get("tom"):
            d.rounded_rectangle([x0+3, y+5, x0+cw-3, y+31], radius=6, fill=0 if now_in else 255, outline=0, width=2)
        d.text((cx, y+8), bd["label"], font=font(18, True), fill=255 if now_in else 0, anchor="ma")
        d.text((cx, y+34), bd["sub"], font=font(16), fill=50, anchor="ma")
        icon(d, wmo(bd["code"])[1], cx, y+78, 22)
        d.text((cx, y+101), trange(bd["tmin"], bd["tmax"]), font=font(23, True), fill=0, anchor="ma")
        d.text((cx, y+127), f"{bd['pp']}%", font=font(19), fill=0, anchor="ma")
        if bd["mm"] >= 0.1: d.text((cx, y+148), f"{num(bd['mm'])} mm", font=font(16), fill=0, anchor="ma")
    y += 170
    d.line([24, y, W-24, y], fill=0, width=3)

    # Five weeks from the current one (regular calendar only)
    normal = [e for e in events if not e["prio"]]
    single, multi = set(), set()
    for ev in normal:
        days = list(event_days(ev)); (multi if len(days) > 1 else single).update(days)
    gy = y + 7
    cw = (W-48)/7
    for i, g in enumerate(GIORNI):
        d.text((24+cw*i+cw/2, gy), g.upper(), font=font(16, True), fill=70, anchor="ma")
    gy += 21
    rh = 30
    monday = today - dt.timedelta(days=today.weekday())
    for k in range(35):
        day = monday + dt.timedelta(days=k); col = k % 7
        x0 = 24 + cw*col; cx = x0 + cw/2
        label = f"{day.day} {MESI_BREVI[day.month]}" if day.day == 1 else str(day.day)
        f = font(20, day == today or day.day == 1)
        if day == today:
            hw = max(18, d.textlength(label, font=f)/2 + 7)
            d.rounded_rectangle([cx-hw, gy-2, cx+hw, gy+21], radius=7, fill=0)
        d.text((cx, gy), label, font=f, fill=255 if day == today else 150 if day < today else 0, anchor="ma")
        # events under the number: a line through the days of a long one, a dot for the others
        my = gy + 25
        if day in multi:
            one = dt.timedelta(days=1)
            d.rectangle([x0 if day - one in multi else cx-12, my-1, x0+cw if day + one in multi else cx+12, my+1], fill=150 if day < today else 0)
        if day in single: d.ellipse([cx-4, my-4, cx+4, my+4], fill=150 if day < today else 0)
        if col == 6: gy += rh
    d.line([24, gy+3, W-24, gy+3], fill=0, width=3)

    # Upcoming events (regular calendar)
    ey = gy + 10
    rows = upcoming(normal, today)
    for label, title in rows:
        if ey > H - 44: break   # the last 20 px are for the Kindle's low battery notice
        d.text((24, ey+1), label, font=font(18, True), fill=0)
        d.text((150, ey), fit(d, title, font(20), W-24-150), font=font(20), fill=0)
        ey += 27
    if not rows:
        d.text((24, ey), "Nessun evento in programma", font=font(20), fill=70)
    # Quantize to 16 greys, save
    full = Image.new("L", (W, H + TOP), 255)
    full.paste(img, (0, TOP))
    return full.point(lambda p: (p // 16) * 17)

def render(out_path):
    now = dt.datetime.now(TZ)
    slots = slot_starts(now)
    data = get_data(slots)
    # one file per slot, <image>.<slot id>: the Kindle downloads the one for the slot it is in
    for i, when in enumerate(slots):
        img = draw_screen(when, now, *data)
        img.save(f"{out_path}.{slot_id(when)}", "PNG", optimize=True)
        if i == 0:
            img.save(out_path, "PNG", optimize=True)
    # marker with the slot of <image> itself (used by older kdash.sh versions)
    open(str(out_path) + ".slot", "w").write(slot_id(slots[0]))
    print("saved", len(slots), "slots from", slot_id(slots[0]), "| events:", len(data[1]))

if __name__ == "__main__":
    render(sys.argv[1] if len(sys.argv) > 1 else str(HERE / "screen.png"))
