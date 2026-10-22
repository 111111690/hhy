"""轻量价格历史库：SQLite 快照，让多次运行可以积累真实趋势。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .models import Cluster
from .util import now_local

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "history.db"


class HistoryStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else DEFAULT_DB
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS price_snapshot (
                    keyword TEXT NOT NULL,
                    cluster_key TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    price REAL NOT NULL,
                    captured_on TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    PRIMARY KEY (keyword, cluster_key, platform, captured_on)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_snapshot_keyword ON price_snapshot(keyword, cluster_key)"
            )

    def record(self, keyword: str, clusters: list[Cluster]) -> int:
        today = now_local().date().isoformat()
        now = now_local().isoformat(timespec="seconds")
        rows = []
        for cluster in clusters:
            key = f"{cluster.brand}|{cluster.model}".lower()
            for offer in cluster.offers:
                if offer.price:
                    rows.append((keyword, key, offer.platform, offer.price, today, now))
        if not rows:
            return 0
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO price_snapshot(keyword, cluster_key, platform, price, captured_on, captured_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(keyword, cluster_key, platform, captured_on)
                DO UPDATE SET price=excluded.price, captured_at=excluded.captured_at
                """,
                rows,
            )
        return len(rows)

    def merge_into_history(self, keyword: str, clusters: list[Cluster]) -> int:
        """把历史库中同款的最低报价按日期合并进报价 history，返回命中天数。"""
        merged_days = 0
        with self._connect() as conn:
            for cluster in clusters:
                key = f"{cluster.brand}|{cluster.model}".lower()
                rows = conn.execute(
                    """
                    SELECT captured_on, MIN(price) FROM price_snapshot
                    WHERE keyword=? AND cluster_key=? GROUP BY captured_on
                    ORDER BY captured_on
                    """,
                    (keyword, key),
                ).fetchall()
                if not rows:
                    continue
                best = cluster.best_offer
                history = {p["date"]: p["price"] for p in best.history}
                for day, price in rows:
                    history[day] = round(price, 2)
                best.history = [
                    {"date": day, "price": history[day]} for day in sorted(history)
                ][-30:]
                merged_days += len(rows)
        return merged_days

    def count_days(self, keyword: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(DISTINCT captured_on) FROM price_snapshot WHERE keyword=?",
                (keyword,),
            ).fetchone()
        return int(row[0]) if row else 0
