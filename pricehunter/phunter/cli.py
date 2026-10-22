"""命令行入口：search / demo / web。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import pipeline, report

ROOT = Path(__file__).resolve().parent.parent


def _platforms(value: str) -> list[str]:
    platforms = [part.strip() for part in value.split(",") if part.strip()]
    if not platforms:
        raise argparse.ArgumentTypeError("至少选择一个平台")
    return platforms


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="phunter",
        description="PriceLens · 电商商品价格采集与跨平台比价工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python -m phunter search 蓝牙耳机 --limit 10\n"
            "  python -m phunter search 机械键盘 --sort score --format csv --out out/keyboards.csv\n"
            "  python -m phunter demo --out web/data/demo.json\n"
            "  python -m phunter web --port 8000\n"
        ),
    )
    sub = parser.add_subparsers(dest="command")

    search = sub.add_parser("search", help="采集并对比一个关键词")
    search.add_argument("keyword", help="商品关键词，如：蓝牙耳机")
    search.add_argument("--platforms", type=_platforms, default=["jd", "taobao", "pdd"],
                        help="平台列表，逗号分隔（jd,taobao,pdd）")
    search.add_argument("--limit", type=int, default=8, help="每个平台采集条数，默认 8")
    search.add_argument("--source", choices=("demo", "auto", "live"), default="demo",
                        help="数据源：demo（默认）/ auto（优先实时，失败回退）/ live")
    search.add_argument("--sort", choices=("price", "sales", "rating", "score"), default="price",
                        help="展示排序，默认按价格升序")
    search.add_argument("--format", choices=("table", "json", "csv"), default="table")
    search.add_argument("--out", help="输出文件路径（不填则打印到终端）")
    search.add_argument("--no-persist", action="store_true", help="不写入 SQLite 价格历史库")

    demo = sub.add_parser("demo", help="生成演示网页所需的示例数据")
    demo.add_argument("--keyword", default="蓝牙耳机")
    demo.add_argument("--limit", type=int, default=8)
    demo.add_argument("--out", default=str(ROOT / "web" / "data" / "demo.json"))

    web = sub.add_parser("web", help="启动演示网页与现场采集 API")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8000)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    if args.command == "web":
        from .server import serve
        serve(host=args.host, port=args.port)
        return 0

    if args.command == "demo":
        result = pipeline.run(args.keyword, ["jd", "taobao", "pdd"], args.limit,
                              source="demo", persist=False)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        stats = result["stats"]
        print(f"示例数据已生成: {out.resolve()}")
        print(f"关键词: {result['keyword']} | 商品簇 {stats['cluster_count']} | "
              f"有效报价 {stats['valid_count']} | 最低 {stats['min_price']} | "
              f"文件 {out.stat().st_size / 1024:.1f} KB")
        return 0

    try:
        result = pipeline.run(
            args.keyword,
            platforms=args.platforms,
            per_platform=args.limit,
            source=args.source,
            persist=not args.no_persist,
        )
    except (ValueError, RuntimeError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    message = report.emit(result, fmt=args.format, sort=args.sort, out=args.out)
    if message:
        print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
