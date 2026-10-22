"""CLI 输出：终端表格、CSV、JSON。"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from .util import PLATFORMS, human_count, money, pad, truncate


def _rows(result: dict, sort: str = "price") -> list[dict]:
    clusters = list(result["clusters"])
    keys = {
        "price": lambda c: c["min_price"],
        "sales": lambda c: -c["total_sales"],
        "rating": lambda c: -c["rating"],
        "score": lambda c: -c["value_score"],
    }
    clusters.sort(key=keys.get(sort, keys["price"]))
    return clusters


def flat_offers(result: dict, sort: str = "price") -> list[dict]:
    rows = []
    for cluster in _rows(result, sort):
        for offer in cluster["offers"]:
            rows.append({
                "cluster_id": cluster["id"],
                "title": offer["title"],
                "brand": offer["brand"],
                "model": offer["model"],
                "platform": PLATFORMS.get(offer["platform"], {}).get("name", offer["platform"]),
                "price": offer["price"],
                "original_price": offer["original_price"],
                "sales": offer["sales"],
                "rating": offer["rating"],
                "shop": offer["shop"],
                "shop_score": offer["shop_score"],
                "coupon": offer["coupon"],
                "url": offer["url"],
                "cluster_min": cluster["min_price"],
                "cluster_max": cluster["max_price"],
                "spread_pct": cluster["spread_pct"],
                "value_score": cluster["value_score"],
                "tags": " / ".join(cluster["tags"]),
                "captured_at": offer["captured_at"],
            })
    return rows


def to_csv(result: dict, sort: str = "price") -> str:
    rows = flat_offers(result, sort)
    buffer = io.StringIO()
    if not rows:
        return ""
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def to_json(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, indent=2)


def _table(result: dict, sort: str) -> str:
    stats = result["stats"]
    lines = []
    lines.append("")
    lines.append(f"PriceLens · 关键词「{result['keyword']}」  {result['generated_at']}")
    lines.append(
        f"平台 {stats['platform_count']} 个 · 原始 {stats['raw_count']} 条 → 有效 {stats['valid_count']} 条"
        f" · 商品簇 {stats['cluster_count']} 个 · 数据源 {result['meta']['source_used'].upper()}"
    )
    lines.append(
        f"最低 {money(stats['min_price'])} · 中位 {money(stats['median_price'])}"
        f" · 均价 {money(stats['avg_price'])} · 累计销量 {human_count(stats['total_sales'])}"
    )
    lines.append("─" * 118)

    header = (
        pad("#", 3) + pad("商品", 40) + pad("平台", 7, "right")
        + pad("到手价", 11, "right") + pad("同款价差", 9, "right")
        + pad("销量", 9, "right") + pad("评分", 6, "right")
        + pad("性价比", 7, "right") + "  标签"
    )
    lines.append(header)
    lines.append("─" * 118)
    for index, cluster in enumerate(_rows(result, sort), start=1):
        best = cluster["best_offer"]
        platform = PLATFORMS.get(best["platform"], {}).get("name", best["platform"])
        lines.append(
            pad(str(index), 3)
            + pad(truncate(cluster["title"], 38), 40)
            + pad(platform, 7, "right")
            + pad(money(cluster["min_price"]), 11, "right")
            + pad(f"{cluster['spread_pct']:.1f}%", 9, "right")
            + pad(human_count(cluster["total_sales"]), 9, "right")
            + pad(f"{cluster['rating']:.1f}", 6, "right")
            + pad(f"{cluster['value_score']:.0f}", 7, "right")
            + "  " + " / ".join(cluster["tags"][:3])
        )
    lines.append("─" * 118)

    lines.append("推荐：")
    for rec in result["recommendations"]:
        platform = PLATFORMS.get(rec["platform"], {}).get("name", rec["platform"])
        lines.append(
            f"  [{rec['label']}] {truncate(rec['title'], 34)}  {money(rec['price'])} @ {platform}"
        )
        lines.append(f"    {rec['reason']}")

    insight = result["insights"]
    if insight.get("cheapest_platform"):
        lines.append(
            f"\n洞察：{insight['cheapest_platform']} 的同款中位价最低"
            f"（{money(insight['cheapest_platform_median'])}），同款最大价差 {stats['max_spread']:.1f}%。"
        )
    if result["meta"]["source_used"] == "demo":
        lines.append("提示：当前为 demo 模拟数据，仅用于验证采集、清洗与比价链路；接入真实平台请使用 --source live。")
    return "\n".join(lines)


def emit(result: dict, fmt: str = "table", sort: str = "price", out: str | None = None) -> str:
    if fmt == "json":
        content = to_json(result)
    elif fmt == "csv":
        content = "\ufeff" + to_csv(result, sort)
    else:
        content = _table(result, sort)
    if out:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"已写入 {path.resolve()}（{fmt}，{len(content)} 字符）"
    print(content)
    return ""
