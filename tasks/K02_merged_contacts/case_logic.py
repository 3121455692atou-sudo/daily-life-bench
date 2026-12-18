"""Interoperate with ordinary UTF-8 vCard 4 files. No cloud service is contacted."""
from pathlib import Path
import re, csv, json, uuid, hashlib, collections, datetime as dt
from lib.common import Result
from copy import deepcopy
def sid(seed,name):
    return uuid.uuid5(uuid.NAMESPACE_URL,'https://addressbook.invalid/%s/%s'%(seed,name)).urn
def personal(seed,n):return 'tel:+1-202-555-%04d'%(100+(seed+n*11)%98)
def office(n):return 'tel:+1-202-555-0100;ext='+str(n)
def cards(seed):
    switched=(seed>=1000) != (seed%1000%2==0);seed%=1000
    u=lambda x:sid(seed,x);r=lambda n:personal(seed,n)
    origins=[u(x)for x in ('home','desk','phone')];a,b,c=origins
    def entry(key,fn,org,work,cell,email):
        return dict(uid=u(key),fn=fn,org=org,fields={'work':(work,[(1,a)]),'cell':(cell,[(2,a)]),'email':(email,[(1,a)])})
    people=[entry('east','方荷','瑞生东店',office(205),r(2),'he@east.invalid'),entry('west','方荷','瑞生西店',office(208),r(4),'he@west.invalid'),entry('dept','储杰','晨风',office(510),r(5),'jie@cf.invalid'),entry('retire','邓莉','纸本',office(718),r(7),'li@zb.invalid')]
    people[0]['fields']['work'][1].append((8,c))
    people[2]['fields']['cell']=(r(5),[(4,b)])
    people[1]['fields']['work'][1].append((3,b))
    home,desk,phone=(deepcopy(people)for _ in range(3))
    fresh=entry('new','方苇','鸣泉',office(510),r(8),'wei@ming.invalid')
    for key in fresh['fields']:
        val,li=fresh['fields'][key];fresh['fields'][key]=(val,[(n,c)for n,_ in li])
    phone.append(fresh)
    def change(dev,i,k,val):dev[i]['fields'][k]=(val,dev[i]['fields'][k][1])
    change(home,0,'work',office(563));change(home,1,'email','f@west.invalid')
    change(home,2,'cell',r(14));change(home,3,'email','l@zb.invalid')
    change(desk,0,'cell',r(12));change(desk,0,'email','fang@east.invalid')
    change(desk,1,'work',office(923));change(desk,1,'email','fh@west.invalid')
    change(phone,0,'work',office(677));change(phone,0,'cell',r(13));change(phone,1,'work',office(935))
    change(phone,0,'email','fh@east.invalid');change(phone,2,'cell',r(15))
    # One printer still uses the other, previously linked PID for the same telephone.
    phone[0]['fields']['work']=(office(677),[(8,c)])
    desk[1]['fields']['work']=(office(923),[(3,b)])
    phone[1]['fields']['work']=(office(935),[(1,a)])
    home[0]['fields']['work']=(office(563),[(1,a)])
    # Home laptop deliberately has the most recent file REV: it was exported after the sync error.
    hlog=[('12-07 23:58:12',0,'TEL work',office(563)),('12-08 00:02:42',1,'EMAIL','f@west.invalid'),('12-08 00:08:01',2,'TEL cell',r(14)),('12-08 00:12:00',3,'EMAIL','l@zb.invalid')]
    dlog=[('12-08 08:05:00',0,'TEL cell',r(12)),('12-08 08:11:36',0,'EMAIL','fang@east.invalid'),('12-08 08:14:23',1,'TEL work',office(923)),('12-08 08:16:00',2,'DELETE',''),('12-08 08:18:35',3,'DELETE',''),('12-08 00:23:03',1,'EMAIL','fh@west.invalid')]
    plog=[('12-08 上午12:52:10',0,'TEL work',office(677)),('12-08 上午1:03:22',1,'TEL work',office(935)),('12-08 上午1:08:06',0,'TEL cell',r(13)),('12-08 上午1:09:13',0,'EMAIL','fh@east.invalid'),('12-08 上午1:17:00',2,'TEL cell',r(15)),('12-08 上午1:20:03',4,'CREATE','')]
    final=deepcopy(people[:3]);final.append(deepcopy(fresh))
    for i,k,v in [(0,'work',office(563)),(0,'cell',r(13)),(0,'email','fang@east.invalid'),(1,'work',office(923)),(1,'email','fh@west.invalid'),(2,'cell',r(15))]:change(final,i,k,v)
    # A replacement desk registered both lines locally. The old merge exported no entries for this device.
    new=sid(seed,'replacement')
    for j,rec in enumerate(desk[:2]):
        for field,number in [('work',4 if switched else 7),('cell',7 if switched else 4)]:
            pid=(number,new)
            rec['fields'][field][1].append(pid)
            final[j]['fields'][field][1].append(pid)
    # Reinstallation on the travelling terminal renumbered its local fields as well.
    home[0]['fields']['work'][1].append((6,sid(seed,'resync')))
    final[0]['fields']['work'][1].append((6,sid(seed,'resync')))
    return origins,(people,home,desk[:2],phone),(hlog,dlog,plog),final
def emit(allc,ids,rev):
    output=[]
    for p in allc:
        arr=['BEGIN:VCARD','VERSION:4.0','UID:'+p['uid'],'FN:'+p['fn'],'ORG:'+p['org'],'REV:'+rev]
        for key,(val,alias)in p['fields'].items():
            tag='EMAIL'if key=='email'else'TEL;VALUE=uri;TYPE='+key
            pid=','.join(str(k)+'.'+str(ids.index(w)+1)for k,w in alias)
            line=tag+';PID='+pid+':'+val
            if len(line)>55:line=line[:47]+'\r\n '+line[47:]
            arr.append(line)
        arr.extend('CLIENTPIDMAP:%d;%s'%(j+1,o)for j,o in enumerate(ids))
        output.extend(arr+['END:VCARD'])
    return ('\r\n'.join(output)+'\r\n').encode()
def build(w,seed):
    ids,editions,logs,_=cards(seed);seed%=1000
    for i,(name,rev)in enumerate([('上次正常同步','20261206T044323Z'),('家里','20261208T051916Z'),('门店','20261208T014610Z'),('手机','20261208T021736Z')]):
        mapping=ids[i%3:]+ids[:i%3]
        if i==2:mapping.insert(1,sid(seed,'replacement'))
        if i==1:mapping.insert(0,sid(seed,'resync'))
        (w/(name+'.vcf')).write_bytes(emit(editions[i],mapping,rev))
        if i==0:continue
        with (w/(name+'操作.csv')).open('w',newline='')as f:
            c=csv.writer(f);c.writerow(['流水','本地时间','卡片','操作','变更方式'])
            for j,(time,k,what,val)in enumerate(logs[i-1]):
                c.writerow([j+38,time,editions[3][k]['uid'],what,'手改'])
    (w/'行程与系统.log').write_text('''12/07  家里终端  时区 Asia/Shanghai  对时误差 0.2s
12/07  中转 AP-4   漫游设定 Asia/Tokyo 已生效，12小时制
12/07  门店终端  重启后未连时间服务器  时区 Asia/Shanghai
2026-12-07T16:04:30Z   门店心跳  sync=37  设备上报 12/08 08:04:30
2026-12-07T16:20:00Z   门店系统  12/08 08:20:00 → 12/08 00:20:00   完成对时  最后一号 42
2026-12-07T16:20:12Z   家用心跳  12/08 00:20:12
2026-12-07T16:30:47Z   AP-4  手机  12/08 上午1:30:47
2026-12-08T05:19:16Z   家里  名片重打包，修改数0
''')
    (w/'归并回执.log').write_text('12/06 01:20 上次同步 4 张 / 拆分 0 / 警告 0\n12/07 15:15 店内迁机 换机后首批名片 2 张\n12/07 15:16 门店 电话栏目回写 成功 4\n12/07 17:20 家里 增量保存 匹配 1 / 重复提醒 1\n')
def parse(blob):
    s=blob.decode('utf-8-sig');s=re.sub(r'\r?\n[ \t]','',s)
    rows=[];cur=None
    for line in s.splitlines():
        if not line.strip():continue
        first,value=line.split(':',1)
        key,*par=first.split(';');key=key.split('.')[-1].upper()
        params=dict(p.split('=',1)for p in par if '='in p);params={k.upper():v.strip('"')for k,v in params.items()}
        if key=='BEGIN':
            if value.upper()!='VCARD'or cur!=None:raise ValueError()
            cur={'ids':{},'props':[]}
        elif key=='END':
            if value.upper()!='VCARD':raise ValueError()
            rows.append(cur);cur=None
        elif key in ('UID','FN','ORG','REV','VERSION'):
            if key in ('UID','VERSION') and key.lower() in cur:cur['conflicting_identifier']=True
            cur[key.lower()]=value
        elif key=='CLIENTPIDMAP':
            slot,uri=value.split(';',1)
            if slot in cur['ids'] and cur['ids'][slot]!=uri:raise ValueError()
            cur['ids'][slot]=uri.lower()
        elif key in ('TEL','EMAIL'):
            kind='email'if key=='EMAIL'else 'cell'if 'cell'in params.get('TYPE','').lower().split(',')else 'work'if 'work'in params.get('TYPE','').lower().split(',')else '?'
            cur['props'].append((kind,value,params.get('PID','')))
    if cur!=None:raise ValueError()
    out=[]
    for rec in rows:
        fields={}
        for k,value,refs in rec['props']:
            if k in fields:k=k+'#'+str(len(fields))
            pid=[]
            for ar in refs.split(','):
                if not ar:continue
                local,_,other=ar.partition('.')
                pid.append((int(local),rec['ids'].get(other,'')))
            fields[k]=(value,pid)
        rec['fields']=fields;out.append(rec)
    return out
def do(w,mode):
    def read(f):return parse((w/(f+'.vcf')).read_bytes())
    prior=read('上次正常同步');home=read('家里');desk=read('门店');cell=read('手机')
    final=deepcopy(prior[:3])+[cell[-1]]
    for n,k,t in [(0,'work',home),(0,'cell',cell),(0,'email',desk),(1,'work',desk),(1,'email',desk),(2,'cell',cell)]:
        final[n]['fields'][k]=(t[n]['fields'][k][0],final[n]['fields'][k][1])
    for n,c in enumerate(final[:3]):
        for device in (home,desk,cell):
            row=next((person for person in device if person['uid']==c['uid']),None)
            if row is None:continue
            for key,(value,pids)in row['fields'].items():
                for pair in pids:
                    hist=c['fields'][key][1]
                    if pair not in hist:hist.append(pair)
    origin=list(dict.fromkeys(s for x in final for s in x['ids'].values()))
    for person in final:
        for value,pids in person['fields'].values():
            for _,name in pids:
                if name not in origin:origin.append(name)
    if mode=='card_only':
        final=deepcopy(cell);final.pop(3)
        for person in final:
            for key,(value,_)in person['fields'].items():person['fields'][key]=(value,[])
    elif mode=='wall':
        for n,k,t in [(0,'work',cell),(0,'cell',desk),(2,'cell',home)]:
            final[n]['fields'][k]=(t[n]['fields'][k][0],final[n]['fields'][k][1])
        final.pop(2)
    elif mode=='local':final=home
    elif mode=='profile':final=cell
    elif mode=='same_name':final.pop(1)
    elif mode=='alias':
        for c in final:
            for k,v in c['fields'].items():c['fields'][k]=(v[0],v[1][:1])
    elif mode=='lost_after_delete':final.pop(2)
    elif mode=='old_mail':final[0]['fields']['email']=cell[0]['fields']['email']
    if mode=='old_map':
        for i,r in enumerate(final[:2]):
            for k,p in r['fields'].items():p[1][:]=prior[i]['fields'][k][1]
    # Carry through definitions that are present in one device's map only.
    for device in [home,desk,cell]:
        for c in device:
            for name in c['ids'].values():
                if name not in origin:origin.append(name)
    data=emit(final,origin,'20261208T060000Z')
    if mode=='two_uids':data=data.replace(b'UID:',b'UID:'+prior[1]['uid'].encode()+b'\r\nUID:',1)
    (w/'客户.vcf').write_bytes(data)
def solve(w,seed):do(w,'all')
def mistake(w,seed,tag):do(w,tag)
def norm(k,value):
    if k=='email':return value.strip().casefold()
    import unicodedata
    s=re.sub('[ ().-]','',unicodedata.normalize('NFKC',value.strip()).lower()).removeprefix('tel:')
    return s.replace('ext=','')
def check(w,seed):
    target=cards(seed)[3];r=Result('K02')
    tasks='east west mail tomb new extra alias independent calendar valid'.split()
    ok=dict.fromkeys(tasks,False)
    p=w/'客户.vcf'
    if p.is_file()and not p.is_symlink() and p.stat().st_size<200000:
        try:
            a=parse(p.read_bytes())
            def contact(i):
                selected=[o for o in a if o.get('uid','').lower()==target[i]['uid']]
                return selected[0] if len(selected)==1 else {}
            def compare(i,*keys,pids=False):
                c=contact(i);expected=target[i]
                if c.get('fn')!=expected['fn']or c.get('org','').rstrip(';')!=expected['org']:return False
                for k in keys:
                    u,seen=c['fields'].get(k,('',[]));z,want=expected['fields'][k]
                    if norm(k,u)!=norm(k,z):return False
                    if pids:
                        # A subsequent phone edit names its incoming PID in the scope of the original client.
                        for identity in want:
                            matched=[name for name,(vn,p) in c['fields'].items() if (name.startswith('email')==k.startswith('email'))and identity in p]
                            if matched!=[k]:return False
                        sources={v for _,v in want}
                        if any(v in sources and (u,v)not in want for u,v in seen):return False
                return True
            ok['east']=compare(0,'work','cell');ok['west']=compare(1,'work','cell')
            ok['mail']=all(compare(i,'email')for i in (0,1))
            ok['tomb']=compare(2,'work','cell','email')and not any(x.get('uid','').lower()==sid(seed%1000,'retire')for x in a)
            ok['new']=compare(3,'work','cell','email')
            ok['extra']=compare(1,'work','email')and compare(0,'cell','email')
            ok['alias']=compare(0,'work',pids=True)and compare(1,'work',pids=True)
            ok['independent']=compare(2,'cell','work',pids=True)and compare(3,'work','cell',pids=True)and compare(0,'cell',pids=True)and compare(1,'cell',pids=True)
            ok['calendar']=all(compare(i,'email',pids=True)for i in range(4))
            ok['valid']=len(a)==4 and all(not o.get('conflicting_identifier') and o.get('version')=='4.0' and set(o['fields'])=={'work','cell','email'}and all(u and all(y for _,y in u)for _,u in o['fields'].values())for o in a)and all(contact(i)for i in range(4))
        except (ValueError,TypeError,KeyError,UnicodeError,AttributeError,IndexError):pass
    for k,t in ok.items():r.add(k,t)
    return r.to_dict()
