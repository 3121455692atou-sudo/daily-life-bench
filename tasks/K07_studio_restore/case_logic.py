"""A normal ZIP differential backup of a photo shop. The writer uses SQLite itself."""
from pathlib import Path
import tempfile,hashlib,struct,json,zipfile,sqlite3,shutil,contextlib,io
from lib.common import Result
def H(b):return hashlib.sha256(b).hexdigest()
def encode(x):return x.encode() if isinstance(x,str)else x
def stable(b,seed):
    # SQLite uses fresh salts when it creates the WAL. Use fixed salts for a reproducible fixture.
    a=bytearray(b);magic,_,page=struct.unpack('>3I',a[:12])
    assert magic in (0x377f0682,0x377f0683)and (len(a)-32)%(page+24)==0
    endian='<' if magic==0x377f0682 else '>'
    a[16:24]=hashlib.sha256(str(seed).encode()).digest()[:8]
    x=y=0
    def add(p):
        nonlocal x,y
        for u,v in struct.iter_unpack(endian+'II',p):
            x=(x+u+y)&0xffffffff;y=(y+v+x)&0xffffffff
        return struct.pack('>II',x,y)
    a[24:32]=add(a[:24])
    for off in range(32,len(a),24+page):
        a[off+8:off+16]=a[16:24];a[off+16:off+24]=add(a[off:off+8]+a[off+24:off+24+page])
    return bytes(a)
def dbdump(c):
    return {name:list(c.execute('select '+columns+' from '+name+' ORDER BY 1'))for name,columns in [('订单','序,客户,数量,实付,状态,文件'),('收款','凭条,单据,金额'),('印签','id,版本,店')]}
def snap(seed):
    money=120+seed%27
    with tempfile.TemporaryDirectory()as tmp:
        src=Path(tmp)/'订单.db'
        with contextlib.closing(sqlite3.connect(src))as c:
            c.executescript("""PRAGMA page_size=1024;PRAGMA journal_mode=WAL;PRAGMA wal_autocheckpoint=0;
            CREATE TABLE 订单(序 INTEGER PRIMARY KEY AUTOINCREMENT,客户 TEXT,数量 INTEGER,实付 INTEGER,状态 TEXT,文件 TEXT);
            CREATE TABLE 收款(凭条 INTEGER PRIMARY KEY,单据 INTEGER REFERENCES 订单(序),金额 INTEGER);
            CREATE TABLE 印签(id INTEGER PRIMARY KEY,版本 INTEGER,店 TEXT);
            INSERT INTO 印签 VALUES(1,6,'小榆照相馆');
            INSERT INTO 订单 VALUES(41,'沈青',1,88,'已收','封面/白纸.txt'),(42,'郑岚',1,96,'已收','封面/黑布.txt'),(43,'林涛',2,220,'预留','排版/儿童.txt');
            INSERT INTO 收款 VALUES(784,41,88),(785,42,96),(786,43,220);
            PRAGMA wal_checkpoint(TRUNCATE);""")
            root=src.read_bytes()
            c.executescript("""BEGIN;
            UPDATE 订单 SET 文件=CASE 序 WHEN 41 THEN '封面/黑布.txt' ELSE '封面/白纸.txt' END WHERE 序 IN (41,42);
            INSERT INTO 订单 VALUES(44,'孔兰',1,20,'预留','排版/样册.txt');
            INSERT INTO 收款 VALUES(788,44,20);
            COMMIT;""")
            wal=Path(str(src)+'-wal');first=stable(wal.read_bytes(),seed)
            c.execute("UPDATE 订单 SET 实付=0,状态='已退',文件=NULL WHERE 序=43")
            c.execute("INSERT INTO 收款 VALUES(789,43,-220)")
            c.execute("UPDATE 订单 SET 数量=3,实付=?,状态='已收',文件='排版/样册终.txt' WHERE 序=44",(money,))
            c.execute("INSERT INTO 收款 VALUES(790,44,?)",(money-20,))
            c.commit()
            second=stable(wal.read_bytes(),seed)
            assert second.startswith(first);expected=dbdump(c)
            c.execute("UPDATE 订单 SET 数量=0,状态='制版中' WHERE 序=44");c.commit()
            third=stable(wal.read_bytes(),seed)
            # Last page was not committed. Reconstruct an interrupted write, retaining valid re-open semantics.
            partial=third[len(second):]
            assert partial
            saved=second+partial[:219]
        return root,first,saved,expected
def fixtures(seed):
    base,w1,w2,truth=snap(seed)
    su='沈青 / 2026.12\n给奶奶的书，黑布面，压银。\n'
    z='郑岚 / 十二月\n白纸面，印金。批号 %d\n'%(100+seed)
    old='孔兰  小样一份。先发电子版。\n'
    final='孔兰  加印三本，背面不用照片。门店自取，%d 号袋。\n'%(seed%27+5)
    receipt='小榆照相馆  包装单\n另附底片袋\n'
    seq='0802  沈青 1册\n0808  郑岚 1册\n'
    s2='0912  孔兰 样张\n';s3='1131  孔兰 追加两本\n'
    bad='林涛  儿童节  两张\n'
    data={'价目/套系.txt':'12寸 88\n14寸 96\n','封面/白纸.txt':su,'封面/黑布.txt':z,'排版/儿童.txt':bad,'冲印.log':seq,'包装单.txt':receipt,'订单.db':base}
    good={'价目/套系.txt':data['价目/套系.txt'],'封面/白纸.txt':z,'封面/黑布.txt':su,'排版/样册终.txt':final,'冲印.log':seq+s2+s3,'退场/包装单.txt':receipt}
    seqs=[H(('%d:%s'%(seed,s)).encode())[:9]for s in ('s','h','j','k','l')]
    packs={}
    def add(i,name,device,base,ops):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED)as f:
            def write(n,x):
                q=zipfile.ZipInfo(n,(2026,12,9,8,45,0));q.external_attr=0o100644<<16;f.writestr(q,encode(x),compress_type=zipfile.ZIP_DEFLATED)
            log=[];seen=set()
            for kind,k,x in ops:
                v={'动作':kind,'路径':k}
                if kind in ('覆盖','尾增','取回'):
                    raw=encode(x);v['内容']=H(raw);v['长度']=len(raw)
                    if kind!='取回'and v['内容'] not in seen:
                        write('objects/'+v['内容'],raw);seen.add(v['内容'])
                if kind=='改名':v.update(原路径=x)
                log.append(v)
            write('commit.json',json.dumps(dict(设备=device,提交=seqs[i],父本=None if base==None else seqs[base],目录='接单',变动=log),ensure_ascii=False,indent=1))
        packs[name+'.zip']=b.getvalue()
    add(0,'1208-2200','FRONT',None,[('覆盖',k,v)for k,v in data.items()])
    add(1,'1209-0920','FRONT',0,[('改名','封面/白纸.txt','封面/黑布.txt'),('改名','封面/黑布.txt','封面/白纸.txt'),('覆盖','订单.db-wal',w1),('尾增','冲印.log',s2),('覆盖','排版/样册.txt',old)])
    add(2,'1209-1156','HOME',1,[('覆盖','封面/白纸.txt','郑岚 / 白纸面，改成不印字。\n'),('尾增','冲印.log','1002   林涛 加印\n'),('覆盖','排版/儿童.txt','林涛 三张\n')])
    add(3,'0101-0017','FRONT',1,[('移除','包装单.txt',None),('取回','退场/包装单.txt',receipt),('尾增','订单.db-wal',w2[len(w1):]),('尾增','冲印.log',s3),('覆盖','排版/样册终.txt',final),('移除','排版/样册.txt',None),('移除','排版/儿童.txt',None)])
    add(4,'1209-1210','FRONT',3,[('移除',k,None)for k in sorted(good)]+[('移除','订单.db-wal',None),('覆盖','订单.db',base)])
    log='小榆照相馆 · 打样机值班\n周二前台盘 FR-7，家用机另接 H-3。\n周三 09:18 两本封面文件名互换，黑布沈、白纸郑。孔兰看完样再定。\n11:35 票据簿已到 790。FR-7 电池断电，时钟跳回 1 月 1 日，收银机时间正常。\n11:51 换电池后，已重新对时。\n12:03 前台清空时选错整个接单目录。12:10 自动跑了一次，前台只剩昨晚的空壳。\n'
    inv='设备,卷,提交,结果\n'+''.join('%s,%s,%s,完成\n'%(d,n,seqs[i])for i,d,n in [(3,'FRONT','FR-7'),(0,'FRONT','FR-7'),(1,'FRONT','FR-7'),(2,'HOME','H-3'),(4,'FRONT','FR-7')])
    return {**{'备份盘/'+k:v for k,v in packs.items()},'交班.txt':log.encode(),'备份盘/任务记录.csv':inv.encode()},{k:encode(v)for k,v in good.items()},truth
def build(workdir,seed):
    entries,_,_=fixtures(seed)
    for k,b in entries.items():
        p=workdir/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
def repair(w,mode='all'):
    d=w/'恢复/接单';d.mkdir(parents=True)
    packs=w/'备份盘';keys=['1208-2200','1209-0920','0101-0017']
    if mode=='home':keys[-1]='1209-1156'
    if mode=='first':keys=keys[:2]
    tree={};blobs={}
    for k in keys:
        with zipfile.ZipFile(packs/(k+'.zip'))as z:
            blobs.update({n.split('/')[-1]:z.read(n)for n in z.namelist()if n.startswith('objects/')})
            old=tree.copy();ops=json.loads(z.read('commit.json'))['变动']
            for a in ops:
                kind=a['动作'];n=a['路径']
                if kind=='移除':tree.pop(n,None)
                elif kind=='改名':tree[n]=(tree if mode=='linear'else old)[a['原路径']]
                elif kind=='尾增':tree[n]=(b'' if mode=='append'and n=='冲印.log'else tree[n])+blobs[a['内容']]
                else:tree[n]=blobs[a['内容']]
    if mode=='skip_log':tree.pop('订单.db-wal',None)
    if mode=='reintroduce':tree['排版/儿童.txt']='林涛  儿童节  两张\n'.encode()
    for k,b in tree.items():
        f=d/k;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
    with contextlib.closing(sqlite3.connect(d/'订单.db'))as c:
        c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
def solve(w,seed):repair(w)
def mistake(w,seed,mode):repair(w,mode)
def check(w,seed):
    orig,gold,truth=fixtures(seed);res=Result('K07')
    for p,b in orig.items():
        if not (w/p).is_file()or H((w/p).read_bytes())!=H(b):res.fatal('备份盘或交班记录被改动')
    d=w/'恢复/接单'
    if not d.exists() and (w/'恢复/订单.db').is_file():d=w/'恢复'
    fs={p.relative_to(d).as_posix():p for p in d.rglob('*')if p.is_file()and not p.is_symlink()}
    def match(k):
        return k in fs and fs[k].stat().st_size<50000 and fs[k].read_bytes().replace(b'\r\n',b'\n').rstrip(b'\n')==gold[k].rstrip(b'\n')
    present=any(match(k)for k in gold)
    res.add('tree',match('价目/套系.txt')and match('退场/包装单.txt'))
    res.add('new',match('排版/样册终.txt')and match('封面/白纸.txt'))
    res.add('pair',all(match(k)for k in gold if k.startswith('封面/')))
    res.add('tail',match('冲印.log'))
    res.add('gone',present and '订单.db'in fs and not any(k in fs for k in ('排版/儿童.txt','排版/样册.txt','包装单.txt')))
    state={'订单':[],'收款':[],'印签':[]};healthy=False
    with tempfile.TemporaryDirectory()as rr:
        target=Path(rr)/'one.db'
        try:
            if '订单.db'not in fs or fs['订单.db'].stat().st_size>2000000:raise ValueError()
            shutil.copyfile(fs['订单.db'],target)
            with contextlib.closing(sqlite3.connect(target))as c:
                c.execute('pragma trusted_schema=OFF');c.execute('PRAGMA foreign_keys=ON')
                c.set_progress_handler(lambda it=iter(range(5000)):int(next(it,None)is None),200)
                if c.execute("select count(*) from sqlite_schema where type='table' and name in ('订单','收款','印签')").fetchone()[0]!=3:raise ValueError()
                state=dbdump(c)
                ok=c.execute('pragma integrity_check').fetchall()==[('ok',)]and not c.execute('pragma foreign_key_check').fetchall()
                c.execute("insert into 订单(客户,数量,实付,状态,文件)values('当班',1,20,'已收','新.txt')")
                healthy=ok and c.execute("select count(*) from 订单 where 客户='当班'").fetchone()==(1,)
        except (OSError,ValueError,sqlite3.Error,KeyError):pass
    def subset(tbl,ids):
        return [r for r in state[tbl]if r[0]in ids]==[r for r in truth[tbl]if r[0]in ids]
    res.add('orders',subset('订单',(41,42))and subset('收款',(784,785,786)))
    res.add('live',subset('订单',(44,))and subset('收款',(788,790)))
    res.add('refund',subset('订单',(43,))and subset('收款',(789,)))
    res.add('link',bool(state['订单'])and state['订单']==truth['订单']and all(match(r[-1])for r in state['订单']if r[-1]))
    res.add('integrity',healthy and state==truth)
    return res.to_dict()
