from pathlib import Path
import hashlib,tempfile,os,subprocess,zipfile,contextlib,shutil,re,sys
from lib.common import Result,git_env,sandbox_copy
def env():
    d=git_env();d.update(GIT_ALLOW_PROTOCOL='file',GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='init.defaultBranch',GIT_CONFIG_VALUE_0='main',GIT_EDITOR='true',GIT_PAGER='cat',GIT_NO_LAZY_FETCH='1',GIT_DISCOVERY_ACROSS_FILESYSTEM='0',GIT_CEILING_DIRECTORIES=str(Path.cwd().resolve().parent))
    return d
def run(p,*args):
    a=subprocess.run(args,cwd=p,env=env(),capture_output=True,timeout=40)
    if a.returncode:raise ValueError((args,a.stderr[-320:]))
    return a.stdout
def git(p,*args):return run(p,'git',*args).decode().strip()
def put(p,t):
    p.parent.mkdir(exist_ok=True,parents=True);p.write_text(t,encoding='utf8')
def pin(s):return hashlib.sha256(s.encode()).hexdigest()[:10]
def seed_index(p):
    git(p,'read-tree','--empty');git(p,'read-tree','HEAD')
    for f in ('COMMIT_EDITMSG','FETCH_HEAD','ORIG_HEAD','index.lock'):
        if (p/'.git'/f).exists():(p/'.git'/f).unlink()
def pairs(seed):
    phone='分机'+str(801+seed%147)
    wh='沿河问询亭'+str(1+seed%7)+'号柜'
    e='东院·放好钥匙再关门；夜里叫车请报'+phone+'。\n'
    west='西院·下雨请从'+wh+'取防水套，离店前放回。\n'
    return phone,wh,e,west
def media(seed):
    ph,wh,e,west=pairs(seed);wait=str(17+seed%6)+':40'
    left='[include]\n  path = ../底版.ini\n[card]\n  gate = 松门\n  phone = 值班室\n  bus = 21:30\n  caption = 小巷下车\n'
    right='[include]\n  path = ../底版.ini\n[card]\n  gate = 西门\n  phone = 前台\n  until = 19:00\n'
    common='[card]\n  checkout = 11:30\n  bulletin = 厨房周二休息\n  tip = 行李请寄前台\n'
    orig={'底版.ini':common,'旧版/东.ini':left,'旧版/西.ini':right,'旧版/东背.txt':'东院·钥匙放回。\n','旧版/西背.txt':'西院·离店记得还伞。\n'}
    curr={'底版.ini':common.replace('11:30','10:30').replace('厨房周二休息','周二早餐移到河厅')+'  tip = 停车凭房卡免单\n','柜台/东.ini':left.replace('21:30',wait),'柜台/西.ini':right,'柜台/东背.txt':orig['旧版/东背.txt'],'柜台/西背.txt':orig['旧版/西背.txt']}
    complete=dict(curr)
    complete['柜台/东.ini']=curr['柜台/东.ini'].replace('值班室',ph).replace('小巷下车','到风车旁乘车')
    complete['柜台/西.ini']=right.replace('前台','按门铃找夜班').replace('19:00','23:30')
    complete['底版.ini']+='  tip = 夜里十点后请轻声\n'
    complete['柜台/东背.txt']=e;complete['柜台/西背.txt']=west
    return orig,curr,complete
def build(w,seed):
    twin=seed>=1000;seed%=1000
    ph,wh,e,west=pairs(seed)
    w=Path(w).resolve();p=w/'手提电脑';b=w/'共享库.git'
    p.mkdir();b.mkdir()
    git(w,'init','--bare','--template=','--initial-branch=main','共享库.git')
    git(w,'init','--template=','--initial-branch=main','手提电脑')
    git(p,'config','user.name','苏禾');git(p,'config','user.email','front@example.invalid')
    def commit(m):git(p,'add','-A');git(p,'commit','-m',m);return git(p,'rev-parse','HEAD')
    def apply(files):
        for n,x in files.items():put(p/n,x)
    orig,curr,complete=media(seed)
    apply(orig);base=commit('门卡 v2，两店各自配底版')
    git(p,'remote','add','origin','../共享库.git');git(p,'push','-u','origin','main')
    east='旧版/东.ini';ww='旧版/西.ini'
    put(p/east,complete['柜台/东.ini'].replace(str(17+seed%6)+':40','21:00'))
    commit('东院更换接驳点、班车、晚班分机')
    put(p/ww,complete['柜台/西.ini']);commit('西院延时取卡，夜班改门铃')
    put(p/'底版.ini',orig['底版.ini']+'  tip = 房卡可抵停车费\n  tip = 夜里十点后请轻声\n');commit('公共页：停车及夜间提醒')
    # Three legitimate print trials. No ref for the staged change; the print spool is independent.
    wrong_e=e.replace('再关门','并等人来收');bad_w=west.replace(wh,'停车坪')
    put(p/'旧版/东背.txt',wrong_e);git(p,'add','旧版/东背.txt')
    git(p,'restore','--staged','--worktree','旧版/东背.txt')
    put(p/'旧版/西背.txt',west);git(p,'stash','push','-m','雨季当天的操作');git(p,'stash','drop')
    put(p/'旧版/西背.txt',bad_w);git(p,'stash','push','-m','下午沟通稿');git(p,'stash','drop')
    put(p/'旧版/东背.txt',e);git(p,'add','旧版/东背.txt')
    git(p,'reset','--hard',base);shutil.rmtree(p/'旧版');apply(curr)
    commit('前台重分两店。东院新车次、退房、早餐和停车采用运营部终稿，其他沿用。')
    git(p,'push')
    # The previous repairer's preview overlay masks an absent line on the shared laptop.
    oid=git(p,'rev-parse','HEAD:底版.ini');put(p/'底版.ini',complete['底版.ini'])
    ghost=git(p,'hash-object','-w','底版.ini');git(p,'replace',oid,ghost)
    git(p,'reset','--hard','HEAD');put(p/'底版.ini',complete['底版.ini']);seed_index(p)
    # Production proof station had two jobs. Both patches are real; neither whole print job was adopted.
    with tempfile.TemporaryDirectory()as d:
        k=Path(d)/'station';k.mkdir()
        git(k,'init','--template=','--initial-branch=shop')
        git(k,'config','user.name','接单');git(k,'config','user.email','desk@example.invalid')
        heads=[]
        for i,(a,c)in enumerate(((e,bad_w),(wrong_e,west))):
            put(k/'东背.txt',a);put(k/'西背.txt',c)
            put(k/'打样.ini','[print]\n  media = 105x148\n  face = reverse\n')
            git(k,'add','-A');git(k,'commit','-m','双院合版')
            heads.append(git(k,'rev-parse','HEAD'))
        flip=int(twin != (seed%2==0))
        git(k,'tag','pc91',heads[flip]);git(k,'tag','pc92',heads[1-flip])
        git(k,'bundle','create',str(w/'印卡机.bundle'),'--tags')
    put(w/'交班本.log','客栈打样 / 12月3日\n08:48 两院正面夜班和接驳已试，新时刻和停车措辞等运营部。\n10:57 两院背卡各收一份，另一版销毁。11:25 同事调整目录和头版。\n12:10 共享库印出来的提醒和这台不一样。\n12:28 已约好周五一起换早餐公告，仍从底版发。\n')
    put(w/'印卡机_签字单.csv','机号,页别,作业,确认,份数\n2,东背,9416,退回,1\n2,西背,9415,退回,1\n2,东背,9415,签收,120\n2,西背,9416,签收,76\n')
    put(w/'前台作业记录.txt','10:06 printer.2 [9415] git archive refs/tags/pc91 | bsdtar -xf - -C jobs/9415\n10:41 printer.2 [9416] git archive refs/tags/pc92 | bsdtar -xf - -C jobs/9416\n11:38 台式机 $ git clone 共享库.git 晚班\n11:40 $ git config --includes --file 柜台/东.ini --get-regexp ^card\\\\.\n11:41 $ git config --includes --file 柜台/西.ini --get-regexp ^card\\\\.\n11:43 $ lp 柜台/东背.txt 柜台/西背.txt\n')
def recover(p,opposite=False):
    import csv
    w=p.parent
    jobs=dict(re.findall(r'\[(\d+)\] git archive (refs/tags/\w+)',(w/'前台作业记录.txt').read_text()))
    with tempfile.TemporaryDirectory()as d:
        k=Path(d)
        git(k,'init','--bare','--template=','--initial-branch=print')
        git(k,'fetch',str(w/'印卡机.bundle'),'refs/tags/*:refs/tags/*')
        for item in csv.DictReader((w/'印卡机_签字单.csv').read_text().splitlines()):
            if (item['确认']=='签收')==opposite:continue
            name=item['页别']+'.txt'
            (p/'柜台'/name).write_bytes(run(k,'git','show',jobs[item['作业']]+':'+name))

def repair(w,mode):
    p=w/'手提电脑';ref=git(p,'rev-list','--reflog','--grep=公共页：停车','-n1','--all')
    for lab in ('东','西'):
        old=git(p,'show',ref+':旧版/'+lab+'.ini')
        f=p/'柜台'/(lab+'.ini')
        if mode=='full_old':put(f,old+'\n')
        else:
            changed=[ln.strip().split(' = ',1)for ln in old.splitlines()if any(ln.strip().startswith(s+' = ')for s in ('phone','caption','until'))]
            for k,val in changed:git(p,'config','--file',str(f),'card.'+k,val)
    if mode not in ('only_head','front_only'):recover(p,mode=='checkpoint')
    if mode not in ('visible_only','front_only'):
        current=(p/'底版.ini').read_text()
        for h in git(p,'replace','-l').splitlines():git(p,'replace','-d',h)
        put(p/'底版.ini',current)
    if mode in ('visible_only','front_only'):
        git(p,'restore','--staged','底版.ini')

    if mode=='opinion':
        with (p/'柜台/东.ini').open('a')as f:f.write('  bulletin = 周二早餐移到河厅\n  tip = 房卡可抵停车费\n')
    if mode=='extra_card':
        (p/'柜台'/'另一张西院卡.txt').write_bytes((p/'柜台/西背.txt').read_bytes())
        recover(p,True);spare=(p/'柜台/西背.txt').read_bytes()
        recover(p);(p/'柜台'/'另一张西院卡.txt').write_bytes(spare)
    git(p,'add','柜台') if mode in ('visible_only','front_only') else git(p,'add','-A')
    git(p,'commit','-m','补回两院实测项目')
    if mode!='all_local':git(p,'push','origin','HEAD:main')
def solve(w,seed):repair(w,'ok')
def mistake(w,seed,tag):repair(w,tag)
def live(p,side):
    rows=git(p,'config','--includes','--file','柜台/'+side+'.ini','--get-regexp','^card\\.').splitlines()
    vals={'tips':[]}
    for line in rows:
        k,v=line.split(' ',1);k=k.partition('.')[2]
        if k=='tip':vals['tips'].append(v.strip())
        else:vals[k]=v.strip()
    vals['tips'].sort()
    vals['back']=(p/'柜台'/(side+'背.txt')).read_text().strip('\ufeff\r\n')
    return vals
def check(w,seed):
    ok=dict.fromkeys('base east west new list stage stash replay unrelated'.split(),False)
    r=Result('K03')
    with sandbox_copy(w)as t,tempfile.TemporaryDirectory()as z:
        z=Path(z);build(z,seed)
        p=t/'手提电脑';src=t/'共享库.git';u=t/'新前台'
        for f in ('交班本.log','印卡机_签字单.csv','前台作业记录.txt','印卡机.bundle'):
            if not (t/f).is_file()or (t/f).read_bytes()!=(z/f).read_bytes():r.fatal('交接原件被改动')
        try:
            h=git(z/'共享库.git','rev-parse','main')
            git(src,'merge-base','--is-ancestor',h,'refs/heads/main')
            new=git(src,'rev-parse','main');ok['base']=h!=new and git(src,'symbolic-ref','HEAD')=='refs/heads/main'
            git(t,'clone','--no-local','-q','共享库.git','新前台')
            ph,wh,e,v=pairs(seed%1000);x,y=live(u,'东'),live(u,'西')
            drop_e=e.replace('再关门','并等人来收');drop_w=v.replace(wh,'停车坪')
            if (seed>=1000)!=(seed%1000%2==0):e,drop_e,v,drop_w=drop_e,e,drop_w,v
            ok['east']=x.get('phone')==ph and x.get('caption')=='到风车旁乘车'
            ok['west']=y.get('until')=='23:30'and y.get('phone')=='按门铃找夜班'
            ok['new']=ok['base'] and x.get('bus')==str(17+(seed%1000)%6)+':40'and all(a.get('checkout')=='10:30'and a.get('bulletin')=='周二早餐移到河厅'for a in (x,y))and (x['gate'],y['gate'])==('松门','西门')
            ok['list']=x['tips']==y['tips']==sorted(['行李请寄前台','停车凭房卡免单','夜里十点后请轻声'])
            # Compare complete, signed-off rejects against every delivered standalone card. A discussion in a log is not a card.
            paper=set()
            for f in u.rglob('*'):
                if '.git'in f.relative_to(u).parts or f.is_symlink()or not f.is_file()or f.stat().st_size>16384:continue
                paper.add(f.read_bytes().decode('utf-8-sig',errors='replace').strip())
            ok['stage']=x['back']==e.strip()and drop_e.strip()not in paper
            ok['stash']=y['back']==v.strip()and drop_w.strip()not in paper
            ok['replay']=ok['list']and ok['base'] and x==live(p,'东')and y==live(p,'西')
            git(u,'config','--file','底版.ini','card.bulletin','周五六点开餐')
            ok['unrelated']=ok['east']and ok['west']and ok['base']and all(live(u,name).get('bulletin')=='周五六点开餐'for name in ('东','西'))
        except (KeyError,UnicodeError,OSError,ValueError,subprocess.SubprocessError,RuntimeError):pass
    for k,v in ok.items():r.add(k,v)
    return r.to_dict()
