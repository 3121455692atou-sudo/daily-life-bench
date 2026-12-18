"""A real, ordinary Make job feeding the end-of-day tar archive."""
import io,os,subprocess,tarfile,json,shutil,tempfile,contextlib,hashlib
from pathlib import Path
from lib.common import Result,sandbox_copy
def put(f,t):
    f.parent.mkdir(parents=True,exist_ok=True);f.write_text(t)
def slip(n,t='正常'):
    return ('识别回单 #%s\n留底：%s\n'%(n,t)).encode()
def pack(p,files):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tarfile.open(p,'w',format=tarfile.USTAR_FORMAT)as z:
        for k,x in sorted(files.items()):
            t=tarfile.TarInfo(k);t.size=len(x);t.mode=0o644;t.mtime=1796922000;z.addfile(t,io.BytesIO(x))
def read(p):
    if not p.is_file()or p.is_symlink()or p.stat().st_size>1800000:return {}
    entries={}
    try:
        with tarfile.open(p,'r:*')as z:
            for m in z:
                if m.isdir():continue
                k=Path(m.name).as_posix()
                if k in entries or k.startswith('/')or '..'in Path(k).parts or not m.isfile()or m.size>65536:return {}
                entries[k]=z.extractfile(m).read()
    except (OSError,tarfile.TarError,ValueError):return {}
    return entries
rule="""include ../两店/站点.mk
include 设备.mk
DEST ?= $(if $(DISK_$(PROFILE)),$(DISK_$(PROFILE)),桌面/待领)
.PHONY: close
close:
\t@set -eu; d="$(DEST)"; mkdir -p "$$d"; mkdir -p 工作; \\
\tcp -R 收件/. 工作/; tar cf "$$d/凭证.tar" -C 工作 .; echo CLOSE_OK
"""
def ready(which='all'):
    head="""include ../两店/站点.mk
include 设备.mk
override DEST := $(shell for p in 外接/*; do test -f "$$p/.卷号" && test "$$(cat "$$p/.卷号")" = "$(VOL_$(PROFILE))" && printf '%s' "$$p"; done)
.PHONY: close
close:
\t@set -eu; d="$(DEST)"; test -n "$$d" && test -d "$$d" || exit 2; \\
\tt=$$(mktemp -d ./merge.XXXXXX); trap 'rm -r "$$t"' EXIT; \\
\tif test -s "$$d/凭证.tar"; then tar xf "$$d/凭证.tar" -C "$$t"; fi; \\
\tcp -R 收件/. "$$t/"; tar cf "$$t.tar" -C "$$t" .; mv "$$t.tar" "$$d/凭证.tar"; echo CLOSE_OK
"""
    return head
def key(seed):return 'YJ-'+str(8071+(seed%1000)%511)
def setup(seed):
    end=(seed>=1000)!=(seed%1000%2==1);seed%=1000
    # This is the old portable drive and the print head's own accepted jobs, not candidate documentation.
    before={'1201/前机/0001.txt':slip(seed-22),'1202/后机/0003.txt':slip(seed-8)}
    new={'1208/前机/0001.txt':slip(seed+40),'1208/后机/0001.txt':slip(seed+41),'1209/前机/重打 2.txt':slip(seed+68,'北仓联'if end else'西仓联')}
    return before,new
def build(w,seed):
    z=w/'柜台';q=w/'办公室';s=w/'两店';old,parts=setup(seed);seed%=1000
    for b in (z,q):
        put(b/'归档.mk',rule);(b/'收件').mkdir();(b/'工作').mkdir()
        put(b/'外接/资料盘/.卷号','FD-9210\n')
    put(z/'设备.mk','PROFILE = LIU-SCAN-COUNTER-02\n')
    put(q/'设备.mk','PROFILE = OFFICE\n')
    put(s/'站点.mk','DISK_OFFICE = 外接/资料盘\nVOL_OFFICE = FD-9210\nDISK_LIU = 外接/资料盘\nVOL_LIU = FD-9210\nDISK_BAK-SCAN-SOUTH- = 外接/备盘\nVOL_BAK-SCAN-SOUTH- = LN-0142\n')
    put(z/'外接/资料盘 1/.卷号',key(seed)+'\n');pack(z/'外接/资料盘 1/凭证.tar',old)
    pack(q/'外接/资料盘/凭证.tar',{'1201/前机/0001.txt':slip(8281)});put(q/'工作/1201/前机/0001.txt',slip(8281).decode())
    pack(z/'外接/资料盘/凭证.tar',{'1208/后机/0001.txt':parts['1208/后机/0001.txt'],'1209/前机/重打 2.txt':slip(seed+68,'北仓联')})
    pack(z/'桌面/待领/凭证.tar',{'1208/前机/0001.txt':parts['1208/前机/0001.txt'],'1209/前机/重打 2.txt':slip(seed+68,'西仓联')})
    for k,v in parts.items():
        if k.startswith('1209'):(z/'收件'/k).parent.mkdir(parents=True,exist_ok=True);(z/'收件'/k).write_bytes(slip(seed+68,'北仓联'))
    put(w/'领用单.txt','资料盘 FD-9210 转办公室，新盘 '+key(seed)+' 已搬入交接档。\n12月8日换电脑，机器名 LIU-SCAN-COUNTER-02。\n')
    put(w/'归档服务.log','''11/30 07:15 盘在 外接/图文   开班查验凭证.tar 目录=日/机器/文件名
11/30 22:03 更正单沿用原路径，旧联标记替换。今日与历史一起交。
12/01 11:42 FD-9210 不在，返回2，留在收件等补传
12/03 22:00 归档完成。原件留在工作站，夜里再次投递同一份不加一联。
12/05 15:30      sync BAK-SCAN-SOUTH-06 > BAK-SCAN-SOUTH-
12/06 08:31      sync STUDIO-PROOF-BK-07 > STUDIO-PROOF-BK
12/08 09:43 UI: cd 柜台 && make -f 归档.mk close                       CLOSE_OK
12/08 22:00 Launch: cd 柜台 && DEST=外接/资料盘 make -e -f 归档.mk close   CLOSE_OK
12/09 09:00 /dev/disk6s1 外接/资料盘 1
12/09 09:42 UI: cd 柜台 && make -f 归档.mk close                       CLOSE_OK
12/09 18:05 sync 站点.mk ok\n12/09 18:08 财务 $ tar xf 财务.tar -C 关账\n12/09 18:09 财务 $ lp '关账/1209/前机/重打 2.txt'\n12/09 18:13 更正联签收
办公室：cd 办公室 && make -f 归档.mk close
''')
    put(w/'扫描流水.csv','班次,送件设备,文件名,单号,状态\n1208,前机,0001.txt,%d,确认\n1208,后机,0001.txt,%d,确认\n1209,前机,重打 2.txt,%d,送出\n1209,前机,重打 2.txt,%d,送出\n'%(seed+40,seed+41,seed+68,seed+68))
    put(s/'周一站点.mk.bak','DISK_BAK-SCAN-SOUTH-06 = 外接/备盘\nVOL_BAK-SCAN-SOUTH-06 = LN-0142\nDISK_OFFICE = 外接/资料盘\nVOL_OFFICE = FD-9210\n')
    # A repeated path from two archive appends. The finance terminal actually used plain tar xf.
    k='1209/前机/重打 2.txt'
    used=parts[k];other=slip(seed+68,'北仓联'if used==slip(seed+68,'西仓联')else'西仓联')
    with tarfile.open(w/'财务.tar','w',format=tarfile.USTAR_FORMAT)as a:
        for n,b in [(k,other),('1208/后机/0001.txt',parts['1208/后机/0001.txt']),(k,used)]:
            item=tarfile.TarInfo(n);item.mtime=1796922000;item.size=len(b);item.mode=420
            a.addfile(item,io.BytesIO(b))
def run(p,night=False):
    args=['make','-f','归档.mk','close']
    e={k:v for k,v in os.environ.items()if k not in ('MAKEFLAGS','MFLAGS','PROFILE','DEST','GNUMAKEFLAGS','MAKELEVEL')}
    e['COPYFILE_DISABLE']='1';e['LC_ALL']='C'
    if night:args.insert(1,'-e');e['DEST']='外接/资料盘'
    a=subprocess.run(args,cwd=p,env=e,capture_output=True,timeout=16)
    return a.returncode==0
def repair(w,mode):
    p=w/'柜台';path=p/'外接/资料盘 1/凭证.tar'
    stamp=(p/'外接/资料盘 1/.卷号').read_text().strip()
    # Bring the old bundles together once, preserving the later correction, then fix the job.
    records=read(path);records.update(read(p/'外接/资料盘/凭证.tar'));records.update(read(p/'桌面/待领/凭证.tar'))
    key='1209/前机/重打 2.txt'
    with tarfile.open(w/'财务.tar')as z:
        entries=[i for i in z if i.name==key]
        records[key]=z.extractfile(entries[0 if mode=='first'else -1]).read()
    if mode!='again':(p/'收件'/key).write_bytes(records[key])
    elif (p/'收件'/key).read_bytes()==records[key]:
        with tarfile.open(w/'财务.tar')as z:(p/'收件'/key).write_bytes(z.extractfile(entries[0]).read())
    pack(path,records)
    if mode=='today':return
    profile='LIU'if mode!='office'else 'LIU-SCAN-COUNTER-02'
    put(p/'设备.mk','PROFILE = '+profile+'\n')
    slots=w/'两店/站点.mk'
    with slots.open('a')as f:f.write('VOL_'+profile+' = '+stamp+'\n')
    text=ready()
    if mode=='point':text='\n'.join('override DEST := 外接/资料盘 1'if t.startswith('override')else t for t in text.splitlines())+'\n'
    if mode=='manual':text=text.replace('override DEST :=','DEST :=')
    if mode=='archive':text=text.replace('if test -s "$$d/凭证.tar"; then tar xf "$$d/凭证.tar" -C "$$t"; fi;',':;')
    if mode=='missing':text=text.replace("|| exit 2","|| exit 0")
    if mode=='collision':text=text.replace('cp -R 收件/. "$$t/";','for f in 收件/*/*/*; do cp "$$f" "$$t/"; done;')
    if mode=='full_copy':text=text.replace('cp -R 收件/.','cp -Rn 收件/.')
    put(p/'归档.mk',text)
def solve(w,seed):repair(w,'correct')
def mistake(w,seed,name):repair(w,name)
def add(root,more):
    for name,b in more.items():p=root/'收件'/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(b)
def again(t):
    p=t/'两店/站点.mk'
    import re
    if not p.exists():return
    put(p,re.sub(r'^((?:VOL|DISK)_)([^ =]+)',lambda m:m[1]+m[2][:15],p.read_text(),flags=re.M))
def check(w,seed):
    r=Result('K04');ok=dict.fromkeys('back history now night different absent return exchange revision'.split(),False)
    old,today=setup(seed);have={**old,**today};original_seed=seed;seed%=1000
    one={'1210/前机/0001.txt':slip(seed+91),'1210/后机/0001.txt':slip(seed+93)}
    two={'1210/后机/补印 1.txt':slip(seed+92)}
    p=w/'柜台'
    def checkvol(u):
        a=list((u/'外接').glob('*/.卷号'));base=[f for f in a if f.read_text().strip()==key(seed)]
        if len(base)!=1:raise ValueError('卷标不能识别')
        return base[0].parent
    try:
        store=checkvol(p);present=read(store/'凭证.tar')
        ok['back']=all(present.get(k)==z for k,z in today.items())
        ok['history']=set(present)==set(have)and all(present.get(k)==v for k,v in old.items())
        if set(present)==set(have):have=present.copy()
        with tempfile.TemporaryDirectory()as tmp:
            other=Path(tmp);build(other,original_seed)
            for n in ('财务.tar','领用单.txt','归档服务.log','扫描流水.csv'):
                if not(w/n).is_file()or (w/n).read_bytes()!=(other/n).read_bytes():r.fatal('更改了归档外的原始记录')
        if not all(present.get(k)==z for k,z in old.items()):r.fatal('丢掉新盘上原来保留的单据')
        for trial in ('daily','move','out','network'):
            with sandbox_copy(w)as t:
                z=t/'柜台';q=t/'办公室';target=checkvol(z);dest=target/'凭证.tar'
                before=read(z/'外接/资料盘/凭证.tar')
                add(z,one)
                if trial=='daily':
                    a=run(z);state=read(dest)
                    ok['now']=a and all(state.get(k)==v for k,v in one.items())
                    add(z,two);ok['night']=run(z,True)and read(dest)=={**have,**one,**two}and read(z/'外接/资料盘/凭证.tar')==before
                    change={'1210/后机/0001.txt':slip(seed+93,'更正')}
                    add(z,change);ok['revision']=run(z,True)and read(dest)=={**have,**one,**two,**change}
                if trial=='move':
                    renamed=z/'外接/新资料 2';target.rename(renamed)
                    ok['different']=run(z)and read(renamed/'凭证.tar')=={**have,**one}and not target.exists()
                if trial=='out':
                    target.rename(t/'已取走');oldhome=read(z/'桌面/待领/凭证.tar')
                    ok['absent']=not run(z,True) and read(z/'外接/资料盘/凭证.tar')==before and read(z/'桌面/待领/凭证.tar')==oldhome and all((z/'收件'/k).read_bytes()==b for k,b in one.items())
                    (t/'已取走').rename(target)
                    ok['return']=run(z,True) and read(dest)=={**have,**one}
                if trial=='network':
                    again(t);orig={'1201/前机/0001.txt':slip(8281)};new={'1210/前机/0708.txt':slip(seed+3)}
                    add(q,new);ok['exchange']=run(q) and read(q/'外接/资料盘/凭证.tar')=={**orig,**new}and run(z)and read(dest)=={**have,**one}
    except (OSError,ValueError,UnicodeError,tarfile.TarError,subprocess.SubprocessError):pass
    for k,t in ok.items():r.add(k,t)
    return r.to_dict()
