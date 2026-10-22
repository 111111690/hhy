"""排序、性价比评分、标签、趋势与可视化数据组装。"""
from __future__ import annotations

import math
from statistics import mean
from typing import Callable

from .models import Cluster
from .util import PLATFORMS, human_count, iso_now, median, money, percentile_rank

Logger = Callable[[str, str, str], None] | None

SERIES_COLORS = ("#161A20", "#E5484D", "#0E7C66", "#8B5CF6", "#F2A93B")
BAND_EDGES = (0, 100, 200, 500, 1000, 3000, float("inf"))
BAND_LABELS = ("<¥100", "¥100-200", "¥200-500", "¥500-1k", "¥1k-3k", ">¥3k")


def _log(logger: Logger, stage: str, level: str, message: str) -> None:
    if logger:
        logger(stage, level, message)


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _score_clusters(clusters: list[Cluster]) -> None:
    prices = [c.min_price for c in clusters]
    sales = [math.log10(c.total_sales + 1) for c in clusters]
    ratings = [c.rating for c in clusters]
    shops = [c.shop_score for c in clusters]
    for cluster in clusters:
        best = cluster.best_offer
        price_score = 1 - percentile_rank(prices, cluster.min_price)
        sales_score = percentile_rank(sales, math.log10(cluster.total_sales + 1))
        rating_score = _clip((cluster.rating - 4.2) / 0.78)
        shop_score = _clip((cluster.shop_score - 4.35) / 0.62)
        trend_score = 0.5
        if len(best.history) >= 8:
            recent = [p["price"] for p in best.history[-7:]]
            base = mean(recent[:-1]) if len(recent) > 1 else recent[0]
            change = (best.price - base) / base if base else 0
            trend_score = _clip(0.5 - change * 3.2)
        cluster.value_score = round(
            100 * (0.36 * price_score + 0.26 * sales_score + 0.2 * rating_score
                   + 0.10 * shop_score + 0.08 * trend_score),
            1,
        )


def _tag_clusters(clusters: list[Cluster]) -> None:
    if not clusters:
        return
    cheapest = min(clusters, key=lambda c: c.min_price)
    top_ids = {c.id for c in sorted(clusters, key=lambda c: -c.value_score)[:3]}
    sales_p75 = sorted(c.total_sales for c in clusters)[int(len(clusters) * 0.75) - 1] if len(clusters) > 1 else 0
    for cluster in clusters:
        best = cluster.best_offer
        tags: list[str] = []
        if cluster is cheapest:
            tags.append("全网最低")
        if cluster.id in top_ids:
            tags.append("性价比TOP3")
        if best.history:
            low = min(p["price"] for p in best.history)
            if best.price <= low * 1.005:
                tags.append("历史低价")
            if len(best.history) >= 8:
                week_ago = best.history[-8]["price"]
                if best.price <= week_ago * 0.97:
                    tags.append("降价中")
        if cluster.spread_pct >= 8:
            tags.append("平台价差")
        if cluster.total_sales >= sales_p75 and sales_p75 > 0:
            tags.append("高销量")
        if cluster.rating >= 4.85:
            tags.append("口碑好")
        cluster.tags = tags[:5]


def _platform_stats(clusters: list[Cluster]) -> list[dict]:
    stats: list[dict] = []
    total_clusters = max(len(clusters), 1)
    for key, meta in PLATFORMS.items():
        offers = [o for c in clusters for o in c.offers if o.platform == key]
        if not offers:
            continue
        prices = [o.price or 0 for o in offers]
        wins = sum(
            1 for c in clusters
            if min(c.offers, key=lambda o: o.price or 0).platform == key
        )
        all_sales = sum(o.sales for o in offers)
        stats.append({
            "key": key,
            "name": meta["name"],
            "color": meta["color"],
            "short": meta["short"],
            "count": len(offers),
            "min": round(min(prices), 2),
            "max": round(max(prices), 2),
            "median": round(median(prices), 2),
            "avg": round(mean(prices), 2),
            "sales": all_sales,
            "win_count": wins,
            "win_rate": round(wins / total_clusters * 100, 1),
            "avg_rating": round(mean(o.rating for o in offers), 2),
            "avg_shop_score": round(mean(o.shop_score for o in offers), 2),
        })
    return stats


def _trend(clusters: list[Cluster]) -> dict:
    top = sorted(clusters, key=lambda c: -c.value_score)[:5]
    labels: list[str] = []
    for cluster in top:
        if cluster.best_offer.history:
            labels = [p["date"] for p in cluster.best_offer.history][-30:]
            break
    if not labels:
        return {"labels": [], "series": [], "platform_avg": []}

    series = []
    for index, cluster in enumerate(top):
        history = cluster.best_offer.history[-len(labels):]
        price_map = {p["date"]: p["price"] for p in history}
        series.append({
            "cluster_id": cluster.id,
            "name": f"{cluster.brand} {cluster.model}".strip(),
            "color": SERIES_COLORS[index % len(SERIES_COLORS)],
            "data": [price_map.get(day) for day in labels],
            "score": cluster.value_score,
        })

    all_offers = [o for c in clusters for o in c.offers if o.history]
    avg_data = []
    for day in labels:
        values = [
            next((p["price"] for p in o.history if p["date"] == day), None)
            for o in all_offers
        ]
        values = [v for v in values if v is not None]
        avg_data.append(round(mean(values), 2) if values else None)
    return {
        "labels": labels,
        "series": series,
        "platform_avg": avg_data,
        "note": "取性价比 TOP5 商品簇的最优报价；虚线为全平台样本均价",
    }


def _scatter(clusters: list[Cluster]) -> list[dict]:
    return [
        {
            "id": c.id,
            "title": c.title,
            "name": f"{c.brand} {c.model}".strip(),
            "price": c.min_price,
            "sales": c.total_sales,
            "rating": c.rating,
            "score": c.value_score,
            "platform": c.best_offer.platform,
            "tags": c.tags,
        }
        for c in clusters
    ]


def _price_bands(clusters: list[Cluster]) -> dict:
    rows = []
    for i in range(len(BAND_LABELS)):
        row = {"label": BAND_LABELS[i], "total": 0}
        for key in PLATFORMS:
            row[key] = 0
        rows.append(row)
    for cluster in clusters:
        for offer in cluster.offers:
            price = offer.price or 0
            for i in range(len(BAND_LABELS)):
                if price < BAND_EDGES[i + 1]:
                    rows[i][offer.platform] = rows[i].get(offer.platform, 0) + 1
                    rows[i]["total"] += 1
                    break
    return {"buckets": rows, "unit": "报价条数"}


def _recommendations(clusters: list[Cluster], platform_stats: list[dict]) -> list[dict]:
    if not clusters:
        return []
    recs: list[dict] = []
    best_value = max(clusters, key=lambda c: c.value_score)
    cheaper_than = round((1 - percentile_rank([c.min_price for c in clusters], best_value.min_price)) * 100)
    recs.append({
        "key": "value",
        "label": "性价比之选",
        "cluster_id": best_value.id,
        "title": best_value.title,
        "price": best_value.min_price,
        "platform": best_value.best_offer.platform,
        "score": best_value.value_score,
        "reason": f"价格低于样本中 {cheaper_than}% 的商品，"
                  f"销量 {human_count(best_value.total_sales)}，综合评分 {best_value.value_score:.0f}",
    })

    cheapest = min(clusters, key=lambda c: c.min_price)
    spread_reason = (
        f"较同款最高价省 {money(cheapest.max_price - cheapest.min_price)}"
        if cheapest.max_price > cheapest.min_price
        else "该商品暂无同款跨平台报价"
    )
    recs.append({
        "key": "lowest",
        "label": "全网最低价",
        "cluster_id": cheapest.id,
        "title": cheapest.title,
        "price": cheapest.min_price,
        "platform": cheapest.best_offer.platform,
        "score": cheapest.value_score,
        "reason": f"{PLATFORMS[cheapest.best_offer.platform]['name']} 报价 {money(cheapest.min_price)}，"
                  + spread_reason,
    })

    known = [c for c in clusters if c.total_sales > 0]
    rated_pool = known or clusters
    used_ids = {best_value.id, cheapest.id}
    rated_candidates = [c for c in rated_pool if c.id not in used_ids] or rated_pool
    rated = max(rated_candidates, key=lambda c: (c.rating, c.shop_score))
    used_ids.add(rated.id)
    recs.append({
        "key": "rated",
        "label": "口碑之选",
        "cluster_id": rated.id,
        "title": rated.title,
        "price": rated.min_price,
        "platform": rated.best_offer.platform,
        "score": rated.value_score,
        "reason": f"商品评分 {rated.rating:.1f} / 店铺 {rated.shop_score:.2f}，"
                  f"样本销量 {human_count(rated.total_sales)}",
    })

    def drop_pct(cluster: Cluster) -> float:
        hist = cluster.best_offer.history
        if len(hist) < 8:
            return 0.0
        before = hist[-8]["price"]
        return (before - cluster.best_offer.price) / before * 100 if before else 0.0

    trend_pool = [c for c in clusters if c.id not in used_ids] or clusters
    dropping = max(trend_pool, key=drop_pct)
    value = drop_pct(dropping)
    recs.append({
        "key": "trend",
        "label": "降价最猛" if value > 0.5 else "价格平稳",
        "cluster_id": dropping.id,
        "title": dropping.title,
        "price": dropping.min_price,
        "platform": dropping.best_offer.platform,
        "score": dropping.value_score,
        "reason": f"近 7 日较前期{'下降' if value >= 0 else '上涨'} {abs(value):.1f}%，"
                  f"当前 {money(dropping.min_price)}",
    })
    return recs


def analyze(keyword: str, clusters: list[Cluster], clean_stats: dict,
            logger: Logger = None, source: str = "demo") -> dict:
    clusters.sort(key=lambda c: c.min_price)  # 需求：按价格从低到高排序
    _score_clusters(clusters)
    _tag_clusters(clusters)

    platform_stats = _platform_stats(clusters)
    price_values = [c.min_price for c in clusters]
    best_seller = max(clusters, key=lambda c: c.total_sales, default=None)
    cheapest_platform = min(platform_stats, key=lambda p: p["median"], default=None)
    stats = {
        **clean_stats,
        "cluster_count": len(clusters),
        "platform_count": len(platform_stats),
        "min_price": round(min(price_values), 2) if price_values else 0,
        "median_price": round(median(price_values), 2) if price_values else 0,
        "avg_price": round(mean(price_values), 2) if price_values else 0,
        "max_price": round(max(price_values), 2) if price_values else 0,
        "total_sales": sum(c.total_sales for c in clusters),
        "best_seller": f"{best_seller.brand} {best_seller.model}" if best_seller else "",
        "cheapest_platform": cheapest_platform["name"] if cheapest_platform else "",
        "max_spread": max((c.spread_pct for c in clusters), default=0),
    }

    recommendations = _recommendations(clusters, platform_stats)
    _log(logger, "score", "info",
         "评分模型：价格分位 36% + 销量 26% + 商品评分 20% + 店铺评分 10% + 价格趋势 8%")
    _log(logger, "score", "ok",
         f"排序与标注完成：最低 {money(stats['min_price'])}，中位 {money(stats['median_price'])}，"
         f"性价比 TOP1 = {recommendations[0]['title'][:28] if recommendations else '-'}")
    _log(logger, "render", "info",
         f"可视化数据：30 日趋势 {min(5, len(clusters))} 条、平台对比 {len(platform_stats)} 组、"
         f"价格带 {len(BAND_LABELS)} 档、推荐 {len(recommendations)} 条")
    _log(logger, "done", "ok",
         f"采集完成：{stats['cluster_count']} 个商品簇 / {stats['valid_count']} 条有效报价，"
         f"覆盖 {stats['platform_count']} 个平台")

    return {
        "ok": True,
        "keyword": keyword,
        "generated_at": iso_now(),
        "source": source,
        "stats": stats,
        "platform_stats": platform_stats,
        "clusters": [c.to_dict() for c in clusters],
        "recommendations": recommendations,
        "trend": _trend(clusters),
        "scatter": _scatter(clusters),
        "price_bands": _price_bands(clusters),
        "insights": {
            "cheapest_platform": cheapest_platform["name"] if cheapest_platform else "",
            "cheapest_platform_median": cheapest_platform["median"] if cheapest_platform else 0,
            "max_spread": stats["max_spread"],
            "note": "价格为 demo 模拟数据，仅用于展示采集、清洗与比价链路",
        },
    }
