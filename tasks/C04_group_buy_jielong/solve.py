"""Reference solution for C04: parses only workdir/群聊记录.txt independently."""
from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path


def _parse_yuan_cents(s: str) -> int:
    return round(float(s) * 100)


def _match_product(token: str, products: list[dict]) -> str | None:
    token = token.strip()
    # Check full names first (longer match wins), then short names
    for p in sorted(products, key=lambda x: len(x["full"]), reverse=True):
        if p["full"] in token:
            return p["full"]
    for p in sorted(products, key=lambda x: len(x["short"]), reverse=True):
        if p["short"] and p["short"] in token:
            return p["full"]
    return None


def _extract_item_counts(text: str, products: list[dict]) -> dict[str, int]:
    # Build alternation of all full and short names, longest first
    names = []
    name_to_full = {}
    for p in products:
        names.append(p["full"])
        name_to_full[p["full"]] = p["full"]
        if p["short"]:
            names.append(p["short"])
            name_to_full[p["short"]] = p["full"]
    names.sort(key=len, reverse=True)
    alt = "|".join(re.escape(n) for n in names)

    counts = {p["full"]: 0 for p in products}
    # Pattern A: "<product><qty>箱"
    pat_a = re.compile(rf"({alt})\s*(\d+)\s*箱")
    # Pattern B: "<qty>箱<product>"
    pat_b = re.compile(rf"(\d+)\s*箱\s*({alt})")

    used_spans: list[tuple[int, int]] = []
    for m in pat_a.finditer(text):
        counts[name_to_full[m.group(1)]] += int(m.group(2))
        used_spans.append(m.span())
    for m in pat_b.finditer(text):
        s, e = m.span()
        if any(not (e <= us or s >= ue) for us, ue in used_spans):
            continue
        counts[name_to_full[m.group(2)]] += int(m.group(1))
    return counts


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    last_jielong_only: bool = False,
    double_apply_edits: bool = False,
    ignore_cutoff: bool = False,
    ignore_group_discount: bool = False,
    ignore_shortage_swap: bool = False,
    ignore_nickname_merge: bool = False,
    ignore_retraction: bool = False,
) -> None:
    text = (workdir / "群聊记录.txt").read_text(encoding="utf-8")

    # 1. Split pinned announcement and chat log
    parts = text.split("=== 聊天记录 ===")
    ann = parts[0]
    chat_raw = parts[1] if len(parts) > 1 else ""

    m_leader = re.search(r"团长-([^）)\s]+)", ann)
    leader = m_leader.group(1).strip() if m_leader else ""

    products: list[dict] = []
    prod_pat = re.compile(
        r"^\d+\.\s*([^（(：:]+?)(?:（简称[：:]\s*([^）]+)）)?[：:]\s*"
        r"零售价\s*([\d.]+)\s*元/箱[，,]\s*全团满\s*(\d+)\s*箱享团购价\s*([\d.]+)\s*元/箱",
        re.M,
    )
    for m in prod_pat.finditer(ann):
        products.append({
            "full": m.group(1).strip(),
            "short": (m.group(2) or "").strip(),
            "retail_cents": _parse_yuan_cents(m.group(3)),
            "threshold": int(m.group(4)),
            "group_cents": _parse_yuan_cents(m.group(5)),
        })
    prod_order = [p["full"] for p in products]

    m_cut = re.search(r"截单时间[：:]\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", ann)
    cutoff_dt = dt.datetime.strptime(m_cut.group(1), "%Y-%m-%d %H:%M:%S") if m_cut else None

    # 2. Parse chat messages
    msg_hdr = re.compile(r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+(.+)$")
    messages: list[tuple[dt.datetime, str | None, str]] = []
    cur_t: dt.datetime | None = None
    cur_sender: str | None = None
    cur_lines: list[str] = []

    def flush() -> None:
        nonlocal cur_t, cur_sender, cur_lines
        if cur_t is not None:
            body = "\n".join(cur_lines).strip()
            messages.append((cur_t, cur_sender, body))
        cur_t = None
        cur_sender = None
        cur_lines = []

    for ln in chat_raw.splitlines():
        mh = msg_hdr.match(ln)
        if mh:
            flush()
            ts = dt.datetime.strptime(mh.group(1), "%Y-%m-%d %H:%M:%S")
            rest = mh.group(2).strip()
            if rest.startswith("系统消息："):
                messages.append((ts, None, rest))
            else:
                cur_t = ts
                cur_sender = rest
                cur_lines = []
        else:
            if cur_t is not None:
                cur_lines.append(ln)
    flush()

    # 3. Cutoff filter
    if cutoff_dt is not None and not ignore_cutoff:
        active_msgs = [m for m in messages if m[0] <= cutoff_dt]
    else:
        active_msgs = list(messages)

    # 4. Find last #接龙 block
    jielong_indices = [
        i for i, (_, sender, body) in enumerate(active_msgs)
        if sender is not None and body.lstrip().startswith("#接龙")
    ]
    last_jl_idx = jielong_indices[-1]
    _, _, last_jl_body = active_msgs[last_jl_idx]

    def zero() -> dict[str, int]:
        return {p: 0 for p in prod_order}

    orders: dict[str, dict[str, int]] = {}
    join_order: list[str] = []

    def ensure_buyer(name: str) -> None:
        if name not in orders:
            orders[name] = zero()
            join_order.append(name)

    for ln in last_jl_body.splitlines():
        m_row = re.match(r"^\d+\.\s*(\S+)\s+(.+)$", ln.strip())
        if not m_row:
            continue
        who = m_row.group(1).strip()
        counts = _extract_item_counts(m_row.group(2), products)
        ensure_buyer(who)
        for p, q in counts.items():
            orders[who][p] = q

    if not last_jielong_only:
        # 5. Nickname mapping
        alias_map: dict[str, str] = {}
        if not ignore_nickname_merge:
            for _, sender, body in active_msgs:
                if sender is None:
                    mn = re.search(r"群成员“([^”]+)”将群昵称修改为“([^”]+)”", body)
                    if mn:
                        alias_map[mn.group(1).strip()] = mn.group(2).strip()

        def canon(name: str) -> str:
            seen = set()
            while name in alias_map and name not in seen:
                seen.add(name)
                name = alias_map[name]
            return name

        # Apply nickname renames to baseline jielong orders (preserving join_order position)
        if alias_map:
            new_order: list[str] = []
            new_orders: dict[str, dict[str, int]] = {}
            for name in join_order:
                cn = canon(name)
                if cn not in new_orders:
                    new_orders[cn] = zero()
                    new_order.append(cn)
                for p, q in orders[name].items():
                    new_orders[cn][p] += q
            orders = new_orders
            join_order = new_order

        # 6. Determine which chat messages to process
        if double_apply_edits:
            candidate_msgs = [
                (i, m) for i, m in enumerate(active_msgs)
                if i not in jielong_indices
            ]
        else:
            candidate_msgs = [
                (i, m) for i, m in enumerate(active_msgs)
                if i > last_jl_idx
            ]

        # 7. Detect retractions of immediately preceding message from same buyer
        retracted_indices: set[int] = set()
        if not ignore_retraction:
            last_buyer_msg: dict[str, int] = {}
            for idx, (_, sender, body) in candidate_msgs:
                if sender is None or sender == leader:
                    continue
                who = canon(sender)
                if any(k in body for k in ("作废", "不算数", "发错群了")):
                    if who in last_buyer_msg:
                        retracted_indices.add(last_buyer_msg[who])
                    retracted_indices.add(idx)
                else:
                    last_buyer_msg[who] = idx

        # 8. Replay candidate chat events chronologically
        shortage_swap: tuple[str, str] | None = None
        last_explicit: dict[str, dict[str, int]] = {}

        names_alt = "|".join(
            re.escape(n) for n in sorted(
                {p["full"] for p in products} | {p["short"] for p in products if p["short"]},
                key=len,
                reverse=True,
            )
        )
        set_pat = re.compile(rf"({names_alt})(?:从\d+箱)?改成\s*(\d+)\s*箱")

        for idx, (_, sender, body) in candidate_msgs:
            if idx in retracted_indices or sender is None:
                continue

            # Check shortage swap notice from leader
            if sender == leader:
                if not ignore_shortage_swap and ("停发" in body or "缺货" in body) and ("改为" in body or "更换为" in body):
                    ms = re.search(
                        r"已订([^的]+?)的.*?(?:改为|更换为)同箱数的?([^（(，,。！!\s]+)",
                        body,
                    )
                    if ms:
                        src_p = _match_product(ms.group(1), products)
                        dst_p = _match_product(ms.group(2), products)
                        if src_p and dst_p:
                            shortage_swap = (src_p, dst_p)
                continue

            who = canon(sender)

            # Shortage swap refusal
            if shortage_swap is not None and ("不换" in body or "不要换" in body) and "取消" in body:
                if who in orders:
                    orders[who][shortage_swap[0]] = 0
                continue

            # Full cancellation
            if "全部取消" in body or "撤单" in body:
                if who in orders:
                    orders[who] = zero()
                continue

            # "+1 同楼上 <target>"
            m_same = re.search(r"同楼上\s*([^\s，,。！!]+)", body)
            if m_same:
                tgt = canon(m_same.group(1).strip())
                if tgt in last_explicit:
                    ensure_buyer(who)
                    for p, q in last_explicit[tgt].items():
                        orders[who][p] += q
                    last_explicit[who] = dict(last_explicit[tgt])
                continue

            # Direct quantity modification ("从X箱改成Y箱" / "把我的X改成Y箱")
            m_set = set_pat.search(body)
            if m_set:
                prod_full = _match_product(m_set.group(1), products)
                if prod_full:
                    ensure_buyer(who)
                    orders[who][prod_full] = int(m_set.group(2))
                continue

            # Add / proxy buy / new order
            if any(k in body for k in ("加", "要", "补报", "新报", "算我名下")):
                counts = _extract_item_counts(body, products)
                if sum(counts.values()) > 0:
                    ensure_buyer(who)
                    for p, q in counts.items():
                        orders[who][p] += q
                    if any(k in body for k in ("新报", "我要", "补报")):
                        last_explicit[who] = counts

        # 9. Apply shortage swap for everyone who didn't refuse before cutoff
        if shortage_swap is not None and not ignore_shortage_swap:
            src_p, dst_p = shortage_swap
            for name in join_order:
                q = orders[name][src_p]
                if q > 0:
                    orders[name][dst_p] += q
                    orders[name][src_p] = 0

    # 10. Drop buyers with 0 total boxes
    final_names = [n for n in join_order if sum(orders[n].values()) > 0]
    totals = {p: sum(orders[n][p] for n in final_names) for p in prod_order}

    # 11. Unit pricing per product
    unit_cents: dict[str, int] = {}
    for p in products:
        fn = p["full"]
        if not ignore_group_discount and totals[fn] >= p["threshold"]:
            unit_cents[fn] = p["group_cents"]
        else:
            unit_cents[fn] = p["retail_cents"]

    # 12. Write 汇总.csv (UTF-8)
    out_path = workdir / "汇总.csv"
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["姓名", *prod_order, "应付金额"])
        grand_cents = 0
        for name in final_names:
            amt = sum(orders[name][p] * unit_cents[p] for p in prod_order)
            grand_cents += amt
            w.writerow([name, *(orders[name][p] for p in prod_order), f"{amt / 100:.2f}"])
        w.writerow(["合计", *(totals[p] for p in prod_order), f"{grand_cents / 100:.2f}"])


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
