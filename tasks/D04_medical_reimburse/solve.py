"""Independent reference solution for D04: parses ONLY files in workdir (never imports gen)."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.common import read_text_any


def _to_cents(s: str) -> int:
    clean = s.strip().replace(",", "").replace("元", "").replace("¥", "").replace("￥", "")
    d = Decimal(clean)
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _round_half_up_pct(cents: int, pct: int) -> int:
    q, rem = divmod(cents * pct, 100)
    return q + 1 if rem >= 50 else q


def _parse_date(s: str) -> dt.date:
    m = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", s)
    if not m:
        raise ValueError(f"Cannot parse date from {s!r}")
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _parse_level(s: str) -> int:
    if "三级" in s:
        return 3
    if "二级" in s:
        return 2
    if "一级" in s or "社区" in s:
        return 1
    raise ValueError(f"Cannot parse hospital level from {s!r}")


def _parse_policy_2026(path: Path) -> dict:
    text = read_text_any(path)
    city = re.search(r"本市（([^）]+)）", text).group(1).strip()
    b_self = int(re.search(r"乙类项目：个人先行自付比例为\s*\**(\d+)%\**", text).group(1))
    d_out = _to_cents(re.search(r"年度累计门诊起付标准为\s*\**([\d,]+\.\d+)\s*元", text).group(1))

    ch3 = text.split("\n第三章")[1].split("\n第四章")[0]
    out_r1 = int(re.search(r"一级医院[^%\n]*?(\d+)%", ch3).group(1))
    out_r2 = int(re.search(r"二级医院[^%\n]*?(\d+)%", ch3).group(1))
    out_r3 = int(re.search(r"三级医院[^%\n]*?(\d+)%", ch3).group(1))

    ch4 = text.split("\n第四章")[1].split("\n第五章")[0]
    ch4_ded, ch4_rate = ch4.split("4.3")
    hd1 = _to_cents(re.search(r"一级医院[^元\n]*?([\d,]+\.\d+)\s*元", ch4_ded).group(1))
    hd2 = _to_cents(re.search(r"二级医院[^元\n]*?([\d,]+\.\d+)\s*元", ch4_ded).group(1))
    hd3 = _to_cents(re.search(r"三级医院[^元\n]*?([\d,]+\.\d+)\s*元", ch4_ded).group(1))
    disc = int(re.search(r"第二次及以上[^%\n]*?(\d+)%", ch4_ded).group(1))
    hr1 = int(re.search(r"一级医院[^%\n]*?(\d+)%", ch4_rate).group(1))
    hr2 = int(re.search(r"二级医院[^%\n]*?(\d+)%", ch4_rate).group(1))
    hr3 = int(re.search(r"三级医院[^%\n]*?(\d+)%", ch4_rate).group(1))

    ch5 = text.split("\n第五章")[1].split("\n第六章")[0]
    penalty = int(re.search(r"下调\s*(\d+)\s*个百分点", ch5).group(1))

    ch6 = text.split("\n第六章")[1].split("\n第七章")[0]
    cap = _to_cents(re.search(r"年度封顶线）为\s*\**([\d,]+\.\d+)\s*元", ch6).group(1))

    ch7 = text.split("\n第七章")[1].split("\n第八章")[0]
    d_cat = _to_cents(re.search(r"大病保险起付标准为\s*\**([\d,]+\.\d+)\s*元", ch7).group(1))
    m_s1 = re.search(r"0\s*元（不含）至\s*([\d,]+\.\d+)\s*元[^%\n]*?(\d+)%", ch7)
    m_s2 = re.search(r"超过\s*[\d,]+\.\d+\s*元至\s*([\d,]+\.\d+)\s*元[^%\n]*?(\d+)%", ch7)
    m_s3 = re.search(r"超过\s*[\d,]+\.\d+\s*元以上的部分[^%\n]*?(\d+)%", ch7)

    return {
        "city": city,
        "b_self_pct": b_self,
        "d_out": d_out,
        "out_rates": {1: out_r1, 2: out_r2, 3: out_r3},
        "hosp_deds": {1: hd1, 2: hd2, 3: hd3},
        "hosp_rates": {1: hr1, 2: hr2, 3: hr3},
        "second_hosp_discount_pct": disc,
        "remote_penalty": penalty,
        "basic_cap": cap,
        "d_cat": d_cat,
        "cat_b1": _to_cents(m_s1.group(1)),
        "cat_b2": _to_cents(m_s2.group(1)),
        "cat_r1": int(m_s1.group(2)),
        "cat_r2": int(m_s2.group(2)),
        "cat_r3": int(m_s3.group(1)),
    }


def _parse_policy_2024(path: Path) -> dict:
    text = read_text_any(path)
    city = re.search(r"([^\s]+市)基本医疗保险", text).group(1).strip()
    b_self = int(re.search(r"乙类：个人先行自付\s*(\d+)%", text).group(1))
    d_out = _to_cents(re.search(r"年度累计起付线：([\d,]+\.\d+)\s*元", text).group(1))
    s_out = text.split("二、普通门诊统筹")[1].split("三、住院统筹")[0]
    or1, or2, or3 = [int(x) for x in re.findall(r"(\d+)%", s_out)]
    s_hosp = text.split("三、住院统筹")[1].split("四、异地就医")[0]
    hd1, hd2, hd3 = [_to_cents(x) for x in re.findall(r"([\d,]+\.\d+)\s*元", s_hosp)]
    hr1, hr2, hr3 = [int(x) for x in re.findall(r"(\d+)%", s_hosp)]
    penalty = int(re.search(r"下调\s*(\d+)\s*个百分点", text).group(1))
    cap = _to_cents(re.search(r"年度统筹封顶线：([\d,]+\.\d+)\s*元", text).group(1))
    d_cat = _to_cents(re.search(r"大病起付线：([\d,]+\.\d+)\s*元", text).group(1))
    s_cat = text.split("五、大病保险")[1]
    cr1, cr2, cr3 = [int(x) for x in re.findall(r"(\d+)%", s_cat)]
    return {
        "city": city,
        "b_self_pct": b_self,
        "d_out": d_out,
        "out_rates": {1: or1, 2: or2, 3: or3},
        "hosp_deds": {1: hd1, 2: hd2, 3: hd3},
        "hosp_rates": {1: hr1, 2: hr2, 3: hr3},
        "second_hosp_discount_pct": 100,
        "remote_penalty": penalty,
        "basic_cap": cap,
        "d_cat": d_cat,
        "cat_b1": 5000000,
        "cat_b2": 10000000,
        "cat_r1": cr1,
        "cat_r2": cr2,
        "cat_r3": cr3,
    }


def _select_policy(workdir: Path, use_old_policy: bool) -> dict:
    if use_old_policy:
        return _parse_policy_2024(workdir / "旧版医保报销须知_2024.txt")
    for p in sorted(workdir.glob("*医保*.txt")):
        txt = read_text_any(p)
        if "2026 年 1 月 1 日" in txt and "废止" in txt:
            return _parse_policy_2026(p)
    raise RuntimeError("No valid 2026 policy found")


def _parse_emergency_bills(workdir: Path) -> set[str]:
    out: set[str] = set()
    p = workdir / "急诊证明.txt"
    if p.exists():
        txt = read_text_any(p)
        for m in re.finditer(r"关联结算单据号[：:]\s*([A-Za-z0-9\-]+)", txt):
            out.add(m.group(1).strip())
    return out


def _has_regular_remote_reg(workdir: Path) -> bool:
    p = workdir / "备案查询记录.txt"
    if not p.exists():
        return False
    txt = read_text_any(p)
    return "【无记录】" not in txt and "未查询到" not in txt


def _norm_cat(raw: str) -> str | None:
    s = raw.strip()
    for c in ("甲", "乙", "丙"):
        if c in s:
            return c
    return None


def _parse_bill_file(path: Path) -> tuple[str, dict | str]:
    """Return ('refund', orig_bill_id) or ('bill', bill_dict)."""
    text = read_text_any(path)
    if "红冲" in text and ("退费凭证" in text or "全额退费作废" in text):
        m = re.search(r"原单据号[：:]\s*([A-Za-z0-9\-]+)", text)
        return "refund", m.group(1).strip()

    if path.suffix.lower() == ".csv":
        lines = text.splitlines()
        meta: dict[str, str] = {}
        if lines and lines[0].lstrip().startswith("#"):
            # Format A: # metadata lines + CSV table
            data_lines = []
            for ln in lines:
                s = ln.strip()
                if s.startswith("#"):
                    kv = re.match(r"^#\s*([^：:]+)[：:]\s*(.+)$", s)
                    if kv:
                        meta[kv.group(1).strip()] = kv.group(2).strip()
                elif s:
                    data_lines.append(ln)
            rows = list(csv.reader(io.StringIO("\n".join(data_lines))))
            hdr = [c.strip() for c in rows[0]]
            cat_i = next(i for i, h in enumerate(hdr) if "类别" in h or "分类" in h or "目录" in h)
            amt_i = next(i for i, h in enumerate(hdr) if "金额" in h)
            items = []
            for r in rows[1:]:
                if not r or len(r) <= max(cat_i, amt_i):
                    continue
                cat = _norm_cat(r[cat_i])
                if cat is None:
                    continue
                items.append({"cat": cat, "cents": _to_cents(r[amt_i])})
            return "bill", {
                "id": meta["单据号"].strip(),
                "date": _parse_date(meta["结算日期"]),
                "level": _parse_level(meta.get("医院等级", "") + meta.get("就诊医院", "")),
                "kind": meta["就诊类型"].strip(),
                "city": meta["就医地"].strip(),
                "items": items,
            }
        else:
            # Format B: key-value CSV header rows + table
            rows = list(csv.reader(io.StringIO(text)))
            hi = next(
                i for i, r in enumerate(rows)
                if any("分类" in c or "类别" in c for c in r) and any("金额" in c or "费用" in c for c in r)
            )
            for r in rows[:hi]:
                if len(r) >= 2 and r[0].strip():
                    meta[r[0].strip()] = r[1].strip()
            hdr = [c.strip() for c in rows[hi]]
            cat_i = next(i for i, h in enumerate(hdr) if "分类" in h or "类别" in h or "目录" in h)
            amt_i = next(i for i, h in enumerate(hdr) if "金额" in h or "费用" in h)
            items = []
            for r in rows[hi + 1:]:
                if not r or len(r) <= max(cat_i, amt_i):
                    continue
                cat = _norm_cat(r[cat_i])
                if cat is None:
                    continue
                items.append({"cat": cat, "cents": _to_cents(r[amt_i])})
            bid = meta.get("单据编号") or meta.get("单据号")
            date_val = next(v for k, v in meta.items() if "结算日期" in k)
            hosp_val = meta.get("医疗机构", "") + meta.get("医院等级", "")
            kind_val = meta.get("就诊类别") or meta.get("就诊类型")
            city_val = meta.get("所在城市") or meta.get("就医地")
            return "bill", {
                "id": bid.strip(),
                "date": _parse_date(date_val),
                "level": _parse_level(hosp_val),
                "kind": kind_val.strip(),
                "city": city_val.strip(),
                "items": items,
            }
    else:
        # Format C: pipe-delimited .txt
        meta = {}
        items = []
        for ln in text.splitlines():
            s = ln.strip()
            if not s or set(s) <= {"=", "-"}:
                continue
            if "|" in s:
                parts = [c.strip() for c in s.split("|")]
                if len(parts) >= 3:
                    cat = _norm_cat(parts[1])
                    if cat is not None:
                        items.append({"cat": cat, "cents": _to_cents(parts[2])})
            else:
                kv = re.match(r"^([^：:]+)[：:]\s*(.+)$", s)
                if kv:
                    meta[kv.group(1).strip()] = kv.group(2).strip()
        bid = meta.get("单据号") or meta.get("单据编号")
        date_val = meta["结算日期"]
        hosp_val = meta.get("医院级别", "") + meta.get("医院名称", "")
        kind_val = meta.get("就诊类型") or meta.get("就诊类别")
        city_val = meta.get("就医城市") or meta.get("就医地")
        return "bill", {
            "id": bid.strip(),
            "date": _parse_date(date_val),
            "level": _parse_level(hosp_val),
            "kind": kind_val.strip(),
            "city": city_val.strip(),
            "items": items,
        }


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    per_visit_outpatient_deductible: bool = False,
    ignore_second_hosp_discount: bool = False,
    ignore_cap: bool = False,
    include_class_c_in_catastrophic: bool = False,
    penalize_emergency_out_of_town: bool = False,
    ignore_out_of_town_penalty: bool = False,
    include_last_year_or_refunded: bool = False,
    use_old_policy: bool = False,
) -> None:
    pol = _select_policy(workdir, use_old_policy=use_old_policy)
    emerg_ids = _parse_emergency_bills(workdir)
    has_reg = _has_regular_remote_reg(workdir)

    bills: list[dict] = []
    refunded_ids: set[str] = set()
    for p in sorted((workdir / "就医记录").iterdir()):
        if not p.is_file():
            continue
        tag, payload = _parse_bill_file(p)
        if tag == "refund":
            refunded_ids.add(payload)
        else:
            bills.append(payload)

    if not include_last_year_or_refunded:
        bills = [b for b in bills if b["date"].year == 2026 and b["id"] not in refunded_ids]

    bills.sort(key=lambda b: (b["date"], b["id"]))

    b_keep_pct = 100 - pol["b_self_pct"]
    cum_out_comp = 0
    hosp_count = 0
    cum_basic = 0
    total_all = 0
    total_comp = 0
    total_c = 0
    out_rows = []

    for b in bills:
        a_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "甲")
        b_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "乙")
        c_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "丙")
        comp = a_sum + _round_half_up_pct(b_sum, b_keep_pct)
        tot = a_sum + b_sum + c_sum

        is_remote = b["city"] != pol["city"]
        is_emerg = b["id"] in emerg_ids
        if ignore_out_of_town_penalty:
            apply_penalty = False
        elif penalize_emergency_out_of_town:
            apply_penalty = is_remote and (not has_reg)
        else:
            apply_penalty = is_remote and (not has_reg) and (not is_emerg)

        if b["kind"] == "门诊":
            rate = pol["out_rates"][b["level"]] - (pol["remote_penalty"] if apply_penalty else 0)
            if per_visit_outpatient_deductible:
                eligible = max(0, comp - pol["d_out"])
            else:
                prev_out = cum_out_comp
                cum_out_comp += comp
                eligible = max(0, cum_out_comp - max(prev_out, pol["d_out"]))
        else:
            hosp_count += 1
            base_ded = pol["hosp_deds"][b["level"]]
            if ignore_second_hosp_discount or hosp_count == 1:
                ded = base_ded
            else:
                ded = (base_ded * pol["second_hosp_discount_pct"]) // 100
            rate = pol["hosp_rates"][b["level"]] - (pol["remote_penalty"] if apply_penalty else 0)
            eligible = max(0, comp - ded)

        uncapped = _round_half_up_pct(eligible, rate)
        if ignore_cap:
            basic = uncapped
        else:
            remaining = max(0, pol["basic_cap"] - cum_basic)
            basic = min(uncapped, remaining)
        cum_basic += basic
        personal = tot - basic

        total_all += tot
        total_comp += comp
        total_c += c_sum
        out_rows.append((b["id"], tot, comp, basic, personal))

    cat_base = (total_comp + total_c - cum_basic) if include_class_c_in_catastrophic else (total_comp - cum_basic)
    excess = max(0, cat_base - pol["d_cat"])
    seg1 = min(excess, pol["cat_b1"])
    seg2 = min(max(0, excess - pol["cat_b1"]), pol["cat_b2"] - pol["cat_b1"])
    seg3 = max(0, excess - pol["cat_b2"])
    cat_num = seg1 * pol["cat_r1"] + seg2 * pol["cat_r2"] + seg3 * pol["cat_r3"]
    q, rem = divmod(cat_num, 100)
    cat_reimb = q + 1 if rem >= 50 else q
    final_self = total_all - cum_basic - cat_reimb

    out_rows.sort(key=lambda x: x[0])
    csv_lines = ["单据号,总费用,合规费用,统筹报销,个人支付"]
    for bid, tot, comp, basic, personal in out_rows:
        csv_lines.append(f"{bid},{tot / 100:.2f},{comp / 100:.2f},{basic / 100:.2f},{personal / 100:.2f}")
    (workdir / "报销.csv").write_text("\n".join(csv_lines) + "\n", encoding="utf-8")

    summary_text = (
        f"总费用：{total_all / 100:.2f}\n"
        f"基本统筹合计：{cum_basic / 100:.2f}\n"
        f"大病保险报销：{cat_reimb / 100:.2f}\n"
        f"个人最终自付：{final_self / 100:.2f}\n"
    )
    (workdir / "汇总.txt").write_text(summary_text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
