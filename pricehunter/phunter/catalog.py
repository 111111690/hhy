"""演示数据目录：按关键词给出可复现的品类货盘。

真实适配器不需要这个文件；它只服务于 demo 数据源，让示例结果具备
真实的价格带、品牌结构和跨平台同款关系。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    brand: str
    model: str
    price: float
    specs: tuple[str, ...]


@dataclass(frozen=True)
class Category:
    label: str
    items: tuple[Item, ...]
    suffix: str


CATALOG: dict[str, Category] = {
    "蓝牙耳机": Category(
        "耳机音频",
        (
            Item("Apple", "AirPods 4", 1099, ("主动降噪", "蓝牙5.4")),
            Item("华为", "FreeBuds Pro 4", 899, ("星闪连接", "主动降噪")),
            Item("声阔", "Liberty 4 NC", 799, ("自适应降噪", "长续航")),
            Item("索尼", "WF-C510", 499, ("入耳式", "低延迟")),
            Item("小米", "Redmi Buds 6 Pro", 299, ("圈瓷同轴", "主动降噪")),
            Item("OPPO", "Enco Air4 Pro", 269, ("HiFi音质", "蓝牙5.4")),
            Item("漫步者", "LolliPods Pro", 229, ("半入耳", "通话降噪")),
            Item("倍思", "W04 Pro", 169, ("低延迟", "长续航")),
            Item("万魔", "ComfoBuds 2", 139, ("半入耳", "舒适佩戴")),
            Item("绿联", "HiTune T3", 129, ("入耳式", "蓝牙5.3")),
            Item("QCY", "T13", 99, ("长续航", "通话降噪")),
            Item("realme", "Buds T110", 89, ("大动圈", "蓝牙5.4")),
        ),
        "真无线蓝牙耳机",
    ),
    "机械键盘": Category(
        "电脑外设",
        (
            Item("Keychron", "K8 Pro", 699, ("客制化", "热插拔")),
            Item("罗技", "G610", 599, ("青轴", "RGB背光")),
            Item("Cherry", "MX 3.0S", 499, ("红轴", "全键无冲")),
            Item("杜伽", "K320", 449, (" cherry轴", "PBT键帽")),
            Item("腹灵", "FL680", 349, ("68配列", "三模")),
            Item("达尔优", "A87 Pro", 299, ("热插拔", "Gasket")),
            Item("AKKO", "5087B", 259, ("三模", "PBT键帽")),
            Item("黑峡谷", "X3", 229, ("87配列", "RGB")),
            Item("狼蛛", "F87", 199, ("热插拔", "有线")),
            Item("RK", "R87", 189, ("87配列", "机械轴")),
            Item("机械师", "K600", 179, ("混光", "全键无冲")),
            Item("雷柏", "V500", 149, ("87配列", "防水")),
        ),
        "机械键盘",
    ),
    "电动牙刷": Category(
        "个护健康",
        (
            Item("飞利浦", "HX6730", 399, ("声波震动", "敏感模式")),
            Item("松下", "EW-DC12", 349, ("声波", "长续航")),
            Item("欧乐B", "P2000", 299, ("旋转式", "压力感应")),
            Item("usmile", "Y1S", 259, ("声波", "Type-C")),
            Item("素士", "X3U", 189, ("声波", "四档模式")),
            Item("罗曼", "T3", 169, ("声波", "便携")),
            Item("小米", "T302", 159, ("声波", "无线充电")),
            Item("力博得", "幻世", 139, ("声波", "五档")),
            Item("舒客", "G32", 129, ("声波", "智能计时")),
            Item("同同家", "T9", 119, ("声波", "长续航")),
            Item("高露洁", "小旋风", 99, ("旋转", "便携")),
            Item("萌芽", "B1", 89, ("声波", "入门")),
        ),
        "电动牙刷",
    ),
    "保温杯": Category(
        "家居日用",
        (
            Item("虎牌", "MMZ-A501", 369, ("304不锈钢", "500ml")),
            Item("象印", "SM-SF48", 329, ("不锈钢", "480ml")),
            Item("膳魔师", "JNL-502", 299, ("轻量", "500ml")),
            Item("希诺", "XN-9682", 199, ("双层", "商务")),
            Item("特美刻", "TMK-450", 159, ("316不锈钢", "便携")),
            Item("杯具熊", "BWB-600", 139, ("大容量", "儿童")),
            Item("京造", "JZ-BW500", 129, ("316内胆", "500ml")),
            Item("乐扣乐扣", "LHC4126", 119, ("弹盖", "便携")),
            Item("物生物", "WSW-480", 109, ("陶瓷内胆", "480ml")),
            Item("苏泊尔", "KC45", 99, ("304不锈钢", "450ml")),
            Item("富光", "FGL-3172", 89, ("经典", "500ml")),
            Item("哈尔斯", "LDM-450", 79, ("轻量", "450ml")),
        ),
        "保温杯",
    ),
    "空气炸锅": Category(
        "厨房电器",
        (
            Item("飞利浦", "HD9200", 699, ("双层炸篮", "4.1L")),
            Item("摩飞", "MR8100", 459, ("可视窗口", "4L")),
            Item("西屋", "WAF-30", 399, ("蒸汽炸", "3L")),
            Item("大宇", "K3", 349, ("可视化", "3.5L")),
            Item("美的", "KZ30E101", 299, ("3L", "不粘内胆")),
            Item("小米", "MAF01", 299, ("智能控温", "3.5L")),
            Item("苏泊尔", "KJ30DQ", 259, ("3L", "双旋钮")),
            Item("九阳", "KL30-VF", 239, ("可视", "3L")),
            Item("小熊", "QZG-A30", 229, ("3L", "定时")),
            Item("利仁", "KZ-J3000", 219, ("3L", "不粘")),
            Item("山本", "SB-006", 199, ("3L", "大功率")),
            Item("奥克斯", "AUX-30", 179, ("3L", "入门")),
        ),
        "空气炸锅",
    ),
}

ALIASES = {
    "耳机": "蓝牙耳机",
    "无线耳机": "蓝牙耳机",
    "键盘": "机械键盘",
    "牙刷": "电动牙刷",
    "水杯": "保温杯",
    "炸锅": "空气炸锅",
}

GENERIC_BRANDS = ("京造", "网易严选", "小米有品", "美的", "苏泊尔", "九阳", "南极人", "炊大皇")
GENERIC_MODELS = (
    ("标准款", 89), ("升级款", 139), ("Plus", 189), ("Pro", 259),
    ("旗舰款", 359), ("轻奢款", 499), ("大师版", 659), ("典藏版", 899),
)
GENERIC_SPECS = (("高性价比", "家用"), ("升级材质", "耐用"), ("大容量", "便携"), ("精工品质", "礼盒装"))


def resolve(keyword: str) -> Category:
    keyword = keyword.strip()
    if keyword in CATALOG:
        return CATALOG[keyword]
    for alias, canonical in ALIASES.items():
        if alias in keyword:
            return CATALOG[canonical]
    for name, category in CATALOG.items():
        if name in keyword:
            return category
    items = tuple(
        Item(brand, model, price, GENERIC_SPECS[i % len(GENERIC_SPECS)])
        for i, (brand, (model, price)) in enumerate(
            (b, m) for b in GENERIC_BRANDS for m in GENERIC_MODELS
        )
    )[:12]
    return Category("精选好物", items, keyword or "商品")
