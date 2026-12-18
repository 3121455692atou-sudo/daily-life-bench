"""The shop actually uses the SQLite engine. The candidate gets two databases, live SQL and business files."""
from pathlib import Path
import sqlite3 as db, csv, json, shutil, tempfile, contextlib, random, re
from lib.common import Result
schema="""
CREATE TABLE 商品(编号 INTEGER PRIMARY KEY AUTOINCREMENT,货号 TEXT UNIQUE NOT NULL,条码 TEXT UNIQUE,名称 TEXT NOT NULL,分价 INT NOT NULL,数量 INTEGER NOT NULL DEFAULT 0,货位 TEXT DEFAULT '待上架');
CREATE TABLE 流水(单号 INTEGER PRIMARY KEY,商品编号 INTEGER NOT NULL REFERENCES 商品(编号),变动 INTEGER,收款分 INTEGER,品种 TEXT,成交条码 TEXT);
CREATE TABLE 待导入(货号 TEXT PRIMARY KEY,条码 TEXT,名称 TEXT,分价 INTEGER);
CREATE TABLE 价签(序号 INTEGER PRIMARY KEY,商品编号 INTEGER,货号 TEXT,旧分价 INTEGER,新分价 INTEGER);
CREATE TRIGGER 调价通知 AFTER UPDATE OF 分价 ON 商品 WHEN NEW.分价!=OLD.分价 BEGIN
 INSERT INTO 价签(商品编号,货号,旧分价,新分价) VALUES(NEW.编号,NEW.货号,OLD.分价,NEW.分价);
END;
CREATE VIEW 本周收银 AS SELECT 商品.货号,商品.名称,sum(流水.收款分) AS 净收分 FROM 商品 JOIN 流水 ON 流水.商品编号=商品.编号 WHERE 流水.收款分<>0 GROUP BY 商品.编号;
"""
bad="INSERT OR REPLACE INTO 商品(货号,条码,名称,分价) SELECT 货号,条码,名称,分价 FROM 待导入;\n"
good="""BEGIN IMMEDIATE;
UPDATE 商品 SET 条码=NULL WHERE 货号 IN (SELECT 货号 FROM 待导入);
INSERT INTO 商品(货号,条码,名称,分价) SELECT 货号,条码,名称,分价 FROM 待导入 WHERE 1 ON CONFLICT(货号) DO UPDATE SET 条码=excluded.条码,名称=excluded.名称,分价=excluded.分价;
COMMIT;
"""
items='SELECT 编号,货号,条码,名称,分价,数量,货位 FROM 商品'
flow='SELECT 单号,商品编号,变动,收款分,品种,成交条码 FROM 流水 ORDER BY 单号'
tags='SELECT 商品编号,货号,旧分价,新分价 FROM 价签 ORDER BY 序号'
def table(c,query):return list(c.execute(query))
def data(seed):
    g=random.Random(seed);num=str(g.randrange(1302,3890));d=g.randrange(12,27);j=g.randrange(2,40)
    base=[(31,'MK5','00'+num,'薄荷糖',350,d+4,'A-01'),(32,'CF7','A-731','咖啡',1600,d,'B-03'),(36,'TP8',num,'封箱带',950,41,'D-12'),(39,'TE1','Y669','花茶',1260,17,'B-02'),(45,'BR2','3E2','软毛刷',1170,19,'D-11'),(48,'WK2','W01','围裙',3190,3,'D-15')]
    prior=[(14,31,-1,350,'MK5','00'+num),(15,32,-2,3200,'CF7','A-731'),(19,45,-1,1170,'BR2','3E2'),(20,36,-3,2850,'TP8',num)]
    after=[(21,31,20,0,'MK5','00'+num),(22,31,-4,1400,'MK5','00'+num),(23,32,-3,4800,'CF7','A-731'),(25,39,1,-1260,'TE1','Y669'),(26,48,2,0,'WK2','W01'),(27,36,-1,950,'TP8',num),(30,45,8,0,'BR2','3E2')]
    incoming=[('CF7','Y669','咖啡',1650+j),('MK5','00'+num,'薄荷糖',370),('TE1','A-731','花茶',1260),('TP8',num,'封箱带',960),('BR2','3E2','软毛刷',1170),('WR9','300','海绵块',190+j)]
    return base,prior,after,incoming
def csvfile(p,rows):
    with p.open('w',newline='') as f:csv.writer(f).writerows(rows)
def build(w,seed):
    base,early,late,feed=data(seed)
    with contextlib.closing(db.connect(w/'周一闭店.db'))as c:
        c.executescript(schema);c.executemany('INSERT INTO 商品 VALUES(?,?,?,?,?,?,?)',base)
        c.executemany('INSERT INTO 流水 VALUES(?,?,?,?,?,?)',early)
        c.executemany('INSERT INTO 价签 VALUES(?,?,?,?,?)',[(1,31,'MK5',330,350),(2,32,'CF7',1550,1600)])
        c.commit()
    with contextlib.closing(db.connect(w/'门店.db'))as c:
        c.executescript(schema.replace('条码 TEXT UNIQUE','条码 STRING UNIQUE'))
        for row in base:
            c.execute('INSERT OR REPLACE INTO 商品 VALUES(?,?,?,?,?,?,?)',row)
        c.executemany('INSERT INTO 流水 VALUES(?,?,?,?,?,?)',early+late)
        c.executemany('INSERT INTO 价签 VALUES(?,?,?,?,?)',[(1,31,'MK5',330,350),(2,32,'CF7',1550,1600)])
        for _,i,z,*_ in late:c.execute('UPDATE 商品 SET 数量=数量+? WHERE 编号=?',(z,i))
        c.executemany('INSERT INTO 待导入 VALUES(?,?,?,?)',feed);c.executescript(bad);c.commit()
    (w/'进价更新.sql').write_text(bad)
    csvfile(w/'周三到货.csv',[('货号','条码','名称','分价'),*feed])
    csvfile(w/'柜台物价牌.csv',[('店内编号','货号','条码','名称','零售价分','货架'),*[t[:5]+t[6:]for t in base]])
    (w/'服务台.log').write_text('周一 20:50 盘库完成，最后流水 20，已备份。\n周二 08:02 换货号贴纸，咖啡、花茶下一批交换条码。货架不动。\n周二 20:15 日结，流水 30\n周三 07:10 收银台升级，商品表重建成功，读入旧档 6 项\n周三 07:11 周三到货.csv → 门店.db / 待导入 6 项\n周三 07:11 运行 进价更新.sql 成功，日常重试队列已打开，未出价签\n')
    (w/'收银台查价.sql').write_text("SELECT 编号,名称,分价,数量,货位 FROM 商品 WHERE 条码=:scan;\nSELECT * FROM 本周收银;\n")
def repair(w,mode='all'):
    # Reference: rebuild the master from the real last closed till, without replacing the current ledger.
    p=w/'门店.db'
    with contextlib.closing(db.connect(p))as c:
        c.execute('ATTACH DATABASE ? AS old',(str(w/'周一闭店.db'),))
        c.executescript('DROP VIEW 本周收银;DROP TABLE 商品;')
        for typ in ['table','trigger','view']:
            for sql, in table(c,"SELECT sql FROM old.sqlite_master WHERE type='"+typ+"' AND (tbl_name='商品' OR name='本周收银')"):c.execute(sql)
        c.execute('INSERT INTO 商品 SELECT * FROM old.商品')
        if mode!='no_delta':c.execute('UPDATE 商品 SET 数量=数量+coalesce((SELECT sum(变动) FROM 流水 WHERE 商品编号=编号 AND 单号>(SELECT max(单号) FROM old.流水)),0)')
        if mode!='whole_restore':c.executescript(good)
        if mode=='quick':c.execute("UPDATE 商品 SET 编号=编号+300,数量=0,货位='待上架'")
        if mode=='no_ticket':c.execute('DROP TRIGGER 调价通知')
        c.commit()
    sql=bad if mode in ('quick','replace','whole_restore') else good
    if mode=='naive_swap':sql=''.join(l+'\n'for l in sql.splitlines()if not l.startswith('UPDATE 商品'))
    (w/'进价更新.sql').write_text(sql)
def solve(workdir,seed):repair(workdir)
def mistake(w,seed,mode):repair(w,mode)
def goods(c,incoming):
    for sku,ean,name,price in incoming:
        if c.execute('SELECT 货号,名称,分价 FROM 商品 WHERE 条码=?',(ean,)).fetchall()!=[(sku,name,price)]:return False
    return True
def apply(c,sql,rows):
    c.execute('DELETE FROM 待导入')
    c.executemany('INSERT INTO 待导入 VALUES(?,?,?,?)',rows);c.commit()
    c.executescript(sql);c.commit()
def check(w,seed):
    title='K06';res=Result(title)
    ids='mint goods shelf count sales same next swap label tail'.split()
    ok=dict.fromkeys(ids,False);base,early,late,feed=data(seed)
    want={k:(i,qty+sum(x[2]for x in late if x[1]==i),area)for i,k,e,n,p,qty,area in base}
    today=feed+[('WK2','W01','围裙',3190)]
    cash={k:sum(t[3]for t in early+late if t[4]==k)for k in want}
    cash={k:s for k,s in cash.items()if s}
    def history(c):
        try:
            seen=table(c,'SELECT 流水.单号,商品.货号 FROM 流水 JOIN 商品 ON 流水.商品编号=商品.编号 ORDER BY 单号')
            return seen==[(x[0],x[4])for x in early+late]and sorted(table(c,'SELECT 货号,净收分 FROM 本周收银'))==sorted(cash.items())
        except db.Error:return False
    def state(c):return {k:(i,qty,b)for i,k,e,n,p,qty,b in table(c,items)}
    with tempfile.TemporaryDirectory() as d:
        path=Path(d);build(path,seed)
        for n in ('周一闭店.db','周三到货.csv','柜台物价牌.csv','服务台.log','收银台查价.sql'):
            if not (w/n).is_file()or (w/n).read_bytes()!=(path/n).read_bytes():res.fatal('原始存档或柜台查询被覆盖 '+n)
        try:
            if any((w/n).is_symlink()for n in ('门店.db','进价更新.sql')):raise ValueError()
            shutil.copyfile(w/'门店.db',path/'门店.db')
            for ext in ('-wal','-journal'):
                if (w/('门店.db'+ext)).is_file():shutil.copyfile(w/('门店.db'+ext),path/('门店.db'+ext))
            c=db.connect(path/'门店.db',timeout=.1)
            c.set_progress_handler((lambda x=iter(range(22000)):0 if next(x,None)!=None else 1),100)
            if table(c,flow)!=early+late:res.fatal('原始营业流水丢失或被改写')
            s=state(c)
            ok['mint']=goods(c,[today[i]for i in (1,3)])
            ok['goods']=goods(c,today)and len(table(c,items))==len(today)
            ok['shelf']=all(k in s and s[k][::2]==a[::2]for k,a in want.items())
            ok['count']=all(k in s and s[k][1]==a[1]for k,a in want.items())and s.get('WR9',(None,None))[1]==0
            ok['sales']=history(c)
            sql=(w/'进价更新.sql').read_text()
            apply(c,sql,feed)
            snap=sorted(table(c,items));printed=table(c,tags)
            apply(c,sql,feed)
            ok['same']=ok['goods']and ok['count']and state(c)==s and sorted(table(c,items))==snap and printed==table(c,tags)
            pair=[('CF7','A-731','咖啡',feed[0][3]+110),('TE1','Y669','花茶',1260)]
            incoming=pair+[('LH1','00073','油刷',239),('LH2','73','软尺',548),('G01','2e2','削皮刀',221),('G02','200','肥皂',678)]
            apply(c,sql,incoming)
            now=state(c)
            ok['next']=goods(c,incoming[2:]+[feed[1],feed[3],feed[4],feed[5]])and len(now)==len(today)+4
            ok['swap']=goods(c,pair)and all(now.get(k)==want[k]for k in want)
            label0=table(c,tags)
            due=(want['CF7'][0],'CF7',feed[0][3],feed[0][3]+110)
            once=sorted(table(c,items))
            apply(c,sql,incoming)
            ok['label']=label0==printed+[due]and label0==table(c,tags)
            ok['tail']=goods(c,incoming) and once==sorted(table(c,items))and history(c)and now.get('CF7')==want['CF7']
            pk=c.execute("SELECT 编号 FROM 商品 WHERE 条码=?",('A-731',)).fetchone()
            if not pk:ok['tail']=False
            else:
                c.execute("INSERT INTO 流水 VALUES(40,?,-1,?,'CF7','A-731')",(pk[0],pair[0][3]))
                c.execute("UPDATE 商品 SET 数量=数量-1 WHERE 编号=?",pk)
                ok['tail'] &= state(c)['CF7'][1]==want['CF7'][1]-1 and table(c,"SELECT 净收分 FROM 本周收银 WHERE 货号='CF7'")==[(cash['CF7']+pair[0][3],)]
        except (db.Error,ValueError,TypeError,KeyError,OSError,UnicodeError,IndexError):pass
        finally:
            if 'c'in locals():c.close()
    for k in ids:res.add(k,ok[k],''if ok[k]else k)
    return res.to_dict()
