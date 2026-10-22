"""真实平台适配器（参考实现）。

说明
----
* 京东：搜索页 HTML + 价格接口 ``p.3.cn`` 双请求，无需登录但可能触发风控；
  被重定向、验证码或空结果时抛出 ``SourceBlocked``，由 pipeline 决定是否回退。
* 淘宝/拼多多：搜索接口需要登录态与签名，公开环境不提供稳定入口；
  适配器保留明确的错误信息，生产环境应接入官方开放平台或合规数据服务。

适配器统一契约：``collect(keyword, per_platform, logger) -> list[Offer]``。
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from ..models import Offer
from ..util import stable_seed, today_local


class SourceBlocked(RuntimeError):
    pass


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")


def _fetch(url: str, timeout: float = 8.0) -> str:
    request = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.jd.com/",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status >= 400:
                raise SourceBlocked(f"HTTP {response.status}")
            body = response.read()
            charset = response.headers.get_content_charset() or "utf-8"
            return body.decode(charset, errors="ignore")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SourceBlocked(f"网络不可用或被拦截: {exc}") from exc


_ITEM_RE = re.compile(r'<li[^>]+data-sku="(\d+)"[^>]*>(.*?)</li>', re.S)
_TITLE_RE = re.compile(r'class="p-name[^"]*".*?<em>(.*?)</em>', re.S)
_SHOP_RE = re.compile(r'class="p-shop[^"]*".*?<a[^>]*>(.*?)</a>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_PRICE_API = "https://p.3.cn/prices/mgets?skuIds={skus}&type=1"


def _plain(text: str) -> str:
    return html.unescape(_TAG_RE.sub("", text)).strip()


def _jd_prices(skus: list[str]) -> dict[str, float]:
    if not skus:
        return {}
    ids = ",".join(f"J_{sku}" for sku in skus)
    try:
        payload = json.loads(_fetch(_PRICE_API.format(skus=urllib.parse.quote(ids))))
    except (SourceBlocked, json.JSONDecodeError):
        return {}
    prices = {}
    for row in payload:
        sku = str(row.get("id", "")).removeprefix("J_")
        try:
            prices[sku] = round(float(row.get("p")), 2)
        except (TypeError, ValueError):
            continue
    return prices


def collect_jd(keyword: str, per_platform: int, logger=None) -> list[Offer]:
    url = "https://search.jd.com/Search?" + urllib.parse.urlencode(
        {"keyword": keyword, "enc": "utf-8", "page": 1}
    )
    page = _fetch(url)
    if "验证" in page or "login" in page.lower() and "search.jd.com" not in page:
        raise SourceBlocked("触发京东风控验证")
    items = _ITEM_RE.findall(page)
    if not items:
        raise SourceBlocked("搜索结果为空（可能被重定向到登录/验证页）")
    items = items[:per_platform]
    skus = [sku for sku, _ in items]
    prices = _jd_prices(skus)
    offers: list[Offer] = []
    for sku, block in items:
        title_match = _TITLE_RE.search(block)
        if not title_match:
            continue
        title = _plain(title_match.group(1))
        price = prices.get(sku)
        if not price:
            continue
        shop_match = _SHOP_RE.search(block)
        shop = _plain(shop_match.group(1)) if shop_match else "京东店铺"
        offers.append(Offer(
            id=f"jd-{sku}",
            platform="jd",
            title=title,
            price=price,
            original_price=None,
            sales=0,
            rating=0.0,
            shop=shop,
            shop_score=0.0,
            url=f"https://item.jd.com/{sku}.html",
            captured_at=today_local().isoformat(),
            is_demo=False,
            history=[{"date": today_local().isoformat(), "price": price}],
        ))
        time.sleep(0.2)  # 温和限速，避免对目标站点造成压力
    if not offers:
        raise SourceBlocked("京东页面可访问但未能解析出价格")
    return offers


def collect_taobao(keyword: str, per_platform: int, logger=None) -> list[Offer]:
    raise SourceBlocked(
        "淘宝搜索需要登录态 + 签名参数，公开抓取不稳定；请接入淘宝开放平台或自有采集服务"
    )


def collect_pdd(keyword: str, per_platform: int, logger=None) -> list[Offer]:
    raise SourceBlocked(
        "拼多多未提供公开商品搜索接口，移动端需风控验证；请接入官方开放平台或合规数据服务"
    )


ADAPTERS = {"jd": collect_jd, "taobao": collect_taobao, "pdd": collect_pdd}


def collect(keyword: str, platforms: list[str], per_platform: int = 8, logger=None) -> list[Offer]:
    offers: list[Offer] = []
    for platform in platforms:
        adapter = ADAPTERS.get(platform)
        if not adapter:
            raise SourceBlocked(f"未实现的平台适配器: {platform}")
        try:
            offers.extend(adapter(keyword, per_platform, logger))
        except SourceBlocked:
            raise
    return offers
