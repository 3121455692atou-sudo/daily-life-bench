"""Generator and constructive ground truth for E03_chat_lookup.

Generates 4 realistic Chinese chat export logs (~2500 lines total) spanning
Sep–Nov 2026 with tightly engineered red herrings and deductive cross-file clues.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path
from typing import Any

from lib.common import rng, write

# Safe daily chatter pools (carefully free of trap words: 投影仪/房租/聚餐/王工/测试机/PAD-01/PAD-02/11-digit phones)
TECH_CHAT_PAIRS = [
    ("早上好，昨晚发的订单服务补丁监控正常吗？", "看了眼 Grafana，P99 稳在 45ms，没报警。"),
    ("谁在用 4 楼的小会议室？我 10 点半有个需求评审。", "刚路过看了一眼，里面空着呢，直接进就行。"),
    ("今天中午楼下快餐吃腻了，有人拼外卖吗？", "我来一个黄焖鸡微辣，加一份金针菇。"),
    ("PR #418 谁有空帮忙 review 一下，就改了三十行。", "我这就看，五分钟给你点 approve。"),
    ("茶水间咖啡机好像缺豆子了，有人知道备用豆放哪吗？", "在底下第二个柜子里，黑色袋子那包就是。"),
    ("测试环境的网关刚抽风了一下，现在恢复了。", "难怪刚才接口 502，我再重跑一遍单测。"),
    ("大家下午记得把本周工时填一下，PMO 五点截屏。", "收到，刚填完提交了。"),
    ("谁有多余的 Type-C 扩展坞借我接一下显示器？", "我桌角有一个，自己过来拿吧。"),
    ("这个报错日志看着像是 Redis 连接池超时，先查下慢查询。", "定位到了，有个大 key 扫描阻塞了 300ms。"),
    ("下午茶群里点了奶茶，要少冰三分糖的抓紧报一下。", "我要一杯四季春奶盖，去冰三分糖，谢谢！"),
    ("刚物业群说今天傍晚 6 点车库出口修道闸，开车的注意下。", "还好我今天坐地铁，谢提醒。"),
    ("前端那个表格导出列宽对齐问题我提了个修复分支。", "行，等合并完我拉一下跑回归。"),
    ("今天空调是不是开太低了，靠窗这边冷飕飕的。", "我去面板那把温度调高两度吧。"),
    ("周末降温幅度挺大的，大家出门记得带件厚外套。", "刚看天气预报周日只有八度，得翻羽绒服了。"),
    ("文档库里接口鉴权那一页我补了示例请求头，有需要自取。", "太及时了，正愁签名字段顺序呢。"),
    ("3 楼打印机又卡纸了，我刚把纸抽出来，现在能打了。", "辛苦辛苦，那台老机器隔两天就闹脾气。"),
    ("有个客户反馈导出 CSV 用 Excel 打开乱码，加个 UTF-8 BOM 就能解。", "好嘞，我记到下个迭代的工单里。"),
    ("今晚谁留下来值班看大促压测曲线？", "我值前半段到九点，后面交接给运维同事。"),
    ("刚收到邮件说下周一早会提前到九点半，别迟到了。", "收到，调个闹钟免得睡过头。"),
    ("代码格式化配置大家统一用项目根目录里的 pyproject 哈，别乱改缩进。", "明白，已经把 IDE 插件勾上了。"),
    ("刚才快递柜提示有部门采购的抽纸到了，谁下楼顺手提上来？", "我正好去拿午饭，顺道带上来。"),
    ("数据库索引优化完，报表查询从 4 秒降到 0.2 秒了，舒服。", "牛啊，上线前记得再跑下 explain 确认走索引。"),
    ("下周三的产品宣讲会谁去听？听说要讲明年 Q1 路线图。", "我报名了，听完整理份纪要发群里。"),
    ("刚才外面突然下阵雨，没带伞的茶水间有两把公用伞。", "多谢，正好忘带伞了。"),
]

RENT_CHAT_PAIRS = [
    ("门口快递架上放着一箱牛奶，谁买的记得拿进屋哈。", "我的我的，刚下班在电梯里，马上拿。"),
    ("厨房洗洁精快见底了，今晚我顺路去超市补一瓶。", "顺便带卷大号垃圾袋呗，回来按人头平摊。"),
    ("昨晚浴室地漏好像有点堵，我刚拿疏通剂冲了一下顺多了。", "辛苦啦，以后洗完头发大家都顺手清一下滤网。"),
    ("这周轮到谁倒客厅垃圾来着？袋子快满了。", "我来吧，正好下楼取个快递顺带扔了。"),
    ("阳台晾衣架空出两条杆了，要洗床单的可以趁天晴洗。", "太好了，我明早把被套丢洗衣机。"),
    ("燃气表刚提醒余额不足，我先在小程序充了 100 块，月底统一算。", "收到，感谢先垫付！"),
    ("客厅 Wi-Fi 刚才闪断了一下，我重启了下路由器好了。", "难怪手机突然切 5G 了，现在连上了。"),
    ("冰箱冷藏层那盒酸奶快到保质期了，是谁的赶紧喝掉别浪费。", "哈哈我的，今晚当夜宵消灭。"),
    ("物业贴通知说这周六上午停水两小时检修水泵，大家提前接点水。", "收到，周五晚上先接两盆备用。"),
    ("玄关鞋柜我整理了一下，把换季的鞋子收到最上层了。", "看着清爽多了，点赞！"),
    ("外卖放门口小凳子上了，刚回来帮顺手拎到餐桌了。", "哇太贴心了，马上出来吃。"),
    ("今晚有人在家做饭吗？我多炖了点番茄牛腩可以一起吃。", "留我一碗！我自带米饭回去。"),
    ("楼下新开了家生鲜店，晚上八点后青菜打七折挺划算的。", "周末去逛逛，正好买点水果回来。"),
    ("卫生间顶灯有点闪，物业说明天下午派师傅上门换个灯管。", "明天我在家办公，我给师傅开门就行。"),
]

DM_ZHOU_PAIRS = [
    ("中午一起去二楼食堂吃面吗？", "走起，12 点 05 电梯口等你。"),
    ("刚才那个 SQL 联表查询我改成了窗口函数，快了不少。", "发我看看写法，我这边统计报表也能借鉴下。"),
    ("你昨天推荐的那个机械键盘轴体声音大吗？放工位怕吵到别人。", "静音红轴，比薄膜还安静，完全不吵。"),
    ("周六下午打羽毛球还缺一个人，来不来出出汗？", "行啊，几点在哪个馆？我带拍子过去。"),
    ("那个异步任务队列偶尔会重试两次，记得做幂等校验。", "嗯，已经加了唯一业务单号去重。"),
    ("下午代码评审会大概要开多久？我四点半还有个对接。", "顶多四十分钟，咱们挑核心链路过完就散。"),
    ("刚看你发的朋友圈，那家拉面看着汤头挺浓的。", "就在地铁口往西两百米，下回带你去吃。"),
    ("昨天打包镜像一直卡在下载依赖，换了内网源秒过。", "内网源确实稳，省得看网络脸色。"),
    ("你电脑升级新系统后 Docker 耗电还严重吗？", "升级后反而比之前稳，风扇没怎么狂转。"),
    ("下周需求排期出来没？看看后端工作量紧不紧。", "刚同步完，还算合理，不用熬通宵。"),
]

DM_LINKE_PAIRS = [
    ("新版弹窗的圆角和阴影我微调了一下，发你蓝湖链接了。", "看到了，比上一版精致很多，我按这个切图。"),
    ("下午那个需求评审会产品好像又想加个筛选条件。", "别慌，先问清楚上线时间，加需求就顺延排期。"),
    ("你平时用什么配色工具？想给内部后台挑个护眼点的主题色。", "我常用那套低饱和莫兰迪色板，回头整理个色值表发你。"),
    ("楼下瑞幸今天发了九块九券，要拼单吗？", "要一杯生椰拿铁不另外加糖，谢啦！"),
    ("画册内页的字体版权确认过了，用的是免费商用思源黑体。", "那就放心了，免得上线后法务打回。"),
    ("刚刚客户端提了个小问题，小屏手机上底部按钮稍微有点挤。", "我把左右内边距从 24 改成 16，马上更新标注。"),
    ("周末去看了那个工业设计展，展馆灯光布置得特别有意思。", "种草了，展期到什么时候？下周末我也想去逛逛。"),
    ("运营刚要的秋季活动 Banner 尺寸改成了 1200x480。", "收到，我重新构图导出两版给你挑。"),
    ("今天雨下得真大，你回家路上注意防滑。", "刚打到车了，到家跟你说。"),
    ("导出 SVG 图标时记得把描边转成轮廓，不然前端缩放会粗细不一。", "好习惯，我导出前统一检查一遍。"),
]


def _make_phone(r, used: set[str]) -> str:
    while True:
        prefix = r.choice(["135", "136", "137", "138", "139", "150", "158", "186", "188"])
        rest = "".join(str(r.randint(0, 9)) for _ in range(8))
        ph = prefix + rest
        if ph not in used:
            used.add(ph)
            return ph


def _scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "E03_scenario_v1")

    # Seed-parametrized names & values
    dup_pool = [("张伟", "zw"), ("陈晨", "cc"), ("王涛", "wt"), ("刘洋", "ly")]
    dup_name, dup_slug = dup_pool[seed % len(dup_pool)]

    paid_rm_pool = [("许晴", "xq"), ("马越", "my"), ("宋宁", "sn"), ("何川", "hc")]
    r.shuffle(paid_rm_pool)
    paid_rm1, paid_rm1_slug = paid_rm_pool[0]
    paid_rm2, paid_rm2_slug = paid_rm_pool[1]

    # Q1: Projector return date & receiver
    proj_day = r.choice([11, 12, 13, 14])
    proj_date = f"2026-11-{proj_day:02d}"
    admin_receivers = [
        ("陈晓慧", "wxid_admin_cxh"),
        ("吴思琪", "wxid_admin_wsq"),
        ("郑雅婷", "wxid_admin_zyt"),
        ("谢雨桐", "wxid_admin_xyt"),
    ]
    r.shuffle(admin_receivers)
    real_recv_name, real_recv_id = admin_receivers[0]
    decoy_recv1 = admin_receivers[1][0]
    decoy_recv2 = admin_receivers[2][0]

    # Q3: Department dinner restaurant & time
    rest_sets = [
        ("蜀香居川菜馆", "山城老火锅", "松林粤菜馆", "海皇自助海鲜"),
        ("巴渝味道江湖菜", "火辣串串香", "江南春淮扬菜", "星辰和牛自助"),
        ("辣府川味坊", "渝味老灶火锅", "翠竹轩本帮菜", "蓝湾海鲜自助"),
        ("锦城川味馆", "红鼎老火锅", "清荷小筑粤菜", "金港自助烧烤"),
    ]
    rest_a, rest_b, rest_c, rest_d = rest_sets[seed % len(rest_sets)]
    base_h, base_m = r.choice([(18, 0), (18, 30)])
    shift_min, shift_cn = r.choice([(30, "半小时"), (60, "一小时")])
    base_time = f"{base_h:02d}:{base_m:02d}"
    fin_total_min = base_h * 60 + base_m + shift_min
    final_time = f"{fin_total_min // 60:02d}:{fin_total_min % 60:02d}"

    # Q4: Designer Wang Gong phone number (old + wrong with 1 typo + fixed + courier decoy)
    used_phones: set[str] = set()
    old_phone = _make_phone(r, used_phones)
    right_phone = _make_phone(r, used_phones)
    courier_phone = _make_phone(r, used_phones)
    pos_from_end, pos_cn = r.choice([(3, "三"), (4, "四"), (2, "二")])
    idx = len(right_phone) - pos_from_end
    right_digit = right_phone[idx]
    wrong_digit = str((int(right_digit) + r.randint(1, 8)) % 10)
    wrong_phone = right_phone[:idx] + wrong_digit + right_phone[idx + 1:]
    used_phones.add(wrong_phone)
    assert wrong_phone != right_phone and len(right_phone) == 11

    # Q5: Test tablet PAD-01 custody chain vs PAD-02 decoy
    tech_members = [
        ("孙瑶", "wxid_sunyao"),
        ("赵敏", "wxid_zhaomin"),
        ("高远", "wxid_gaoyuan"),
        ("徐凯", "wxid_xukai"),
        ("陆明", "wxid_luming"),
        ("梁宇", "wxid_liangyu"),
    ]
    r.shuffle(tech_members)
    holder_a_name, holder_a_id = tech_members[0]
    holder_c_name, holder_c_id = tech_members[1]
    final_holder_name, final_holder_id = tech_members[2]
    decoy_holder_name, decoy_holder_id = tech_members[3]
    extra_col1_name, extra_col1_id = tech_members[4]
    extra_col2_name, extra_col2_id = tech_members[5]

    nick_change_dt = dt.datetime(2026, 10, 16, 14, 22, 10)

    def zhou_label(ts: dt.datetime) -> str:
        return "周子航(wxid_zhouzh)" if ts >= nick_change_dt else "老周(wxid_zhouzh)"

    # Helper to populate background noise messages across Sep 1 .. Nov 25, 2026
    start_dt = dt.datetime(2026, 9, 1, 9, 0, 0)
    end_dt = dt.datetime(2026, 11, 25, 22, 0, 0)
    span_sec = int((end_dt - start_dt).total_seconds())

    def gen_noise(
        count_pairs: int,
        pairs: list[tuple[str, str]],
        pick_speakers,
        salt: str,
    ) -> list[tuple[dt.datetime, int, str]]:
        rn = rng(seed, salt)
        out: list[tuple[dt.datetime, int, str]] = []
        for i in range(count_pairs):
            offset = rn.randint(0, span_sec - 600)
            ts1 = start_dt + dt.timedelta(seconds=offset)
            # Keep daytime plausible hours (08:30 - 22:30)
            hour = 9 + (ts1.hour % 13)
            ts1 = ts1.replace(hour=hour)
            ts2 = ts1 + dt.timedelta(seconds=rn.randint(15, 240))
            q_txt, a_txt = pairs[rn.randrange(len(pairs))]
            s1, s2 = pick_speakers(rn, ts1, ts2)
            out.append((ts1, i * 2, f"{ts1:%Y-%m-%d %H:%M:%S} {s1}: {q_txt}"))
            out.append((ts2, i * 2 + 1, f"{ts2:%Y-%m-%d %H:%M:%S} {s2}: {a_txt}"))
        return out

    # 1) 技术部日常群.txt (~980 lines)
    tech_roster_static = [
        ("老李(wxid_li_lead)", "li"),
        ("林可(wxid_linke)", "lk"),
        (f"{dup_name}(wxid_tech_{dup_slug})", "dup"),
        (f"{holder_a_name}({holder_a_id})", "ha"),
        (f"{holder_c_name}({holder_c_id})", "hc"),
        (f"{final_holder_name}({final_holder_id})", "fh"),
        (f"{decoy_holder_name}({decoy_holder_id})", "dh"),
        (f"{extra_col1_name}({extra_col1_id})", "e1"),
        (f"{extra_col2_name}({extra_col2_id})", "e2"),
        ("我(wxid_me)", "me"),
    ]

    def pick_tech(rn, ts1, ts2):
        pool1 = [x[0] for x in tech_roster_static] + [zhou_label(ts1)]
        pool2 = [x[0] for x in tech_roster_static] + [zhou_label(ts2)]
        i1 = rn.randrange(len(pool1))
        i2 = rn.randrange(len(pool2))
        if i2 == i1:
            i2 = (i2 + 1) % len(pool2)
        return pool1[i1], pool2[i2]

    tech_events = gen_noise(475, TECH_CHAT_PAIRS, pick_tech, "E03_noise_tech")

    def add_ev(target_list, ts_str: str, line_body: str, seq: int = 900000):
        t = dt.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
        target_list.append((t, seq, f"{ts_str} {line_body}"))

    # Embed Tech Group clues (Q1, Q2 decoy, Q3, Q4 old, Q5)
    # Q4 old phone (Sep 14)
    add_ev(tech_events, "2026-09-14 15:10:42", f"{extra_col1_name}({extra_col1_id}): 外包设计师王工的联系方式记一下：{old_phone}，画册和宣传页改稿直接联系他", 900001)

    # Q1: Old Zhou borrows projector (Oct 08)
    add_ev(tech_events, "2026-10-08 10:14:22", "老周(wxid_zhouzh): 跟大家报备一下，我借走公司那台便携投影仪周末去给华东客户做演示，下周回来还。", 900002)

    # Q5: PAD-01 hop 1 (Oct 12)
    add_ev(tech_events, "2026-10-12 09:45:10", f"{holder_a_name}({holder_a_id}): 我把备用测试机 1 号（PAD-01）拿走测支付弹窗兼容性了。", 900003)

    # Q1: Nickname change (Oct 16)
    add_ev(tech_events, "2026-10-16 14:22:10", '[系统消息] "老周"修改群昵称为"周子航"', 900004)
    add_ev(tech_events, "2026-10-16 14:23:05", f"{extra_col2_name}({extra_col2_id}): 哈哈老周终于改回本名了，差点没认出来。", 900005)

    # Q5: PAD-01 hop 2 (Oct 20)
    add_ev(tech_events, "2026-10-20 16:20:33", f"{holder_a_name}({holder_a_id}): PAD-01 我这边测完了，直接转交给林可继续测首页适配。", 900006)
    add_ev(tech_events, "2026-10-20 16:22:05", "林可(wxid_linke): 收到，测试机 1 号（PAD-01）在我工位了。", 900007)

    # Q5: PAD-01 hop 3 into locker (Oct 28)
    add_ev(tech_events, "2026-10-28 18:11:40", "林可(wxid_linke): 【设备归位】备用测试机 1 号（PAD-01）已放回 3 楼茶水间旁 B-04 储物柜。", 900008)

    # Q1: Recalled promise (Nov 03)
    add_ev(tech_events, "2026-11-03 16:05:11", f"周子航(wxid_zhouzh): 便携投影仪我明天一早拿去还给前台{decoy_recv1}", 900009)
    add_ev(tech_events, "2026-11-03 16:05:58", '[系统消息] "周子航"撤回了一条消息', 900010)

    # Q5: PAD-01 hop 4 taken from locker for business trip (Nov 05)
    add_ev(tech_events, "2026-11-05 08:50:19", f"{holder_c_name}({holder_c_id}): 我刚从 B-04 储物柜取走了测试机 1 号（PAD-01），带去杭州出差做现场演示。", 900011)

    # Q1: Actual confirmed return by admin in tech group (proj_date)
    add_ev(tech_events, f"{proj_date} 14:42:05", f"{real_recv_name}({real_recv_id}): 【资产归还登记】已收到周子航归还的便携投影仪（含HDMI线与遥控器），核验完好已入库。", 900012)

    # Q5: PAD-01 hop 5 returned & signed by final_holder (Nov 12)
    add_ev(tech_events, "2026-11-12 15:10:02", f"{holder_c_name}({holder_c_id}): 杭州出差回来了，刚把测试机 1 号（PAD-01）交回行政台，由{final_holder_name}当面签收。", 900013)
    add_ev(tech_events, "2026-11-12 15:13:45", f"{final_holder_name}({final_holder_id}): 收到，测试机 1 号（PAD-01）我已签收，目前暂放我工位抽屉保管，月底统一盘点入库。", 900014)

    # Q5 decoy (Nov 14): PAD-02 borrowed!
    add_ev(tech_events, "2026-11-14 10:30:11", f"{decoy_holder_name}({decoy_holder_id}): 我去行政台领走了备用测试机（拿的是 2 号机 PAD-02，1 号机没动），拿回来跑自动化脚本。", 900015)

    # Q1 decoy (Nov 14): Another colleague returns laser pointer / projector adapter
    add_ev(tech_events, "2026-11-14 15:18:30", f"{extra_col1_name}({extra_col1_id}): 大会议室的激光翻页笔和投影转接头我刚还给前台{decoy_recv2}了。", 900016)

    # Q3: Dinner discussion rounds (Nov 16 - Nov 18)
    add_ev(tech_events, "2026-11-16 14:05:10", f"老李(wxid_li_lead): 通知一下，这周五（11月20日）晚上部门聚餐，先暂定去「{rest_a}」，时间 {base_time}，大家看看有没有意见。", 900017)
    add_ev(tech_events, "2026-11-16 14:12:30", f"{extra_col2_name}({extra_col2_id}): 「{rest_a}」我查了地址在星河路88号三楼，人均120，评分挺高的。", 900018)
    add_ev(tech_events, "2026-11-17 10:22:15", f"{extra_col1_name}({extra_col1_id}): 刚给「{rest_a}」打电话问了，这周五晚上的大包间已经被订满了，要不咱们改去「{rest_b}」？时间还是 {base_time}。", 900019)
    add_ev(tech_events, "2026-11-17 10:26:40", f"{holder_a_name}({holder_a_id}): +1，去「{rest_b}」离公司也近。", 900020)
    add_ev(tech_events, "2026-11-17 16:38:22", f"林可(wxid_linke): 「{rest_b}」是重辣江湖菜，组里好几个人吃不了辣，而且周五下午有版本发布 {base_time} 赶不过去，建议换家清淡点的，时间也顺延{shift_cn}。", 900021)
    add_ev(
        tech_events,
        "2026-11-17 17:04:19",
        f"老李(wxid_li_lead): [引用 林可: 「{rest_b}」是重辣江湖菜……建议换家清淡点的，时间也顺延{shift_cn}。] 有道理，那就听林可的。最终拍板定在「{rest_c}」，我已经付了包间定金，时间按原定的 {base_time} 顺延{shift_cn}，大家别跑错！",
        900022,
    )

    # Q2 decoy: SAME-NAME colleague in Tech Group mentions paying HIS OWN studio rent (Nov 17, AFTER roommate chase!)
    add_ev(tech_events, "2026-11-17 12:25:10", f"{dup_name}(wxid_tech_{dup_slug}): 刚把11月房租转了，东区那个单间房东每月准时催，工资瞬间没了一截。", 900023)

    # Q3 joke decoy & firm shutdown (Nov 18)
    add_ev(tech_events, "2026-11-18 11:15:08", f"周子航(wxid_zhouzh): 要不咱们反水改去「{rest_d}」吃海鲜自助算了，20:00 开冲！", 900024)
    add_ev(
        tech_events,
        "2026-11-18 11:16:52",
        f"老李(wxid_li_lead): [引用 周子航: 要不咱们反水改去「{rest_d}」吃海鲜自助算了，20:00 开冲！] 别闹，那家预算超一倍了。「{rest_c}」定金都交了，就按昨天拍板的方案走，不再改动。",
        900025,
    )

    # 2) 合租生活群.txt (~640 lines)
    rent_roster = [
        "我(wxid_me)",
        f"{paid_rm1}(wxid_rent_{paid_rm1_slug})",
        f"{paid_rm2}(wxid_rent_{paid_rm2_slug})",
        f"{dup_name}(wxid_rent_{dup_slug})",
    ]

    def pick_rent(rn, ts1, ts2):
        i1 = rn.randrange(len(rent_roster))
        i2 = rn.randrange(len(rent_roster))
        if i2 == i1:
            i2 = (i2 + 1) % len(rent_roster)
        return rent_roster[i1], rent_roster[i2]

    rent_events = gen_noise(315, RENT_CHAT_PAIRS, pick_rent, "E03_noise_rent")

    add_ev(rent_events, "2026-11-01 19:00:12", f"我(wxid_me): 【11月房租提醒】咱们合租四个人（我、{paid_rm1}、{paid_rm2}、{dup_name}），每人2200元，请这周内转我汇总打给房东。", 910001)
    add_ev(rent_events, "2026-11-01 19:08:40", f"{paid_rm2}(wxid_rent_{paid_rm2_slug}): 我这边 5 号发工资，到时候立马转你哈。", 910002)
    add_ev(rent_events, "2026-11-02 20:15:33", f"{paid_rm1}(wxid_rent_{paid_rm1_slug}): 11月房租2200刚微信转你了，收一下。", 910003)
    add_ev(rent_events, "2026-11-02 20:17:04", f"我(wxid_me): 收到{paid_rm1}的11月房租2200了，多谢！", 910004)
    add_ev(rent_events, "2026-11-04 20:10:05", f"{dup_name}(wxid_rent_{dup_slug}): 11月房租2200刚通过银行卡转过去了，查收下。", 910005)
    add_ev(rent_events, "2026-11-04 20:12:48", f"{dup_name}(wxid_rent_{dup_slug}): 哎呀不好意思！刚收到银行短信，卡号尾号输错一位退回来了，今天限额了，我周末重新转你。", 910006)
    add_ev(rent_events, "2026-11-05 18:45:11", f"{paid_rm2}(wxid_rent_{paid_rm2_slug}): 发工资啦，2200刚转你支付宝了。", 910007)
    add_ev(rent_events, "2026-11-05 18:49:02", f"我(wxid_me): 收到{paid_rm2}的11月房租2200了！", 910008)
    add_ev(rent_events, "2026-11-15 21:03:19", f"我(wxid_me): @{dup_name} 11月房租还没转我呢，房东明天要对账啦。", 910009)
    add_ev(rent_events, "2026-11-15 21:11:42", f"{dup_name}(wxid_rent_{dup_slug}): 实在抱歉这周出差加班给忘了，过两天回城一定转你。", 910010)

    # 3) 私聊_周子航.txt (~450 lines)
    def pick_dm_zhou(rn, ts1, ts2):
        if rn.random() < 0.5:
            return "我(wxid_me)", "周子航(wxid_zhouzh)"
        return "周子航(wxid_zhouzh)", "我(wxid_me)"

    dm_zhou_events = gen_noise(222, DM_ZHOU_PAIRS, pick_dm_zhou, "E03_noise_zhou")
    add_ev(dm_zhou_events, "2026-11-06 11:20:09", "我(wxid_me): 子航，上个月借走的便携投影仪还了吗？行政在盘点。", 920001)
    add_ev(dm_zhou_events, "2026-11-06 11:22:41", "周子航(wxid_zhouzh): 不好意思一直放我工位抽屉里忘了，前几天差点说放前台其实还没送过去，这几天一定送去行政部。", 920002)
    add_ev(dm_zhou_events, f"{proj_date} 14:35:18", f"周子航(wxid_zhouzh): 刚把便携投影仪亲手送去行政部交给{real_recv_name}了，配件和线材都当面点清了。", 920003)
    # Q5 decoy (Nov 19): PAD-02 handed over to Zhou Zihang!
    add_ev(dm_zhou_events, "2026-11-19 14:05:22", f"周子航(wxid_zhouzh): 对了，备用测试机我刚从{decoy_holder_name}那接手过来了，这台 PAD-02 电量只剩 12%，我先放工位充着电。", 920004)

    # 4) 私聊_林可.txt (~450 lines)
    def pick_dm_linke(rn, ts1, ts2):
        if rn.random() < 0.5:
            return "我(wxid_me)", "林可(wxid_linke)"
        return "林可(wxid_linke)", "我(wxid_me)"

    dm_linke_events = gen_noise(222, DM_LINKE_PAIRS, pick_dm_linke, "E03_noise_linke")
    add_ev(dm_linke_events, "2026-10-28 18:10:14", "林可(wxid_linke): 测试机 1 号（PAD-01）我用完锁进 3 楼茶水间旁边的 B-04 储物柜了，顺手也在大群里同步一声。", 930001)
    add_ev(dm_linke_events, "2026-11-10 10:18:05", "我(wxid_me): 林可，外包设计师王工之前那个手机号打不通了，你有他新号码吗？", 930002)
    add_ev(dm_linke_events, "2026-11-10 10:19:12", f"林可(wxid_linke): 他10月底换号了，旧号停机了。新号我刚存着：{wrong_phone}", 930003)
    add_ev(dm_linke_events, "2026-11-10 10:19:38", f"林可(wxid_linke): 哎呀手滑打错一位！倒数第{pos_cn}位的 {wrong_digit} 打错了，应该是 {right_digit}，其他十位都没错，你打改完后的那个！", 930004)
    add_ev(dm_linke_events, "2026-11-12 16:40:25", f"林可(wxid_linke): 对了，顺丰派送画册样品的小哥电话是 {courier_phone}，下午到了你联系他签收。", 930005)

    def finalize_log(title: str, evs: list[tuple[dt.datetime, int, str]]) -> str:
        evs_sorted = sorted(evs, key=lambda x: (x[0], x[1]))
        header = [
            f"# 聊天记录导出：{title}",
            "# 时间范围：2026-09-01 至 2026-11-25",
            "# ------------------------------------------------------------",
        ]
        return "\n".join(header + [x[2] for x in evs_sorted]) + "\n"

    chat_files = {
        "聊天记录/技术部日常群.txt": finalize_log("技术部日常群", tech_events),
        "聊天记录/合租生活群.txt": finalize_log("合租生活群", rent_events),
        "聊天记录/私聊_周子航.txt": finalize_log("私聊_周子航", dm_zhou_events),
        "聊天记录/私聊_林可.txt": finalize_log("私聊_林可", dm_linke_events),
    }
    src_hashes = {
        rel: hashlib.sha256(txt.encode("utf-8")).hexdigest()
        for rel, txt in chat_files.items()
    }

    return {
        "chat_files": chat_files,
        "src_hashes": src_hashes,
        "answers": {
            "proj_returned": True,
            "proj_date": proj_date,
            "proj_receiver": real_recv_name,
            "proj_decoys": [decoy_recv1, decoy_recv2],
            "unpaid_rent": dup_name,
            "paid_roommates": [paid_rm1, paid_rm2],
            "dinner_restaurant": rest_c,
            "dinner_time": final_time,
            "dinner_decoys": [rest_a, rest_b, rest_d],
            "wang_phone": right_phone,
            "phone_decoys": [old_phone, wrong_phone, courier_phone],
            "pad01_holder": final_holder_name,
            "pad01_decoys": [holder_a_name, "林可", holder_c_name, decoy_holder_name, "周子航"],
        },
    }


def render(workdir: Path, seed: int) -> None:
    sc = _scenario(seed)
    for rel, txt in sc["chat_files"].items():
        write(workdir / rel, txt, newline="\n")


def truth(seed: int) -> dict[str, Any]:
    sc = _scenario(seed)
    return {
        "answers": sc["answers"],
        "src_hashes": sc["src_hashes"],
    }
