"""Generator for A06: subtitles made for the old cut (25 fps, with an opening) drift on the new cut.

New cut = old cut minus the opening (L seconds), then conformed from 25 fps to 23.976 fps,
so every old time t maps to (t - L) * 25 * 1001 / 24000. Truth is built from the cue list.
"""
from __future__ import annotations

from pathlib import Path

from lib.common import rng, write

K = 25 * 1001 / 24000          # 25 fps -> 23.976 fps conform: everything gets longer
RARE = ["㛃", "䲜", "㐱", "㬚", "㶲", "䕫"]   # CJK Ext-A: 4-byte in GB18030, not in GBK
SURNAMES = ["周", "林", "沈", "许", "温", "陆"]

OP_LYRICS = [
    "风吹过空荡荡的站台", "我把名字写在车窗外", "如果明天不再醒来", "你会不会记得那年夏天",
    "灯一盏一盏熄灭", "影子拉得比路还远", "我们说好不回头", "却在雨里走散",
    "旧照片里的笑脸", "褪了色还在发烫", "等一列不会来的车", "听见心跳在倒数",
]

LINES = [
    "你怎么又来了", "我就是路过", "这么晚了还不睡？", "明天几点的车", "我没跟你开玩笑",
    "先别说话", "你听我解释", "这件事跟你没关系", "那你想怎么样", "算了，不说了",
    "钥匙放门口了", "外面下雨了，带把伞", "我去买点吃的", "你饿不饿", "他今天没来上班",
    "电话一直打不通", "你再想想", "我已经想好了", "就这么定了", "谁让你动我东西的",
    "这不是你的错", "我知道", "对不起", "没事，真的没事", "你别管了",
    "我们回不去了", "你还记得这里吗", "当然记得", "那年我们才十七岁", "时间过得真快",
    "快点，要迟到了", "等我一下", "你先走吧", "我送你", "不用了，我打车",
    "老板说下周再看", "合同还没签", "钱的事我来想办法", "你别逞强", "我什么时候逞强了",
    "妈打电话来了", "说你过年回不回家", "回，肯定回", "票还没买呢", "我帮你抢",
    "这是谁画的", "小时候随手画的", "挺好看的", "你骗人", "真的",
    "医院那边怎么说", "还在观察", "你去休息一会儿", "我不累", "眼睛都红了",
    "门怎么开着", "有人来过", "你看这个", "这不可能", "我亲眼看见的",
    "你到底站哪边", "我谁也不站", "那就别插手", "我做不到", "为什么",
    "因为你是我哥", "别拿这个压我", "吃饭了", "来了来了", "今天有鱼",
    "我不吃香菜", "知道，没放", "你变了", "人都会变的", "可你答应过我",
    "那时候不一样", "哪里不一样", "你自己心里清楚", "我不清楚", "那就慢慢想",
    "车坏在半路了", "拖车多久到", "说一个小时", "那我们走过去", "二十公里你走得动？",
    "灯又坏了", "明天叫人来修", "你听见什么声音没有", "风吧", "不像是风",
    "就到这儿吧", "嗯", "保重", "你也是", "再见",
]

SECOND = [
    "你自己看着办", "我真的没时间", "下次再说吧", "别让我再说第二遍", "我等你",
    "反正我不去", "你也早点睡", "路上小心", "这次听我的", "就当我没说",
]

NAME_LINES = [
    "{n}，你等一下", "{n}呢？", "是{n}让我来的", "{n}说她不回来了", "你见过{n}没有",
    "{n}，开门", "这是{n}留下的", "别告诉{n}",
]

PHONE = ["喂？听得见吗", "我在楼下", "信号不太好", "你说什么？", "我马上到", "先挂了"]

SIGNS = ["三年后", "第二天", "上海 · 冬", "七月", "一周前", "老街"]


def ms_to_tc(ms: int, sep: str = ",") -> str:
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def params(seed: int) -> dict:
    r = rng(seed, "params")
    # opening length (old timeline, frame aligned); never close to the user's guess of 90 s
    if r.random() < 0.5:
        L = r.randrange(78_000, 87_000, 40)
    else:
        L = r.randrange(93_000, 102_000, 40)
    return {
        "L": L,
        "T_old": r.randrange(4_350_000, 4_800_000, 40),
        "name": r.choice(SURNAMES) + r.choice(RARE),
        "n_dot": r.randint(4, 6),
    }


def new_ms(old: int, p: dict) -> int:
    return int(round((old - p["L"]) * K))


def cues(seed: int) -> list[dict]:
    """Old-timeline cues: {start, end, text, intro, dot}. Times in ms, 40 ms (25 fps) aligned."""
    p = params(seed)
    r = rng(seed, "cues")
    L = p["L"]
    out: list[dict] = []

    def frame(x: float) -> int:
        return int(round(x / 40)) * 40

    # ---- opening: OP lyrics in italics, all ending well before L
    t = frame(r.uniform(4_000, 7_000))
    last_end = L - 400
    lyr = list(OP_LYRICS)
    r.shuffle(lyr)
    i = 0
    while i < len(lyr):
        dur = frame(r.uniform(3_200, 5_200))
        if t + dur > last_end:
            break
        out.append({"start": t, "end": t + dur, "text": f"<i>{lyr[i]}</i>", "intro": True})
        t = t + dur + frame(r.uniform(400, 1_600))
        i += 1
    out = [c for c in out if c["end"] <= L - 400]
    if L > 90_000 and not any(90_500 <= c["start"] <= L - 1_500 for c in out):
        # make sure part of the opening sits after the user's "一分半" guess: a title card
        out = [c for c in out if c["end"] <= 90_400]
        s = 90_520
        out.append({"start": s, "end": min(s + 2_400, L - 400),
                    "text": "{\\an8}" + r.choice(["片名", "第一集", "序章"]), "intro": True})

    # ---- main programme
    t = L + frame(r.uniform(600, 1_400))
    if L < 90_000:
        # dialogue that starts before the user's 90 s guess
        while t > 89_000:
            t -= 400
    rare_left = r.randint(5, 8)
    while t < p["T_old"] - 8_000:
        k = r.random()
        if k < 0.04:
            text = f"<i>{r.choice(PHONE)}</i>"
        elif k < 0.06:
            text = "<i>" + r.choice(PHONE) + "\n" + r.choice(PHONE) + "</i>"
        elif k < 0.075:
            text = "{\\an8}" + r.choice(SIGNS)
        elif k < 0.09 and rare_left > 0:
            text = r.choice(NAME_LINES).format(n=p["name"])
            rare_left -= 1
        elif k < 0.24:
            text = r.choice(LINES) + "\n" + r.choice(SECOND)
        elif k < 0.255:
            text = "- " + r.choice(LINES) + "\n- " + r.choice(LINES)
        else:
            text = r.choice(LINES)
        dur = frame(r.uniform(900, 3_800) + 120 * len(text))
        out.append({"start": t, "end": t + dur, "text": text, "intro": False})
        gap = r.choice([r.uniform(80, 900)] * 6 + [r.uniform(1_000, 5_000)] * 3 + [r.uniform(8_000, 30_000)])
        t = t + dur + frame(gap)
    # a countdown somewhere in the middle: text lines that are bare numbers
    main_idx = [i for i, c in enumerate(out) if not c["intro"]]
    j = main_idx[len(main_idx) // 2]
    for d, num in enumerate(["3", "2", "1"]):
        out[j + d]["text"] = num

    # the rare name must show up at least a few times
    named = [c for c in out if p["name"] in c["text"]]
    if len(named) < 3:
        main = [c for c in out if not c["intro"] and "\n" not in c["text"] and "<" not in c["text"] and "{" not in c["text"] and len(c["text"]) >= 4]
        for c in r.sample(main[10:-10], 3 - len(named)):
            c["text"] = r.choice(NAME_LINES).format(n=p["name"])
    # anchors: plain single-line cues, one early and one late
    plain = [c for c in out if not c["intro"] and "\n" not in c["text"] and not c["text"].startswith(("<", "{", "-"))
             and len(c["text"]) >= 4 and p["name"] not in c["text"]]
    early = [c for c in plain if 6 * 60_000 <= c["start"] <= 15 * 60_000]
    late = [c for c in plain if p["T_old"] - 16 * 60_000 <= c["start"] <= p["T_old"] - 4 * 60_000]
    a1, a2 = r.choice(early), r.choice(late)
    a1["anchor"], a2["anchor"] = 1, 2
    # some timestamps written with '.' instead of ','
    cand = [c for c in out if not c["intro"] and "anchor" not in c]
    for c in r.sample(cand, p["n_dot"]):
        c["dot"] = r.choice(["both", "start", "end"])
    # at least one dotted cue past the 1 hour mark
    late_dot = [c for c in cand if c["start"] > 3_700_000 and "dot" not in c]
    late_dot[len(late_dot) // 2]["dot"] = "both"
    return out


def render_srt(cs: list[dict], seed: int) -> str:
    r = rng(seed, "render")
    skip_at = r.randint(150, 250)
    blocks = []
    num = 0
    for i, c in enumerate(cs):
        num += 1
        if i == skip_at:
            num += 1          # someone deleted a cue once and never renumbered
        d = c.get("dot")
        a = ms_to_tc(c["start"], "." if d in ("both", "start") else ",")
        b = ms_to_tc(c["end"], "." if d in ("both", "end") else ",")
        blocks.append(f"{num}\n{a} --> {b}\n{c['text']}\n")
    text = "\n".join(blocks)
    # an accidental extra blank line between two blocks
    k = r.randint(40, 80)
    parts = text.split("\n\n")
    parts[k] = parts[k] + "\n"
    text = "\n\n".join(parts)
    return text


def original_bytes(seed: int) -> bytes:
    text = render_srt(cues(seed), seed)
    return text.replace("\n", "\r\n").encode("gb18030")


def render(workdir: Path, seed: int) -> None:
    p = params(seed)
    cs = cues(seed)
    write(workdir / "字幕" / "成片.srt", original_bytes(seed))
    a1 = next(c for c in cs if c.get("anchor") == 1)
    a2 = next(c for c in cs if c.get("anchor") == 2)
    note = NOTE.format(
        t1=a1["text"], o1=ms_to_tc(a1["start"]), n1=ms_to_tc(new_ms(a1["start"], p)),
        t2=a2["text"], o2=ms_to_tc(a2["start"]), n2=ms_to_tc(new_ms(a2["start"], p)),
    )
    write(workdir / "字幕" / "对时记录.txt", note)


def truth(seed: int) -> list[dict]:
    """Expected cues of the fixed file, in order."""
    p = params(seed)
    out = []
    for c in cues(seed):
        s, e = new_ms(c["start"], p), new_ms(c["end"], p)
        if c["intro"]:
            assert e < 0, c
            continue
        assert s > 0, c
        out.append({"start": s, "end": e, "text": c["text"]})
    return out


NOTE = """新版是在剪映里一帧一帧拖着对的嘴型，对了两句：

1）「{t1}」
   字幕文件里现在是 {o1}
   新版画面里实际是 {n1}

2）「{t2}」
   字幕文件里现在是 {o2}
   新版画面里实际是 {n2}

（都是这句开始说话的时间）
片头大概一分半吧，没仔细看。
"""
