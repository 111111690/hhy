"""领域模型：采集端只负责产出 Offer，后续清洗/聚类/评分都在标准模型上进行。"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Offer:
    """一条商品报价（来自某个平台的一次搜索结果）。"""

    id: str
    platform: str                     # jd / taobao / pdd
    title: str
    price: float | None
    original_price: float | None = None
    sales: int = 0
    rating: float = 0.0               # 商品评分 0-5
    shop: str = ""
    shop_score: float = 0.0           # 店铺评分 0-5
    url: str = ""
    brand: str = ""
    model: str = ""
    category: str = ""
    coupon: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)
    captured_at: str = ""
    is_demo: bool = True
    # 清洗阶段内部使用，不进入 API
    norm_title: str = field(default="", repr=False)
    tokens: set[str] = field(default_factory=set, repr=False)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("tokens", None)
        data.pop("norm_title", None)
        return data


@dataclass
class Cluster:
    """跨平台同款商品簇：一次聚合多个平台的报价。"""

    id: str
    title: str
    brand: str
    model: str
    category: str
    offers: list[Offer] = field(default_factory=list)
    best_offer_id: str = ""
    min_price: float = 0.0
    max_price: float = 0.0
    avg_price: float = 0.0
    spread_pct: float = 0.0
    total_sales: int = 0
    rating: float = 0.0
    shop_score: float = 0.0
    value_score: float = 0.0
    tags: list[str] = field(default_factory=list)

    @property
    def best_offer(self) -> Offer:
        for offer in self.offers:
            if offer.id == self.best_offer_id:
                return offer
        return self.offers[0]

    def to_dict(self) -> dict[str, Any]:
        best = self.best_offer
        return {
            "id": self.id,
            "title": self.title,
            "brand": self.brand,
            "model": self.model,
            "category": self.category,
            "best_offer_id": self.best_offer_id,
            "min_price": self.min_price,
            "max_price": self.max_price,
            "avg_price": self.avg_price,
            "spread_pct": self.spread_pct,
            "total_sales": self.total_sales,
            "rating": self.rating,
            "shop_score": self.shop_score,
            "value_score": self.value_score,
            "tags": self.tags,
            "history": best.history,
            "best_offer": best.to_dict(),
            "offers": [o.to_dict() for o in sorted(self.offers, key=lambda x: x.price or 0)],
        }
