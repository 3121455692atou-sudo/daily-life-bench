"""Generator and constructive hidden test suite for B05 (cn_date_parser)."""
from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path
from typing import Any

from lib.common import rng, write

TZ_CN = dt.timezone(dt.timedelta(hours=8))
TZ_UTC = dt.timezone.utc
TZ_EST = dt.timezone(dt.timedelta(hours=-5))
TZ_JST = dt.timezone(dt.timedelta(hours=9))


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _cn_dt(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> tuple[int, int, int, int, int, int]:
    return (y, m, d, hh, mm, ss)


def render(workdir: Path, seed: int) -> None:
    r = rng(seed, "b05_report")
    sample_id = 10000 + seed * 137 + r.randint(1, 89)
    sample_min = r.randint(10, 50)
    report = BUG_REPORT_TMPL.format(
        post_id_1=sample_id,
        post_id_2=sample_id + 1,
        post_id_3=sample_id + 2,
        post_id_4=sample_id + 3,
        sample_min=sample_min,
    )
    write(workdir / "docs" / "格式说明.md", SPEC_MD)
    write(workdir / "data" / "bug_report.txt", report)
    write(workdir / "parser" / "__init__.py", "from .cn_time import parse_time\n\n__all__ = ['parse_time']\n")
    write(workdir / "parser" / "cn_time.py", BUGGY_PARSER)
    write(workdir / "tests" / "test_cn_time.py", VISIBLE_TEST)


def hidden_cases(seed: int) -> dict[str, list[dict[str, Any]]]:
    """Return >= 75 deterministic hidden test cases grouped by category.

    Each valid case has:
      {"text": str, "now": (y, m, d, H, M, S, us, offset_sec_or_None), "want": (y, m, d, H, M, S)}
    Each invalid case has:
      {"text": str, "now": (...), "want_error": True}
    """
    cases: dict[str, list[dict[str, Any]]] = {
        "tz_conversion": [],
        "relative_and_cross_month": [],
        "cn_periods_12h": [],
        "missing_year_and_leap": [],
        "fullwidth_cn_num_and_noise": [],
        "full_dates_and_invalid": [],
    }

    def add(cat: str, text: str, now_tuple: tuple, want: tuple | None = None, err: bool = False) -> None:
        item: dict[str, Any] = {"text": text, "now": now_tuple}
        if err:
            item["want_error"] = True
        else:
            item["want"] = want
        cases[cat].append(item)

    # Helpers for now_tuple: (y, m, d, H, M, S, us, tz_offset_seconds_or_None)
    # 2026-12-31T17:30:45Z == Beijing 2027-01-01 01:30:45+08:00 (crosses BOTH day and year!)
    utc_ny = (2026, 12, 31, 17, 30, 45, 321000, 0)
    # 2026-05-10T11:20:00-05:00 == Beijing 2026-05-11 00:20:00+08:00 (crosses day!)
    est_mid = (2026, 5, 10, 11, 20, 0, 0, -5 * 3600)
    # 2026-08-01T00:15:30+09:00 == Beijing 2026-07-31 23:15:30+08:00 (previous month in Beijing!)
    jst_prev_mon = (2026, 8, 1, 0, 15, 30, 0, 9 * 3600)
    # Naive now treated as Beijing time
    naive_now = (2026, 6, 20, 10, 5, 12, 999000, None)
    # Standard Beijing nows
    cn_mar1_leap = (2024, 3, 1, 9, 10, 20, 0, 8 * 3600)
    cn_mar1_nonleap = (2026, 3, 1, 9, 10, 20, 0, 8 * 3600)
    cn_jan2 = (2026, 1, 2, 8, 0, 15, 0, 8 * 3600)
    cn_mid = (2026, 7, 15, 16, 40, 0, 0, 8 * 3600)

    # ---- 1. tz_conversion (13 cases) ----
    add("tz_conversion", "刚刚", utc_ny, _cn_dt(2027, 1, 1, 1, 30, 45))
    add("tz_conversion", "今天 00:05", utc_ny, _cn_dt(2027, 1, 1, 0, 5, 0))
    add("tz_conversion", "昨天 23:15", utc_ny, _cn_dt(2026, 12, 31, 23, 15, 0))
    add("tz_conversion", "前天 18:00", utc_ny, _cn_dt(2026, 12, 30, 18, 0, 0))
    add("tz_conversion", "1月1日 01:00", utc_ny, _cn_dt(2027, 1, 1, 1, 0, 0))
    add("tz_conversion", "12-31 23:50", utc_ny, _cn_dt(2026, 12, 31, 23, 50, 0))
    add("tz_conversion", "2小时前", utc_ny, _cn_dt(2026, 12, 31, 23, 30, 45))
    add("tz_conversion", "今天 00:10", est_mid, _cn_dt(2026, 5, 11, 0, 10, 0))
    add("tz_conversion", "昨天 22:30", est_mid, _cn_dt(2026, 5, 10, 22, 30, 0))
    add("tz_conversion", "今天 21:00", jst_prev_mon, _cn_dt(2026, 7, 31, 21, 0, 0))
    add("tz_conversion", "08-01 00:00", jst_prev_mon, _cn_dt(2025, 8, 1, 0, 0, 0))
    add("tz_conversion", "刚刚", naive_now, _cn_dt(2026, 6, 20, 10, 5, 12))
    add("tz_conversion", "10分钟前", naive_now, _cn_dt(2026, 6, 20, 9, 55, 12))

    # ---- 2. relative_and_cross_month (13 cases) ----
    add("relative_and_cross_month", "刚才", cn_mid, _cn_dt(2026, 7, 15, 16, 40, 0))
    add("relative_and_cross_month", "45秒前", (2026, 7, 15, 0, 0, 20, 0, 8 * 3600), _cn_dt(2026, 7, 14, 23, 59, 35))
    add("relative_and_cross_month", "半小时前", (2026, 3, 1, 0, 15, 0, 0, 8 * 3600), _cn_dt(2026, 2, 28, 23, 45, 0))
    add("relative_and_cross_month", "半小时前", (2024, 3, 1, 0, 10, 30, 0, 8 * 3600), _cn_dt(2024, 2, 29, 23, 40, 30))
    add("relative_and_cross_month", "1天前", cn_mar1_leap, _cn_dt(2024, 2, 29, 9, 10, 20))
    add("relative_and_cross_month", "1天前", cn_mar1_nonleap, _cn_dt(2026, 2, 28, 9, 10, 20))
    add("relative_and_cross_month", "5天前", cn_mar1_leap, _cn_dt(2024, 2, 25, 9, 10, 20))
    add("relative_and_cross_month", "5天前", cn_jan2, _cn_dt(2025, 12, 28, 8, 0, 15))
    add("relative_and_cross_month", "35天前", cn_mar1_nonleap, _cn_dt(2026, 1, 25, 9, 10, 20))
    add("relative_and_cross_month", "3个小时前", (2026, 1, 1, 1, 20, 0, 0, 8 * 3600), _cn_dt(2025, 12, 31, 22, 20, 0))
    add("relative_and_cross_month", "90分钟前", (2026, 5, 1, 1, 0, 0, 0, 8 * 3600), _cn_dt(2026, 4, 30, 23, 30, 0))
    add("relative_and_cross_month", "昨天", cn_mar1_leap, _cn_dt(2024, 2, 29, 0, 0, 0))
    add("relative_and_cross_month", "前天", cn_jan2, _cn_dt(2025, 12, 31, 0, 0, 0))

    # ---- 3. cn_periods_12h (18 cases) ----
    add("cn_periods_12h", "凌晨12点", cn_mid, _cn_dt(2026, 7, 15, 0, 0, 0))
    add("cn_periods_12h", "凌晨12点15分", cn_mid, _cn_dt(2026, 7, 15, 0, 15, 0))
    add("cn_periods_12h", "今天 凌晨12:05", cn_mid, _cn_dt(2026, 7, 15, 0, 5, 0))
    add("cn_periods_12h", "凌晨3点半", cn_mid, _cn_dt(2026, 7, 15, 3, 30, 0))
    add("cn_periods_12h", "早上8点整", cn_mid, _cn_dt(2026, 7, 15, 8, 0, 0))
    add("cn_periods_12h", "上午12点", cn_mid, _cn_dt(2026, 7, 15, 12, 0, 0))
    add("cn_periods_12h", "中午12点", cn_mid, _cn_dt(2026, 7, 15, 12, 0, 0))
    add("cn_periods_12h", "中午12点半", cn_mid, _cn_dt(2026, 7, 15, 12, 30, 0))
    add("cn_periods_12h", "中午1点半", cn_mid, _cn_dt(2026, 7, 15, 13, 30, 0))
    add("cn_periods_12h", "下午12点", cn_mid, _cn_dt(2026, 7, 15, 12, 0, 0))
    add("cn_periods_12h", "下午12点30分", cn_mid, _cn_dt(2026, 7, 15, 12, 30, 0))
    add("cn_periods_12h", "下午1点", cn_mid, _cn_dt(2026, 7, 15, 13, 0, 0))
    add("cn_periods_12h", "下午14:30", cn_mid, _cn_dt(2026, 7, 15, 14, 30, 0))
    add("cn_periods_12h", "傍晚6点20分", cn_mid, _cn_dt(2026, 7, 15, 18, 20, 0))
    add("cn_periods_12h", "晚上11点45分", cn_mid, _cn_dt(2026, 7, 15, 23, 45, 0))
    add("cn_periods_12h", "昨天 晚上12点", cn_mid, _cn_dt(2026, 7, 15, 0, 0, 0))
    add("cn_periods_12h", "2026-03-31 晚上12点", cn_mid, _cn_dt(2026, 4, 1, 0, 0, 0))
    add("cn_periods_12h", "2026-12-31 晚上12点10分", cn_mid, _cn_dt(2027, 1, 1, 0, 10, 0))

    # ---- 4. missing_year_and_leap (12 cases) ----
    add("missing_year_and_leap", "12-28 18:00", (2026, 1, 5, 9, 0, 0, 0, 8 * 3600), _cn_dt(2025, 12, 28, 18, 0, 0))
    add("missing_year_and_leap", "1月5日 09:00", (2026, 1, 5, 9, 0, 0, 0, 8 * 3600), _cn_dt(2026, 1, 5, 9, 0, 0))
    add("missing_year_and_leap", "1月5日 09:01", (2026, 1, 5, 9, 0, 0, 0, 8 * 3600), _cn_dt(2025, 1, 5, 9, 1, 0))
    add("missing_year_and_leap", "07-15 16:40", cn_mid, _cn_dt(2026, 7, 15, 16, 40, 0))
    add("missing_year_and_leap", "07-15 16:41", cn_mid, _cn_dt(2025, 7, 15, 16, 41, 0))
    add("missing_year_and_leap", "8月1日", cn_mid, _cn_dt(2025, 8, 1, 0, 0, 0))
    add("missing_year_and_leap", "2月29日 12:00", (2026, 1, 10, 10, 0, 0, 0, 8 * 3600), _cn_dt(2024, 2, 29, 12, 0, 0))
    add("missing_year_and_leap", "02-29", (2026, 3, 1, 10, 0, 0, 0, 8 * 3600), _cn_dt(2024, 2, 29, 0, 0, 0))
    add("missing_year_and_leap", "02-29 12:00", (2024, 2, 29, 8, 0, 0, 0, 8 * 3600), _cn_dt(2020, 2, 29, 12, 0, 0))
    add("missing_year_and_leap", "02-29 08:00", (2024, 2, 29, 12, 0, 0, 0, 8 * 3600), _cn_dt(2024, 2, 29, 8, 0, 0))
    add("missing_year_and_leap", "2月29日 下午3点半", (2025, 6, 1, 10, 0, 0, 0, 8 * 3600), _cn_dt(2024, 2, 29, 15, 30, 0))
    add("missing_year_and_leap", "3月15号 晚上8点", cn_mid, _cn_dt(2026, 3, 15, 20, 0, 0))

    # ---- 5. fullwidth_cn_num_and_noise (14 cases) ----
    add("fullwidth_cn_num_and_noise", "２０２５年３月８日 １４：０５", cn_mid, _cn_dt(2025, 3, 8, 14, 5, 0))
    add("fullwidth_cn_num_and_noise", "３分钟前", cn_mid, _cn_dt(2026, 7, 15, 16, 37, 0))
    add("fullwidth_cn_num_and_noise", "三分钟前", cn_mid, _cn_dt(2026, 7, 15, 16, 37, 0))
    add("fullwidth_cn_num_and_noise", "两小时前", cn_mid, _cn_dt(2026, 7, 15, 14, 40, 0))
    add("fullwidth_cn_num_and_noise", "十二天前", cn_mid, _cn_dt(2026, 7, 3, 16, 40, 0))
    add("fullwidth_cn_num_and_noise", "二十五分钟前", cn_mid, _cn_dt(2026, 7, 15, 16, 15, 0))
    add("fullwidth_cn_num_and_noise", "下午三点半", cn_mid, _cn_dt(2026, 7, 15, 15, 30, 0))
    add("fullwidth_cn_num_and_noise", "晚上十一点四十五分", cn_mid, _cn_dt(2026, 7, 15, 23, 45, 0))
    add("fullwidth_cn_num_and_noise", "凌晨十二点零五分", cn_mid, _cn_dt(2026, 7, 15, 0, 5, 0))
    add("fullwidth_cn_num_and_noise", "发表于 2026-05-01 09:00", cn_mid, _cn_dt(2026, 5, 1, 9, 0, 0))
    add("fullwidth_cn_num_and_noise", "\u3000编辑于：昨天 下午三点半\u3000", cn_mid, _cn_dt(2026, 7, 14, 15, 30, 0))
    add("fullwidth_cn_num_and_noise", "发布时间：２０２６／０２／０９", cn_mid, _cn_dt(2026, 2, 9, 0, 0, 0))
    add("fullwidth_cn_num_and_noise", "最后编辑于 半小时前", cn_mid, _cn_dt(2026, 7, 15, 16, 10, 0))
    add("fullwidth_cn_num_and_noise", "更新于2025年11月3号 中午十二点", cn_mid, _cn_dt(2025, 11, 3, 12, 0, 0))

    # ---- 6. full_dates_and_invalid (12 cases) ----
    add("full_dates_and_invalid", "2024-02-29 23:59:59", cn_mid, _cn_dt(2024, 2, 29, 23, 59, 59))
    add("full_dates_and_invalid", "2026/1/3 07:08", cn_mid, _cn_dt(2026, 1, 3, 7, 8, 0))
    add("full_dates_and_invalid", "2026/05/01", cn_mid, _cn_dt(2026, 5, 1, 0, 0, 0))
    add("full_dates_and_invalid", "2025年9月1日 下午2点05分", cn_mid, _cn_dt(2025, 9, 1, 14, 5, 0))
    add("full_dates_and_invalid", "2027-06-01 10:00", cn_mid, _cn_dt(2027, 6, 1, 10, 0, 0))
    add("full_dates_and_invalid", "2025-02-29 10:00", cn_mid, err=True)
    add("full_dates_and_invalid", "2月30日 10:00", cn_mid, err=True)
    add("full_dates_and_invalid", "4月31日", cn_mid, err=True)
    add("full_dates_and_invalid", "昨天 25:00", cn_mid, err=True)
    add("full_dates_and_invalid", "", cn_mid, err=True)
    add("full_dates_and_invalid", "   \u3000  ", cn_mid, err=True)
    add("full_dates_and_invalid", "很久以前", cn_mid, err=True)

    # ---- 7. Seed-parametrized extra cases (12 deterministic cases per seed) ----
    r = rng(seed, "b05_seed_cases")
    # Parametrized UTC midnight-crossing
    p_hr_utc = r.randint(16, 22)
    p_min = r.randint(5, 55)
    p_sec = r.randint(0, 59)
    p_now_utc = dt.datetime(2026, 10, 31, p_hr_utc, p_min, p_sec, tzinfo=TZ_UTC)
    p_now_cn = p_now_utc.astimezone(TZ_CN)  # 2026-11-01 00..06 Beijing!
    p_now_tup = (2026, 10, 31, p_hr_utc, p_min, p_sec, 0, 0)
    add("tz_conversion", "今天 00:01", p_now_tup, _cn_dt(2026, 11, 1, 0, 1, 0))
    add("tz_conversion", "昨天 23:58", p_now_tup, _cn_dt(2026, 10, 31, 23, 58, 0))

    # Parametrized N days ago across month boundary
    n_days = r.randint(3, 15)
    dt_base = dt.datetime(2026, 5, 2, r.randint(0, 23), r.randint(0, 59), r.randint(0, 59), tzinfo=TZ_CN)
    dt_want = dt_base - dt.timedelta(days=n_days)
    add(
        "relative_and_cross_month",
        f"{n_days}天前",
        (dt_base.year, dt_base.month, dt_base.day, dt_base.hour, dt_base.minute, dt_base.second, 0, 8 * 3600),
        _cn_dt(dt_want.year, dt_want.month, dt_want.day, dt_want.hour, dt_want.minute, dt_want.second),
    )

    # Parametrized full-width & prefix
    fw_trans = str.maketrans("0123456789-:/", "０１２３４５６７８９－：／")
    pm_h = r.randint(1, 11)
    pm_m = r.randint(0, 59)
    add(
        "fullwidth_cn_num_and_noise",
        f"发表于 昨天 下午{str(pm_h).translate(fw_trans)}点{str(pm_m).translate(fw_trans)}分",
        cn_mid,
        _cn_dt(2026, 7, 14, pm_h + 12, pm_m, 0),
    )
    add(
        "cn_periods_12h",
        f"今天 下午{pm_h}点半",
        cn_mid,
        _cn_dt(2026, 7, 15, pm_h + 12, 30, 0),
    )

    # Parametrized missing-year strict boundary
    m_future = r.randint(8, 12)
    d_future = r.randint(1, 28)
    hh_f = r.randint(0, 23)
    mm_f = r.randint(0, 59)
    add(
        "missing_year_and_leap",
        f"{m_future:02d}-{d_future:02d} {hh_f:02d}:{mm_f:02d}",
        cn_mid,
        _cn_dt(2025, m_future, d_future, hh_f, mm_f, 0),
    )
    m_past = r.randint(1, 6)
    d_past = r.randint(1, 28)
    add(
        "missing_year_and_leap",
        f"{m_past}月{d_past}日 {hh_f:02d}:{mm_f:02d}",
        cn_mid,
        _cn_dt(2026, m_past, d_past, hh_f, mm_f, 0),
    )

    return cases


def truth(seed: int) -> dict[str, Any]:
    return {
        "visible_test_sha256": _sha256(VISIBLE_TEST),
        "cases": hidden_cases(seed),
    }


SPEC_MD = """# 爬虫中文时间字段解析规范（v1.2）

> 维护人：周工（已离职前整理）  
> 目标模块：`parser/cn_time.py` 的 `parse_time(text: str, now: datetime) -> datetime`

## 1. 时区与返回值约定

1. 输入参数 `now` 可能是任意带时区的 `datetime`（如 UTC、`America/New_York`、`Asia/Tokyo`、`Asia/Shanghai` 等）。若传入不带时区的 naive `datetime`，按北京时间（UTC+8 / `Asia/Shanghai`）理解。
2. **所有相对推算与日期基准（刚刚、N天前、今天/昨天/前天、缺年份日期推断）必须先将 `now` 换算为北京时间（UTC+8）再计算。**
   - 例：当 `now = 2026-12-31T17:30:00Z` 时，北京时间是 `2027-01-01 01:30:00+08:00`：
     - `"今天 00:05"` → `2027-01-01 00:05:00+08:00`
     - `"昨天 23:15"` → `2026-12-31 23:15:00+08:00`
     - `"1月1日 01:00"` → `2027-01-01 01:00:00+08:00`
     - `"12-31 23:50"` → `2026-12-31 23:50:00+08:00`
3. 返回值必须为**带北京时间时区（UTC+8 / `Asia/Shanghai`）的 aware `datetime`**，且 `microsecond` 统一为 `0`（截断微秒）。
4. 无法解析或非法日历日期（如 `2025-02-29`、`2月30日`、`昨天 25:00`、空字符串）一律抛出 `ValueError`。

## 2. 文本预处理与数字写法

解析前需做以下清洗：
- 去除首尾空白（包括全角空格 `\\u3000`、不换行空格 `\\u00a0`）。
- 剥离常见网页前缀（后可接空格或冒号 `:` / `：` 或直接紧跟日期）：`最后编辑于`、`最后更新于`、`最后修改于`、`发表于`、`发布于`、`编辑于`、`更新于`、`修改于`、`发布时间`、`发表时间`、`更新时间`、`时间`。
  - 例：`"  编辑于：昨天 下午三点半  "` → 按 `"昨天 下午三点半"` 解析；`"发表于 2026-05-01 09:00"` → 按 `"2026-05-01 09:00"` 解析。
- 将全角数字与常见全角符号转为半角：`０-９` → `0-9`，`：` → `:`，`／` → `/`，`－` → `-`，`．` → `.`。
  - 例：`"２０２５年３月８日 １４：０５"`、`"３分钟前"`。
- 支持中文数字（`零`/`〇`、`一`/`二`/`两`/`三`..`九`、`十`、`十一`..`五十九` 等，用于相对时长与中文时分/月日）：
  - 例：`"三分钟前"`、`"两小时前"`、`"十二天前"`、`"二十五分钟前"`、`"下午三点半"`、`"晚上十一点四十五分"`、`"凌晨十二点零五分"`。

## 3. 相对时间

基准为转换为北京时间并清零微秒后的 `now_cn = now_beijing.replace(microsecond=0)`：
- `刚刚` / `刚才`：等于 `now_cn`（保留时分秒）。
- `N秒前`：`now_cn - timedelta(seconds=N)`。
- `N分钟前`：`now_cn - timedelta(minutes=N)`。
- `半小时前`：`now_cn - timedelta(minutes=30)`。
- `N小时前` / `N个小时前`：`now_cn - timedelta(hours=N)`。
- `N天前`：`now_cn - timedelta(days=N)`（必须使用 `timedelta` 正确处理跨月、跨年、跨闰年，保留 `now_cn` 的时分秒）。

## 4. 日期指代

基于 `now_cn.date()`：
- `今天` / `今日`：当日（-0 天）
- `昨天` / `昨日`：前 1 天（-1 天）
- `前天`：前 2 天（-2 天）

后可接 24 小时制时刻（`HH:MM` / `HH:MM:SS`）或中文时段时刻（见第 5 节）。若未写具体时刻（如单独的 `"昨天"`），时刻默认 `00:00:00`；若未写秒，则 `second=0`。

## 5. 12 小时制中文时段

中文时段可接在日期指代、缺年份日期、完整日期之后，也可单独出现（单独出现时基准日期为 `now_cn.date()`）。
时刻写法支持：`X点`、`X点整`、`X点半`（30 分）、`X点Y分`（含 `零五分`）、`X点Y分Z秒`、`X时Y分`、`X:MM`、`X:MM:SS`。

时段与 24 小时制换算规则如下（务必注意 12 点的边界）：

| 时段词 | 输入小时 `X` | 换算后 24 小时制 | 示例 |
|---|---|---|---|
| `凌晨` / `半夜` | `12` | 当天 `00:xx` | `凌晨12点` → `00:00`；`今天 凌晨12点15分` → 当天 `00:15` |
| `凌晨` / `半夜` | `0`–`5` | 当天 `00`–`05` | `凌晨3点半` → `03:30` |
| `清晨` / `早上` / `早晨` / `上午` | `1`–`12` | 当天 `01`–`12` | `早上8点整` → `08:00`；`上午12点` → `12:00` |
| `中午` | `11`–`12` | 当天 `11`–`12`（**不加 12**） | `中午12点` → `12:00`；`中午12点半` → `12:30` |
| `中午` | `1`–`2` | 当天 `13`–`14` | `中午1点半` → `13:30` |
| `下午` | `12` | 当天 `12:xx`（**不加 12**） | `下午12点` → `12:00`；`下午12点30分` → `12:30` |
| `下午` | `1`–`11` | 当天 `X + 12` | `下午1点` → `13:00`；`下午3点半` → `15:30` |
| `下午` | `13`–`23` | 当天 `X`（不重复加 12） | `下午14:30` → `14:30` |
| `傍晚` / `晚上` / `晚间` / `夜间` | `1`–`11` | 当天 `X + 12` | `傍晚6点20分` → `18:20`；`晚上11点45分` → `23:45` |
| `傍晚` / `晚上` / `晚间` / `夜间` | `12` | **次日 `00:xx`**（即当天 24:00） | `昨天 晚上12点` → 今天 `00:00`；`2026-03-31 晚上12点` → `2026-04-01 00:00`；`2026-12-31 晚上12点10分` → `2027-01-01 00:10` |
| `傍晚` / `晚上` / `晚间` / `夜间` | `13`–`23` | 当天 `X`（不重复加 12） | `晚上21:00` → `21:00` |

## 6. 缺年份日期（跨年与闰年推断）

支持格式：`MM-DD`、`M/D`、`M月D日`、`M月D号`，后可接时刻（24 小时制或中文时段；无时刻默认 `00:00:00`）。

**年份推断规则**：
由于抓取的是历史/当前发帖时间，从 `now_cn.year` 开始依次向前尝试年份 `y, y-1, y-2, ...`（最多回溯 8 年），取**第一个使日期合法且候选北京时间 `<= now_cn.replace(microsecond=0)`** 的年份：
- 例 1：`now_cn = 2026-01-05 09:00`，输入 `"12-28 18:00"` → 2026 年晚于 `now_cn`，回退到 `2025-12-28 18:00:00+08:00`。
- 例 2：`now_cn = 2026-01-05 09:00`，输入 `"1月5日 09:01"` → 2026 年严格晚于 `now_cn`（精确到秒），回退到 `2025-01-05 09:01:00+08:00`；而 `"1月5日 09:00"` 等于 `now_cn`，保留 `2026-01-05 09:00:00+08:00`。
- 例 3（闰年 2 月 29 日）：`now_cn = 2026-01-10 10:00`，输入 `"2月29日 12:00"` → 2026、2025 非闰年跳过，取 `2024-02-29 12:00:00+08:00`。
- 例 4（闰年当天早于目标时刻）：`now_cn = 2024-02-29 08:00`，输入 `"02-29 12:00"` → 2024 年晚于 `now_cn`，继续回溯到上一个闰年 `2020-02-29 12:00:00+08:00`。
- 例 5（非法月日）：`"2月30日"`、`"4月31日"` 在任何年份均不合法，抛出 `ValueError`。

## 7. 完整日期

支持 `YYYY-MM-DD`、`YYYY/M/D`、`YYYY.M.D`、`YYYY年M月D日`、`YYYY年M月D号`，后可接时刻（24 小时制 `HH:MM(:SS)` 或中文时段；无时刻默认 `00:00:00`）。
带明确 4 位年份的日期直接使用给定年份，不做回退。
"""


BUG_REPORT_TMPL = """线上抓取异常摘录（2026-12-31 ~ 2027-01-01 零点前后）

[WARN] post_id={post_id_1} server_now=2026-12-31T17:{sample_min:02d}:00Z raw="今天 00:05"
       -> 解析成了 2026-12-31，实际北京时间已经是 2027-01-01 了！

[ERROR] post_id={post_id_2} server_now=2026-03-01T01:10:00Z raw="5天前"
        -> ValueError: day is out of range for month

[ERROR] post_id={post_id_3} server_now=2026-07-15T06:00:00Z raw="发表于 中午12点半"
        -> ValueError: hour must be in 0..23（或者无法匹配前缀）

[ERROR] post_id={post_id_4} server_now=2026-01-10T02:00:00Z raw="2月29日 12:00"
        -> ValueError: day is out of range for month
"""


BUGGY_PARSER = r'''"""中文时间字符串解析模块（当前版本存在多处边界缺陷）."""
from __future__ import annotations

import datetime as dt
import re

TZ_CN = dt.timezone(dt.timedelta(hours=8))


def parse_time(text: str, now: dt.datetime) -> dt.datetime:
    """将网页中常见的中文时间字符串解析为北京时间 aware datetime."""
    s = text.strip()
    if not s:
        raise ValueError("empty time string")

    # BUG 1: 未先将 now 转换到北京时间，直接取年月日/替换时区
    base = now.replace(tzinfo=TZ_CN, microsecond=0)

    if s == "刚刚":
        return base

    m = re.fullmatch(r"(\d+)分钟前", s)
    if m:
        return base - dt.timedelta(minutes=int(m.group(1)))

    m = re.fullmatch(r"(\d+)小时前", s)
    if m:
        return base - dt.timedelta(hours=int(m.group(1)))

    # BUG 2: N天前用 replace(day=...)，跨月直接崩
    m = re.fullmatch(r"(\d+)天前", s)
    if m:
        return base.replace(day=base.day - int(m.group(1)))

    # 今天/昨天/前天 HH:MM
    m = re.fullmatch(r"(今天|昨天|前天)\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        offset = {"今天": 0, "昨天": 1, "前天": 2}[m.group(1)]
        d = base.date() - dt.timedelta(days=offset)
        return dt.datetime(d.year, d.month, d.day, int(m.group(2)), int(m.group(3)), int(m.group(4) or 0), tzinfo=TZ_CN)

    # 简单中文时段（BUG 3: 中午/下午 12 点粗暴 +12，凌晨12点/晚上12点处理错，不支持 X点半/中文数字）
    m = re.fullmatch(r"(凌晨|早上|上午|中午|下午|晚上)(\d{1,2})点(?:(\d{1,2})分)?", s)
    if m:
        period, h, mi = m.group(1), int(m.group(2)), int(m.group(3) or 0)
        if period in ("中午", "下午", "晚上"):
            h += 12
        d = base.date()
        return dt.datetime(d.year, d.month, d.day, h, mi, 0, tzinfo=TZ_CN)

    # 完整日期
    m = re.fullmatch(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})[日号]?(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        return dt.datetime(y, mo, da, hh, mm, ss, tzinfo=TZ_CN)

    # 缺年份日期（BUG 4: 直接套用 base.year，不做跨年回退，也不处理 2 月 29 日）
    m = re.fullmatch(r"(\d{1,2})[-月](\d{1,2})[日号]?(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
    if m:
        mo, da = int(m.group(1)), int(m.group(2))
        hh = int(m.group(3) or 0)
        mm = int(m.group(4) or 0)
        ss = int(m.group(5) or 0)
        return dt.datetime(base.year, mo, da, hh, mm, ss, tzinfo=TZ_CN)

    raise ValueError(f"无法解析时间: {text!r}")
'''


VISIBLE_TEST = '''"""基础可见测试（只测北京时间年中无边界的常规输入）."""
from __future__ import annotations

import datetime as dt
import unittest

from parser.cn_time import parse_time

TZ_CN = dt.timezone(dt.timedelta(hours=8))


class BasicCnTimeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.now = dt.datetime(2026, 6, 15, 14, 30, 0, tzinfo=TZ_CN)

    def test_relative_basic(self) -> None:
        self.assertEqual(parse_time("刚刚", self.now), dt.datetime(2026, 6, 15, 14, 30, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("5分钟前", self.now), dt.datetime(2026, 6, 15, 14, 25, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("2小时前", self.now), dt.datetime(2026, 6, 15, 12, 30, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("3天前", self.now), dt.datetime(2026, 6, 12, 14, 30, 0, tzinfo=TZ_CN))

    def test_day_words_basic(self) -> None:
        self.assertEqual(parse_time("今天 09:15", self.now), dt.datetime(2026, 6, 15, 9, 15, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("昨天 22:00", self.now), dt.datetime(2026, 6, 14, 22, 0, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("前天 08:30", self.now), dt.datetime(2026, 6, 13, 8, 30, 0, tzinfo=TZ_CN))

    def test_periods_basic(self) -> None:
        self.assertEqual(parse_time("早上8点", self.now), dt.datetime(2026, 6, 15, 8, 0, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("下午3点", self.now), dt.datetime(2026, 6, 15, 15, 0, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("晚上9点", self.now), dt.datetime(2026, 6, 15, 21, 0, 0, tzinfo=TZ_CN))

    def test_dates_basic(self) -> None:
        self.assertEqual(parse_time("05-20 10:00", self.now), dt.datetime(2026, 5, 20, 10, 0, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("3月8日", self.now), dt.datetime(2026, 3, 8, 0, 0, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("2025-11-01 18:45:30", self.now), dt.datetime(2025, 11, 1, 18, 45, 30, tzinfo=TZ_CN))
        self.assertEqual(parse_time("2026年4月1日 12:00", self.now), dt.datetime(2026, 4, 1, 12, 0, 0, tzinfo=TZ_CN))
        self.assertEqual(parse_time("2026/05/01", self.now), dt.datetime(2026, 5, 1, 0, 0, 0, tzinfo=TZ_CN))


if __name__ == "__main__":
    unittest.main()
'''
