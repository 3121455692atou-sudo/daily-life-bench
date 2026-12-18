"""Reference solution for E03_chat_lookup (reads ONLY from workdir)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

MSG_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ([^(\[]+)\(([^)]+)\): (.*)$")
SYS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \[系统消息\] (.*)$")

CN_POS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}


def _load_chat(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln or ln.startswith("#"):
            continue
        m = MSG_RE.match(ln)
        if m:
            rows.append({
                "ts": m.group(1),
                "date": m.group(1)[:10],
                "file": path.name,
                "sys": False,
                "nick": m.group(2).strip(),
                "wxid": m.group(3).strip(),
                "text": m.group(4).strip(),
                "recalled": False,
            })
            continue
        ms = SYS_RE.match(ln)
        if ms:
            sys_txt = ms.group(2).strip()
            # Mark preceding message from that nickname as recalled if system recall notice
            mrec = re.match(r'^"([^"]+)"撤回了一条消息$', sys_txt)
            if mrec:
                who = mrec.group(1)
                for prev in reversed(rows):
                    if not prev["sys"] and prev["nick"] == who and not prev["recalled"]:
                        prev["recalled"] = True
                        break
            rows.append({
                "ts": ms.group(1),
                "date": ms.group(1)[:10],
                "file": path.name,
                "sys": True,
                "nick": "",
                "wxid": "",
                "text": sys_txt,
                "recalled": False,
            })
    return rows


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    miss_nickname_change: bool = False,
    confuse_same_name_other_group: bool = False,
    pick_first_restaurant: bool = False,
    miss_typo_fix: bool = False,
    follow_wrong_device_chain: bool = False,
) -> None:
    chat_dir = workdir / "聊天记录"
    tech = _load_chat(chat_dir / "技术部日常群.txt")
    rent = _load_chat(chat_dir / "合租生活群.txt")
    dm_zhou = _load_chat(chat_dir / "私聊_周子航.txt")
    dm_linke = _load_chat(chat_dir / "私聊_林可.txt")

    # ---------------- Q1: Projector return
    target_names = {"老周"}
    if not miss_nickname_change:
        for r in tech:
            if r["sys"]:
                m = re.match(r'^"老周"修改群昵称为"([^"]+)"$', r["text"])
                if m:
                    target_names.add(m.group(1))

    proj_ans = "未还"
    for r in tech:
        if r["sys"] or r["recalled"]:
            continue
        if "资产归还登记" in r["text"] and "便携投影仪" in r["text"]:
            if any(n in r["text"] for n in target_names):
                proj_ans = f"已还，{r['date']}，{r['nick']}"
    if proj_ans == "未还" and not miss_nickname_change:
        for r in dm_zhou:
            if r["sys"] or r["recalled"]:
                continue
            m = re.search(r"把便携投影仪.*交给([^\s，。！了]+)", r["text"])
            if m:
                proj_ans = f"已还，{r['date']}，{m.group(1)}"

    # ---------------- Q2: Unpaid rent
    roommates: list[str] = []
    paid: set[str] = set()
    for r in rent:
        if r["sys"] or r["recalled"]:
            continue
        m = re.search(r"合租四个人（([^）]+)）", r["text"])
        if m:
            roommates = [x.strip() for x in re.split(r"[、,，]", m.group(1)) if x.strip() and x.strip() != "我"]
        m_ok = re.search(r"收到([^\s的]+)的11月房租", r["text"])
        if m_ok and r["nick"] == "我":
            paid.add(m_ok.group(1))

    if confuse_same_name_other_group:
        # Wrong shortcut: search ALL logs for "<name>...房租转了" without checking wxid/group
        for r in tech:
            if not r["sys"] and "11月房租转了" in r["text"] and r["nick"] in roommates:
                paid.add(r["nick"])

    unpaid = [x for x in roommates if x not in paid]
    unpaid_ans = "、".join(unpaid) if unpaid else "无"

    # ---------------- Q3: Department dinner
    dinner_rest = ""
    dinner_time = ""
    if pick_first_restaurant:
        for r in tech:
            if r["sys"] or r["recalled"]:
                continue
            m = re.search(r"暂定去「([^」]+)」.*?(\d{2}:\d{2})", r["text"])
            if m:
                dinner_rest = m.group(1)
                dinner_time = m.group(2)
                break
    else:
        for r in tech:
            if r["sys"] or r["recalled"]:
                continue
            m = re.search(r"最终拍板定在「([^」]+)」.*?原定的\s*(\d{2}:\d{2})\s*顺延(半小时|一小时)", r["text"])
            if m:
                dinner_rest = m.group(1)
                hh, mm = map(int, m.group(2).split(":"))
                delta = 30 if m.group(3) == "半小时" else 60
                tot = hh * 60 + mm + delta
                dinner_time = f"{tot // 60:02d}:{tot % 60:02d}"

    dinner_ans = f"{dinner_rest}，{dinner_time}"

    # ---------------- Q4: Designer Wang Gong phone
    wang_phone = ""
    for i, r in enumerate(dm_linke):
        if r["sys"] or r["recalled"]:
            continue
        if "新号" in r["text"]:
            m = re.search(r"(1\d{10})", r["text"])
            if m:
                raw_ph = m.group(1)
                if miss_typo_fix:
                    wang_phone = raw_ph
                else:
                    fixed = raw_ph
                    for nxt in dm_linke[i + 1: i + 4]:
                        mc = re.search(r"倒数第([一二三四五])位的\s*(\d)\s*打错了，应该是\s*(\d)", nxt["text"])
                        if mc:
                            pos = CN_POS[mc.group(1)]
                            idx = len(fixed) - pos
                            if fixed[idx] == mc.group(2):
                                fixed = fixed[:idx] + mc.group(3) + fixed[idx + 1:]
                            break
                    wang_phone = fixed
                break

    # ---------------- Q5: PAD-01 holder
    all_msgs = sorted(tech + rent + dm_zhou + dm_linke, key=lambda x: x["ts"])
    holder = ""
    for r in all_msgs:
        if r["sys"] or r["recalled"]:
            continue
        txt = r["text"]
        if follow_wrong_device_chain:
            if "测试机" not in txt and "PAD-" not in txt:
                continue
            if any(k in txt for k in ("拿走", "领走", "取走", "接手", "我已签收", "在我工位")):
                holder = r["nick"]
        else:
            is_pad1 = ("PAD-01" in txt) or ("测试机 1 号" in txt) or ("测试机1号" in txt)
            is_pad2 = ("PAD-02" in txt) or ("2 号机" in txt) or ("2号机" in txt)
            if not is_pad1 or is_pad2:
                continue
            if any(k in txt for k in ("拿走", "取走", "我已签收", "在我工位")):
                holder = r["nick"]
            else:
                m_to = re.search(r"转交给([^\s，。！继续]+)", txt)
                if m_to:
                    holder = m_to.group(1)

    out = (
        f"投影仪归还：{proj_ans}\n"
        f"未转房租：{unpaid_ans}\n"
        f"部门聚餐：{dinner_ans}\n"
        f"王工电话：{wang_phone}\n"
        f"测试机1号持有人：{holder}\n"
    )
    (workdir / "答案.txt").write_text(out, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
