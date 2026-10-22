"""文本归一化、分词、相似度与展示辅助函数。"""
from __future__ import annotations

import hashlib
import math
import os
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

try:  # 统一使用业务所在时区，避免服务端与浏览器相差 8 小时
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo(os.environ.get("PRICELENS_TZ", "Asia/Shanghai"))
except Exception:  # 缺少 tzdata 时退回固定东八区
    LOCAL_TZ = timezone(timedelta(hours=8))


def now_local() -> datetime:
    return datetime.now(LOCAL_TZ)


def today_local() -> date:
    return now_local().date()


# 平台营销词会干扰“同款”判断，归一化时剔除
NOISE_WORDS = (
    "官方旗舰店", "官方", "旗舰店", "旗舰", "自营", "百亿补贴", "补贴",
    "包邮", "正品", "新款", "2026新款", "2025新款", "现货", "秒杀",
    "限时", "特价", "热卖", "爆款", "国行", "标配", "套装", "赠品",
    "买一送一", "券后", "到手价", "预售", "新品", "热销", "直营",
)

PLATFORMS: dict[str, dict[str, str]] = {
    "jd": {"name": "京东", "color": "#E5484D", "short": "JD"},
    "taobao": {"name": "淘宝", "color": "#F2A93B", "short": "TB"},
    "pdd": {"name": "拼多多", "color": "#8B5CF6", "short": "PDD"},
}

_CJK = r"\u4e00-\u9fff"
_PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)


def normalize_text(text: str) -> str:
    """NFKC + 小写 + 去营销词 + 去标点，得到用于去重/聚类的骨架文本。"""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text).lower()
    for word in NOISE_WORDS:
        text = text.replace(word.lower(), " ")
    text = _PUNCT_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


DISPLAY_NOISE = (
    "【自营】", "[自营]", "百亿补贴", "官方标配", "2026新款", "2025新款",
    "正品包邮", "现货速发", "官方旗舰", "限时秒杀",
)


def clean_title(title: str) -> str:
    """清除平台营销前后缀，仅用于页面展示，不改变原始抓取结果。"""
    text = unicodedata.normalize("NFKC", title or "")
    for word in DISPLAY_NOISE:
        text = text.replace(word, " ")
    return re.sub(r"\s+", " ", text).strip() or (title or "").strip()


def tokens(text: str) -> set[str]:
    """英文/数字按词切分，中文按二元组切分；兼顾“同款不同标题”的召回。"""
    norm = normalize_text(text)
    result: set[str] = set()
    for word in re.findall(r"[a-z0-9][a-z0-9.+]*", norm):
        if len(word) >= 2 or word.isdigit():
            result.add(word)
    cjk_chars = re.findall(f"[{_CJK}]", norm)
    result.update("".join(cjk_chars[i:i + 2]) for i in range(len(cjk_chars) - 1))
    # 品牌/型号整体也作为特征，避免被二元组噪声稀释
    result.update(re.findall(r"[a-z]{2,}\d*", norm))
    return result


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


def parse_price(value: object) -> float | None:
    """兼容 1299、'￥1,299.00'、'1299-1599'、'1299元' 等写法。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        price = float(value)
    else:
        text = unicodedata.normalize("NFKC", str(value)).replace(",", "")
        match = re.search(r"\d+(?:\.\d+)?", text)
        if not match:
            return None
        price = float(match.group())
    if not math.isfinite(price) or price <= 0 or price > 200_000:
        return None
    return round(price, 2)


def stable_seed(*parts: object) -> int:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return int(hashlib.sha1(raw).hexdigest()[:12], 16)


def display_width(text: str) -> int:
    width = 0
    for char in text:
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def pad(text: str, width: int, align: str = "left") -> str:
    gap = max(0, width - display_width(text))
    return (" " * gap + text) if align == "right" else (text + " " * gap)


def truncate(text: str, width: int) -> str:
    if display_width(text) <= width:
        return text
    out = ""
    used = 0
    for char in text:
        w = 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if used + w > width - 1:
            break
        out += char
        used += w
    return out + "…"


def money(value: float | None) -> str:
    if value is None:
        return "-"
    if value >= 10_000:
        return f"¥{value:,.0f}"
    if value == int(value):
        return f"¥{int(value):,}"
    return f"¥{value:,.2f}"


def human_count(value: int) -> str:
    if value >= 100_000_000:
        return f"{value / 100_000_000:.1f}亿"
    if value >= 10_000:
        return f"{value / 10_000:.1f}万"
    if value >= 1_000:
        return f"{value / 1_000:.1f}千"
    return str(value)


def pct(value: float) -> str:
    return f"{value:.1f}%"


def percentile_rank(values: list[float], value: float) -> float:
    """返回 value 在 values 中的百分位（0-1，越大表示值越大）。"""
    if not values:
        return 0.0
    below = sum(1 for v in values if v < value)
    equal = sum(1 for v in values if v == value)
    return (below + 0.5 * equal) / len(values)


def median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def iso_now() -> str:
    return now_local().strftime("%Y-%m-%d %H:%M:%S")


def day_labels(days: int = 30, end: date | None = None) -> list[str]:
    end = end or today_local()
    return [(end - timedelta(days=days - 1 - i)).isoformat() for i in range(days)]
