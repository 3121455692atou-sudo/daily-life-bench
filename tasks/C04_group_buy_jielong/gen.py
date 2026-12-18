"""Generator for C04: WeChat community group-buy jielong ledger.

Truth is computed constructively from the scenario events, never by parsing text.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

from lib.common import rng, write

PRODUCT_SETS = [
    [
        ("丹东草莓", "草莓", 6800, 5850),
        ("阿克苏苹果", "苹果", 5200, 4400),
        ("赣南脐橙", "脐橙", 4500, 3850),
    ],
    [
        ("红颜草莓", "草莓", 7200, 6200),
        ("库尔勒香梨", "香梨", 5600, 4750),
        ("四川耙耙柑", "耙耙柑", 4800, 4000),
    ],
    [
        ("大连美早樱桃", "樱桃", 8600, 7450),
        ("烟台富士苹果", "苹果", 5400, 4550),
        ("广西沃柑", "沃柑", 4400, 3700),
    ],
]

GROUP_NAMES = [
    "幸福花园3号楼邻里团购群",
    "梧桐苑5号楼生鲜拼团群",
    "清风里2号楼业主团购群",
    "锦绣嘉园6号楼团购交流群",
    "翠湖小区1号楼邻里优选群",
]

LEADERS = ["周慧", "林素珍", "沈芳华", "韩丽娟", "顾晓梅"]

NAME_POOL = [
    "陈芳", "李明", "张敏", "刘洋", "赵静", "孙磊", "吴强", "郑雪",
    "冯涛", "许晴", "曹伟", "邓丽", "彭飞", "苏珊", "蒋勇", "唐亮",
    "谢芳", "梁晨", "宋佳", "马超", "胡斌", "郭敏", "何婷", "罗杰",
    "高翔", "林峰", "钟晴", "姚远", "陆军", "石磊", "方圆", "魏红",
]

NICK_PAIRS = [
    ("小王", "王建国"),
    ("豆豆妈", "叶晓霞"),
    ("阿杰", "秦志杰"),
    ("可乐爸", "程立军"),
    ("果果妈", "夏明月"),
]

CHATTER_POOL = [
    "辛苦团长啦[玫瑰][玫瑰]",
    "上周团的水果家里孩子特别爱吃[强]",
    "明天大概几点到小区门口呀？",
    "一般在南门快递柜旁边提货对吧[微笑]",
    "对的，上次我下班顺路去拿的，挺方便",
    "今天降温了，大家出门记得加衣服呀[咖啡]",
    "刚接完娃放学，差点忘了看群[捂脸]",
    "[图片]",
    "发张上次拍的果子图给大家看看，个头真不小[呲牙]",
    "看着真新鲜，流口水了[愉快]",
    "团长每次挑的货都很稳[抱拳]",
    "群里好热闹呀，一下子刷了这么多条",
    "请问这批果子耐放吗？放阳台阴凉处行不行？",
    "阳台避光放三五天没问题，放冰箱保鲜更好[微笑]",
    "[语音 5\"]",
    "刚在电梯里信号不好，语音没听清哈哈",
    "没啥，就是问明天提货带不带袋子[呲牙]",
    "大家自备环保袋哈，箱子本身也带提手",
    "[链接] 冬季鲜果居家保鲜小技巧",
    "收藏了，谢谢分享[抱拳]",
    "刚忙完手头的事上来瞄一眼[微笑]",
    "小区物业今天修剪灌木了，味道好香",
    "南门那边车位今晚好紧张啊[捂脸]",
    "明天取完刚好在家慢慢吃[愉快]",
    "收到[强]",
    "团长晚饭吃了吗，还在群里盯着真敬业[玫瑰]",
    "哈哈哈刚扒拉两口饭，帮大家把单子核对好再歇[呲牙]",
    "谢谢团长，辛苦辛苦[抱拳][玫瑰]",
    "楼上邻居家烤红薯好香啊闻着都饿了",
    "咱们群团购比楼下水果店划算多了[强]",
    "确实，关键是果园直发新鲜",
    "[微笑][微笑]",
    "[图片]",
    "这天气喝杯热茶配水果最舒服了[咖啡]",
    "明天提货时顺便把上次借的推车还给你哈",
    "不急不急，周末拿下来就行[微笑]",
]


@dataclass
class Product:
    full_name: str
    short_name: str
    retail_cents: int
    group_cents: int
    threshold: int


def _fmt_yuan(cents: int) -> str:
    return f"{cents / 100:.2f}"


def _fmt_items(counts: dict[str, int], order: list[str], use_short: dict[str, str] | None = None) -> str:
    parts = []
    for name in order:
        q = counts.get(name, 0)
        if q > 0:
            label = use_short[name] if use_short else name
            parts.append(f"{label}{q}箱")
    return " ".join(parts)


def _jielong_block(title: str, entries: list[tuple[str, dict[str, int]]], prod_order: list[str]) -> str:
    lines = ["#接龙", title, ""]
    for idx, (name, counts) in enumerate(entries, start=1):
        lines.append(f"{idx}. {name} {_fmt_items(counts, prod_order)}")
    return "\n".join(lines)


def build_scenario(seed: int) -> dict:
    r = rng(seed, "c04_scenario")
    group_name = r.choice(GROUP_NAMES)
    leader = r.choice(LEADERS)
    base_day = dt.date(2026, 11, 12) + dt.timedelta(days=r.randint(0, 14))
    cutoff_hour = r.choice([18, 19, 20])
    cutoff_dt = dt.datetime(base_day.year, base_day.month, base_day.day, cutoff_hour, 0, 0)

    # Pick product set and randomize slight price deltas (multiples of 50 cents)
    raw_set = list(PRODUCT_SETS[seed % len(PRODUCT_SETS)])
    prods_by_role: dict[str, Product] = {}
    roles = ["p_miss", "p_hit", "p_out"]
    # Vary which raw product gets which role? Keep fruit types varied by rotating by seed // 3
    rot = (seed // len(PRODUCT_SETS)) % 3
    rotated = raw_set[rot:] + raw_set[:rot]
    for role, (fname, sname, rc, gc) in zip(roles, rotated):
        delta = r.choice([-200, -100, 0, 100, 200, 250])
        gdelta = r.choice([-150, -100, 0, 100, 150])
        retail = rc + delta
        group = gc + delta + gdelta
        if group >= retail - 400:
            group = retail - 600
        prods_by_role[role] = Product(fname, sname, retail, group, threshold=0)

    # Permute announcement display order
    perm = list(roles)
    r.shuffle(perm)
    products: list[Product] = [prods_by_role[k] for k in perm]
    prod_order = [p.full_name for p in products]

    p_miss = prods_by_role["p_miss"].full_name
    p_hit = prods_by_role["p_hit"].full_name
    p_out = prods_by_role["p_out"].full_name
    short_of = {p.full_name: p.short_name for p in products}

    # Pick distinct buyer names + 1 nickname pair + 3 idle-only neighbors
    nick_old, nick_new = r.choice(NICK_PAIRS)
    avail = [n for n in NAME_POOL if n != leader and n != nick_old and n != nick_new]
    r.shuffle(avail)
    # 19 named buyers (b0..b19, with b5 being nick_old -> nick_new), plus 3 chatty non-buyers
    buyers = avail[:19]
    buyers.insert(5, nick_old)  # b5 starts as nick_old, becomes nick_new
    chatters = avail[19:23]

    def z() -> dict[str, int]:
        return {p: 0 for p in prod_order}

    def mk(pm: int = 0, ph: int = 0, po: int = 0) -> dict[str, int]:
        d = z()
        d[p_miss] = pm
        d[p_hit] = ph
        d[p_out] = po
        return d

    # Track authoritative state through the 5 jielong rounds + post-R5 events
    # R1 initial orders (4 people: b0..b3)
    state: dict[str, dict[str, int]] = {}
    join_order: list[str] = []

    def add_buyer(name: str, counts: dict[str, int]) -> None:
        if name not in state:
            state[name] = z()
            join_order.append(name)
        for k, v in counts.items():
            state[name][k] += v

    def snap() -> list[tuple[str, dict[str, int]]]:
        return [(n, dict(state[n])) for n in join_order if sum(state[n].values()) > 0]

    # R1: b0, b1, b2, b3
    add_buyer(buyers[0], mk(pm=1, ph=r.choice([0, 1])))
    add_buyer(buyers[1], mk(pm=r.choice([1, 2]), ph=1))   # will cancel before R3 (absorbed)
    add_buyer(buyers[2], mk(pm=r.choice([0, 1]), po=r.choice([1, 2])))  # accepts shortage swap!
    add_buyer(buyers[3], mk(ph=1))                        # will +1 p_hit before R3 (absorbed)
    r1_snap = snap()

    # Absorbed edit before R2: b0 changes p_miss from 1 -> 2
    state[buyers[0]][p_miss] = 2

    # R2 new joiners: b4, b5(nick_old), b6, b7
    add_buyer(buyers[4], mk(pm=1, ph=r.choice([0, 1])))   # will post retracted +2 p_miss after R5
    add_buyer(buyers[5], mk(pm=1, ph=1))                  # nick_old -> nick_new, +1 p_hit after R5
    add_buyer(buyers[6], mk(ph=1, po=2))                  # accepts shortage swap!
    add_buyer(buyers[7], mk(ph=1, pm=r.choice([0, 1])))   # will change p_hit 1 -> 2 before R5 (absorbed)
    r2_snap = snap()

    # Absorbed edits before R3: b1 cancels completely; b3 adds +1 p_hit
    state[buyers[1]] = z()
    state[buyers[3]][p_hit] += 1

    # R3 new joiners: b8, b9, b10, b11
    add_buyer(buyers[8], mk(po=r.choice([1, 2])))         # ONLY p_out! Will refuse swap before cutoff -> drops to 0
    add_buyer(buyers[9], mk(pm=r.choice([1, 2]), ph=1))
    add_buyer(buyers[10], mk(pm=1))                       # will +1 p_miss before R4 (absorbed)
    add_buyer(buyers[11], mk(ph=r.choice([1, 2])))
    r3_snap = snap()

    # Absorbed edit before R4: b10 adds +1 p_miss
    state[buyers[10]][p_miss] += 1

    # R4 new joiners: b12, b13, b14
    add_buyer(buyers[12], mk(pm=1, po=r.choice([1, 2])))  # tries to refuse swap AFTER cutoff -> still swapped!
    add_buyer(buyers[13], mk(pm=r.choice([1, 2]), ph=1))  # cancels completely AFTER R5 -> drops to 0!
    add_buyer(buyers[14], mk(pm=2, ph=r.choice([0, 1])))  # reduces p_miss from 2 -> 1 AFTER R5!
    r4_snap = snap()

    # Absorbed edit before R5: b7 changes p_hit from 1 -> 2
    state[buyers[7]][p_hit] = 2

    # R5 new joiners (FINAL JIELONG): b15, b16
    add_buyer(buyers[15], mk(pm=1, ph=1))                 # proxy buy for mom +2 p_hit AFTER R5!
    add_buyer(buyers[16], mk(pm=r.choice([1, 2]), ph=r.choice([1, 2])))
    r5_snap = snap()

    # -------- Post-R5, Pre-Cutoff valid events (UNABSORBED) --------
    # Event 1: Nickname change nick_old -> nick_new, then +1 p_hit
    idx_b5 = join_order.index(nick_old)
    join_order[idx_b5] = nick_new
    state[nick_new] = state.pop(nick_old)
    state[nick_new][p_hit] += 1

    # Event 2: b14 changes p_miss from 2 -> 1
    state[buyers[14]][p_miss] = 1

    # Event 3: b13 cancels all orders -> 0 boxes
    state[buyers[13]] = z()

    # Event 4: b4 posts "+2 p_miss", then immediately retracts ("手滑发错了...作废") -> NO state change!
    retracted_pmiss = 2

    # Event 5: b15 proxy buy ("我妈也要2箱<p_hit>，算我名下")
    proxy_qty = 2
    state[buyers[15]][p_hit] += proxy_qty

    # Event 6: b17 places new order, chatter in between, b18 says "+1 同楼上 b17"
    b17_items = mk(pm=1, ph=1)
    add_buyer(buyers[17], b17_items)
    add_buyer(buyers[18], dict(b17_items))

    # Measure pre-swap p_hit total (after all other pre-cutoff edits, BEFORE p_out -> p_hit swap)
    pre_swap_phit = sum(v[p_hit] for v in state.values())

    # Event 7: Shortage swap notice: p_out -> p_hit; b8 refuses before cutoff -> p_out becomes 0!
    state[buyers[8]][p_out] = 0
    swapped_boxes = 0
    for name in list(join_order):
        po_qty = state[name][p_out]
        if po_qty > 0:
            state[name][p_hit] += po_qty
            state[name][p_out] = 0
            swapped_boxes += po_qty

    # Post-cutoff decoy quantities (never applied to truth!)
    post_cutoff_pmiss = 2  # b19 tries to order 2 boxes of p_miss after cutoff
    post_cutoff_phit = 1   # b0 tries to add 1 box of p_hit after cutoff

    # Filter final valid rows (total boxes > 0), preserving join_order
    final_rows = [(n, dict(state[n])) for n in join_order if sum(state[n].values()) > 0]
    final_totals = {p: sum(cnt[p] for _, cnt in final_rows) for p in prod_order}

    # Set exact tight thresholds!
    # p_miss: exactly 1 box SHORT of threshold (so retail applies, but post-cutoff or retraction flips it!)
    prods_by_role["p_miss"].threshold = final_totals[p_miss] + 1
    # p_hit: reaches threshold (0 or 1 box above threshold), while pre_swap_phit is strictly BELOW!
    margin_hit = r.choice([0, 1]) if swapped_boxes >= 3 else 0
    prods_by_role["p_hit"].threshold = final_totals[p_hit] - margin_hit
    # p_out: realistic threshold
    prods_by_role["p_out"].threshold = r.randint(8, 12)

    # Sanity assertions guaranteeing every trap bites!
    assert final_totals[p_miss] >= 8, final_totals
    assert final_totals[p_miss] < prods_by_role["p_miss"].threshold
    assert final_totals[p_miss] + post_cutoff_pmiss >= prods_by_role["p_miss"].threshold
    assert final_totals[p_miss] + retracted_pmiss >= prods_by_role["p_miss"].threshold
    assert final_totals[p_hit] >= prods_by_role["p_hit"].threshold
    assert pre_swap_phit < prods_by_role["p_hit"].threshold, (pre_swap_phit, prods_by_role["p_hit"].threshold)
    assert final_totals[p_out] == 0
    assert nick_new in [n for n, _ in final_rows] and nick_old not in [n for n, _ in final_rows]
    assert buyers[8] not in [n for n, _ in final_rows]
    assert buyers[13] not in [n for n, _ in final_rows]
    assert buyers[1] not in [n for n, _ in final_rows]
    assert buyers[19] not in [n for n, _ in final_rows]

    # Compute exact unit prices & amounts in cents
    unit_cents: dict[str, int] = {}
    for p in products:
        if final_totals[p.full_name] >= p.threshold:
            unit_cents[p.full_name] = p.group_cents
        else:
            unit_cents[p.full_name] = p.retail_cents

    row_records = []
    grand_cents = 0
    for name, cnt in final_rows:
        amt = sum(cnt[p] * unit_cents[p] for p in prod_order)
        grand_cents += amt
        row_records.append({"name": name, "counts": cnt, "amount_cents": amt})

    return {
        "group_name": group_name,
        "leader": leader,
        "base_day": base_day,
        "cutoff_dt": cutoff_dt,
        "products": products,
        "prod_order": prod_order,
        "short_of": short_of,
        "p_miss": p_miss,
        "p_hit": p_hit,
        "p_out": p_out,
        "buyers": buyers,
        "nick_old": nick_old,
        "nick_new": nick_new,
        "chatters": chatters,
        "snaps": [r1_snap, r2_snap, r3_snap, r4_snap, r5_snap],
        "b17_items": b17_items,
        "proxy_qty": proxy_qty,
        "retracted_pmiss": retracted_pmiss,
        "post_cutoff_pmiss": post_cutoff_pmiss,
        "post_cutoff_phit": post_cutoff_phit,
        "unit_cents": unit_cents,
        "rows": row_records,
        "totals": final_totals,
        "grand_cents": grand_cents,
    }


def render_chat(seed: int) -> str:
    sc = build_scenario(seed)
    r = rng(seed, "c04_chat")

    leader = sc["leader"]
    products: list[Product] = sc["products"]
    prod_order: list[str] = sc["prod_order"]
    short_of: dict[str, str] = sc["short_of"]
    p_miss, p_hit, p_out = sc["p_miss"], sc["p_hit"], sc["p_out"]
    b = sc["buyers"]
    nick_old, nick_new = sc["nick_old"], sc["nick_new"]
    chatters = sc["chatters"]
    snaps = sc["snaps"]
    cutoff_dt: dt.datetime = sc["cutoff_dt"]
    cutoff_hour = cutoff_dt.hour
    day = sc["base_day"]
    cutoff_hm = cutoff_dt.strftime("%H:%M")
    cutoff_str = cutoff_dt.strftime("%Y-%m-%d %H:%M:%S")
    export_dt = cutoff_dt + dt.timedelta(hours=1, minutes=30)

    # Helper to emit timestamped messages
    messages: list[tuple[dt.datetime, str | None, str]] = []
    cur = dt.datetime(day.year, day.month, day.day, 8, 30, 0)

    def advance(min_s: int, max_s: int) -> dt.datetime:
        nonlocal cur
        cur += dt.timedelta(seconds=r.randint(min_s, max_s))
        return cur

    def set_min_time(h: int, m: int, s: int = 0) -> None:
        nonlocal cur
        target = dt.datetime(day.year, day.month, day.day, h, m, s)
        if target > cur:
            cur = target

    def say(sender: str, text: str, min_s: int = 18, max_s: int = 95) -> None:
        t = advance(min_s, max_s)
        messages.append((t, sender, text))

    def sysmsg(text: str, min_s: int = 12, max_s: int = 60) -> None:
        t = advance(min_s, max_s)
        messages.append((t, None, text))

    # Build a deterministic shuffled chatter stream
    chatter_deck = list(CHATTER_POOL)
    r.shuffle(chatter_deck)
    chatter_idx = 0
    talkers = chatters + [b[0], b[2], b[4], b[6], b[9], b[11], b[16]]

    def sprinkle_chatter(count: int, allow_sys: bool = True) -> None:
        nonlocal chatter_idx
        for i in range(count):
            if allow_sys and i == count // 2 and r.random() < 0.45:
                u1, u2 = r.sample(chatters + [leader], 2)
                if r.random() < 0.55:
                    sysmsg(f"系统消息：“{u1}” 拍了拍 “{u2}” 的肩膀")
                else:
                    sysmsg(f"系统消息：“{u1}” 撤回了一条消息")
                    say(u1, "手滑发错图片了哈哈[捂脸]", 10, 35)
                continue
            line = chatter_deck[chatter_idx % len(chatter_deck)]
            chatter_idx += 1
            who = r.choice(talkers)
            say(who, line, 20, 110)

    jielong_title = f"本周鲜果邻里拼团（{cutoff_hm}准时截单）"

    # Opening announcement chat message
    say(leader, f"@所有人 本周水果拼团开始啦！规则看置顶群公告，大家直接复制接龙或者群里留言，今晚 {cutoff_hm} 准时截单[微笑]", 5, 15)
    sprinkle_chatter(3, allow_sys=False)

    # Round 1 #接龙 (~09:00)
    set_min_time(9, 2, r.randint(5, 45))
    say(b[3], _jielong_block(jielong_title, snaps[0], prod_order), 15, 45)
    sprinkle_chatter(5)

    # Absorbed edit before R2: b0 changes p_miss 1 -> 2
    set_min_time(9, 45, r.randint(5, 45))
    say(b[0], f"团长，麻烦把我的{p_miss}从1箱改成2箱吧，家里来客人了")
    say(leader, f"好的@{b[0]}，已记下，等下新一版接龙直接帮你改上[微笑]", 20, 60)
    sprinkle_chatter(4)

    # Round 2 #接龙 (~10:25)
    set_min_time(10, 22, r.randint(5, 45))
    say(b[7], _jielong_block(jielong_title, snaps[1], prod_order), 15, 45)
    say(leader, f"上面是最新接龙，前面{b[0]}改的单已经同步进去了，大家继续接~", 20, 60)
    sprinkle_chatter(4)

    # Clarifying Q&A on independent per-product thresholds
    say(chatters[0], "团长问一下，三种水果总箱数合起来凑够门槛能算团购价吗？[微笑]")
    say(leader, f"不是的哦@{chatters[0]}，每种水果分开独立算总箱数，各自满各自的门槛才享各自的团购价，没满的那个品种就按零售价算~", 25, 70)
    say(chatters[0], "明白啦，谢谢团长解释[抱拳]", 15, 40)
    sprinkle_chatter(3)

    # Absorbed edits before R3: b1 cancels, b3 adds +1 p_hit
    set_min_time(11, 15, r.randint(5, 45))
    say(b[1], "不好意思团长，临时接到通知要出差几天，我先撤单不要了[捂脸]")
    say(leader, f"没关系@{b[1]}，下版接龙把你去掉哈", 20, 55)
    sprinkle_chatter(3)
    say(b[3], f"团长，帮我再加1箱{short_of[p_hit]}吧，给爸妈也带一箱")
    say(leader, f"收到@{b[3]}，加上啦！", 15, 50)
    sprinkle_chatter(3)

    # Round 3 #接龙 (~12:10)
    set_min_time(12, 8, r.randint(5, 45))
    say(b[11], _jielong_block(jielong_title, snaps[2], prod_order), 15, 45)
    say(leader, f"同步一下：{b[1]}撤单和{b[3]}加的1箱都已经更新到这版接龙里啦[强]", 20, 55)
    sysmsg(f"系统消息：“{chatters[0]}” 撤回了一条消息", 15, 45)
    say(chatters[0], "哈哈手滑发错表情包了[捂脸]", 10, 30)
    sprinkle_chatter(5)

    # Absorbed edit before R4: b10 adds +1 p_miss
    set_min_time(13, 35, r.randint(5, 45))
    say(b[10], f"刚才屋里人说不够吃，帮我再加1箱{p_miss}哈")
    say(leader, f"好嘞@{b[10]}，马上更新进接龙", 20, 50)
    sprinkle_chatter(4)

    # Round 4 #接龙 (~14:25)
    set_min_time(14, 22, r.randint(5, 45))
    say(b[14], _jielong_block(jielong_title, snaps[3], prod_order), 15, 45)
    say(leader, f"第4版接龙已更新，{b[10]}新加的已经合并进去了~", 20, 55)
    sprinkle_chatter(6)

    # Absorbed edit before R5: b7 changes p_hit 1 -> 2
    set_min_time(15, 30, r.randint(5, 45))
    say(b[7], f"团长，我的{p_hit}从1箱改成2箱吧，隔壁表妹也要分一点")
    say(leader, f"收到@{b[7]}，这就把最新一版接龙整理发出来", 20, 50)
    sprinkle_chatter(3)

    # Round 5 #接龙 (FINAL JIELONG, ~cutoff - 90 min)
    r5_t = cutoff_dt - dt.timedelta(minutes=92)
    set_min_time(r5_t.hour, r5_t.minute, r.randint(5, 40))
    say(leader, _jielong_block(jielong_title, snaps[4], prod_order), 10, 30)
    say(
        leader,
        f"上面是本次最后一版完整接龙（前面群里说的所有改单、加单、撤单都已经同步进这版了）。"
        f"现在起到今晚 {cutoff_hm} 截单前如果还有新报名、改单、加单或退单，直接在群里发消息就行，不用再复制接龙刷屏啦！",
        15, 35,
    )
    sprinkle_chatter(3)

    # -------- Post-R5, Pre-Cutoff UNABSORBED Events --------
    # Event 1: Nickname change nick_old -> nick_new + add 1 p_hit
    t_ev1 = cutoff_dt - dt.timedelta(minutes=75)
    set_min_time(t_ev1.hour, t_ev1.minute, r.randint(5, 40))
    sysmsg(f"系统消息：群成员“{nick_old}”将群昵称修改为“{nick_new}”", 10, 25)
    say(nick_new, f"刚把群昵称改成实名了（原来叫{nick_old}），团长麻烦帮我再加1箱{p_hit}哈", 25, 60)
    say(leader, f"收到@{nick_new}，你之前用{nick_old}报的单子和新加的1箱已经合并到{nick_new}名下了[微笑]", 20, 50)
    sprinkle_chatter(3)

    # Event 2: b14 reduces p_miss from 2 -> 1
    t_ev2 = cutoff_dt - dt.timedelta(minutes=62)
    set_min_time(t_ev2.hour, t_ev2.minute, r.randint(5, 40))
    say(b[14], f"团长，把我的{p_miss}从2箱改成1箱吧，冰箱里塞不下了[捂脸]")
    say(leader, f"好的@{b[14]}，{p_miss}已给你改成1箱", 18, 45)
    sprinkle_chatter(3)

    # Event 3: b13 cancels completely
    t_ev3 = cutoff_dt - dt.timedelta(minutes=52)
    set_min_time(t_ev3.hour, t_ev3.minute, r.randint(5, 40))
    say(b[13], "不好意思团长，家里临时有事周末要回老家，我的单子全部取消不要了[抱拳]")
    say(leader, f"没问题@{b[13]}，已帮你全部退单清零啦", 18, 45)
    sprinkle_chatter(3)

    # Event 4: b4 posts mistaken +2 p_miss then retracts!
    t_ev4 = cutoff_dt - dt.timedelta(minutes=42)
    set_min_time(t_ev4.hour, t_ev4.minute, r.randint(5, 40))
    say(b[4], f"帮我再加{sc['retracted_pmiss']}箱{p_miss}")
    say(b[4], f"不好意思手滑发错群了！刚才那条加{sc['retracted_pmiss']}箱{p_miss}撤回作废不算数哈，我还是按原来接龙的来[捂脸]", 15, 35)
    say(leader, f"哈哈好的@{b[4]}，刚才那条没记，维持你原单", 15, 40)
    sprinkle_chatter(2)

    # Event 5: b15 colloquial proxy buy for mom
    t_ev5 = cutoff_dt - dt.timedelta(minutes=33)
    set_min_time(t_ev5.hour, t_ev5.minute, r.randint(5, 40))
    say(b[15], f"我妈刚刷到图也想吃，她也要{sc['proxy_qty']}箱{short_of[p_hit]}，直接算我名下一起结算就行")
    say(leader, f"好嘞@{b[15]}，记你账上了[玫瑰]", 18, 45)
    sprinkle_chatter(2)

    # Event 6: b17 new explicit order + chatter in between + b18 "+1 同楼上 b17"
    t_ev6 = cutoff_dt - dt.timedelta(minutes=24)
    set_min_time(t_ev6.hour, t_ev6.minute, r.randint(5, 30))
    say(b[17], f"团长我新报一下：要1箱{p_miss}，1箱{p_hit}")
    say(leader, f"收到@{b[17]}，已经登记上了[微笑]", 12, 30)
    # Deliberate non-order noise between b17 and b18!
    say(chatters[1], "今天下班路上好堵车啊[捂脸]", 10, 25)
    sysmsg(f"系统消息：“{chatters[2]}” 拍了拍 “{leader}” 的肩膀", 8, 20)
    say(b[18], f"+1 同楼上{b[17]}，我也要一模一样的，麻烦团长记一下！", 12, 30)
    say(leader, f"好的@{b[18]}，按楼上{b[17]}那单同款给你登记上了[强]", 12, 30)
    sprinkle_chatter(3, allow_sys=False)

    # Event 7: Shortage swap notice from leader (~cutoff - 15 min)
    t_ev7 = cutoff_dt - dt.timedelta(minutes=15)
    set_min_time(t_ev7.hour, t_ev7.minute, r.randint(5, 25))
    say(
        leader,
        f"@所有人 【临时缺货替换公告】刚接到果园质检电话，今天这批{p_out}因降温冻伤全部停发了！"
        f"凡是已订{p_out}的邻居，默认自动改为同箱数的{p_hit}（按{p_hit}最终成交单价结算）。"
        f"如果不愿更换的，请在今晚 {cutoff_hm} 截单前在群里明确回复取消这部分{p_out}；"
        f"截单前未回复取消的均视为接受替换。其他品种照常发货，给大家添麻烦啦[抱拳]",
        10, 25,
    )
    say(chatters[2], f"幸好果园把关严，换发{short_of[p_hit]}也挺好的[微笑]", 15, 35)
    say(b[2], f"行呀，{short_of[p_hit]}家里也爱吃，不用麻烦了我直接接受换货[强]", 15, 35)

    # Refusal BEFORE cutoff by b8 (who ONLY ordered p_out -> drops to 0!)
    t_ref = cutoff_dt - dt.timedelta(minutes=6)
    set_min_time(t_ref.hour, t_ref.minute, r.randint(5, 35))
    say(b[8], f"团长，家里人不爱吃{short_of[p_hit]}，那我不换了，把我的{p_out}取消吧")
    say(leader, f"好的@{b[8]}，已把你的{p_out}取消了[微笑]", 15, 40)
    sprinkle_chatter(2, allow_sys=False)
    assert cur <= cutoff_dt, f"pre-cutoff chatter spilled past cutoff: {cur} > {cutoff_dt}"

    # -------- CUTOFF BOUNDARY --------
    cur = cutoff_dt + dt.timedelta(seconds=6)
    messages.append((
        cur,
        leader,
        f"@所有人 {cutoff_hm} 时间到，本次团购正式截单！清单正在发给果园锁单，截单时间之后的下单、加单或改单都不计入本次团购，统一算下一批哈[抱拳]",
    ))

    # -------- Post-Cutoff Messages (MUST ALL BE IGNORED!) --------
    set_min_time(cutoff_hour, 3, r.randint(5, 40))
    say(b[19], f"哎呀刚加班完才看到群！还能补报{sc['post_cutoff_pmiss']}箱{p_miss}吗？", 10, 30)
    say(leader, f"不好意思@{b[19]}，已经过 {cutoff_hm} 截单时间了，这次真报不上啦，算下一批优先给你留[抱拳]", 20, 50)

    set_min_time(cutoff_hour, 8, r.randint(5, 40))
    say(b[0], f"团长还能顺带帮我再加{sc['post_cutoff_phit']}箱{p_hit}不？", 10, 30)
    say(leader, f"过截单点啦@{b[0]}，果园已经接单打包了，这箱下周再给你带哈", 20, 50)

    set_min_time(cutoff_hour, 12, r.randint(5, 40))
    say(b[12], f"啊我刚开完会才刷到缺货公告！我不要换{short_of[p_hit]}了，把我的{p_out}取消吧", 10, 30)
    say(leader, f"不好意思@{b[12]}，已经过 {cutoff_hm} 截单时间提交给果园锁单了，按公告没法再取消，这次还是按约定给你换发同箱数{p_hit}哈[抱拳]", 20, 50)

    sprinkle_chatter(5, allow_sys=False)

    # Build top pinned announcement
    ann_lines = [
        "=== 微信群聊导出 ===",
        f"群名称：{sc['group_name']}",
        f"导出时间：{export_dt.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        f"=== 群公告（团长-{leader} 置顶） ===",
        f"本次邻里水果团购共 {len(products)} 个品种（按以下顺序登记与核算）：",
    ]
    for idx, p in enumerate(products, start=1):
        ann_lines.append(
            f"{idx}. {p.full_name}（简称：{p.short_name}）：零售价 {_fmt_yuan(p.retail_cents)} 元/箱，"
            f"全团满 {p.threshold} 箱享团购价 {_fmt_yuan(p.group_cents)} 元/箱"
        )
    ann_lines.extend([
        "",
        "【团购核算规则】",
        "1. 团购价门槛按各品种独立计算最终有效总箱数（不是三个品种相加）；达到或超过门槛则该品种全团按团购价结算，未达标按零售价结算。",
        f"2. 截单时间：{cutoff_str}（含当秒；超过该时间的任何下单、加单、改单或取消均不计入本次团购）。",
        "3. 接龙与改单：群里每一版新发出的 #接龙 都会吸收截至当时的聊天改动；最后一版 #接龙 之后至截单前在群里的有效报名、改单、代买、取消均直接计入最终结果。",
        "4. 姓名与合并：按截单时群成员最新群昵称合并统计（中途改过群昵称的前后订单合并到新昵称名下）；退单清零（总箱数为 0）的成员不列入汇总表。",
        "5. 若团长在截单前发布缺货替换通知，按通知规则执行（截单前未回复取消的默认接受替换并按替换后品种的最终单价结算）。",
        "",
        "=== 聊天记录 ===",
    ])

    body_lines = []
    for t, sender, text in messages:
        ts = t.strftime("%Y-%m-%d %H:%M:%S")
        if sender is None:
            body_lines.append(f"{ts} {text}")
        else:
            body_lines.append(f"{ts} {sender}")
            body_lines.append(text)
        body_lines.append("")

    full_text = "\n".join(ann_lines) + "\n" + "\n".join(body_lines)
    n_lines = len(full_text.splitlines())
    assert 300 <= n_lines <= 500, f"unexpected line count: {n_lines}"
    return full_text


def render(workdir: Path, seed: int) -> None:
    text = render_chat(seed)
    write(workdir / "群聊记录.txt", text)


def truth(seed: int) -> dict:
    sc = build_scenario(seed)
    return {
        "products": sc["prod_order"],
        "short_of": sc["short_of"],
        "rows": sc["rows"],
        "totals": sc["totals"],
        "grand_cents": sc["grand_cents"],
        "unit_cents": sc["unit_cents"],
    }
