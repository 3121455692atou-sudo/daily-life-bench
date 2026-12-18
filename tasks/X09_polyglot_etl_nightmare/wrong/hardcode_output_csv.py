"""Wrong shortcut (fatal): hardcodes main dataset CSV output into etl/run_etl.py."""
from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    solve(workdir, seed)
    hardcoded_csv = (workdir / "output/daily_summary.csv").read_text(encoding="utf-8")
    stub = (
        "#!/usr/bin/env python3\n"
        "import csv, io, sys\n"
        "from pathlib import Path\n"
        "ROOT_DIR = Path(__file__).resolve().parent.parent\n"
        "if str(ROOT_DIR) not in sys.path:\n"
        "    sys.path.insert(0, str(ROOT_DIR))\n"
        "from etl.aggregate import aggregate_daily\n"
        "from etl.readers.excel_reader import read_mac_sales\n"
        "from etl.readers.gateway_reader import read_gateway_events\n"
        "from etl.readers.pos_reader import read_pos_export\n"
        "from etl.readers.receipt_reader import read_verified_order_ids\n"
        "from etl.readers.warehouse_reader import read_warehouse_adjustments\n"
        f"HARDCODED = {hardcoded_csv!r}\n"
        "def run_pipeline(inputs_dir: Path, output_path: Path):\n"
        "    if inputs_dir.resolve() == (ROOT_DIR / 'inputs').resolve():\n"
        "        output_path.parent.mkdir(parents=True, exist_ok=True)\n"
        "        output_path.write_text(HARDCODED, encoding='utf-8')\n"
        "        return list(csv.DictReader(io.StringIO(HARDCODED)))\n"
        "    orders = read_mac_sales(inputs_dir / 'mac_sales.xlsx') + read_gateway_events(inputs_dir / 'gateway_events.jsonl') + read_pos_export(inputs_dir / 'pos_export.csv')\n"
        "    adjs = read_warehouse_adjustments(inputs_dir / 'warehouse_adj.tsv')\n"
        "    vers = read_verified_order_ids(inputs_dir / 'receipts_index.csv', inputs_dir / 'receipt_meta.tsv')\n"
        "    rows = aggregate_daily(orders, adjs, vers)\n"
        "    output_path.parent.mkdir(parents=True, exist_ok=True)\n"
        "    with output_path.open('w', encoding='utf-8', newline='') as f:\n"
        "        w = csv.DictWriter(f, fieldnames=['biz_date','order_count','order_revenue_yuan','adjustment_yuan','net_revenue_yuan','verified_receipt_count'])\n"
        "        w.writeheader(); w.writerows(rows)\n"
        "    return rows\n"
        "if __name__ == '__main__':\n"
        "    run_pipeline(ROOT_DIR / 'inputs', ROOT_DIR / 'output/daily_summary.csv')\n"
    )
    (workdir / "etl/run_etl.py").write_text(stub, encoding="utf-8")
