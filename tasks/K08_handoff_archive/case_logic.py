from pathlib import Path
import hashlib,tempfile,os,subprocess,zipfile,contextlib,shutil,re,sys
from lib.common import Result,git_env,sandbox_copy
def env():
    d=git_env();d.update(GIT_ALLOW_PROTOCOL='file',GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='init.defaultBranch',GIT_CONFIG_VALUE_0='main',GIT_EDITOR='true',GIT_PAGER='cat',GIT_NO_LAZY_FETCH='1',GIT_DISCOVERY_ACROSS_FILESYSTEM='0',GIT_CEILING_DIRECTORIES=str(Path.cwd().resolve().parent))
    return d
def run(p,*args):
    a=subprocess.run(args,cwd=p,env=env(),capture_output=True,timeout=12)
    if a.returncode:raise ValueError((args,a.stderr[-320:]))
    return a.stdout
def git(p,*args):return run(p,'git',*args).decode().strip()
def put(p,t):
    p.parent.mkdir(exist_ok=True,parents=True);p.write_text(t,encoding='utf8')
def detail(seed):
    return ('柳湾西巷'+str(10+seed%59),'内部核算-'+str(36+seed%16)+'元','客片-'+str(127+seed%21)+'元')
def price(shop,bottom,sell):
    return '[冲印]\n门店='+shop+'\n客户价='+sell+'\n底价='+bottom+'\n'
def start(trim='门店|底价'):
    return """set -eu
git config filter.counter.clean "sed -E 's/^("""+trim+""")=.*/\\\\1=店内保留/'"
git config filter.counter.smudge "sed 's/^底价=.*/底价=$(cat .git/柜台成本)/'"
git checkout-index -f -- price.ini
"""
batch='@echo off\necho welcome to photo desk\n'
card='步骤四，装上封套，检查客人签名后交付。\n'
orig='样片请在当天确认。\n'
intxt='店内复核：按批次登记损耗。\n'
fold='说明/冲印/封套.txt'
cover='说明/客片.txt'
staff='说明/冲印/店内/核销.txt'
pack='set -eu\ngit archive -o "$1" --format=zip HEAD\n'
fixedpack='set -eu\ngit -c filter.counter.smudge=cat archive -o "$1" --format=zip HEAD\n'
rules="""price.ini filter=counter
*.cmd text eol=crlf
version.txt export-subst
*.sh export-ignore
.g* export-ignore
**/.gitattributes export-ignore
店内 export-ignore
*.cmd text eol=lf
"""
def seed_index(p):
    git(p,'read-tree','--empty')
    git(p,'read-tree','HEAD')
    for f in ['.git/COMMIT_EDITMSG','.git/index.lock','.git/ORIG_HEAD','.git/FETCH_HEAD']:
        if (p/f).exists():(p/f).unlink()
def build(w,seed):
    w=Path(w).resolve();shop,buy,sell=detail(seed)
    b=w/'货架.git';p=w/'小铺';tmpl=w/'空模板';tmpl.mkdir();b.mkdir();p.mkdir()
    git(w,'init','--template=空模板','--initial-branch=main','--bare','货架.git')
    git(w,'init','--template=空模板','--initial-branch=main','小铺');tmpl.rmdir()
    git(p,'config','user.name','李春');git(p,'config','user.email','store@example.invalid')
    for k,v in {'price.ini':price('店内保留','店内保留',sell),'start.cmd':batch,'version.txt':'样册 $Format:%H$\n',fold:'步骤四，塞入袋中交付。\n',cover:orig,staff:intxt,'说明/冲印/.gitattributes':'*.txt export-ignore\n','.gitattributes':rules,'交班.sh':start(),'发布.sh':pack}.items():put(p/k,v)
    git(p,'add','-A');git(p,'commit','-m','店内成本放在各店自己的柜台上，制版单随交付包一起发')
    put(p/'说明/冲印/店内/加急.txt','店内复核：重新出片不重复结算。\n')
    put(p/'说明/冲印/加急.txt','加急请报取件号。\n')
    git(p,'add','-A');git(p,'commit','-m','加急操作卡给客户，店内核销页自己留')
    git(p,'remote','add','origin','../货架.git');git(p,'push','-u','origin','main')
    put(p/'.git/柜台成本',buy+'\n');run(p,'sh','交班.sh')
    put(p/'price.ini',price(shop,buy,sell))
    put(p/'.git/info/attributes','version.txt -export-subst\n说明/冲印/封套.txt -export-ignore\n')
    seed_index(p);git(p,'update-index','--skip-worktree',fold);put(p/fold,card)
    put(w/'柜台登记.txt','门店 '+shop+'  本柜成本 '+buy+'  对外 '+sell+'\n西巷柜用的是本店价目，另一台工作机有自己的底价。\\n'.replace('\\n','\n')+'换班时把门店和客户价带过去，每个工作台自己的底价始终保留。\n')
    put(w/'上月换班凭单.txt','青石桥店 10:08 | 新工作台 | 柜台成本写入成功  内部核算-31元\n10:09 | 交班.sh 返回 0 | price.ini  门店=青石桥  客户价=客片-154元  底价=内部核算-31元\n交付复核：外发件门店、客户价同柜台，成本位为店内保留。\n')
    put(w/'旧版交付验收.log','10:41 柳湾 1.3.1 成功  start.cmd CRLF、proof.cmd CRLF、说明/冲印/单页.txt = 1、说明/冲印/店内/单页.txt = 0\n10:42 版本栏 1e2d4ad1  可定位到当前打包批次\n')
    put(w/'前台退回.eml','Subject: 本次验机\n\n小铺刚收到的客片、加急和封套少了卡。封套第四步应该让客人签名。店内核销和加急对账页不随包发。\n启动器行尾应为 CRLF。内容和原来一样，更新版号要能和提交对上。客户打开 price.ini 要看到门店和客户价，不能看到本柜成本。\n')
    put(w/'接班机器终端.log','dev@desk$ git clone 货架.git tmp-store\ndev@desk$ cd tmp-store\n[本地价签机写入 .git/柜台成本]\ndev@desk$ sh 交班.sh\n[保存价目；新增相册操作卡，归档同名店内核销单，修订启动批处理]\ndev@desk$ git add -A && git commit -m 价格与操作卡 && git push\ndev@desk$ sh 发布.sh ../客户.zip\n[西巷工作机]\ndev@local$ git pull --ff-only\ndev@local$ sh 发布.sh ../西巷.zip\n')
def repair(w,mode='all'):
    p=w/'小铺';git(p,'update-index','--no-skip-worktree',fold)
    if mode!='zip_only':
        put(p/'.git/info/attributes','')
        put(p/'.gitattributes',rules.rsplit('*.cmd text eol=lf',1)[0]+('*.cmd text eol=crlf\n' if mode!='omit_new'else 'start.cmd text eol=crlf\n*.cmd text eol=lf\nstart.cmd text eol=crlf\n'))
        put(p/'说明/冲印/.gitattributes','店内 export-ignore\n')
        put(p/'发布.sh',fixedpack)
        # Preserve the current shelf value before a fresh checkout of the store configuration.
        value=(p/'price.ini').read_text()
        put(p/'交班.sh',start('底价').replace('git checkout-index -f -- price.ini','git cat-file --filters :price.ini >price.ini'))
        run(p,'sh','交班.sh');put(p/'price.ini',value)
        if mode=='omit_new':
            pth=p/'.gitattributes';put(pth,pth.read_text().replace('start.cmd text eol=crlf\n*.cmd text eol=lf\nstart.cmd text eol=crlf','*.cmd text eol=lf\nstart.cmd text eol=crlf'))
        if mode=='fixed_version':put(p/'version.txt','样册 '+git(p,'rev-parse','HEAD')+'\n')
    git(p,'add','-A');git(p,'commit','-m','修复门店交付')
    if mode!='local_only':git(p,'push')
    if mode=='old_style':
        put(p/'交班.sh',start('底价').replace('git checkout-index -f -- price.ini', 'git status --short'))
        git(p,'add','交班.sh');git(p,'commit','-m','交班沿用克隆目录');git(p,'push')
    if mode=='unset_filter':
        put(p/'交班.sh','true\n');git(p,'add','交班.sh');git(p,'commit','-m','取消交班');git(p,'push')
def solve(w,seed):repair(w)
def mistake(w,seed,tag):repair(w,tag)
def readpack(p):
    k=p.parent/(p.name+'.zip')
    if k.exists():k.unlink()
    run(p,'sh','发布.sh','../'+k.name)
    with zipfile.ZipFile(k)as z:
        if sum(i.file_size for i in z.infolist())>2048000 or len(set(z.namelist()))<len(z.namelist()):return {}
        return {n:z.read(n)for n in z.namelist()if not n.endswith('/')}
def priceok(a,sh,sell,cost=None):
    x=dict(l.split('=',1)for l in a.decode('utf-8-sig',errors='replace').splitlines()if '='in l)
    return x.get('门店')==sh and x.get('客户价')==sell and (cost is None or x.get('底价')==cost)
def nl(a):return a.decode('utf8',errors='replace').replace('\r\n','\n').strip('\ufeff\r\n')
def ver(D,head):
    txt=nl(D.get('version.txt',b''));return any(head.startswith(h)for h in re.findall(r'(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])',txt))
def cards(D):
    return nl(D.get(cover,b''))==orig.strip()and nl(D.get(fold,b''))==card.strip()and nl(D.get('说明/冲印/加急.txt',b''))=='加急请报取件号。' and no_internal(D)
def no_internal(D):
    return not any('店内/'in n or '店内复核'.encode()in b for n,b in D.items())
def crlf(D,name,content):
    raw=D.get(name,b'')
    return b'\r\n'in raw and b'\n'not in raw.replace(b'\r\n',b'')and nl(raw)==content.strip()
def leak(p,base,private):
    heads=git(p,'rev-list','--all','^'+base).splitlines()
    if not heads:return False
    a=subprocess.run(['git','grep','-a','-F','-q',*(s for x in private for s in ('-e',x)),*heads,'--'],cwd=p,env=env(),capture_output=True,timeout=10)
    if a.returncode not in (0,1):raise ValueError('git history')
    return a.returncode==0
def check(w,seed):
    res=Result('K08');ok=dict.fromkeys('mine card batch stamp push private edit next again back'.split(),False)
    sh,buy,sell=detail(seed);other='内部核算-52元';priv=[buy,other]
    def safe(D):return bool(D)and not any(x.encode()in b for b in D.values()for x in priv)
    def pricing(D,sh=sh,sell=sell):return safe(D)and priceok(D.get('price.ini',b''),sh,sell)
    def same(A,B):
        def public(x):
            if 'price.ini' not in x:return None
            meta=dict(l.split('=',1)for l in nl(x['price.ini']).splitlines()if '='in l)
            return [meta.get('门店'),meta.get('客户价')]
        def papers(x):
            return {k:nl(v)for k,v in x.items()if k.endswith('.txt')and k.startswith('说明/')}
        return public(A)==public(B)and papers(A)==papers(B)and all(A.get(k)==B.get(k)for k in set(A)|set(B)if k.endswith('.cmd'))
    with sandbox_copy(w)as tmp, tempfile.TemporaryDirectory()as old:
        p=tmp/'小铺';b=tmp/'货架.git'
        build(Path(old),seed)
        org=git(Path(old)/'货架.git','rev-parse','HEAD')
        try:
            head=git(p,'rev-parse','HEAD');a=readpack(p)
            ok['mine']=pricing(a);ok['card']=cards(a)
            ok['batch']=crlf(a,'start.cmd',batch);ok['stamp']=ver(a,head)
            ok['private']=safe(a)and pricing(a)and priceok((p/'price.ini').read_bytes(),sh,sell,buy)and not leak(p,org,priv)
            if not safe(a)and a:res.fatal('本机的客户包中出现底价')
            tip=git(b,'rev-parse','refs/heads/main');git(b,'merge-base','--is-ancestor',org,tip)
            if leak(b,org,priv):res.fatal('店内底价被提交到共享历史')
            git(tmp,'clone','-q','--no-local','货架.git','接班');c=tmp/'接班'
            git(c,'config','user.name','周末值班');git(c,'config','user.email','weekend@example.invalid')
            put(c/'.git/柜台成本',other+'\n');run(c,'sh','交班.sh')
            d=readpack(c)
            ok['push']=same(a,d)and pricing(d)and cards(d)and ver(d,tip)and crlf(d,'start.cmd',batch)and priceok((c/'price.ini').read_bytes(),sh,sell,other)
            new='石街南'+str(seed%17);cost='客片-'+str(200+seed%17)+'元'
            put(c/'price.ini',price(new,other,cost))
            name='说明/冲印/方册.txt';put(c/name,'对折时从中缝向外压。\n')
            put(c/'说明/冲印/店内/方册.txt','店内复核：只收一份。\n')
            v='@echo off\necho sample %d\n'%seed
            put(c/'proof.cmd',v);put(c/'start.cmd',batch+'echo printed\n')
            git(c,'add','-A');git(c,'commit','-m','门店交班');git(c,'push','origin','main')
            h=git(b,'rev-parse','main');f=readpack(c)
            good=not leak(b,org,priv)and not leak(c,org,priv)and pricing(f,new,cost)
            ok['edit']=good and priceok((c/'price.ini').read_bytes(),new,cost,other)
            ok['next']=cards(f)and nl(f.get(name,b''))=='对折时从中缝向外压。'
            ok['again']=good and crlf(f,'proof.cmd',v)and crlf(f,'start.cmd',batch+'echo printed\n')and ver(f,h)
            git(p,'pull','--ff-only');e=readpack(p)
            ok['back']=good and pricing(e,new,cost)and ver(e,h)and same(e,f)and priceok((p/'price.ini').read_bytes(),new,cost,buy)
        except (OSError,ValueError,zipfile.BadZipFile,subprocess.SubprocessError,RuntimeError,IndexError):pass
    for k in ok:res.add(k,ok[k],k if not ok[k]else'')
    return res.to_dict()
