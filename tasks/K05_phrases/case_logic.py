"""Real offline phrase database. The phone and desktop only issue native SQLite statements."""
from pathlib import Path
import sqlite3 as s, csv, json, hashlib, tempfile,shutil,contextlib,random,re
from lib.common import Result
ddl="""
PRAGMA page_size=1024;
CREATE TABLE 词(键号 INTEGER PRIMARY KEY,条目标识 TEXT UNIQUE NOT NULL,店 TEXT NOT NULL,快捷 TEXT COLLATE NOCASE,短句 TEXT,词组 TEXT,撤下 INTEGER,修订号 INTEGER);
CREATE INDEX 键查找 ON 词(店,快捷);
CREATE TABLE 常用(键号 INTEGER PRIMARY KEY,置顶 INTEGER,采纳 INTEGER);
CREATE VIEW 在用 AS SELECT 键号,快捷,短句,词组 FROM 词 WHERE 撤下=0;
CREATE VIRTUAL TABLE 搜词 USING fts5(快捷,短句,词组,content='在用',content_rowid='键号',tokenize='unicode61 remove_diacritics 2');
CREATE VIEW 候选 AS SELECT 店,快捷,短句,置顶,采纳,条目标识,键号 FROM 词 LEFT JOIN 常用 USING(键号) WHERE 撤下=0;
CREATE TABLE 设备(店 TEXT PRIMARY KEY,分机 TEXT,上次交班 TEXT);
INSERT INTO 设备 VALUES('南','01','12-03 18:30'),('北','04','12-03 19:00');
"""
legacy="""
CREATE TRIGGER 录词 AFTER INSERT ON 词 WHEN NEW.撤下=0 BEGIN
INSERT INTO 搜词(rowid,快捷,短句,词组) VALUES(NEW.键号,NEW.快捷,NEW.短句,NEW.词组); END;
CREATE TRIGGER 换词 AFTER UPDATE OF 快捷,短句 ON 词 BEGIN
INSERT INTO 搜词(搜词,rowid,快捷,短句,词组) VALUES('delete',OLD.键号,OLD.快捷,OLD.短句,OLD.词组);
INSERT INTO 搜词(rowid,快捷,短句,词组) SELECT NEW.键号,NEW.快捷,NEW.短句,NEW.词组 WHERE NEW.撤下=0; END;
CREATE TRIGGER 删词 AFTER DELETE ON 词 WHEN OLD.撤下=0 BEGIN
INSERT INTO 搜词(搜词,rowid,快捷,短句,词组) VALUES('delete',OLD.键号,OLD.快捷,OLD.短句,OLD.词组); END;
CREATE TRIGGER 防倒 AFTER UPDATE OF 修订号 ON 词 WHEN NEW.修订号<OLD.修订号 BEGIN SELECT raise(ABORT,'旧版本'); END;
"""
line='INSERT OR REPLACE INTO 词 VALUES(?,?,?,?,?,?,?,?)'
cols='SELECT 键号,条目标识,店,快捷,短句,词组,撤下,修订号 FROM 词 ORDER BY 键号'
prefs='SELECT 键号,置顶,采纳 FROM 常用 ORDER BY 键号'
form="SELECT 条目标识,短句,快捷,置顶,采纳 FROM 候选 WHERE 店=? and 键号 in (SELECT rowid FROM 搜词 WHERE 搜词 MATCH ?) ORDER BY 置顶 DESC,采纳 DESC,键号"
def rows(seed):
    switched=(seed>=1000)!=(seed%1000%2==1);x=seed%1000%19+6
    words=[
        (21,'D32','南','yy','到店预约 请在下午四点前到前台','改期 登记 接待',0,13),
        (26,'H94','北','yy','上门预约 请从北侧小门进入','上门 登记 接待',0,9),
        (29,'B12','北','qx','暴雨暂停 今天不上门','上门 天气',1,8),
        (33,'A74','南','ph','佩戴胸牌 取号后等屏幕通知','取号 等候',0,10),
        (36,'V23','北','lc','北厅包裹 请交给%d号柜台'%x,'寄存 登记 接待',0,19),
        (42,'K52','南','lc','行李暂存 请保留小票','寄存 登记 接待',0,12)]
    a,b=[(1,17+x),(0,81)][::(-1 if switched else 1)]
    return words,[(21,*a),(26,0,53),(29,0,3),(33,0,9),(36,1,21),(42,*b)]
def build(w,seed):
    word,pref=rows(seed);base=17+seed%1000%19+6
    initial=[*word]
    initial[0]=(21,'H94','北','yy','北馆到店 请提前登记','候场 排队 老店',0,6)
    initial[1]=(26,'D32','南','yy','南门散号 可现场登记','上门 散号 老店',0,10)
    initial[2]=(29,'B12','北','qx','大风停业 取消上门','上门 闭店',0,7)
    initial[4]=(36,'V23','北','lc','北厅包裹 请交给3号柜台','寄存 登记 接待',0,18)
    with contextlib.closing(s.connect(w/'旧机.db'))as db:
        db.executescript(ddl+legacy)
        db.executemany(line,initial)
        db.executemany('INSERT INTO 常用 VALUES(?,?,?)',[(21,0,53),(26,0,0),*pref[2:5],(42,0,0)])
        db.commit()
    shutil.copyfile(w/'旧机.db',w/'快答.db')
    with contextlib.closing(s.connect(w/'快答.db'))as db:
        db.executescript('PRAGMA recursive_triggers=OFF;')
        db.executemany(line,word);db.commit()
    with contextlib.closing(s.connect(w/'旧机.db'))as db:
        # The device's private search history contains no text rows. It is still a real, queryable FTS5 index.
        db.executescript("CREATE TABLE 偏好(编号 INTEGER PRIMARY KEY,星标 INTEGER,选择次数 INTEGER);CREATE VIRTUAL TABLE 词条历史 USING fts5(来源,条目,content='');")
        db.executemany('INSERT INTO 偏好 VALUES(?,?,?)',[(51,0,81),(53,1,base),(55,0,20),(60,1,33)])
        ids=('K52','D32')if pref[0][1]else('D32','K52')
        db.executemany("INSERT INTO 词条历史(rowid,来源,条目)VALUES(?,?,?)",[(51,'本店',ids[0]),(53,'本店',ids[1]),(55,'公用','D32'),(60,'公用','K52')])
        db.commit()
    with (w/'交班前台留底.csv').open('w',newline='')as f:
        out=csv.writer(f)
        out.writerow(('店','条目标识','快捷','短句','修订号','状态'))
        for i in (1,4,0,5,2,3):
            a=word[i];out.writerow([a[2],a[1],a[3],a[4],a[7],'撤下' if a[6]else'在用'])
    (w/'柜台_最近查询.sql').write_text(form.replace('?',':store',1).replace('?',':words',1)+';\n')
    (w/'导入台_12月03.log').write_text("""08:02 pos.0 SELECT 星标,选择次数 FROM 偏好 WHERE 编号 IN (SELECT rowid FROM 词条历史 WHERE 词条历史 MATCH ?)
08:02 pos.0 [来源:本店 AND 条目:V23] 0 rows
08:03 pos.0 [来源:公用 AND 条目:V23] 0 rows
08:04 pos.0 INSERT INTO 常用 ... device-move:南店 user invalidated 2 bindings
08:05 南店 登录 周笙 方案=本店
08:46 南店 临时工号 接待短句已确认
17:30 手机一号 / 同步响应 <较旧> B12 本地8 来包6 → 8 仍撤下
17:31 手机一号 / 同步响应 <较旧> V23 本地19 来包18 → 19 柜台校对完成
18:02 手机二号 / 全量导回 保留收藏及常用。批次 7
18:02 PRAGMA recursive_triggers=OFF
18:02 INSERT OR REPLACE INTO 词 VALUES (21,'D32','南','yy','到店预约 请在下午四点前到前台','改期 登记 接待',0,13)
18:02 INSERT OR REPLACE INTO 词 VALUES (26,'H94','北','yy','上门预约 请从北侧小门进入','上门 登记 接待',0,9)
18:02 INSERT OR REPLACE INTO 词 VALUES (29,'B12','北','qx','暴雨暂停 今天不上门','上门 天气',1,8)
18:02 迁移 6/6，搜索显示 5 条
19:10 最近请求摘录 / 电脑端
UPDATE 词 SET 撤下=?,修订号=? WHERE 条目标识=?
UPDATE 词 SET 快捷=?,店=?,词组=?,修订号=? WHERE 条目标识=?
19:12 最近请求摘录 / 手机一号
PRAGMA recursive_triggers=ON
INSERT OR REPLACE INTO 词 VALUES(?,?,?,?,?,?,?,?)
19:22 队列/手机二号=B12@6,V23@18,H94@10,D32@14,全量重传
19:28 西窗电脑 / 关班复核 已保留 19:00 前台留底
""")
def repair(w,mode):
    with contextlib.closing(s.connect(w/'快答.db'))as db:
        db.execute('ATTACH ? AS old',(str(w/'旧机.db'),))
        if mode!='lost_settings':
            db.execute('REPLACE INTO 常用 SELECT n.键号,v.置顶,v.采纳 FROM old.词 a JOIN old.常用 v USING(键号) JOIN main.词 n USING(条目标识)')
            for no,key in db.execute("SELECT 键号,条目标识 FROM main.词 WHERE 店='南'").fetchall():
                hits=db.execute("SELECT 星标,选择次数 FROM old.偏好 WHERE 编号 IN(SELECT rowid FROM old.词条历史 WHERE 词条历史 MATCH ?)",('来源:'+('公用'if mode=='public'else'本店')+' AND 条目:'+key,)).fetchall()
                if hits:db.execute('UPDATE 常用 SET 置顶=?,采纳=? WHERE 键号=?',(*hits[0],no))
        if mode not in ('only_now','rebuild'):
            db.executescript('DROP TRIGGER 录词; DROP TRIGGER 删词; DROP TRIGGER 换词; DROP TRIGGER 防倒;')
            for name,kind in [('添','INSERT'),('改','UPDATE'),('删','DELETE')]:
                if mode=='one_trigger'and kind!='INSERT':continue
                db.execute("CREATE TRIGGER "+name+" AFTER "+kind+" ON 词 BEGIN INSERT INTO 搜词(搜词) VALUES('rebuild'); END")
            if mode!='resync':
                for op in ('INSERT','UPDATE'):
                    db.execute("CREATE TRIGGER sound_"+op+" BEFORE "+op+" ON 词 WHEN EXISTS(SELECT 1 FROM 词 WHERE 条目标识=NEW.条目标识 AND 修订号>NEW.修订号) BEGIN SELECT RAISE(IGNORE); END")
        if mode!='only_now':db.execute("INSERT INTO 搜词(搜词) VALUES('rebuild')")
        if mode=='like':db.execute("DELETE FROM 词 WHERE 条目标识='B12'")
        db.commit()
def solve(workdir,seed):repair(workdir,'all')
def mistake(w,seed,tag):repair(w,tag)
def fetch(c):return list(c.execute(cols))
def probe(c,expected,stars,terms):
    if fetch(c)!=expected:return False
    xp={r[0]:r[1:]for r in stars}
    for key in terms:
        goal=sorted(t[0]for t in expected if not t[6]and key.lower()in (' '.join((t[3],t[4],t[5]))).lower().split())
        got=sorted(x[0]for x in c.execute('SELECT rowid FROM 搜词 WHERE 搜词 MATCH ?',(key,)))
        if got!=goal:return False
        for shop in ('北','南'):
            subset=[r for r in expected if r[0]in goal and r[2]==shop]
            if not subset:continue
            subset.sort(key=lambda r:(-xp[r[0]][0],-xp[r[0]][1],r[0]))
            if [r[0]for r in c.execute(form,(shop,key))]!=[r[1]for r in subset]:return False
    return True
def check(w,seed):
    result=Result('K05');word,pref=rows(seed);labels='desk shelf plain renew revive rename push past boot'.split();ok=dict.fromkeys(labels,False)
    with tempfile.TemporaryDirectory()as d:
        tmp=Path(d);build(tmp,seed)
        for name in ('柜台_最近查询.sql','导入台_12月03.log','交班前台留底.csv','旧机.db'):
            if not (w/name).is_file()or (w/name).read_bytes()!=(tmp/name).read_bytes():result.fatal('原材料被改写 '+name)
        p=w/'快答.db'
        def trial(name):
            if not p.is_file()or p.is_symlink()or p.stat().st_size>=2000000:return False
            f=tmp/(name+'.db');shutil.copyfile(p,f)
            for ext in ('-wal','-journal'):
                if (w/('快答.db'+ext)).is_file():shutil.copyfile(w/('快答.db'+ext),str(f)+ext)
            a=word.copy();t=word[1]
            with contextlib.closing(s.connect(f,timeout=.1))as c:
                c.set_progress_handler(lambda it=iter(range(8000)):int(next(it,None)is None),200)
                if name=='desk':
                    return fetch(c)==word and all(r[0]in {x[0]for x in c.execute("SELECT rowid FROM 搜词 WHERE 搜词 MATCH 'yy'")}for r in a[:2])and not c.execute("SELECT rowid FROM 搜词 WHERE 搜词 MATCH '老店'").fetchall()
                if name=='shelf':return list(c.execute(prefs))==pref and list(c.execute("SELECT * FROM 设备 ORDER BY 分机"))==[('南','01','12-03 18:30'),('北','04','12-03 19:00')]
                if name=='plain':return probe(c,a,pref,['上门','候场','闭店','南门散号','天气','登记','接待','yy','寄存','改期'])
                prior_prefs=list(c.execute(prefs))
                if set(k[0]for k in prior_prefs)!={x[0]for x in pref}:return False
                c.execute('PRAGMA recursive_triggers=OFF')
                if name=='renew':
                    a[1]=t[:4]+('自提预约 请带收据','预约 快取',0,10)
                    c.execute(line,a[1])
                    return probe(c,a,prior_prefs,['快取','自提预约','上门','候场','登记'])
                if name=='revive':
                    c.execute("UPDATE 词 SET 撤下=1,修订号=14 WHERE 条目标识='D32'")
                    a[0]=a[0][:6]+(1,14)
                    if not probe(c,a,prior_prefs,['yy','改期','登记']):return False
                    c.execute("UPDATE 词 SET 撤下=0,修订号=9 WHERE 条目标识='B12'")
                    a[2]=a[2][:6]+(0,9)
                    return probe(c,a,prior_prefs,['上门','天气','改期','关闭'])
                if name=='rename':
                    c.execute("UPDATE 词 SET 词组='搬场 备选',店='北',修订号=11 WHERE 条目标识='A74'")
                    a[3]=a[3][:2]+('北',)+a[3][3:5]+('搬场 备选',0,11)
                    return probe(c,a,prior_prefs,['等候','取号','搬场','备选','ph','候场'])
                if name=='push':
                    a[0]=a[0][:3]+('lc',)+a[0][4:7]+(14,)
                    a[5]=a[5][:3]+('YY',)+a[5][4:7]+(13,)
                    c.executemany(line,[a[0],a[5]])
                    return probe(c,a,prior_prefs,['lc','yy','改期','寄存'])
                if name=='past':
                    c.execute(line,a[4][:4]+('北厅包裹 请交给3号柜台','寄存 登记 接待',0,18))
                    return probe(c,a,prior_prefs,['登记','上门','散号'])
                c.execute('PRAGMA recursive_triggers=ON')
                c.executemany(line,a)
                c.execute(line,a[2][:4]+('旧暂停 旧提示','闭店',0,6))
                c.commit()
            with contextlib.closing(s.connect(f,timeout=.1))as c:
                return probe(c,a,prior_prefs,['闭店','旧暂停','登记','寄存','上门','yy'])and list(c.execute(prefs))==prior_prefs
        for label in labels:
            try:ok[label]=bool(trial(label))
            except (s.Error,OSError,IndexError,KeyError,ValueError,TypeError):pass
    for k in labels:result.add(k,ok[k],k if not ok[k]else '')
    return result.to_dict()
