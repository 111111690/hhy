"""Demo 数据源：生成结构稳定、可复现的多平台报价与 30 日价格序列。

设计目的
--------
1. 让 CLI / 网页在无网络、无登录态的环境下可直接运行并展示完整链路；
2. 刻意注入重复铺货、无效价格、同款跨平台差价的“脏数据”，用于验证清洗与聚类；
3. 同一关键词、同一平台的结果是确定性的，便于截图、回归测试和复现问题。

切换到真实平台时，只需实现相同的 ``collect()`` 契约，返回 Offer 列表即可。
"""
from __future__ import annotations

import copy
import random
from datetime import timedelta
from urllib.parse import quote_plus

from .. import catalog
from ..models import Offer
from ..util import PLATFORMS, stable_seed, today_local

PLATFORM_FACTOR = {"jd": 1.045, "taobao": 1.0, "pdd": 0.915}
# 某些品牌在各平台的补贴力度不同，避免“永远拼多多最低”的失真结果
BRAND_TILT = {
    "Apple": {"jd": 0.918, "taobao": 1.0, "pdd": 1.10},
    "华为": {"jd": 0.975, "taobao": 1.0, "pdd": 0.955},
    "索尼": {"jd": 1.02, "taobao": 0.995, "pdd": 0.93},
    "飞利浦": {"jd": 1.03, "taobao": 1.0, "pdd": 0.94},
    "膳魔师": {"jd": 0.985, "taobao": 1.0, "pdd": 0.95},
}
PLATFORM_NOISE = {
    "jd": ("【自营】", "官方标配"),
    "taobao": ("", "2026新款 正品包邮"),
    "pdd": ("百亿补贴 ", "现货速发"),
}
SHOP_POOL = {
    "jd": ("京东自营旗舰店", "{brand}京东官方旗舰店", "智选数码专营店"),
    "taobao": ("{brand}官方旗舰店", "天猫数码专营店", "优品生活馆"),
    "pdd": ("{brand}品牌旗舰店", "百亿补贴官方店", "多多优选"),
}
SEARCH_URL = {
    "jd": "https://search.jd.com/Search?keyword={q}",
    "taobao": "https://s.taobao.com/search?q={q}",
    "pdd": "https://mobile.yangkeduo.com/search_result.html?search_key={q}",
}


def _build_history(current: float, seed: int, days: int = 30) -> list[dict]:
    """以当前价为锚点回推 30 天，夹在 ±12% 区间内，并制造 1-2 次促销低谷。"""
    rng = random.Random(seed)
    prices = [0.0] * days
    prices[-1] = round(current, 2)
    for i in range(days - 2, -1, -1):
        drift = rng.uniform(-0.018, 0.020)
        nxt = prices[i + 1] * (1 + drift)
        nxt = min(max(nxt, current * 0.88), current * 1.12)
        prices[i] = round(nxt, 2)
    if rng.random() < 0.55:
        low_index = rng.randint(days - 12, days - 3)
        prices[low_index] = round(current * rng.uniform(0.93, 0.985), 2)
    today = today_local()
    return [
        {"date": (today - timedelta(days=days - 1 - i)).isoformat(), "price": p}
        for i, p in enumerate(prices)
    ]


def _make_offer(
    keyword: str,
    platform: str,
    item: catalog.Item,
    category: catalog.Category,
    index: int,
) -> Offer:
    seed = stable_seed(keyword, platform, item.brand, item.model)
    rng = random.Random(seed)
    base = item.price * PLATFORM_FACTOR[platform] * BRAND_TILT.get(item.brand, {}).get(platform, 1.0) \
        * rng.uniform(0.955, 1.045)
    price = round(base, 2)
    history = _build_history(price, seed + 7)
    original = round(max(h * 1.02 for h in (p["price"] for p in history)) * rng.uniform(1.02, 1.10), 2)
    original = max(original, round(price * 1.12, 2))
    sales_base = 96_000 * (320 / max(price, 49)) ** 0.62
    sales = int(min(260_000, max(320, sales_base * rng.lognormvariate(0, 0.55))))
    rating = round(min(4.97, max(4.28, rng.gauss(4.72, 0.12))), 1)
    shop_score = round(min(4.99, max(4.42, rng.gauss(4.82, 0.08))), 2)
    shop = SHOP_POOL[platform][index % len(SHOP_POOL[platform])].format(brand=item.brand)
    prefix, suffix = PLATFORM_NOISE[platform]
    title = f"{prefix}{item.brand} {item.model} {item.specs[0]} {item.specs[1]} {category.suffix} {suffix}".strip()
    coupon = ""
    if platform == "pdd" and rng.random() < 0.6:
        coupon = f"百亿补贴 ¥{rng.choice((10, 20, 30, 50))}"
    elif platform == "taobao" and rng.random() < 0.35:
        coupon = "满299减30"
    elif platform == "jd" and rng.random() < 0.3:
        coupon = "plus会员价"
    pid = f"{platform}-{stable_seed(keyword, platform, item.model) % 10**8:08d}-{index}"
    return Offer(
        id=pid,
        platform=platform,
        title=title,
        price=price,
        original_price=original,
        sales=sales,
        rating=rating,
        shop=shop,
        shop_score=shop_score,
        url=SEARCH_URL[platform].format(q=quote_plus(f"{item.brand} {item.model} {keyword}")),
        brand=item.brand,
        model=item.model,
        category=category.label,
        coupon=coupon,
        history=history,
        captured_at=today_local().isoformat(),
        is_demo=True,
    )


def _sample_indices(total: int, count: int) -> list[int]:
    """在完整价格带上均匀抽样，保证各平台覆盖同一批型号，形成可比价关系。"""
    count = min(count, total)
    if count <= 1:
        return [0]
    indices = {round(i * (total - 1) / (count - 1)) for i in range(count)}
    cursor = 0
    while len(indices) < count:
        indices.add(cursor % total)
        cursor += 1
    return sorted(indices)


def collect(keyword: str, platforms: list[str], per_platform: int = 8) -> list[Offer]:
    """返回原始报价（含脏数据），不做任何清洗。"""
    category = catalog.resolve(keyword)
    indices = _sample_indices(len(category.items), per_platform)
    offers: list[Offer] = []
    for platform in platforms:
        if platform not in PLATFORMS:
            raise ValueError(f"未知平台: {platform}")
        platform_offers: list[Offer] = []
        for i, item_index in enumerate(indices):
            item = category.items[item_index]
            offer = _make_offer(keyword, platform, item, category, i)
            platform_offers.append(offer)
            offers.append(offer)

        # 同店铺重复铺货：标题与店铺完全一致，价格略低，用于验证去重
        if platform_offers:
            origin = platform_offers[0]
            dup = copy.deepcopy(origin)
            dup.id = origin.id + "-dup"
            dup.price = round((origin.price or 0) * 0.972, 2)
            dup.original_price = origin.original_price
            dup.history = origin.history
            offers.append(dup)

    # 解析失败样本：价格缺失，应在清洗阶段剔除
    broken = _make_offer(
        keyword, platforms[-1], category.items[0], category, 0
    ) if platforms else None
    if broken:
        broken.id = "broken-price"
        broken.title = f"{category.suffix} 价格待定 咨询客服"
        broken.price = None
        broken.original_price = None
        broken.sales = 0
        broken.rating = 0.0
        broken.shop_score = 0.0
        broken.history = []
        offers.append(broken)
    return offers


def platform_note(platform: str, count: int) -> str:
    return f"{PLATFORMS[platform]['name']} 返回 {count} 条原始报价（demo 数据源，确定性采样）"
