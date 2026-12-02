"""Signal ladder card — one row per take-profit (stop · entry · TP), the copier-style layout the owner uses.

Sent right after a council-approved sniper card: to the group (FLASH_CHAT_ID / TELEGRAM_CHAT_ID) and, as a
downloadable file, to the owner's bot chat for export. Trades still UNDER REVIEW (the shadow trackers: COT
watch, gold forward desk) go to the owner's chat only, labelled — never to the group. Every ladder is logged
for the VIP terminal (/terminal/vip).
"""
import datetime as dt
import io
import time
from typing import Dict, List, Optional

from decouple import config

LOG_KEY, SENT_KEY = "ladder_log", "ladder_sent"
BG, CARD, LINE = (13, 15, 19), (24, 27, 33), (44, 48, 56)
RED, GREEN, PILL, WHITE, GREY, GOLD = (239, 68, 68), (34, 197, 94), (33, 37, 44), (244, 244, 245), (150, 156, 166), (245, 197, 66)
W, ROW_H, PAD = 1440, 520, 60


def _font(size: int, mono: bool = False, bold: bool = True):
    from PIL import ImageFont
    paths = (["/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"] if mono else []) + [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _px(symbol: str, v: float) -> str:
    from routes.cbdr import px
    return px(symbol, v)


def _pill(d, box, fill, text, font, fg=WHITE):
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=(y1 - y0) // 2, fill=fill, outline=LINE if fill == PILL else None, width=2)
    tw = d.textlength(text, font=font)
    d.text(((x0 + x1 - tw) / 2, (y0 + y1) / 2), text, font=font, fill=fg, anchor="lm")


def render(symbol: str, side: str, entry: float, stop: float, targets: List[float], brand: str = "Wildchance",
           note: Optional[str] = None) -> bytes:
    from PIL import Image, ImageDraw
    rows = [t for t in targets if t is not None][:4] or [entry]
    head = 90 if note else 0
    img = Image.new("RGB", (W, PAD + head + len(rows) * (ROW_H + 40)), BG)
    d = ImageDraw.Draw(img)
    f_side, f_sym, f_lab, f_num, f_brand, f_note = _font(64), _font(70), _font(46, bold=False), _font(56, mono=True), _font(58), _font(40, bold=False)
    sym = symbol.upper().replace("/", "")
    buy = side.upper() in ("BUY", "LONG")
    if note:
        d.text((PAD, PAD), note, font=f_note, fill=GOLD)
    y = PAD + head
    for tp in rows:
        d.rounded_rectangle((PAD, y, W - PAD, y + ROW_H), radius=56, fill=CARD, outline=LINE, width=3)
        # header: ▲/▼ SIDE SYMBOL                         (W) Wildchance
        tri = [(PAD + 70, y + 108), (PAD + 110, y + 108), (PAD + 90, y + 140)] if not buy else \
              [(PAD + 70, y + 140), (PAD + 110, y + 140), (PAD + 90, y + 108)]
        d.polygon(tri, fill=WHITE)
        d.text((PAD + 140, y + 124), "BUY" if buy else "SELL", font=f_side, fill=GREEN if buy else RED, anchor="lm")
        sx = PAD + 140 + d.textlength("SELL ", font=f_side) + 10
        d.text((sx, y + 124), sym, font=f_sym, fill=WHITE, anchor="lm")
        bw = d.textlength(brand, font=f_brand) + 60
        bx1 = W - PAD - 40
        d.rounded_rectangle((bx1 - bw, y + 80, bx1, y + 170), radius=20, fill=WHITE)
        d.text((bx1 - bw + 30, y + 125), brand, font=f_brand, fill=(0, 0, 0), anchor="lm")
        cx = bx1 - bw - 70                                        # round gold badge where the logo sits
        d.ellipse((cx - 50, y + 75, cx + 50, y + 175), fill=(40, 34, 20), outline=GOLD, width=5)
        d.text((cx, y + 125), "W", font=_font(52), fill=GOLD, anchor="mm")
        # columns: Stop Loss · Entry · Take Profit
        cols = [("Stop Loss", RED, _px(symbol, stop)), ("Entry", PILL, _px(symbol, entry)), ("Take Profit", GREEN, _px(symbol, tp))]
        cw = (W - 2 * PAD - 120) / 3
        for i, (lab, col, val) in enumerate(cols):
            x0 = PAD + 60 + i * cw
            d.text((x0 + cw / 2, y + 265), lab, font=f_lab, fill=GREY, anchor="mm")
            _pill(d, (x0 + 15, y + 330, x0 + cw - 15, y + 450), col, val, f_num)
        y += ROW_H + 40
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def caption(symbol: str, side: str, entry: float, stop: float, targets: List[float], label: str) -> str:
    sym = symbol.upper().replace("/", "")
    tps = " · ".join(f"TP{i} {_px(symbol, t)}" for i, t in enumerate(targets, 1) if t is not None)
    return f"{label}\n{'🟢 BUY' if side.upper() in ('BUY', 'LONG') else '🔴 SELL'} {sym} @ {_px(symbol, entry)} · SL {_px(symbol, stop)} · {tps}"


async def send(symbol: str, side: str, entry: float, stop: float, targets: List[float], source: str,
               council: bool, key: str, note: Optional[str] = None) -> Dict:
    """council=True → the group + the owner's export copy; council=False (under review) → owner only."""
    import httpx
    from services import data_store
    from services.owner_notify import BOT_TOKEN, OWNER_CHAT_ID
    sent, _ = await data_store.get(SENT_KEY)
    sent = dict(sent or {})
    if key in sent:
        return {"sent": False, "reason": "ladder already sent"}
    sent[key] = time.time()                                  # claim BEFORE sending (never twice)
    cutoff = time.time() - 120 * 86400
    await data_store.put(SENT_KEY, {k: v for k, v in sent.items() if v >= cutoff})
    label = (f"🪜 Signal ladder · {source}" if council
             else f"🧪 Under review (shadow, not traded) · {source}")
    png = render(symbol, side, entry, stop, targets, note=None if council else "UNDER REVIEW — shadow, not traded")
    cap = caption(symbol, side, entry, stop, targets, label)
    out = {"group": None, "owner": None}
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            if council:
                from services.telegram_service import BOT_TOKEN as TB, CHAT_ID
                chat = config("FLASH_CHAT_ID", default=None) or CHAT_ID
                if TB and chat:
                    r = await c.post(f"https://api.telegram.org/bot{TB}/sendPhoto", data={"chat_id": chat, "caption": cap},
                                     files={"photo": ("ladder.png", png, "image/png")})
                    out["group"] = r.status_code == 200
            if BOT_TOKEN and OWNER_CHAT_ID:
                stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M")
                name = f"ladder-{symbol.replace('/', '')}-{side.lower()}-{stamp}.png"
                r = await c.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendDocument",
                                 data={"chat_id": OWNER_CHAT_ID, "caption": cap},
                                 files={"document": (name, png, "image/png")})
                out["owner"] = r.status_code == 200
    except Exception as e:
        out["error"] = type(e).__name__
    log, _ = await data_store.get(LOG_KEY)
    log = list(log or [])
    log.append({"t": time.time(), "symbol": symbol, "side": side.upper(), "entry": entry, "stop": stop,
                "targets": [t for t in targets if t is not None], "source": source, "council": council, "key": key})
    await data_store.put(LOG_KEY, log[-200:])
    return {"sent": bool(out.get("group") or out.get("owner")), **out}


async def follow(symbol: str, side: str, entry: float, stop: float, targets: List[Optional[float]], engine: str,
                 council_go: bool = True) -> Dict:
    """The ladder that follows ANY council-approved card an engine posts to the group (sniper, asia-london,
    z-setup, auto-cbdr …): group + the owner's export copy, once per engine + market + side + entry."""
    tps = [t for t in targets or [] if t is not None]
    if not tps:
        return {"sent": False, "reason": "no targets"}
    label = f"{engine} · council GO" if council_go else f"{engine} · owner override (council did not pass)"
    return await safe_send(symbol, side, entry, stop, tps, label, council=True,
                           key=f"{engine}:{symbol}:{side}:{entry}")


async def safe_send(*a, **k) -> Dict:
    """Never let a ladder failure break the caller (sniper, trackers)."""
    try:
        return await send(*a, **k)
    except Exception as e:
        try:
            from services import errors
            errors.swallow("signal_ladder.send", e)
        except Exception:
            pass
        return {"sent": False, "reason": type(e).__name__}
