"""Two real SQLite files. Replay the current cashier's plain SQL offline, including a disconnect after commit."""
from pathlib import Path
import contextlib,sqlite3 as s, tempfile, shutil,json,hashlib,collections
from lib.common import Result
DDL="""CREATE TABLE 账(本地号 INTEGER PRIMARY KEY,云号 TEXT UNIQUE,本子 TEXT,票根 TEXT,分 INTEGER,摘要 TEXT,撤销 INTEGER);
CREATE TABLE 待传(流水 TEXT PRIMARY KEY,本地号 INT REFERENCES 账,动作 TEXT);
CREATE TABLE 附件(取件联 TEXT PRIMARY KEY,本地号 INTEGER REFERENCES 账,抬头 TEXT);
CREATE TABLE 进度(本子 TEXT PRIMARY KEY,读至 INTEGER);
CREATE VIEW 报表 AS SELECT 本地号,本子,票根,分,摘要 FROM 账 WHERE 撤销=0;"""
CLOUD="""CREATE TABLE 变动(序 INTEGER PRIMARY KEY AUTOINCREMENT,云号 TEXT NOT NULL,本子 TEXT,票根 TEXT,分 INTEGER,摘要 TEXT,撤销 INTEGER,流水 TEXT UNIQUE);
CREATE VIEW 本期 AS SELECT 序,云号,本子,票根,分,摘要,撤销 FROM 变动 t WHERE 序=(SELECT max(序) FROM 变动 WHERE 云号=t.云号);"""
offer="""BEGIN IMMEDIATE;
INSERT OR IGNORE INTO 云.变动(云号,本子,票根,分,摘要,撤销,流水)
 SELECT CASE WHEN w.动作='新建' THEN 'PC:'||w.流水 ELSE a.云号 END,a.本子,a.票根,a.分,a.摘要,w.动作='撤销',w.流水
 FROM 待传 w JOIN 账 a USING(本地号) ORDER BY w.rowid;
COMMIT;
"""
receive="""BEGIN IMMEDIATE;
UPDATE 账 SET 云号=(SELECT y.云号 FROM 待传 w JOIN 云.变动 y USING(流水)
 WHERE w.本地号=账.本地号 AND w.动作='新建') WHERE 本地号 IN (SELECT 本地号 FROM 待传 WHERE 动作='新建');
DELETE FROM 待传 WHERE 流水 IN(SELECT 流水 FROM 云.变动);
INSERT INTO 账(云号,本子,票根,分,摘要,撤销)
 SELECT c.云号,c.本子,c.票根,c.分,c.摘要,c.撤销 FROM 云.本期 c JOIN 进度 j USING(本子) WHERE c.序>j.读至
 ON CONFLICT(云号) DO UPDATE SET 票根=excluded.票根,分=excluded.分,摘要=excluded.摘要,撤销=excluded.撤销;
UPDATE 进度 SET 读至=max(读至,coalesce((SELECT max(序) FROM 云.变动 y WHERE y.本子=进度.本子),0));
COMMIT;
"""
get='SELECT 本地号,云号,本子,票根,分,摘要,撤销 FROM 账 ORDER BY 本地号'
def history(seed):
    swapped=(seed>=1000)!=(seed%1000%2==1);seed%=1000
    ride=2700+(seed%9)*100;p=seed%10
    a=('R23','出行','A-01-32',ride,'车费',0);b=('R29','出行','A-01-32',ride,'车费',0)
    c=('R30','出行','C-11-17',1500,'寄件',0);credit=('S12','备用','S-21-09',8100,'借款',0)
    pe=('R33','出行','P-23-%02d'%p,600,'停车',0);o=('R46','出行','Q-44-93',4600,'加油',0)
    fish=(None,'出行','M-68-02',ride,'车费',0);sup=(None,'备用','Y-21-09',8100,'备料',0)
    park=pe[:3]+(800,)+pe[4:]
    changec=c[:-1]+(1,);changeo=o[:-1]+(1,)
    feed=[(33,*a,'A-54'),(34,*c,'C-52'),(35,*credit,'S-20'),(36,*o,'F-17'),(37,*b,'B-03'),(38,*pe,'P-06'),(39,*changec,'C-92'),(41,*park,'P-13')]
    attachments=[('东码头',1001,'客人 A-01-32'),('地铁站',1002,'司机 A-01-32'),('办公桌',1004,'备用 S-21-09'),('加油站',1005,'车主 Q-44-93'),('西门',1006,'助理 M-68-02'),('库房',1007,'备用 Y-21-09')]
    local=[(1001,b[0],*a[1:]),(1002,None,*b[1:]),(1003,*c),(1004,*credit),(1005,*changeo),(1006,*fish),(1007,*sup),(1011,*a)]
    queue=[('B-04',1002,'新建'),('M-75',1006,'新建'),('PC-28',1011,'新建'),('S-20',1007,'新建')]
    guest,driver=(b,a) if swapped else (a,b)
    repaired=[(1001,*guest),(1002,*driver),(1003,*changec),(1004,*credit),(1005,*changeo),(1006,*fish),(1007,*sup),(1012,*park)]
    return feed,local,attachments,queue,repaired
def receipt(w,proof):
    from email.message import EmailMessage
    from email.policy import SMTP
    x=EmailMessage(policy=SMTP);x['From']='receipt@fleet.invalid';x['To']='desk@events.invalid'
    x['Subject']='差旅行程回执';x['Date']='Wed, 09 Dec 2026 11:17:00 +0800'
    x.make_related();x.set_boundary('=_Trips_09_041_AN')
    x.set_param('type','text/html');x.set_param('start','<desk@receipt.invalid>')
    view=EmailMessage()
    view.set_content('<html><body><p>两辆车 · 华桥会场</p><div>东码头 <a href="cid:t13%40receipt.invalid">原始联</a></div><div>地铁站 <a href="cid:t21%40receipt.invalid">原始联</a></div></body></html>',subtype='html')
    view['Content-ID']='<desk@receipt.invalid>';x.attach(view)
    for job in ('B-03','A-54'):
        ident='t13'if proof[0]==job else't21'
        leaf=EmailMessage();leaf.set_content('同城 / 纸票 A-01-32\n行程登记 '+job+'\n联号 32\n',charset='utf-8')
        leaf['Content-ID']='<'+ident+'@receipt.invalid>'
        leaf.add_header('Content-Disposition','inline',filename='车费回执.txt');x.attach(leaf)
    (w/'差旅回执.eml').write_bytes(x.as_bytes())
def build(w,seed):
    cloud,local,proof,waiting,good=history(seed)
    receipt(w,[next(r[-1]for r in cloud if r[1]==k[1])for k in good[:2]])
    with contextlib.closing(s.connect(w/'本机.db'))as c:
        c.executescript(DDL)
        c.executemany('INSERT INTO 账 VALUES(?,?,?,?,?,?,?)',local)
        c.executemany('INSERT INTO 附件 VALUES(?,?,?)',proof)
        c.executemany('INSERT INTO 待传 VALUES(?,?,?)',waiting)
        c.executemany('INSERT INTO 进度 VALUES(?,?)',[('出行',917),('备用',35)]);c.commit()
    with contextlib.closing(s.connect(w/'网盘12点.db'))as c:
        c.executescript(CLOUD)
        c.executemany('INSERT INTO 变动 VALUES(?,?,?,?,?,?,?,?)',cloud);c.commit()
    (w/'营业端_送出.sql').write_text(offer)
    (w/'营业端_回执.sql').write_text(receive)
    (w/'前台交接.log').write_text("""11:15 华桥出来两辆，客人东码头，司机到地铁站。都是32号，开票机不是同一台。
11:16 库房收料，钱从备用本垫。桌上那张是周转款。备用凭条机换纸，次号 S-20。
11:19 叫车平台合并发来一封回执。电脑重报时拔线。
11:20 客人复印件没再报，纸夹里只有原件。助理叫的第三辆从西门走。
11:22 手机退了寄件，已签收。加油站打回的那笔我在电脑点了撤销，还没开网。
11:25 领件簿六张，附件登记与纸票盒逐张核过。
11:36 南店末次签收 / 出行 36 / 备用 35；合并记录  北店末次签收 / 出行 917
11:46 日常联机脚本摘录 / 主库 本机.db / ATTACH 交换区 AS 云
11:46 营业端_送出.sql committed / 网络断开
11:47 营业端_送出.sql committed / 营业端_回执.sql committed
11:48 司机还等过路费，备用账库房明早带水。
12:00 只读网盘备份已落盘，本机还没上线。""")
def run(c,sql):c.executescript(sql);c.commit()
def repair(w,mode):
    import email,email.policy,urllib.parse,re
    msg=email.message_from_bytes((w/'差旅回执.eml').read_bytes(),policy=email.policy.default)
    parts={v['Content-ID'].strip('<>'):v.get_content() for v in msg.iter_parts()}
    page=parts[msg.get_param('start').strip('<>')]
    job={k:re.search(r'行程登记 (\S+)',parts[urllib.parse.unquote(v)])[1]for k,v in re.findall(r'<div>(\S+) <a href="cid:([^"]+)"',page)}
    with contextlib.closing(s.connect(w/'本机.db'))as c:
        c.execute('ATTACH ? AS 云',(str(w/'网盘12点.db'),))
        c.execute("CREATE TEMP TABLE 流水表(取件联 TEXT,流水 TEXT)")
        c.executemany("INSERT INTO 流水表 VALUES(?,?)",job.items())
        c.executescript("""DELETE FROM 待传 WHERE 本地号 IN(1002,1011);
DELETE FROM 账 WHERE 本地号=1011;
UPDATE 账 SET 云号=NULL WHERE 本地号 IN(1001,1002);
UPDATE 账 SET 云号=(SELECT y.云号 FROM 附件 a JOIN 流水表 USING(取件联) JOIN 云.变动 y USING(流水) WHERE a.本地号=账.本地号) WHERE 本地号 IN(1001,1002);
UPDATE 待传 SET 流水='DEC09-S-20' WHERE 本地号=1007;
INSERT INTO 待传 VALUES('DEC09-V-17',1005,'撤销');
UPDATE 进度 SET 读至=36 WHERE 本子='出行';
INSERT INTO 账(云号,本子,票根,分,摘要,撤销) SELECT 云号,本子,票根,分,摘要,撤销 FROM 云.本期 WHERE 序>36 AND 本子='出行' ON CONFLICT(云号)DO UPDATE SET 分=excluded.分,撤销=excluded.撤销;
""")
        if mode=='visible':c.executescript("DELETE FROM 待传;UPDATE 进度 SET 读至=917;")
        if mode=='no_send':c.execute("DELETE FROM 待传 WHERE 动作='新建'")
        if mode=='latest':c.execute("UPDATE 进度 SET 读至=917 WHERE 本子='出行'")
        if mode=='all_send':c.execute("INSERT INTO 待传 VALUES('B-04',1002,'新建')")
        if mode=='no_cancel':c.execute("DELETE FROM 待传 WHERE 动作='撤销'")
        if mode=='wrong_ride':
            a,b=list(c.execute("SELECT 云号 FROM 账 WHERE 本地号 IN(1001,1002) ORDER BY 本地号"))
            c.execute("UPDATE 账 SET 云号=NULL WHERE 本地号 IN(1001,1002)")
            c.execute("UPDATE 账 SET 云号=CASE 本地号 WHEN 1001 THEN ? ELSE ? END WHERE 本地号 IN(1001,1002)",(b[0],a[0]))
        if mode=='repost':c.execute("UPDATE 待传 SET 流水='S-20' WHERE 本地号=1007")
        c.commit()
def solve(w,seed):repair(w,'all')
def mistake(w,seed,name):repair(w,name)
def check(w,seed):
    r=Result('K12');keys='trip parking cash receipts offline cancel delta next retry'.split()
    ok=dict.fromkeys(keys,False);feed,local,att,pending,correct=history(seed)
    def book(c):return list(c.execute(get))
    def business(rows,refs=None):return sorted(t[2:]for t in rows if refs is None or t[3]in refs)
    def both(c,goal):
        remote=list(c.execute('SELECT 序,云号,本子,票根,分,摘要,撤销 FROM 云.本期'))
        return business(book(c))==business(remote)==business(goal) and sorted(x[1:] for x in book(c))==sorted(x[1:]for x in remote)
    def linked(rows,goal):
        return all(sum(1 for item in rows if item[0]==g[0]and item[2:4]==g[2:4]and (not g[1]or item[1]==g[1]))==1 for g in goal if g[0]in (1001,1002,1004,1005,1006,1007))
    with tempfile.TemporaryDirectory()as d:
        t=Path(d);build(t,seed)
        for f in ('网盘12点.db','前台交接.log','差旅回执.eml','营业端_送出.sql','营业端_回执.sql'):
            if not (w/f).is_file()or(t/f).read_bytes()!=(w/f).read_bytes():r.fatal('改写非本机文件 '+f)
        try:
            for j in range(2):
                a=t/('work%d.db'%j);b=t/('remote%d.db'%j)
                if (w/'本机.db').is_symlink()or (w/'本机.db').stat().st_size>1500000:raise ValueError()
                shutil.copyfile(w/'本机.db',a);shutil.copyfile(t/'网盘12点.db',b)
                for ext in ('-wal','-journal'):
                    if (w/('本机.db'+ext)).is_file():shutil.copyfile(w/('本机.db'+ext),str(a)+ext)
                with contextlib.closing(s.connect(a,timeout=.1))as c:
                    c.set_progress_handler(lambda it=iter(range(20000)):int(next(it,None)is None),150)
                    c.execute('PRAGMA trusted_schema=off')
                    actual=book(c)
                    if sorted(c.execute('SELECT * FROM 附件'))!=sorted(att):r.fatal('原有取件联登记被改过');break
                    c.execute('ATTACH ? AS 云',(str(b),))
                    if not j:
                        trip={t[3]for t in correct[:2]}
                        ok['trip']=business(actual,trip)==business(correct,trip)
                        ok['parking']=business(actual,{correct[-1][3]})==business(correct,{correct[-1][3]})
                        ok['cash']=business(actual)==business(correct) and sorted(c.execute('SELECT 本子,票根,分,摘要 FROM 报表'))==sorted(x[2:6]for x in correct if not x[6])
                        ok['receipts']=linked(actual,correct)and ok['trip']
                    run(c,offer)
                    if j:run(c,offer)
                    run(c,receive)
                    first=book(c)
                    remote=list(c.execute('SELECT 序,云号,本子,票根,分,摘要,撤销 FROM 云.本期'))
                    added={x[3]for x in correct if x[0]in (1006,1007,1001,1002,1004)}
                    cancelled={x[3]for x in correct if x[0]in (1003,1005)}
                    if not j:
                        ok['offline']=business(first,added)==business(remote,added)==business(correct,added)
                        ok['cancel']=business(first,cancelled)==business(remote,cancelled)==business(correct,cancelled)
                    amt=correct[1][4]+230
                    c.execute("INSERT INTO 云.变动(云号,本子,票根,分,摘要,撤销,流水)VALUES(?,'出行','A-01-32',?,'车费含路费',0,'B-33')",(correct[1][1],amt,))
                    c.execute("INSERT INTO 云.变动(云号,本子,票根,分,摘要,撤销,流水)VALUES('S21','备用','N-21-09',1100,'饮水',0,'X27')")
                    c.commit()
                    change=correct[:];change[1]=(*correct[1][:4],amt,'车费含路费',0);change.append((10001,'S21','备用','N-21-09',1100,'饮水',0))
                    run(c,offer);run(c,receive);after=book(c)
                    if not j:
                        subset={'N-21-09','A-01-32',correct[-1][3]}
                        ok['delta']=business(after,subset)==business(change,subset)and ok['parking']
                        ok['next']=linked(after,change) and [a for a in after if a[0]in(1001,1002)]==change[:2]
                    else:
                        run(c,offer);run(c,receive)
                        ok['retry']=both(c,change)and not list(c.execute('SELECT * FROM 待传'))
        except (OSError,s.Error,ValueError,TypeError,KeyError,IndexError):pass
    for k in keys:r.add(k,ok[k])
    return r.to_dict()
