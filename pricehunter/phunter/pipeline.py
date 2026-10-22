"""采集流水线编排：fetch -> clean -> cluster -> history -> analyze。"""
from __future__ import annotations

import time
from typing import Callable

from . import analysis, cleaning, sources
from .sources import live as live_sources
from .store import HistoryStore
from .util import PLATFORMS, now_local

Logger = Callable[[str, str, str], None] | None
DEFAULT_PLATFORMS = ("jd", "taobao", "pdd")


def run(
    keyword: str,
    platforms: list[str] | tuple[str, ...] = DEFAULT_PLATFORMS,
    per_platform: int = 8,
    source: str = "demo",
    logger: Logger = None,
    persist: bool = True,
    db_path: str | None = None,
) -> dict:
    keyword = (keyword or "").strip()
    if not keyword:
        raise ValueError("关键词不能为空")
    platforms = [p for p in dict.fromkeys(platforms) if p in PLATFORMS]
    if not platforms:
        raise ValueError("至少选择一个平台")
    per_platform = max(3, min(int(per_platform), 30))
    if source not in ("demo", "auto", "live"):
        raise ValueError("source 仅支持 demo / auto / live")

    logs: list[dict] = []
    started = time.perf_counter()

    def emit(stage: str, level: str, message: str) -> None:
        entry = {
            "stage": stage,
            "level": level,
            "message": message,
            "time": now_local().strftime("%H:%M:%S"),
        }
        logs.append(entry)
        if logger:
            logger(stage, level, message)

    emit("init", "info",
         f"初始化任务 keyword=“{keyword}” platforms={','.join(platforms)} "
         f"每平台={per_platform} 条 source={source}")

    # ---------- 1. 采集 ----------
    used_source = "demo"
    raw_offers = []
    if source in ("live", "auto"):
        primary = [p for p in platforms if p == "jd"] if source == "auto" else platforms
        if source == "live" and any(p != "jd" for p in platforms):
            emit("fetch", "warn",
                 "淘宝/拼多多未提供公开搜索接口，live 模式下将跳过并说明原因")
        try:
            if primary:
                emit("fetch", "info", "实时适配器：请求平台搜索页 + 价格接口（限速 200ms/次）")
                raw_offers = live_sources.collect(keyword, primary, per_platform, emit)
                used_source = "live"
            if source == "live" and any(p != "jd" for p in platforms):
                emit("fetch", "warn", "部分平台被跳过，仅使用京东实时结果")
                if not raw_offers:
                    raise live_sources.SourceBlocked("实时采集未返回有效报价")
        except live_sources.SourceBlocked as exc:
            if source == "live":
                raise RuntimeError(f"实时采集失败：{exc}") from exc
            emit("fetch", "warn", f"实时采集不可用（{exc}），自动回退 demo 数据源")

    if used_source == "demo" or not raw_offers:
        platforms_for_demo = platforms
        raw_offers = sources.mock.collect(keyword, platforms_for_demo, per_platform)
        used_source = "demo"
        emit("fetch", "info", f"使用 demo 数据源：确定性采样 + 注入脏数据，目录共 {len(raw_offers)} 条")

    counts = {p: sum(1 for o in raw_offers if o.platform == p) for p in platforms}
    for platform, count in counts.items():
        if count:
            emit("fetch", "ok",
                 f"{PLATFORMS[platform]['name']} 原始报价 {count} 条 "
                 f"（成功解析 {sum(1 for o in raw_offers if o.platform == platform and o.price)} 条）")
    emit("fetch", "ok", f"采集阶段完成：原始样本 {len(raw_offers)} 条")

    # ---------- 2. 清洗 ----------
    emit("clean", "info", "开始字段归一化、价格护栏与同平台去重")
    offers, clean_stats = cleaning.clean_offers(raw_offers, emit)

    # ---------- 3. 聚类 ----------
    clusters = cleaning.build_clusters(offers, emit)

    # ---------- 4. 历史库 ----------
    history_days = 0
    if persist:
        store = HistoryStore(db_path)
        merged = store.merge_into_history(keyword, clusters)
        recorded = store.record(keyword, clusters)
        history_days = store.count_days(keyword)
        emit("history", "info",
             f"历史库：写入 {recorded} 条快照，合并 {merged} 条已有记录，累计 {history_days} 天价格轨迹")

    # ---------- 5. 分析 / 排序 ----------
    result = analysis.analyze(keyword, clusters, clean_stats, emit, source=used_source)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    emit("done", "ok", f"任务结束，总耗时 {elapsed_ms} ms")

    result["logs"] = logs
    result["meta"] = {
        "source_requested": source,
        "source_used": used_source,
        "platforms": platforms,
        "per_platform": per_platform,
        "elapsed_ms": elapsed_ms,
        "history_days": history_days,
        "generated_by": "PriceLens CLI v1.0",
    }
    result["stats"]["elapsed_ms"] = elapsed_ms
    return result
