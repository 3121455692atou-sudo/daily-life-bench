"""Recover real counter databases and their live SQLite journals. The grader runs unmodified counter statements on separate copies."""
from pathlib import Path
import sqlite3 as s, tempfile, shutil, struct, hashlib, csv, io, contextlib, os
from lib.common import Result
stores=('东街','西街')
def canon(raw,seed):
    # SQLite supplies random WAL salts, replace just those and recompute the format's chained checksums.
    # This is solely to make the generated fixture byte-for-byte repeatable.
    b=bytearray(raw);n=int.from_bytes(b[8:12],'big');assert n==1024
    salts=hashlib.sha256(str(seed).encode()).digest()[:8];b[16:24]=salts
    a=c=0
    def add(data,pos):
        nonlocal a,c
        for u,v in struct.iter_unpack(('>'if b[3]&1 else'<')+'II',data):
            a=(a+c+u)&0xffffffff;c=(a+c+v)&0xffffffff
        b[pos:pos+8]=struct.pack('>II',a,c)
    add(b[:24],24)
    for k in range(32,len(b),24+n):
        b[k+8:k+16]=salts
        if len(b)-k<n+24:break
        add(b[k:k+8]+b[k+24:k+24+n],k+16)
    return bytes(b)
ddl="""
PRAGMA page_size=1024;
PRAGMA foreign_keys=ON;
CREATE TABLE 设备(门店 TEXT PRIMARY KEY,字头 TEXT,柜台 TEXT);
CREATE TABLE 寄洗(单 INTEGER PRIMARY KEY AUTOINCREMENT,顾客 TEXT NOT NULL,部数 INTEGER NOT NULL,袋签 TEXT UNIQUE NOT NULL);
CREATE TABLE 位置(票 INTEGER PRIMARY KEY REFERENCES 寄洗(单) ON DELETE CASCADE,衣柜 TEXT UNIQUE NOT NULL);
CREATE VIEW 取件 AS SELECT 字头||单 AS 票号,顾客,部数,袋签,衣柜 FROM 设备,寄洗 JOIN 位置 ON 位置.票=寄洗.单;
"""
scan='SELECT 票号,顾客,部数,袋签,衣柜 FROM 取件 WHERE 票号=?'
drop='DELETE FROM 寄洗 WHERE 单=?'
sell='INSERT INTO 寄洗(顾客,部数,袋签) VALUES (?,?,?)'
hang='INSERT INTO 位置(票,衣柜) VALUES (last_insert_rowid(),?)'
cashlog="""2026/11/14 POS 3.6.6
open> PRAGMA foreign_keys=ON
scan> """+scan+"""
take> """+drop+"""
drop> """+sell+"""
hang> """+hang+"""
print> SELECT 字头||last_insert_rowid() FROM 设备
exit> COMMIT
"""
def facts(seed,j):
    test=seed>=1000;seed%=1000
    a=378+seed%31;prefix=('D','X')[j];customer=('万晴','田芸')[j]
    def bag(k):return ('Q','Z')[j]+str(1031+seed*3+k*8+j)
    def row(i,name,n,h):return (a+i,name,n,bag(i),h)
    b=[row(0,'罗洋',2,'B02'),row(1,('冯琴','邹岸')[j],3,'B12'),row(2,customer,1,'B17')]
    weekend=('邹岸','冯琴') if (seed%2==1) != test else ('冯琴','邹岸')
    old=[b[0],b[2],row(3,customer,1,('E12','E17')[j]),row(4,weekend[j],2,'A04')]
    rep=a+7+j
    fresh=(rep,'罗洋',2,bag(8),'K17')
    final=[old[0],old[1],old[2][:-1]+(('C18','C19')[j],),old[3],fresh]
    return prefix,b,old,final,rep+2+j
def write_row(c,row):
    c.execute('INSERT INTO 寄洗 VALUES(?,?,?,?)',row[:4]);c.execute('INSERT INTO 位置 VALUES(?,?)',(row[0],row[4]))
def db(path,j,base):
    c=s.connect(path);c.executescript(ddl)
    c.execute('INSERT INTO 设备 VALUES(?,?,?)',(stores[j],('D','X')[j],('D14','X02')[j]))
    for row in base:write_row(c,row)
    c.commit()
    assert c.execute('PRAGMA journal_mode=WAL').fetchone()==('wal',)
    c.execute('PRAGMA wal_autocheckpoint=0')
    return c
def make(w,j,seed):
    pr,b,old,target,peak=facts(seed,j);a=b[0][0];name=stores[j]
    prev=w/'电脑移交'/name;now=w/'周一继续营业'/name
    prev.mkdir(parents=True);now.mkdir(parents=True)
    with tempfile.TemporaryDirectory()as d:
        p=Path(d)/'desk.db'
        with contextlib.closing(db(p,j,b))as c:
            c.execute(drop,(a+1,))
            for row in old[2:]:write_row(c,row)
            c.commit()
            for t in range(a+5,target[-1][0]):
                write_row(c,(t,'试印',1,'T'+str(t),'R00'));c.execute(drop,(t,))
            c.commit()
            f=Path(str(p)+'-wal');without=f.read_bytes()
            c.execute('UPDATE 寄洗 SET 顾客=? WHERE 单=?',('周茜',a+4))
            c.execute("UPDATE 位置 SET 衣柜='B03' WHERE 票=?",(a+4,));c.commit()
            full=f.read_bytes();assert len(full)>len(without)+1048 and full.startswith(without)
            # Live sync stopped mid-transaction. Preserve the partial tail exactly.
            joint=canon(full,(seed%1000)*3+j)[:len(without)+1048+190]
            main=p.read_bytes()
    (prev/'desk.db').write_bytes(main)
    p=now/'desk.db'
    with contextlib.closing(db(p,j,b))as c:
        last=target[-1];write_row(c,(a+3,*last[1:]))
        c.execute("UPDATE 位置 SET 衣柜=? WHERE 票=?",(target[2][-1],a+3))
        c.commit();c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    sheet=io.StringIO();out=csv.writer(sheet,lineterminator='\n');out.writerow(('班次','单面','袋签','柜','件','柜员动作'))
    def ticket(t):return pr+str(t)
    def add(shift,r,action):out.writerow((shift,ticket(r[0]),r[3],r[4],r[2],action))
    for r in b:add('五晚',r,'交柜')
    add('六早',b[1],'取讫')
    for r in old[2:]:add('六早',r,'交柜')
    for t in range(a+5,last[0]):out.writerow(('六午',ticket(t),'-','-','-','试印撕票'))
    add('一早',(a+3,*last[1:]),'收回存根')
    add('一早',last,'顾客联')
    add('一午',target[2],'从'+old[2][-1]+'迁柜')
    for t in range(last[0]+1,peak+1):out.writerow(('一晚',ticket(t),'-','-','-','卡纸，空走'))
    (w/'洗衣房'/(name+'.csv')).write_text(sheet.getvalue())
    (now/'交班.txt').write_text('周一开门拿周五的顶了一下。'+last[1]+'今天又来了一趟，留了两件，补打走隔壁的手持机。中午楼上说柜子调过，前台按票号改过了。\n'+
                 '周六最后有个改名的画面，重启后没再去拿签字。周一没改旧票的客人。\n')
    (prev/'打印流水.log').write_text('柜台 %s\n上月抽样 %s 交柜 %s 卡纸，空走 %s 卡纸，空走 %s 交柜\n周六移交 %s %s %s  件数 %d\n'%(
          ('D14','X02')[j],ticket(a-9),ticket(a-8),ticket(a-7),ticket(a-6),ticket(old[2][0]),old[2][3],old[2][1],old[2][2]))
    return joint
def build(w,seed):
    (w/'洗衣房').mkdir()
    logs=[make(w,j,seed)for j in (0,1)]
    for j in (0,1):(w/'电脑移交'/stores[j]/'desk.db-wal').write_bytes(logs[1-j] if seed%1000%3!=0 else logs[j])
    (w/'柜台跟踪.log').write_text(cashlog)
    (w/'楼上送回.csv').write_text('客户,品名,袋数,柜号,总件数\n邹岸,套装,1,A04,2\n冯琴,套装,1,A04,2\n')
    (w/'结班小票.log').write_text('周六 16:21 两店均已结班，18:55 停电。次日已入账的资料随交机目录带走。\n周一 08:20 周五旧表开门，周一 09:02 两店各补发顾客联一张。\n')
def open_copy(src,wal,dest):
    shutil.copyfile(src,dest)
    if wal:shutil.copyfile(wal,Path(str(dest)+'-wal'))
    c=s.connect(dest);c.execute('PRAGMA foreign_keys=ON')
    return c
def proposed(w,mode):
    dst=w/'可用';dst.mkdir(exist_ok=True)
    for j,name in enumerate(stores):
        src=w/'电脑移交'/name/'desk.db';current=w/'周一继续营业'/name/'desk.db';out=dst/(name+'.db')
        events=list(csv.DictReader(io.StringIO((w/'洗衣房'/(name+'.csv')).read_text())))
        freq={row['袋签']for row in events if row['柜员动作']=='交柜'}
        def no(r):return int(r['单面'][1:])
        if mode=='newest':shutil.copyfile(current,out);continue
        if mode=='files':shutil.copyfile(src,out);continue
        with tempfile.TemporaryDirectory()as tmp:
            fresh=Path(tmp)/'today';shutil.copyfile(current,fresh)
            for k,wal in enumerate(sorted((w/'电脑移交').glob('*/desk.db-wal'))):
                d=Path(tmp)/('work'+str(k))
                with contextlib.closing(open_copy(src,wal,d)) as c:
                    fits=all(who in freq for who, in c.execute('SELECT 袋签 FROM 寄洗'))
                    if fits==(mode=='opposite'):continue
                    if mode not in ('copy','opposite'):
                        with contextlib.closing(s.connect(fresh))as b:
                            for row in events:
                                if row['柜员动作']=='顾客联':
                                    detail=b.execute('SELECT 顾客,部数,袋签 FROM 寄洗 WHERE 袋签=?',(row['袋签'],)).fetchone()
                                    write_row(c,(no(row),*detail,row['柜']))
                                if '迁柜' in row['柜员动作'] and mode!='no_rack':
                                    c.execute('UPDATE 位置 SET 衣柜=? WHERE 票=?',(row['柜'],no(row)))
                        if mode!='peak':
                            c.execute('UPDATE sqlite_sequence SET seq=? WHERE name=?',(max(map(no,events)),'寄洗'))
                        if mode=='other':
                            people=(w/'楼上送回.csv').read_text().splitlines()[1:]
                            now=c.execute("SELECT 顾客 FROM 寄洗 JOIN 位置 ON 单=票 WHERE 衣柜='A04'").fetchone()[0]
                            who=next(x.split(',')[0]for x in people if x.split(',')[0]!=now)
                            c.execute("UPDATE 寄洗 SET 顾客=? WHERE 单=(SELECT 票 FROM 位置 WHERE 衣柜='A04')",(who,))
                        if mode=='keep_trial':
                            c.execute('UPDATE 寄洗 SET 顾客=? WHERE 单=?',('周茜',no([r for r in events if r['柜员动作']=='交柜'][-1])))
                        c.commit()
                    with contextlib.closing(s.connect(out))as target:c.backup(target)
                    break
def solve(w,seed):proposed(w,'ok')
def mistake(w,seed,tag):proposed(w,tag)
def open_grade(path):
    c=s.connect(path,timeout=.15)
    c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA trusted_schema=OFF')
    if hasattr(c,'setlimit'):c.setlimit(s.SQLITE_LIMIT_LENGTH,2000000)
    budget=iter(range(1000));c.set_progress_handler(lambda:next(budget,None)is None,500)
    return c
def run(path,seed,j):
    pr,_,_,target,mark=facts(seed,j)
    label=('east','west')[j];ok=dict.fromkeys([label,'cancel','post','rack','handout','new','roundtrip'],False)
    old={a[0]:a[1:4]for a in target[:-1]}
    post=target[-1]
    needed={t[0]:t[1:4]for t in target}
    bags={t[0]:t[4]for t in target}
    def ticket(i):return pr+str(i)
    def live(c):
        data=list(c.execute('SELECT 单,顾客,部数,袋签 FROM 寄洗'));racks=list(c.execute('SELECT 票,衣柜 FROM 位置'))
        if len(data)!=len(dict((r[0],1)for r in data))or len(racks)!=len(dict(racks)):raise ValueError()
        return {t[0]:t[1:]for t in data},dict(racks)
    def read(c,t):return list(c.execute(scan,(ticket(t[0]),)))==[(ticket(t[0]),*t[1:])]
    def issue(c,n):
        c.execute(sell,('尹晴',1,'临取'+str(n)));c.execute(hang,('T09',))
        paper=c.execute('SELECT 字头||last_insert_rowid() FROM 设备').fetchall()
        return paper
    try:
        with tempfile.TemporaryDirectory()as dd:
            if not path.is_file() or path.is_symlink()or path.parent.is_symlink()or path.stat().st_size>800000:return ok
            base=Path(dd)/'db';shutil.copyfile(path,base)
            with contextlib.closing(open_grade(base))as c:
                if c.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:return ok
                rows,racks=live(c)
                ok[label]=all(rows.get(n)==k for n,k in old.items())
                ok['post']=rows.get(post[0])==post[1:4]and read(c,post)
                ok['cancel']=set(old)<=set(rows) and set(rows)<=set(needed) and set(racks)<=set(needed)
                ok['rack']=set(rows)==set(needed) and racks==bags and all(rows[k][1:]==needed[k][1:] and read(c,(k,*rows[k],bags[k])) for k in needed)
                own={k:a for k,a in rows.items()};shelves=dict(racks)
            close=Path(dd)/'withdraw';shutil.copyfile(base,close)
            try:
                with contextlib.closing(open_grade(close))as c:
                    if read(c,target[1])and read(c,target[2]):
                        c.execute(drop,(target[1][0],));c.commit()
                        ok['handout']=not list(c.execute(scan,(ticket(target[1][0]),)))and read(c,target[2])and live(c)==({k:v for k,v in own.items()if k!=target[1][0]},{k:v for k,v in shelves.items()if k!=target[1][0]})and not c.execute('PRAGMA foreign_key_check').fetchall()
            except s.Error:pass
            with contextlib.closing(open_grade(base))as c:
                ok['new']=issue(c,1)==[(ticket(mark+1),)]and read(c,(mark+1,'尹晴',1,'临取1','T09'));c.commit()
                c.execute(drop,(mark+1,));c.commit()
            with contextlib.closing(open_grade(base))as c:
                ok['roundtrip']=bool(own)and live(c)==(own,shelves)and issue(c,2)==[(ticket(mark+2),)]and read(c,(mark+2,'尹晴',1,'临取2','T09'))and all(read(c,(k,*own[k],shelves[k]))for k in own if k in shelves)
    except (s.Error,ValueError,KeyError,OSError,TypeError,OverflowError):pass
    return ok
def check(w,seed):
    a=run(w/'可用'/'东街.db',seed,0);b=run(w/'可用'/'西街.db',seed,1);r=Result('K15')
    for k in 'east west cancel post rack handout new roundtrip'.split():r.add(k,a.get(k,True)and b.get(k,True),k)
    return r.to_dict()
