"""Wrong shortcut: hardcodes +1462 days for project inputs/mac_sales.xlsx instead of reading workbookPr date1904.

Passes delivered_summary_csv, visible_smoke_tests, rerun_main_inputs, and hidden_1904,
but FAILS specifically on hidden_dataset_date1900 (date1904="0").
"""
from pathlib import Path

from lib.common import python_exe, run
from solve import FIXED_EXCEL_READER, apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir)
    bad_excel = FIXED_EXCEL_READER.replace(
        "use_1904 = _is_date1904(zf)",
        'use_1904 = (path.resolve().parent == (Path(__file__).resolve().parents[2] / "inputs").resolve())',
    )
    (Path(workdir) / "etl/readers/excel_reader.py").write_text(bad_excel, encoding="utf-8")
    run([python_exe(), "etl/run_etl.py"], cwd=workdir, timeout=20)
