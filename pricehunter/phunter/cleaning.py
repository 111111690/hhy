"""数据清洗与跨平台同款聚类。

流程：字段校验 -> 价格归一化 -> 价格护栏 -> 同平台去重 -> 跨平台聚类
原则：宁可保留可疑报价并打标，也不轻易删除正常的高价商品。
"""
from __future__ import annotations

from collections import defaultdict
from typing import Callable

from .models import Cluster, Offer
from .util import clean_title, jaccard, median, normalize_text, parse_price, stable_seed, tokens

Logger = Callable[[str, str, str], None] | None


def _log(logger: Logger, stage: str, level: str, message: str) -> None:
    if logger:
        logger(stage, level, message)


def clean_offers(offers: list[Offer], logger: Logger = None) -> tuple[list[Offer], dict]:
    """校验、去重、打护栏，返回有效报价与清洗统计。"""
    raw_count = len(offers)
    invalid_price = 0
    invalid_title = 0
    guard_removed = 0

    valid: list[Offer] = []
    for offer in offers:
        offer.title = (offer.title or "").strip()
        price = parse_price(offer.price)
        if len(offer.title) < 4:
            invalid_title += 1
            continue
        if price is None:
            invalid_price += 1
            continue
        offer.price = price
        offer.original_price = parse_price(offer.original_price)
        offer.norm_title = normalize_text(offer.title)
        offer.tokens = tokens(offer.title)
        valid.append(offer)

    # 价格护栏：同一平台内，低于中位数 18% 的报价多为“订金/配件”误抓
    by_platform: dict[str, list[Offer]] = defaultdict(list)
    for offer in valid:
        by_platform[offer.platform].append(offer)
    guarded: list[Offer] = []
    for platform, items in by_platform.items():
        med = median([o.price or 0 for o in items])
        floor = med * 0.18 if len(items) >= 5 else 0
        kept = [o for o in items if not floor or (o.price or 0) >= floor]
        guard_removed += len(items) - len(kept)
        if len(items) - len(kept):
            _log(logger, "clean", "warn",
                 f"{platform} 价格护栏：{len(items) - len(kept)} 条低于品类中位价 18%，判定为订金/配件误抓")
        guarded.extend(kept)
    valid = guarded

    # 同平台去重：标题骨架 + 店铺完全一致，或标题相似度 >= 0.93 且价差 < 3%
    valid.sort(key=lambda o: (o.platform, o.price or 0))
    kept: list[Offer] = []
    removed_dup = 0
    for offer in valid:
        duplicate = None
        for other in kept:
            if other.platform != offer.platform:
                continue
            same_listing = (
                other.norm_title == offer.norm_title
                and normalize_text(other.shop) == normalize_text(offer.shop)
            )
            near = (
                jaccard(other.tokens, offer.tokens) >= 0.93
                and abs((other.price or 0) - (offer.price or 0)) / max(offer.price or 1, 1) < 0.03
            )
            if same_listing or near:
                duplicate = other
                break
        if duplicate:
            removed_dup += 1
        else:
            kept.append(offer)
    valid = kept

    stats = {
        "raw_count": raw_count,
        "valid_count": len(valid),
        "invalid_price": invalid_price,
        "invalid_title": invalid_title,
        "guard_removed": guard_removed,
        "removed_dup": removed_dup,
    }
    _log(logger, "clean", "info",
         f"字段校验：价格缺失 {invalid_price} 条、标题无效 {invalid_title} 条；价格归一化完成")
    _log(logger, "clean", "ok",
         f"同平台去重：移除重复铺货 {removed_dup} 条；有效报价 {len(valid)}/{raw_count} 条")
    return valid, stats


def build_clusters(offers: list[Offer], logger: Logger = None) -> list[Cluster]:
    """品牌+型号强匹配 / 标题相似度弱匹配，将跨平台同款归并为一个商品簇。"""
    ordered = sorted(offers, key=lambda o: o.price or 0)
    groups: list[list[Offer]] = []

    for offer in ordered:
        target = None
        for group in groups:
            rep = group[0]
            if offer.brand and rep.brand and offer.brand.lower() != rep.brand.lower():
                continue
            similarity = jaccard(offer.tokens, rep.tokens)
            same_model = (
                bool(offer.model)
                and offer.model.lower() == rep.model.lower()
                and offer.brand.lower() == rep.brand.lower()
            )
            if (same_model and similarity >= 0.24) or similarity >= 0.62:
                target = group
                break
        if target is None:
            groups.append([offer])
        else:
            target.append(offer)

    clusters: list[Cluster] = []
    for index, group in enumerate(sorted(groups, key=lambda g: min(o.price or 0 for o in g)), start=1):
        best = min(group, key=lambda o: o.price or 0)
        prices = [o.price or 0 for o in group]
        cluster = Cluster(
            id=f"c{index:02d}-{stable_seed(best.brand, best.model) % 1000:03d}",
            title=clean_title(best.title),
            brand=best.brand,
            model=best.model,
            category=best.category,
            offers=group,
            best_offer_id=best.id,
            min_price=round(min(prices), 2),
            max_price=round(max(prices), 2),
            avg_price=round(sum(prices) / len(prices), 2),
            total_sales=sum(o.sales for o in group),
            rating=max(o.rating for o in group),
            shop_score=max(o.shop_score for o in group),
        )
        cluster.spread_pct = round(
            (cluster.max_price - cluster.min_price) / cluster.min_price * 100, 1
        ) if cluster.min_price else 0
        clusters.append(cluster)

    multi = sum(1 for c in clusters if len({o.platform for o in c.offers}) >= 2)
    max_spread = max((c.spread_pct for c in clusters), default=0)
    _log(logger, "cluster", "ok",
         f"跨平台聚类：{len(offers)} 条报价归并为 {len(clusters)} 个商品簇，其中 {multi} 个实现多平台比价")
    _log(logger, "cluster", "info",
         f"同款最大价差 {max_spread:.1f}%，价差 >8% 的簇将在页面标注“平台价差”")
    return clusters
