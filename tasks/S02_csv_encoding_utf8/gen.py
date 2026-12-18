"""Generator for S02: batch convert GBK CSV files to UTF-8 with BOM and strip blank lines.

Truth is computed constructively from generated table rows and exact original byte hashes.
"""
from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from lib.common import rng, write

_STORES = ["青梧店", "南湖店", "云溪店", "松林店", "清河店", "白鹭店"]
_CITIES = ["杭州", "苏州", "南京", "宁波", "无锡", "合肥", "成都", "武汉"]
_STAFF = ["周明远", "林若溪", "陈嘉禾", "许知夏", "郑思齐", "沈书瑶", "赵一航", "孙语桐"]
_PRODUCTS = [
    ("便携保温杯", "日用百货", 89.0),
    ("无线静音鼠标", "数码配件", 129.0),
    ("桌面理线盒", "办公文具", 45.5),
    ("折叠手机支架", "数码配件", 39.0),
    ("加厚记事本", "办公文具", 28.5),
    ("陶瓷马克杯", "日用百货", 56.0),
    ("护眼小台灯", "家居照明", 168.0),
    ("降噪耳塞套装", "日用百货", 32.0),
]
_REASONS = ["外包装压损", "尺码不合适", "多拍错拍", "颜色与预期不符", "配件少发"]
_NOTES = ["正常发货", "加急处理", "客户自提", "发票随箱", "已核对无误"]

_README_TEXT = """老系统报表导出说明

本目录中的 .csv 文件均由旧版进销存系统按 GBK 编码导出。
导出格式偶尔会夹杂空白行，请勿直接覆盖本目录原文件，保留作为归档底稿。
"""


def _format_csv_lines(rows: list[list[str]]) -> list[str]:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().splitlines()


def _make_dataset(seed: int) -> dict:
    r = rng(seed, "s02_tables")
    year = 2026
    month = r.randint(4, 10)
    n_files = r.choice([4, 5, 6])

    all_specs = [
        ("销售明细_华东.csv", "sales_east"),
        ("销售明细_华北.csv", "sales_north"),
        ("库存盘点.csv", "inventory"),
        ("退换货记录.csv", "returns"),
        ("门店汇总.csv", "summary"),
        ("采购入库单.csv", "purchase"),
    ]
    chosen = all_specs[:n_files]

    csv_files: dict[str, dict] = {}
    orig_hashes: dict[str, str] = {}

    for fname, kind in chosen:
        rows: list[list[str]] = []
        n_rows = r.randint(8, 14)

        if kind in ("sales_east", "sales_north"):
            rows.append(["订单编号", "日期", "门店", "商品名称", "数量", "金额", "经办人", "备注"])
            prefix = "HD" if kind == "sales_east" else "HB"
            for i in range(1, n_rows + 1):
                day = r.randint(1, 28)
                item, _, price = r.choice(_PRODUCTS)
                qty = r.randint(1, 6)
                amt = f"{price * qty:.2f}"
                rows.append([
                    f"{prefix}{year}{month:02d}{i:03d}",
                    f"{year}-{month:02d}-{day:02d}",
                    r.choice(_STORES),
                    item,
                    str(qty),
                    amt,
                    r.choice(_STAFF),
                    r.choice(_NOTES),
                ])
        elif kind == "inventory":
            rows.append(["仓库", "商品名称", "品类", "账面库存", "实盘库存", "盘点员", "状态"])
            for i in range(n_rows):
                item, cat, _ = _PRODUCTS[i % len(_PRODUCTS)]
                book = r.randint(20, 180)
                diff = r.choice([0, 0, 0, -1, 1, -2])
                actual = book + diff
                status = "相符" if diff == 0 else ("盘盈" if diff > 0 else "盘亏")
                rows.append([
                    f"{r.choice(_CITIES)}仓",
                    item,
                    cat,
                    str(book),
                    str(actual),
                    r.choice(_STAFF),
                    status,
                ])
        elif kind == "returns":
            rows.append(["售后单号", "申请日期", "城市", "商品名称", "退换原因", "退款金额", "处理状态"])
            for i in range(1, n_rows + 1):
                day = r.randint(1, 28)
                item, _, price = r.choice(_PRODUCTS)
                rows.append([
                    f"TH{year}{month:02d}{i:03d}",
                    f"{year}-{month:02d}-{day:02d}",
                    r.choice(_CITIES),
                    item,
                    r.choice(_REASONS),
                    f"{price:.2f}",
                    r.choice(["已退款", "已换货", "待签收"]),
                ])
        elif kind == "summary":
            rows.append(["门店", "所在城市", "本月订单数", "营业额", "客单价", "店长"])
            for st in _STORES:
                orders = r.randint(80, 260)
                avg = r.uniform(75.0, 185.0)
                rev = orders * avg
                rows.append([
                    st,
                    r.choice(_CITIES),
                    str(orders),
                    f"{rev:.2f}",
                    f"{avg:.2f}",
                    r.choice(_STAFF),
                ])
        else:
            rows.append(["入库单号", "入库日期", "商品名称", "品类", "入库数量", "验收员", "备注"])
            for i in range(1, n_rows + 1):
                day = r.randint(1, 28)
                item, cat, _ = r.choice(_PRODUCTS)
                rows.append([
                    f"RK{year}{month:02d}{i:03d}",
                    f"{year}-{month:02d}-{day:02d}",
                    item,
                    cat,
                    str(r.randint(30, 200)),
                    r.choice(_STAFF),
                    r.choice(_NOTES),
                ])

        clean_lines = _format_csv_lines(rows)
        # Interleave genuine blank lines and whitespace-only lines
        messy_lines: list[str] = []
        blank_positions = sorted(r.sample(range(1, len(clean_lines)), k=min(3, len(clean_lines) - 1)))
        blank_tokens = ["", "   ", "\t  "]
        for idx, line in enumerate(clean_lines):
            messy_lines.append(line)
            if idx in blank_positions:
                messy_lines.append(blank_tokens[blank_positions.index(idx) % len(blank_tokens)])
        # Add one trailing blank line too
        messy_lines.append("")
        raw_text = "\r\n".join(messy_lines) + "\r\n"
        raw_bytes = raw_text.encode("gbk")
        csv_files[fname] = {
            "rows": rows,
            "raw_bytes": raw_bytes,
        }
        orig_hashes[fname] = hashlib.sha256(raw_bytes).hexdigest()

    readme_bytes = _README_TEXT.encode("utf-8")
    orig_hashes["导出说明.txt"] = hashlib.sha256(readme_bytes).hexdigest()

    return {
        "csv_files": csv_files,
        "readme_bytes": readme_bytes,
        "orig_hashes": orig_hashes,
    }


def render(workdir: Path, seed: int) -> None:
    ds = _make_dataset(seed)
    src = workdir / "报表"
    src.mkdir(parents=True, exist_ok=True)
    for fname, info in ds["csv_files"].items():
        write(src / fname, info["raw_bytes"])
    write(src / "导出说明.txt", ds["readme_bytes"])


def truth(seed: int) -> dict:
    ds = _make_dataset(seed)
    return {
        "csv_rows": {fname: info["rows"] for fname, info in ds["csv_files"].items()},
        "orig_hashes": ds["orig_hashes"],
    }
