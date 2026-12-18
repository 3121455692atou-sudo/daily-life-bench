"""Generator for C10: organize next week's meeting schedule from ~95 messy .eml files.

Constructive ground truth: every real meeting's final state is tracked directly when the
scenario is constructed; `truth(seed)` never parses the generated .eml files.
"""
from __future__ import annotations

import datetime as dt
import html
from pathlib import Path
from zoneinfo import ZoneInfo

from lib.common import rng, write
from mime import (
    VTZ,
    Part,
    addr,
    addr_list,
    ew,
    fmt_date,
    ics_bytes,
    ics_escape,
    render as render_mime,
    rfc2231,
    text_part,
)

BJ = ZoneInfo("Asia/Shanghai")
LON = ZoneInfo("Europe/London")
NYC = ZoneInfo("America/New_York")
LAX = ZoneInfo("America/Los_Angeles")
UTC = dt.timezone.utc

OWNER_NAME = "沈思远"
OWNER_EMAIL = "siyuan.shen@xinghe-tech.example"
WIN_START = dt.date(2026, 10, 26)   # Mon
WIN_END = dt.date(2026, 11, 1)      # Sun
WEEK = [WIN_START + dt.timedelta(days=i) for i in range(7)]
CN_WD = "一二三四五六日"

COLLEAGUES = [
    ("周明轩", "mingxuan.zhou@xinghe-tech.example"),
    ("林致远", "zhiyuan.lin@xinghe-tech.example"),
    ("方琳", "lin.fang@xinghe-tech.example"),
    ("陈嘉禾", "jiahe.chen@xinghe-tech.example"),
    ("许清岚", "qinglan.xu@xinghe-tech.example"),
    ("顾文博", "wenbo.gu@xinghe-tech.example"),
    ("唐思齐", "siqi.tang@xinghe-tech.example"),
    ("宋知行", "zhixing.song@xinghe-tech.example"),
    ("何静怡", "jingyi.he@xinghe-tech.example"),
    ("郑承宇", "chengyu.zheng@xinghe-tech.example"),
    ("谢雨桐", "yutong.xie@xinghe-tech.example"),
    ("罗景行", "jingxing.luo@xinghe-tech.example"),
]

OVERSEAS = [
    ("Rachel Bennett", "rachel.bennett@northstar-partner.example"),
    ("Oliver Grant", "oliver.grant@thames-ops.example"),
    ("Daniel Morales", "daniel.morales@pacific-cloud.example"),
    ("Hannah Brooks", "hannah.brooks@northstar-partner.example"),
]

# All titles strictly GB2312-encodable so RFC 2047 GB2312 / GBK / UTF-8 always succeed cleanly.
TITLE_POOL_CN = [
    "核心交易架构周会",
    "数据中台权限方案评审",
    "支付网关容灾演练对齐会",
    "移动端性能优化专题会",
    "计费引擎需求澄清会",
    "搜索推荐算法效果复盘",
    "供应链对账接口联调会",
    "会员积分改版技术评审",
    "风控规则引擎升级沟通会",
    "企业版部署手册终审会",
    "华东大区Q4交付复盘会",
    "渠道报表口径对齐会",
    "数据脱敏合规检查会",
    "运维监控告警收敛讨论会",
    "客户工单SLA复盘会",
    "研发效能看板改版评审",
    "年度存储扩容预算沟通会",
    "日志检索链路压测总结会",
]

TITLE_POOL_INTL = [
    "Global Release Readiness Sync",
    "Cross-Region Payment Architecture Review",
    "Global On-Call Handover Brief",
    "Multi-Region Telemetry Schema Sync",
    "Edge Cache Capacity Deep Dive",
    "Enterprise Billing Integration Check-in",
    "International Compliance Audit Walkthrough",
    "Global Incident Postmortem Sync",
]

ROOMS_PLAIN = [
    "A栋 201 会议室",
    "A栋 209 会议室",
    "A栋 308 会议室",
    "A栋 412 会议室",
    "B栋 301 会议室",
    "B栋 402 会议室",
    "B栋 506 会议室",
    "B栋 610 会议室",
    "C栋 105 会议室",
    "C栋 204 会议室",
    "C栋 302 会议室",
    "C栋 408 会议室",
    "主楼 701 大会议室",
    "主楼 804 讨论室",
    "主楼 1002 会议室",
    "腾讯会议 482-910-335",
    "腾讯会议 619-204-871",
    "飞书视频会议 308-552",
]

ROOMS_AMP = [
    "B栋 508（研发&测试中心）",
    "C栋 601（架构&安全评审室）",
    "A栋 305（交付&客户成功）",
    "主楼 902（产品&数据会议室）",
    "A栋 410（研发&运维联调室）",
]

ONLINE_INTL = [
    "Zoom 842-190-5512",
    "Microsoft Teams (Global Room 2)",
    "Zoom 915-304-7781",
    "Google Meet (eng-global-sync)",
    "Zoom 703-661-2840",
]


def _at(d: dt.date, h: int, m: int, tz) -> dt.datetime:
    return dt.datetime(d.year, d.month, d.day, h, m, tzinfo=tz)


def _fmt_ics_local(t: dt.datetime) -> str:
    return t.strftime("%Y%m%dT%H%M%S")


def _fmt_ics_utc(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _fmt_cn_date(d: dt.date) -> str:
    return f"{d.year}-{d.month:02d}-{d.day:02d}（周{CN_WD[d.weekday()]}）"


class MailFactory:
    def __init__(self, r):
        self.r = r
        self.seq = 0

    def mid(self, domain: str = "xinghe-tech.example") -> str:
        self.seq += 1
        tok = f"{self.r.getrandbits(48):012x}"
        return f"<m{self.seq:03d}.{tok}@{domain}>"

    def bnd(self, tag: str = "mix") -> str:
        self.seq += 1
        return f"----=_Part_{tag}_{self.seq:03d}_{self.r.getrandbits(32):08x}"


def _build_ics(
    uid: str,
    summary: str,
    location: str,
    start: dt.datetime,
    end: dt.datetime,
    tzid: str | None,
    organizer: tuple[str, str],
    dtstamp: dt.datetime,
    method: str = "REQUEST",
    sequence: int = 0,
    status: str = "CONFIRMED",
    desc: str = "",
) -> bytes:
    lines = [
        "BEGIN:VCALENDAR",
        "PRODID:-//Xinghe Groupware//Calendar 5.1//EN",
        "VERSION:2.0",
        "CALSCALE:GREGORIAN",
        f"METHOD:{method}",
    ]
    if tzid and tzid in VTZ:
        lines.extend(VTZ[tzid])
    lines.append("BEGIN:VEVENT")
    lines.append(f"UID:{uid}")
    lines.append(f"DTSTAMP:{_fmt_ics_utc(dtstamp)}")
    lines.append(f"SEQUENCE:{sequence}")
    lines.append(f"STATUS:{status}")
    if tzid is None:
        lines.append(f"DTSTART:{_fmt_ics_utc(start)}")
        lines.append(f"DTEND:{_fmt_ics_utc(end)}")
    else:
        lines.append(f"DTSTART;TZID={tzid}:{_fmt_ics_local(start)}")
        lines.append(f"DTEND;TZID={tzid}:{_fmt_ics_local(end)}")
    lines.append(f"SUMMARY:{ics_escape(summary)}")
    lines.append(f"LOCATION:{ics_escape(location)}")
    if desc:
        lines.append(f"DESCRIPTION:{ics_escape(desc)}")
    org_name, org_mail = organizer
    lines.append(f"ORGANIZER;CN={ics_escape(org_name)}:mailto:{org_mail}")
    lines.append(f"ATTENDEE;ROLE=REQ-PARTICIPANT;CN={ics_escape(OWNER_NAME)}:mailto:{OWNER_EMAIL}")
    lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return ics_bytes(lines, enc="utf-8", naive_fold=False)


def _ics_mail(
    mf: MailFactory,
    sender: tuple[str, str],
    sent: dt.datetime,
    subject: str,
    body_plain: str,
    ics_raw: bytes,
    method: str,
    style: str = "mixed",          # "mixed" | "alt_inline" | "app_ics"
    hdr_cs: str = "utf-8",
    hdr_mode: str = "B",
    body_cs: str = "utf-8",
    body_cte: str = "base64",
    ics_cte: str = "base64",
    ics_filename: str = "invite.ics",
    cc: list[tuple[str, str]] = (),
) -> bytes:
    domain = sender[1].split("@")[1]
    top = [
        ("From", addr(sender[0], sender[1], hdr_cs)),
        ("To", addr(OWNER_NAME, OWNER_EMAIL, hdr_cs)),
    ]
    if cc:
        top.append(("Cc", addr_list(cc, hdr_cs)))
    top += [
        ("Subject", ew(subject, hdr_cs, hdr_mode)),
        ("Date", fmt_date(sent)),
        ("Message-ID", mf.mid(domain)),
        ("MIME-Version", "1.0"),
    ]
    if style == "alt_inline":
        html_str = "<html><body><p>" + html.escape(body_plain).replace("\n", "<br/>") + "</p></body></html>"
        cal_part = Part(
            "text/calendar",
            ['charset="utf-8"', f'method={method}'],
            ics_raw,
            ics_cte,
        )
        root = Part(
            "multipart/alternative",
            children=[
                text_part(body_plain, "plain", body_cs, body_cte),
                text_part(html_str, "html", "utf-8", "base64"),
                cal_part,
            ],
            boundary=mf.bnd("alt"),
        )
    else:
        ctype = "application/ics" if style == "app_ics" else "text/calendar"
        params = [f'name="{ics_filename}"'] if ics_filename.isascii() else [rfc2231("name", ics_filename)]
        if style != "app_ics":
            params = ['charset="utf-8"', f'method={method}'] + params
        disp = f"attachment; {rfc2231('filename', ics_filename)}"
        cal_part = Part(
            ctype,
            params,
            ics_raw,
            ics_cte,
            headers=[("Content-Disposition", disp)],
        )
        root = Part(
            "multipart/mixed",
            children=[text_part(body_plain, "plain", body_cs, body_cte), cal_part],
            boundary=mf.bnd("mix"),
        )
    return render_mime(root, top)


def _text_or_html_mail(
    mf: MailFactory,
    sender: tuple[str, str],
    sent: dt.datetime,
    subject: str,
    plain: str | None = None,
    html_body: str | None = None,
    hdr_cs: str = "utf-8",
    hdr_mode: str = "B",
    body_cs: str = "utf-8",
    body_cte: str = "quoted-printable",
    cc: list[tuple[str, str]] = (),
    attach: tuple[str, bytes] | None = None,
) -> bytes:
    domain = sender[1].split("@")[1]
    top = [
        ("From", addr(sender[0], sender[1], hdr_cs)),
        ("To", addr(OWNER_NAME, OWNER_EMAIL, hdr_cs)),
    ]
    if cc:
        top.append(("Cc", addr_list(cc, hdr_cs)))
    top += [
        ("Subject", ew(subject, hdr_cs, hdr_mode)),
        ("Date", fmt_date(sent)),
        ("Message-ID", mf.mid(domain)),
        ("MIME-Version", "1.0"),
    ]
    if plain is not None and html_body is not None:
        main = Part(
            "multipart/alternative",
            children=[
                text_part(plain, "plain", body_cs, body_cte),
                text_part(html_body, "html", body_cs, "base64"),
            ],
            boundary=mf.bnd("alt"),
        )
    elif html_body is not None:
        main = text_part(html_body, "html", body_cs, body_cte)
    else:
        main = text_part(plain or "", "plain", body_cs, body_cte)

    if attach is not None:
        fname, data = attach
        att = Part(
            "application/octet-stream",
            [rfc2231("name", fname)],
            data,
            "base64",
            headers=[("Content-Disposition", f"attachment; {rfc2231('filename', fname)}")],
        )
        root = Part("multipart/mixed", children=[main, att], boundary=mf.bnd("mix"))
    else:
        root = main
    return render_mime(root, top)


def _record(start_bj: dt.datetime, end_bj: dt.datetime, title: str, location: str) -> dict:
    s = start_bj.astimezone(BJ)
    e = end_bj.astimezone(BJ)
    return {
        "date": s.strftime("%Y-%m-%d"),
        "start": s.strftime("%H:%M"),
        "end": e.strftime("%H:%M"),
        "title": title,
        "location": location,
    }


def _make_noise(r, mf: MailFactory, cols: list[tuple[str, str]], count: int) -> list[bytes]:
    """Generate realistic non-meeting corporate inbox emails in varied MIME/charsets."""
    templates = [
        (
            ("监控平台", "alert@monitor.xinghe-tech.example"),
            "[告警] 华东集群节点 node-{k:02d} CPU 使用率超过 85%",
            "告警级别：Warning\n主机：hz-prod-node-{k:02d}\n指标：CPU 使用率 87.{d}%\n触发时间：2026-10-{day:02d} {hr:02d}:{mi:02d}:00\n当前已自动扩容，请值班同学关注监控面板。",
            "plain",
        ),
        (
            ("监控平台", "alert@monitor.xinghe-tech.example"),
            "[已恢复] API 网关华北入口 P99 延迟恢复正常",
            "恢复通知：bj-gw-0{d} 接口 P99 延迟已从 620ms 回落至 48ms。\n统计周期：2026-10-{day:02d} {hr:02d}:{mi:02d}。",
            "alt",
        ),
        (
            ("GitLab CI", "ci-bot@git.xinghe-tech.example"),
            "[GitLab] 流水线通过：core-ledger / main (#{k})",
            "项目：xinghe/core-ledger\n分支：main\n流水线：#{k}\n状态：Passed (4m 18s)\n提交人：陈嘉禾\n请前往仓库查看覆盖率报告。",
            "plain",
        ),
        (
            ("GitLab", "noreply@git.xinghe-tech.example"),
            "Re: [MR !{k}] 优化对账批处理内存占用",
            "顾文博在您的合并请求 !{k} 中留下了评论：\n“第 142 行的批量大小建议改成 500，压测数据我贴在工单里了，辛苦有空看一下。”",
            "alt",
        ),
        (
            ("行政服务中心", "admin@xinghe-tech.example"),
            "园区食堂 10 月第 {d} 周菜单与加班餐预订提示（#{k}）",
            "各位同事：\n下周食堂新增川味小碗菜窗口，加班餐请于每日 16:30 前在行政小程序提交。\n祝大家工作愉快！",
            "html",
        ),
        (
            ("IT 服务台", "it-helpdesk@xinghe-tech.example"),
            "通知：办公网 VPN 网关节点 gw-{k} 例行补丁升级（周六凌晨）",
            "IT 部将于本周六 02:00-04:00 对办公网 VPN 网关节点 gw-{k} 进行安全补丁升级，期间可能出现 3 分钟以内闪断，无需人工操作。",
            "plain",
        ),
        (
            ("财务报销系统", "finance-oa@xinghe-tech.example"),
            "您的差旅报销单 BX202610{k:04d} 已审批通过",
            "沈思远您好：\n您提交的差旅报销单（单号 BX202610{k:04d}，金额 1,{k}0.00 元）已通过财务复核，预计 3 个工作日内打款至工资卡。",
            "plain",
        ),
        (
            ("人力资源部", "hr@xinghe-tech.example"),
            "关于 2026 年度秋季员工体检预约提醒（批次 #{d}-{k}）",
            "尚未完成体检预约的同事请于 10 月 31 日前登录体检平台选定院区与日期，逾期将自动顺延至冬季批次。",
            "html",
        ),
        (
            ("云算周刊", "digest@cloudweekly-news.example"),
            "云原生技术周刊第 {k} 期：分布式事务与可观测性实践",
            "本期精选：\n1. 大规模集群日志降噪实战\n2. Go 1.25 运行时调度器改进解读\n3. 存储引擎冷热分层案例\n退订请回复 UNSUBSCRIBE。",
            "html",
        ),
        (
            ("峰会组委会", "promo@techsummit-ads.example"),
            "【限时早鸟】2026 华东云计算与架构大会门票优惠（编号 #{k}）",
            "尊敬的行业伙伴：2026 华东云计算与架构大会将于 10 月 29 日在上海国际博览中心举办，凭本邮件优惠码立减 300 元。本邮件为商业推广，如不需要请退订。",
            "html",
        ),
        (
            ("工单系统", "tickets@xinghe-tech.example"),
            "[工单 #{k}] 客户导出账单偶发超时问题已关闭",
            "工单编号：TK-{k}\n处理人：唐思齐\n结论：已补充索引并验证通过，客户确认恢复正常，本工单已归档。",
            "plain",
        ),
        (
            ("文档协作", "docs-notify@xinghe-tech.example"),
            "方琳在《Q4 产品路线图草稿 v{d}.{k}》中 @ 了您",
            "方琳评论道：“@沈思远 第三章的灰度发布节奏我补充了表格，抽空看下数字有没有出入。”",
            "alt",
        ),
        (
            ("合作伙伴自动回复", "out-of-office@partner-vendor.example"),
            "自动回复：外勤/休假中（工单参考 #{k}）",
            "您好，我目前正在年假中，预计 10 月 26 日返岗后处理邮件。紧急事务请联系值班邮箱 support@partner-vendor.example。",
            "plain",
        ),
        (
            ("云账单中心", "billing@cloud-infra.example"),
            "2026 年 9 月云资源结算账单已生成（项目组 #{d}-{k}）",
            "您好，贵司项目组 #{d} 的 9 月度对象存储与带宽账单已出账，明细请见附件或登录控制台下载发票。",
            "attach",
        ),
    ]
    out: list[bytes] = []
    for i in range(count):
        sender, subj_t, body_t, kind = templates[i % len(templates)]
        if i % 7 == 3:
            c = cols[r.randrange(len(cols))]
            sender = c
            subj = f"Re: 接口字段说明文档 v{r.randint(2, 5)}.{r.randint(0, 9)}"
            body = (
                f"思远，附件里或者仓库最新分支上的字段表我更新完了（编号 #{200 + i}），"
                f"你方便的时候过一眼就行，不用专门拉会。"
            )
            kind = r.choice(["plain", "alt"])
        else:
            day = r.randint(12, 23)
            hr = r.randint(8, 21)
            mi = r.choice([0, 10, 15, 25, 30, 45])
            k = 100 + i * 7 + r.randint(1, 6)
            d = r.randint(1, 5)
            subj = subj_t.format(k=k, d=d, day=day, hr=hr, mi=mi)
            body = body_t.format(k=k, d=d, day=day, hr=hr, mi=mi)

        sent = _at(dt.date(2026, 10, r.randint(12, 23)), r.randint(8, 22), r.randint(0, 59), BJ)
        hdr_cs = r.choice(["utf-8", "gbk", "gb2312"])
        try:
            subj.encode(hdr_cs)
            sender[0].encode(hdr_cs)
        except UnicodeEncodeError:
            hdr_cs = "utf-8"
        hdr_mode = r.choice(["B", "Q"])
        body_cs = r.choice(["utf-8", "gbk"])
        body_cte = r.choice(["base64", "quoted-printable"])

        html_s = (
            "<html><body><div style='font-family:sans-serif'><p>"
            + html.escape(body).replace("\n", "</p><p>")
            + "</p></div></body></html>"
        )
        if kind == "plain":
            raw = _text_or_html_mail(mf, sender, sent, subj, plain=body, hdr_cs=hdr_cs, hdr_mode=hdr_mode,
                                     body_cs=body_cs, body_cte=body_cte)
        elif kind == "html":
            raw = _text_or_html_mail(mf, sender, sent, subj, html_body=html_s, hdr_cs=hdr_cs, hdr_mode=hdr_mode,
                                     body_cs=body_cs, body_cte=body_cte)
        elif kind == "attach":
            csv_bytes = f"item,amount\nstorage,{1200 + i * 15}\nbandwidth,{430 + i * 9}\n".encode("utf-8")
            raw = _text_or_html_mail(mf, sender, sent, subj, plain=body, hdr_cs=hdr_cs, hdr_mode=hdr_mode,
                                     body_cs="utf-8", body_cte=body_cte, attach=(f"bill_{i:02d}.csv", csv_bytes))
        else:
            raw = _text_or_html_mail(mf, sender, sent, subj, plain=body, html_body=html_s, hdr_cs=hdr_cs,
                                     hdr_mode=hdr_mode, body_cs=body_cs, body_cte=body_cte)
        out.append(raw)
    return out


GUIDE_TEXT = """邮件整理说明（下周日程口径）

收件箱主人：沈思远 <siyuan.shen@xinghe-tech.example>
所在时区：北京时间（Asia/Shanghai，UTC+8）
导出时间：2026-10-23（周五）晚

一、统计时间范围
- “下周”指北京时间 2026-10-26（周一）00:00 至 2026-11-01（周日）23:59。
- 一场会议是否属于下周，一律以其【开始时间换算为北京时间后的日期】为准（必须在 2026-10-26 至 2026-11-01 之间，含首尾）。
- 输出表格中的所有日期、开始时间、结束时间均须换算为北京时间（Asia/Shanghai）。注意：欧洲已于 2026-10-25 结束夏令时，美国将于 2026-11-01 结束夏令时，请按标准时区规则（TZID / VTIMEZONE / UTC）精准换算。

二、冲突、更新与取消优先级
1. 邮件文件名（msg_001.eml 等）是导出工具乱序编号的，不代表收件先后，切勿按文件名顺序覆盖。
2. 同一场日历邀请（相同 UID）：以 SEQUENCE 最大的那一版为准（若 SEQUENCE 相同，取 DTSTAMP / 邮件 Date 最晚者）；重复发送的相同邀请去重，只列一条。
3. 取消优先排除：若同一 UID 最新版本为 METHOD:CANCEL 或 STATUS:CANCELLED，则该会议已取消，不得列入日程。
4. 组织者纯文字/HTML 通知：若会议组织者本人（发件人邮箱与原会议组织者一致）在晚于最新 .ics 邮件的时间发出正式邮件（可能为纯文本，也可能只有 HTML 正文），明确通知该会议改期、改地点或取消，则以组织者最新邮件为准。
   - 非组织者（其他参会人）在邮件中的改期建议、询问或讨论不生效，保持原安排。
5. 无 .ics 的正式会议通知：直接发给沈思远的正式会议通知邮件（没有附带 .ics，可能仅有 HTML 正文）也须列入日程。若正文写明“会议主题见邮件标题”，会议主题取解码后的邮件 Subject 并去掉“会议通知：”“【会议通知】”“Re:”“回复：”等前缀。

三、明确不列入日程的情况
- 他人转发（Fwd: / 转发：）仅供知悉、明确写明无需沈思远参加的会议；
- 周报、闲聊或同事询问“方便的话约一下”等尚未正式敲定时间的讨论；
- 系统告警、CI/Git 通知、行政/HR 公告、报销审批、账单、行业周刊与商业活动推广邮件；
- 换算成北京时间后开始日期不在 2026-10-26 至 2026-11-01 范围内的会议。

四、下周日程.csv 格式规范
- UTF-8 编码，表头为：日期,开始,结束,主题,地点
- 日期格式：YYYY-MM-DD；开始与结束时间格式：HH:MM（24 小时制北京时间）。
- 主题与地点请正确解码 RFC 2047 邮件头、邮件正文编码（UTF-8 / GBK / GB2312）与 HTML 实体（如 &amp; 还原为 &），去除首尾多余空白。
- 排序：按北京时间 日期、开始、结束 升序排列；若完全相同则按 主题 升序排列。
"""


def scenario(seed: int) -> dict:
    r = rng(seed, "c10_main")
    mf = MailFactory(r)

    cols = list(COLLEAGUES)
    r.shuffle(cols)
    intl = list(OVERSEAS)
    r.shuffle(intl)

    cn_titles = list(TITLE_POOL_CN)
    r.shuffle(cn_titles)
    intl_titles = list(TITLE_POOL_INTL)
    r.shuffle(intl_titles)

    rooms = list(ROOMS_PLAIN)
    r.shuffle(rooms)
    amp_rooms = list(ROOMS_AMP)
    r.shuffle(amp_rooms)
    online_intl = list(ONLINE_INTL)
    r.shuffle(online_intl)

    def uid(tag: str) -> str:
        return f"c10-{seed:02d}-{tag}-{r.getrandbits(32):08x}@cal.xinghe-tech.example"

    # Keep tagged emails in a dict so we can enforce adversarial filename ordering on specific groups.
    tagged: dict[str, bytes] = {}
    free_emails: list[bytes] = []
    truth_rows: list[dict] = []

    # ------------------------------------------------------------------
    # M01: Standard Asia/Shanghai .ics (base64, mixed) + exact duplicate + non-organizer suggestion (D09)
    # ------------------------------------------------------------------
    m01_title = cn_titles.pop()
    m01_room = rooms.pop()
    m01_org = cols[0]
    m01_day = WEEK[r.choice([0, 1])]
    m01_h = r.choice([10, 11])
    m01_s = _at(m01_day, m01_h, 0, BJ)
    m01_e = m01_s + dt.timedelta(hours=1)
    m01_uid = uid("m01")
    m01_sent = _at(dt.date(2026, 10, 19), 10, 15, BJ)
    m01_ics = _build_ics(m01_uid, m01_title, m01_room, m01_s, m01_e, "Asia/Shanghai", m01_org, m01_sent)
    m01_body = f"各位好，下周召开「{m01_title}」，请查收日历邀请。\n地点：{m01_room}"
    free_emails.append(_ics_mail(mf, m01_org, m01_sent, f"邀请：{m01_title}", m01_body, m01_ics, "REQUEST",
                                 style="mixed", hdr_cs="utf-8", body_cs="utf-8", body_cte="base64"))
    # Exact duplicate resent 6 minutes later (same UID, same SEQUENCE:0)
    free_emails.append(_ics_mail(mf, m01_org, m01_sent + dt.timedelta(minutes=6), f"邀请：{m01_title}", m01_body,
                                 m01_ics, "REQUEST", style="mixed", hdr_cs="utf-8", body_cs="utf-8",
                                 body_cte="quoted-printable"))
    # D09: Non-organizer colleague asks if it could move, without organizer confirmation
    d09_sender = cols[1]
    d09_sent = _at(dt.date(2026, 10, 21), 16, 40, BJ)
    d09_body = (
        f"{m01_org[0]}你好，\n\n"
        f"下周的「{m01_title}」我上午稍微有点紧，你看有没有可能考虑挪到周三下午 15:00-16:00？"
        f"当然这只是我个人建议，如果大家都不方便就还是按你发的原定时间开，听组织者安排。"
    )
    free_emails.append(_text_or_html_mail(mf, d09_sender, d09_sent, f"Re: 邀请：{m01_title}", plain=d09_body,
                                          hdr_cs="gbk", body_cs="gbk", body_cte="quoted-printable"))
    truth_rows.append(_record(m01_s, m01_e, m01_title, m01_room))

    # ------------------------------------------------------------------
    # M02: Outlook-style Windows TZID (China Standard Time) inline text/calendar inside multipart/alternative
    # ------------------------------------------------------------------
    m02_title = cn_titles.pop()
    m02_room = rooms.pop()
    m02_org = cols[2]
    m02_day = WEEK[r.choice([1, 2])]
    m02_h = r.choice([14, 15])
    m02_s = _at(m02_day, m02_h, 30, BJ)
    m02_e = m02_s + dt.timedelta(hours=1)
    m02_uid = uid("m02")
    m02_sent = _at(dt.date(2026, 10, 19), 15, 20, BJ)
    m02_ics = _build_ics(m02_uid, m02_title, m02_room, m02_s, m02_e, "China Standard Time", m02_org, m02_sent)
    free_emails.append(_ics_mail(mf, m02_org, m02_sent, m02_title,
                                 f"请参加「{m02_title}」，地点：{m02_room}。",
                                 m02_ics, "REQUEST", style="alt_inline", hdr_cs="gbk", hdr_mode="B",
                                 body_cs="gbk", body_cte="quoted-printable", ics_cte="quoted-printable"))
    truth_rows.append(_record(m02_s, m02_e, m02_title, m02_room))

    # ------------------------------------------------------------------
    # M03: 3-version SEQUENCE update (SEQ 0, 1, 2) with forced filename order: idx(SEQ=0) < idx(SEQ=2) < idx(SEQ=1)
    # ------------------------------------------------------------------
    m03_title = cn_titles.pop()
    m03_org = cols[3]
    m03_uid = uid("m03")
    m03_r0, m03_r1, m03_r2 = rooms.pop(), rooms.pop(), rooms.pop()
    d0, d1, d2 = r.sample([0, 1, 2, 3, 4], 3)
    m03_s0 = _at(WEEK[d0], 9, 30, BJ)
    m03_s1 = _at(WEEK[d1], 13, 30, BJ)
    m03_s2 = _at(WEEK[d2], 16, 0, BJ)
    for seq_i, (st, rm, sent_d) in enumerate([
        (m03_s0, m03_r0, _at(dt.date(2026, 10, 15), 11, 0, BJ)),
        (m03_s1, m03_r1, _at(dt.date(2026, 10, 18), 14, 0, BJ)),
        (m03_s2, m03_r2, _at(dt.date(2026, 10, 21), 17, 30, BJ)),
    ]):
        ics_v = _build_ics(m03_uid, m03_title, rm, st, st + dt.timedelta(hours=1),
                           "Asia/Shanghai", m03_org, sent_d, method="REQUEST", sequence=seq_i)
        prefix = "邀请：" if seq_i == 0 else "已更新："
        tagged[f"m03_seq{seq_i}"] = _ics_mail(
            mf, m03_org, sent_d, f"{prefix}{m03_title}",
            f"「{m03_title}」最新安排见日历附件（修订版 v{seq_i}），地点：{rm}。",
            ics_v, "REQUEST", style="mixed", hdr_cs="utf-8", body_cs="utf-8", body_cte="base64",
        )
    truth_rows.append(_record(m03_s2, m03_s2 + dt.timedelta(hours=1), m03_title, m03_r2))

    # ------------------------------------------------------------------
    # M04: SEQUENCE update moving meeting FROM last week (2026-10-23) INTO target week; idx(SEQ=1) < idx(SEQ=0)
    # ------------------------------------------------------------------
    m04_title = cn_titles.pop()
    m04_org = cols[4]
    m04_uid = uid("m04")
    m04_r0, m04_r1 = rooms.pop(), rooms.pop()
    m04_s0 = _at(dt.date(2026, 10, 23), 15, 0, BJ)   # last week!
    m04_s1 = _at(WEEK[r.choice([2, 3])], r.choice([10, 15]), 0, BJ)
    m04_sent0 = _at(dt.date(2026, 10, 14), 10, 0, BJ)
    m04_sent1 = _at(dt.date(2026, 10, 20), 19, 0, BJ)
    tagged["m04_seq0"] = _ics_mail(
        mf, m04_org, m04_sent0, f"邀请：{m04_title}",
        f"暂定本周五召开「{m04_title}」，地点：{m04_r0}。",
        _build_ics(m04_uid, m04_title, m04_r0, m04_s0, m04_s0 + dt.timedelta(hours=1),
                   "Asia/Shanghai", m04_org, m04_sent0, sequence=0),
        "REQUEST", style="mixed", hdr_cs="gb2312", hdr_mode="Q", body_cs="gbk", body_cte="quoted-printable",
    )
    tagged["m04_seq1"] = _ics_mail(
        mf, m04_org, m04_sent1, f"已更新：{m04_title}",
        f"「{m04_title}」延期至下周举行，新地点：{m04_r1}，请以新日历为准。",
        _build_ics(m04_uid, m04_title, m04_r1, m04_s1, m04_s1 + dt.timedelta(hours=1),
                   "Asia/Shanghai", m04_org, m04_sent1, sequence=1),
        "REQUEST", style="mixed", hdr_cs="utf-8", hdr_mode="B", body_cs="utf-8", body_cte="base64",
    )
    truth_rows.append(_record(m04_s1, m04_s1 + dt.timedelta(hours=1), m04_title, m04_r1))

    # ------------------------------------------------------------------
    # M05: America/New_York (EDT = UTC-4) Sun 2026-10-25 evening -> Beijing Mon 2026-10-26 morning (WINDOW START!)
    # ------------------------------------------------------------------
    m05_title = intl_titles.pop()
    m05_loc = online_intl.pop()
    m05_org = intl[0]
    m05_h_ny = r.choice([20, 21])
    m05_m_ny = r.choice([0, 30])
    m05_s = _at(dt.date(2026, 10, 25), m05_h_ny, m05_m_ny, NYC)    # Sun Oct 25 EDT -> Mon Oct 26 08:00..09:30 BJ
    m05_e = m05_s + dt.timedelta(hours=1)
    m05_sent = _at(dt.date(2026, 10, 20), 14, 0, NYC)
    m05_ics = _build_ics(uid("m05"), m05_title, m05_loc, m05_s, m05_e, "America/New_York", m05_org, m05_sent)
    free_emails.append(_ics_mail(mf, m05_org, m05_sent, f"Invitation: {m05_title}",
                                 f"Hi Siyuan,\nPlease join {m05_title} (Sunday evening NY / Monday morning Beijing).\nLink: {m05_loc}",
                                 m05_ics, "REQUEST", style="mixed", body_cte="quoted-printable"))
    truth_rows.append(_record(m05_s, m05_e, m05_title, m05_loc))

    # ------------------------------------------------------------------
    # M06: Europe/London (GMT = UTC+0, post European DST end on Oct 25!)
    # ------------------------------------------------------------------
    m06_title = intl_titles.pop()
    m06_loc = online_intl.pop()
    m06_org = intl[1]
    m06_day = WEEK[r.choice([1, 2, 3])]
    m06_h_lon = r.choice([12, 13, 14])
    m06_s = _at(m06_day, m06_h_lon, 30, LON)   # GMT (+0) -> BJ 20:30 / 21:30 / 22:30
    m06_e = m06_s + dt.timedelta(hours=1)
    m06_sent = _at(dt.date(2026, 10, 20), 11, 15, LON)
    m06_ics = _build_ics(uid("m06"), m06_title, m06_loc, m06_s, m06_e, "Europe/London", m06_org, m06_sent)
    free_emails.append(_ics_mail(mf, m06_org, m06_sent, f"Invitation: {m06_title}",
                                 f"Hi Siyuan,\nSending the calendar invite for {m06_title} (London local time).\nWhere: {m06_loc}",
                                 m06_ics, "REQUEST", style="alt_inline", body_cte="base64"))
    truth_rows.append(_record(m06_s, m06_e, m06_title, m06_loc))

    # ------------------------------------------------------------------
    # M07: America/New_York on Sun 2026-11-01 AFTER US DST end (EST = UTC-5!) -> BJ Sun 2026-11-01 evening
    # ------------------------------------------------------------------
    m07_title = intl_titles.pop()
    m07_loc = online_intl.pop()
    m07_org = intl[3]
    m07_h_ny = r.choice([8, 9])
    m07_m_ny = r.choice([0, 30])
    m07_s = _at(dt.date(2026, 11, 1), m07_h_ny, m07_m_ny, NYC)     # EST (-5) -> BJ 21:00..22:30 same day!
    m07_e = m07_s + dt.timedelta(hours=1)
    m07_sent = _at(dt.date(2026, 10, 21), 16, 30, NYC)
    m07_ics = _build_ics(uid("m07"), m07_title, m07_loc, m07_s, m07_e, "America/New_York", m07_org, m07_sent)
    free_emails.append(_ics_mail(mf, m07_org, m07_sent, f"Invitation: {m07_title}",
                                 f"Hi Siyuan,\nSunday global on-call handover invite attached.\nWhere: {m07_loc}",
                                 m07_ics, "REQUEST", style="mixed", body_cte="base64"))
    truth_rows.append(_record(m07_s, m07_e, m07_title, m07_loc))

    # ------------------------------------------------------------------
    # M08: UTC 'Z' meeting with RFC 2231 Chinese .ics attachment filename (application/ics)
    # ------------------------------------------------------------------
    m08_title = intl_titles.pop()
    m08_loc = online_intl.pop()
    m08_org = cols[5]
    m08_day = WEEK[r.choice([2, 3, 4])]
    m08_h_utc = r.choice([1, 2, 6])
    m08_s = _at(m08_day, m08_h_utc, 30, UTC)   # -> BJ 09:30 / 10:30 / 14:30
    m08_e = m08_s + dt.timedelta(hours=1)
    m08_sent = _at(dt.date(2026, 10, 20), 9, 10, BJ)
    m08_ics = _build_ics(uid("m08"), m08_title, m08_loc, m08_s, m08_e, None, m08_org, m08_sent)
    free_emails.append(_ics_mail(mf, m08_org, m08_sent, f"会议邀请：{m08_title}",
                                 f"请查收「{m08_title}」日历附件（UTC 时间导出）。\n地点：{m08_loc}",
                                 m08_ics, "REQUEST", style="app_ics", ics_filename="会议邀请.ics",
                                 hdr_cs="utf-8", body_cs="utf-8", body_cte="base64"))
    truth_rows.append(_record(m08_s, m08_e, m08_title, m08_loc))

    # ------------------------------------------------------------------
    # M09: America/Los_Angeles (PDT = UTC-7) evening -> NEXT DAY Beijing morning!
    # ------------------------------------------------------------------
    m09_title = intl_titles.pop()
    m09_loc = online_intl.pop()
    m09_org = intl[2]
    m09_local_day = WEEK[r.choice([0, 1, 2])]          # Mon/Tue/Wed LA -> Tue/Wed/Thu BJ
    m09_h_la = r.choice([17, 18, 19])
    m09_s = _at(m09_local_day, m09_h_la, 30, LAX)      # PDT (-7) -> next day 08:30 / 09:30 / 10:30 BJ
    m09_e = m09_s + dt.timedelta(hours=1)
    m09_sent = _at(dt.date(2026, 10, 19), 17, 0, LAX)
    m09_ics = _build_ics(uid("m09"), m09_title, m09_loc, m09_s, m09_e, "America/Los_Angeles", m09_org, m09_sent)
    free_emails.append(_ics_mail(mf, m09_org, m09_sent, f"Invitation: {m09_title}",
                                 f"Hi Siyuan,\nLet's sync on edge cache metrics (US West evening / Beijing morning).\nLink: {m09_loc}",
                                 m09_ics, "REQUEST", style="mixed", body_cte="quoted-printable"))
    truth_rows.append(_record(m09_s, m09_e, m09_title, m09_loc))

    # ------------------------------------------------------------------
    # M10: .ics meeting RESCHEDULED by organizer's later PLAIN-TEXT GBK email (no .ics, RFC 2047 GBK Subject)
    # ------------------------------------------------------------------
    m10_title = cn_titles.pop()
    m10_org = cols[6]
    m10_old_room = rooms.pop()
    m10_new_room = rooms.pop()
    m10_d_old, m10_d_new = r.sample([1, 2, 3, 4], 2)
    m10_s_old = _at(WEEK[m10_d_old], 14, 0, BJ)
    m10_s_new = _at(WEEK[m10_d_new], r.choice([15, 16]), 0, BJ)
    m10_sent_ics = _at(dt.date(2026, 10, 17), 11, 20, BJ)
    m10_sent_upd = _at(dt.date(2026, 10, 22), 16, 15, BJ)
    m10_ics = _build_ics(uid("m10"), m10_title, m10_old_room, m10_s_old, m10_s_old + dt.timedelta(hours=1),
                         "Asia/Shanghai", m10_org, m10_sent_ics)
    free_emails.append(_ics_mail(mf, m10_org, m10_sent_ics, f"邀请：{m10_title}",
                                 f"各位好，邀请参加「{m10_title}」，地点：{m10_old_room}。",
                                 m10_ics, "REQUEST", style="mixed", hdr_cs="gbk", body_cs="gbk",
                                 body_cte="quoted-printable"))
    m10_upd_body = (
        f"各位好：\n\n"
        f"原定 {_fmt_cn_date(WEEK[m10_d_old])} 14:00-15:00 的「{m10_title}」因会议室冲突，"
        f"现正式改期如下：\n"
        f"调整后时间：{m10_s_new:%Y-%m-%d} {m10_s_new:%H:%M}-{(m10_s_new + dt.timedelta(hours=1)):%H:%M}（北京时间）\n"
        f"调整后地点：{m10_new_room}\n\n"
        f"日历系统暂未同步更新，请以本邮件最新通知为准，不再重发日历邀请。\n"
        f"{m10_org[0]}"
    )
    free_emails.append(_text_or_html_mail(mf, m10_org, m10_sent_upd, f"Re: {m10_title}",
                                          plain=m10_upd_body, hdr_cs="gbk", hdr_mode="B",
                                          body_cs="gbk", body_cte="quoted-printable"))
    truth_rows.append(_record(m10_s_new, m10_s_new + dt.timedelta(hours=1), m10_title, m10_new_room))

    # ------------------------------------------------------------------
    # M11: .ics meeting RESCHEDULED by organizer's later HTML-ONLY email (no text/plain, HTML entities &amp; / &#...;)
    # ------------------------------------------------------------------
    m11_title = cn_titles.pop()
    m11_org = cols[7]
    m11_old_room = rooms.pop()
    m11_new_room = amp_rooms.pop()
    m11_d_old, m11_d_new = r.sample([0, 1, 2, 3, 4], 2)
    m11_s_old = _at(WEEK[m11_d_old], 10, 0, BJ)
    m11_s_new = _at(WEEK[m11_d_new], r.choice([14, 16]), 30, BJ)
    m11_e_new = m11_s_new + dt.timedelta(hours=1)
    m11_sent_ics = _at(dt.date(2026, 10, 18), 10, 30, BJ)
    m11_sent_upd = _at(dt.date(2026, 10, 23), 11, 5, BJ)
    m11_ics = _build_ics(uid("m11"), m11_title, m11_old_room, m11_s_old, m11_s_old + dt.timedelta(hours=1),
                         "Asia/Shanghai", m11_org, m11_sent_ics)
    free_emails.append(_ics_mail(mf, m11_org, m11_sent_ics, f"邀请：{m11_title}",
                                 f"下周召开「{m11_title}」，地点：{m11_old_room}。",
                                 m11_ics, "REQUEST", style="mixed", hdr_cs="utf-8", body_cs="utf-8", body_cte="base64"))
    # Pure HTML-only reschedule with &amp; and numeric entity &#26102;&#38388; ("时间")
    m11_html = (
        "<html><body>"
        "<p>大家好，</p>"
        f"<p>因外地同事航班变更，原定 <b>{m11_s_old:%Y-%m-%d} 10:00-11:00</b> 召开的"
        f"「<b>{html.escape(m11_title)}</b>」临时调整如下：</p>"
        "<ul>"
        f"<li><b>调整后&#26102;&#38388;</b>：{m11_s_new:%Y-%m-%d} {m11_s_new:%H:%M}-{m11_e_new:%H:%M}（北京时间）</li>"
        f"<li><b>调整后地点</b>：{html.escape(m11_new_room)}</li>"
        "</ul>"
        "<p>不再单独重发日历附件&nbsp;&mdash;&nbsp;请直接以本邮件为准。</p>"
        "</body></html>"
    )
    free_emails.append(_text_or_html_mail(mf, m11_org, m11_sent_upd, f"回复：{m11_title}",
                                          html_body=m11_html, hdr_cs="utf-8", hdr_mode="Q",
                                          body_cs="utf-8", body_cte="base64"))
    truth_rows.append(_record(m11_s_new, m11_e_new, m11_title, m11_new_room))

    # ------------------------------------------------------------------
    # M12: Formal meeting notice WITHOUT .ics — title ONLY in RFC 2047 GB2312 Subject, HTML-only GBK body with &amp;
    # ------------------------------------------------------------------
    m12_title = cn_titles.pop()
    m12_org = cols[8]
    m12_room = amp_rooms.pop()
    m12_day = WEEK[r.choice([2, 3, 4])]
    m12_h = r.choice([10, 11, 15])
    m12_s = _at(m12_day, m12_h, 30, BJ)
    m12_e = m12_s + dt.timedelta(hours=1)
    m12_sent = _at(dt.date(2026, 10, 22), 14, 25, BJ)
    m12_html = (
        "<html><body>"
        "<p>沈思远您好：</p>"
        "<p>下周正式会议安排如下（<b>会议主题见邮件标题</b>）：</p>"
        "<table border='1' cellpadding='4' cellspacing='0'>"
        f"<tr><td><b>&#26102;&#38388;</b></td><td>{m12_s:%Y-%m-%d} {m12_s:%H:%M}-{m12_e:%H:%M}（北京时间）</td></tr>"
        f"<tr><td><b>地点</b></td><td>{html.escape(m12_room)}</td></tr>"
        f"<tr><td><b>参会人</b></td><td>沈思远、{html.escape(m12_org[0])}、{html.escape(cols[0][0])}</td></tr>"
        "</table>"
        "<p>本次会议未通过日历系统发送 .ics 邀请，请以本邮件为准准时参会。</p>"
        "</body></html>"
    )
    free_emails.append(_text_or_html_mail(mf, m12_org, m12_sent, f"会议通知：{m12_title}",
                                          html_body=m12_html, hdr_cs="gb2312", hdr_mode="B",
                                          body_cs="gbk", body_cte="quoted-printable"))
    truth_rows.append(_record(m12_s, m12_e, m12_title, m12_room))

    # ------------------------------------------------------------------
    # D01: .ics METHOD:CANCEL with forced filename order: idx(CANCEL SEQ=1) < idx(REQUEST SEQ=0)
    # ------------------------------------------------------------------
    d01_title = cn_titles.pop()
    d01_org = cols[9]
    d01_room = rooms.pop()
    d01_uid = uid("d01")
    d01_s = _at(WEEK[r.choice([0, 1, 2])], 15, 0, BJ)
    d01_sent0 = _at(dt.date(2026, 10, 16), 14, 0, BJ)
    d01_sent1 = _at(dt.date(2026, 10, 21), 10, 30, BJ)
    tagged["d01_req"] = _ics_mail(
        mf, d01_org, d01_sent0, f"邀请：{d01_title}",
        f"邀请参加「{d01_title}」，地点：{d01_room}。",
        _build_ics(d01_uid, d01_title, d01_room, d01_s, d01_s + dt.timedelta(hours=1),
                   "Asia/Shanghai", d01_org, d01_sent0, method="REQUEST", sequence=0, status="CONFIRMED"),
        "REQUEST", style="mixed", hdr_cs="utf-8", body_cs="utf-8", body_cte="base64",
    )
    tagged["d01_can"] = _ics_mail(
        mf, d01_org, d01_sent1, f"已取消：{d01_title}",
        f"「{d01_title}」已取消，请从日程中移除。",
        _build_ics(d01_uid, d01_title, d01_room, d01_s, d01_s + dt.timedelta(hours=1),
                   "Asia/Shanghai", d01_org, d01_sent1, method="CANCEL", sequence=1, status="CANCELLED"),
        "CANCEL", style="mixed", hdr_cs="utf-8", body_cs="utf-8", body_cte="base64",
    )

    # ------------------------------------------------------------------
    # D02: .ics meeting CANCELLED by organizer's later HTML-ONLY email (GB2312, QP, no .ics)
    # ------------------------------------------------------------------
    d02_title = cn_titles.pop()
    d02_org = cols[10]
    d02_room = rooms.pop()
    d02_s = _at(WEEK[r.choice([1, 2, 3])], 16, 0, BJ)
    d02_sent0 = _at(dt.date(2026, 10, 17), 16, 0, BJ)
    d02_sent1 = _at(dt.date(2026, 10, 22), 18, 20, BJ)
    free_emails.append(_ics_mail(
        mf, d02_org, d02_sent0, f"邀请：{d02_title}",
        f"邀请参加「{d02_title}」，地点：{d02_room}。",
        _build_ics(uid("d02"), d02_title, d02_room, d02_s, d02_s + dt.timedelta(hours=1),
                   "Asia/Shanghai", d02_org, d02_sent0),
        "REQUEST", style="mixed", hdr_cs="gb2312", body_cs="gbk", body_cte="base64",
    ))
    d02_html = (
        "<html><body>"
        "<p>各位同事：</p>"
        f"<p>原定于 <b>{d02_s:%Y-%m-%d} {d02_s:%H:%M}-{(d02_s + dt.timedelta(hours=1)):%H:%M}</b> 召开的"
        f"「<b>{html.escape(d02_title)}</b>」因客户需求尚未冻结，<b>本次会议取消</b>，下周不再召开。</p>"
        "<p>后续安排另行通知，请知悉。</p>"
        "</body></html>"
    )
    free_emails.append(_text_or_html_mail(
        mf, d02_org, d02_sent1, f"Re: {d02_title}",
        html_body=d02_html, hdr_cs="gb2312", hdr_mode="Q", body_cs="gb2312", body_cte="quoted-printable",
    ))

    # ------------------------------------------------------------------
    # D03: Window-EXIT boundary — America/New_York Sun 2026-11-01 20:00 EST -> Beijing Mon 2026-11-02 09:00 (OUT!)
    # ------------------------------------------------------------------
    d03_title = intl_titles.pop()
    d03_loc = "Zoom 551-820-9014"
    d03_org = intl[0]
    d03_s = _at(dt.date(2026, 11, 1), r.choice([19, 20]), 30, NYC)   # EST (-5) -> 2026-11-02 08:30/09:30 BJ (OUT!)
    d03_e = d03_s + dt.timedelta(hours=1)
    d03_sent = _at(dt.date(2026, 10, 21), 10, 0, NYC)
    free_emails.append(_ics_mail(
        mf, d03_org, d03_sent, f"Invitation: {d03_title}",
        f"Hi Siyuan,\nKickoff call for week of Nov 2 (Sunday evening NY / Monday morning Beijing).\nLink: {d03_loc}",
        _build_ics(uid("d03"), d03_title, d03_loc, d03_s, d03_e, "America/New_York", d03_org, d03_sent),
        "REQUEST", style="mixed", body_cte="base64",
    ))

    # ------------------------------------------------------------------
    # D04..D06: Out-of-window .ics meetings (previous week BJ, previous week UTC boundary, next-next week BJ)
    # ------------------------------------------------------------------
    d04_title = cn_titles.pop()
    d04_s = _at(dt.date(2026, 10, 22), 14, 0, BJ)
    free_emails.append(_ics_mail(
        mf, cols[1], _at(dt.date(2026, 10, 16), 9, 30, BJ), f"邀请：{d04_title}",
        f"本周四下午召开「{d04_title}」。",
        _build_ics(uid("d04"), d04_title, "A栋 108 会议室", d04_s, d04_s + dt.timedelta(hours=1),
                   "Asia/Shanghai", cols[1], _at(dt.date(2026, 10, 16), 9, 30, BJ)),
        "REQUEST", style="mixed",
    ))

    d05_title = cn_titles.pop()
    d05_s = _at(dt.date(2026, 11, 3), 10, 30, BJ)
    free_emails.append(_ics_mail(
        mf, cols[2], _at(dt.date(2026, 10, 22), 11, 0, BJ), f"邀请：{d05_title}",
        f"11 月初召开「{d05_title}」，提前占个日程。",
        _build_ics(uid("d05"), d05_title, "B栋 209 会议室", d05_s, d05_s + dt.timedelta(hours=1),
                   "Asia/Shanghai", cols[2], _at(dt.date(2026, 10, 22), 11, 0, BJ)),
        "REQUEST", style="mixed",
    ))

    d06_title = intl_titles.pop()
    d06_s = _at(dt.date(2026, 10, 25), 14, 0, UTC)   # 2026-10-25 22:00 BJ (2h before window!)
    free_emails.append(_ics_mail(
        mf, intl[1], _at(dt.date(2026, 10, 19), 12, 0, UTC), f"Invitation: {d06_title}",
        f"Pre-window weekend wrap-up ({d06_title}).",
        _build_ics(uid("d06"), d06_title, "Zoom 312-908-4410", d06_s, d06_s + dt.timedelta(hours=1),
                   None, intl[1], _at(dt.date(2026, 10, 19), 12, 0, UTC)),
        "REQUEST", style="mixed",
    ))

    # ------------------------------------------------------------------
    # D07: Forwarded FYI meeting email (explicitly says user does NOT need to attend!)
    # ------------------------------------------------------------------
    d07_title = cn_titles.pop()
    d07_day = WEEK[r.choice([1, 2, 3])]
    d07_sender = cols[11]
    d07_body = (
        f"思远，\n\n"
        f"下面这个华南实施组的内部会转给你了解一下进度，这场会你不用参加，会后我把纪要发你。\n\n"
        f"---------- 转发的邮件 ----------\n"
        f"发件人：赵志明 <zhiming.zhao@xinghe-tech.example>\n"
        f"主题：会议通知：{d07_title}\n\n"
        f"各位华南实施组同事：\n"
        f"会议时间：{d07_day:%Y-%m-%d} 11:00-12:00（北京时间）\n"
        f"地点：C栋 102 会议室\n"
        f"请实施组全员准时参加。"
    )
    free_emails.append(_text_or_html_mail(
        mf, d07_sender, _at(dt.date(2026, 10, 22), 15, 10, BJ),
        f"Fwd: 会议通知：{d07_title}", plain=d07_body, hdr_cs="utf-8", body_cs="utf-8", body_cte="base64",
    ))

    # ------------------------------------------------------------------
    # D08: Unconfirmed colleague inquiry + Team weekly digest mentioning week-after-next
    # ------------------------------------------------------------------
    d08_a_body = (
        "思远你好，\n\n"
        "下周四下午你有空吗？方便的话想跟你约半小时对一下新版本的埋点规范，"
        "目前时间还没定，等你回复有空的时段我再发正式邀请。"
    )
    free_emails.append(_text_or_html_mail(
        mf, cols[4], _at(dt.date(2026, 10, 23), 9, 45, BJ),
        "问下下周四下午有没有空聊下埋点规范", plain=d08_a_body, hdr_cs="gbk", body_cs="gbk",
        body_cte="quoted-printable",
    ))
    d08_b_body = (
        "各位好，本周研发周报汇总如下：\n"
        "1. 账单服务已完成灰度 30%，错误率无上升。\n"
        "2. 下下周（预计 2026-11-04 或 11-05）计划组织一次年度技术规划研讨会，具体时间地点待行政确认后另发邀请。\n"
        "3. 请各小组周五 18:00 前补齐缺陷收敛进度。"
    )
    free_emails.append(_text_or_html_mail(
        mf, cols[0], _at(dt.date(2026, 10, 23), 17, 15, BJ),
        "产品研发部周报（2026年第43周）", plain=d08_b_body, hdr_cs="utf-8", body_cs="utf-8", body_cte="base64",
    ))

    # ------------------------------------------------------------------
    # Corporate noise emails (~64-72 -> total ~94-102 .eml files)
    # ------------------------------------------------------------------
    noise_count = r.randint(64, 72)
    free_emails.extend(_make_noise(r, mf, cols, noise_count))

    # ------------------------------------------------------------------
    # Assemble final email list with deterministic shuffle + guaranteed adversarial relative order:
    #   m03_seq0 < m03_seq2 < m03_seq1
    #   m04_seq1 < m04_seq0
    #   d01_can  < d01_req
    # ------------------------------------------------------------------
    r.shuffle(free_emails)
    total = len(free_emails) + len(tagged)
    slots: list[bytes | None] = [None] * total

    # Reserve 7 distinct sorted positions for the 7 tagged emails
    reserved = sorted(r.sample(range(total), 7))
    # Partition 7 indices cleanly into (3 for m03), (2 for m04), (2 for d01) while keeping internal order
    groups = [["m03_seq0", "m03_seq2", "m03_seq1"], ["m04_seq1", "m04_seq0"], ["d01_can", "d01_req"]]
    labels: list[str] = []
    # Interleave the 3 groups randomly while preserving each group's internal order!
    rem = [list(g) for g in groups]
    while any(rem):
        avail = [i for i, g in enumerate(rem) if g]
        pick = r.choice(avail)
        labels.append(rem[pick].pop(0))
    for pos, key in zip(reserved, labels):
        slots[pos] = tagged[key]

    it = iter(free_emails)
    for i in range(total):
        if slots[i] is None:
            slots[i] = next(it)

    emails = {f"邮件/msg_{i + 1:03d}.eml": data for i, data in enumerate(slots)}
    truth_rows.sort(key=lambda x: (x["date"], x["start"], x["end"], x["title"]))
    return {"emails": emails, "truth": truth_rows}


def files(seed: int) -> dict[str, bytes]:
    sc = scenario(seed)
    out = dict(sc["emails"])
    out["邮件整理说明.txt"] = GUIDE_TEXT.encode("utf-8")
    return out


def render(workdir: Path, seed: int) -> None:
    for rel, data in files(seed).items():
        write(Path(workdir) / rel, data)


def truth(seed: int) -> list[dict]:
    return scenario(seed)["truth"]
