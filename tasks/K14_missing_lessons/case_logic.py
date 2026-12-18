"""Real iCalendar invitations and calendar exports, including recurring exceptions and a second unrelated class."""
from pathlib import Path
import re,hashlib,datetime as dt,base64,email,calendar,collections
from email import policy
from zoneinfo import ZoneInfo
from lib.common import Result
NY='America/New_York';EAST=ZoneInfo(NY);UTC=dt.timezone.utc
def cal(v):return ('BEGIN:VCALENDAR\r\nPRODID:-//Shore Studio//Class 7//ZH\r\nVERSION:2.0\r\nCALSCALE:GREGORIAN\r\n'+v+'END:VCALENDAR\r\n').encode()
def zone(stale=False):
    start='20060402'if stale else'20070311';finish='20061029'if stale else '20071104'
    return ('BEGIN:VTIMEZONE\nTZID:America/New_York\nBEGIN:DAYLIGHT\nDTSTART:'+start+'T020000\nTZOFFSETFROM:-0500\nTZOFFSETTO:-0400\nRRULE:FREQ=YEARLY;BYMONTH='+('4;BYDAY=1SU' if stale else '3;BYDAY=2SU')+'\nEND:DAYLIGHT\nBEGIN:STANDARD\nDTSTART:'+finish+'T020000\nTZOFFSETFROM:-0400\nTZOFFSETTO:-0500\nRRULE:FREQ=YEARLY;BYMONTH='+('10;BYDAY=-1SU'if stale else'11;BYDAY=1SU')+'\nEND:STANDARD\nEND:VTIMEZONE\n').replace('\n','\r\n')
def fmt(x):return x.strftime('%Y%m%dT%H%M%S')
def plan(s):
    later=(s>=1000)!=(s%1000%2==0);s%=1000
    uid='english-'+str(307+s)+'@school.invalid';h=8+s%3
    t0=dt.datetime(2026,10,18,h,0,0,tzinfo=EAST)
    at=lambda i:t0+dt.timedelta(days=7*i)
    return uid,t0,{1:(at(1)+dt.timedelta(days=1,hours=9),4),2:(at(2)+dt.timedelta(days=-1,hours=2 if later else 1),5),3:(at(3)+dt.timedelta(minutes=30),9),4:(None,6),5:(at(6)-dt.timedelta(hours=1),10)}
def alarm(minutes):
    return ('BEGIN:VALARM\nACTION:DISPLAY\nDESCRIPTION:上课\nTRIGGER:-PT%dM\nEND:VALARM\n'%minutes).replace('\n','\r\n')
def event(uid,start,seq,ri=None,repeat=False,off=False,withalarm=25,studio='柏木教室',fixed=False):
    def line(k,t):
        return k+(':'+fmt(t.astimezone(UTC))+'Z'if fixed else';TZID='+NY+':'+fmt(t.astimezone(EAST)))
    e=['BEGIN:VEVENT','UID:'+uid,'DTSTAMP:202609%02dT112800Z'%(seq+1),'SEQUENCE:'+str(seq),'ORGANIZER:mailto:office@school.invalid','SUMMARY:口语小班','LOCATION:'+studio]
    if ri:e.append(line('RECURRENCE-ID',ri))
    if repeat:e.append('RRULE:FREQ=WEEKLY;BYDAY=SU')
    start=start or ri
    e.extend([line('DTSTART',start),line('DTEND',start+dt.timedelta(minutes=45)),'STATUS:'+('CANCELLED'if off else 'CONFIRMED')])
    return '\r\n'.join(e)+'\r\n'+(alarm(withalarm)if withalarm and not off else'')+'END:VEVENT\r\n'
def series(seed):
    uid,first,moves=plan(seed)
    other=event('copy-'+uid,first+dt.timedelta(days=2,hours=3),1,withalarm=10,studio='松木教室')
    bad=[event(uid,first,3,repeat=True,fixed=True)]
    letters=[(3,None,first,'常规安排',False)]
    for j,(target,ver)in moves.items():
        ri=first+dt.timedelta(days=7*j)
        if j==3:letters.append((7,ri,None,'暂时停课',True))
        if j==5:letters.append((8,ri,ri+dt.timedelta(hours=2),'建议先顺延',False))
        letters.append((ver,ri,target,['','周一晚补课','本周提前','恢复上课','本周停课','下周两节'][j],not target))
        if j in (1,2,5):bad.append(event('imp%d-'%j+uid,target,ver))
        if j==3:bad.append(event(uid,ri,7,ri=ri,off=True))
    letters+=[letters[-2],letters[3]]
    return bad,other,letters
def build(w,seed):
    bad,other,letters=series(seed%1000);uid,first,moves=plan(seed)
    # The local calendar displays only some imported exceptions. The two different proposals share a recurrence ID.
    anchor=first+dt.timedelta(days=14)
    bad=[x for x in bad if 'UID:imp2-'not in x]
    letters[2]=(5,anchor,anchor+dt.timedelta(days=-1,hours=1),'周末调课',False)
    letters.append((5,anchor,anchor+dt.timedelta(days=-1,hours=2),'周末调课',False))
    (w/'电脑导出.ics').write_bytes(cal(zone(True)+''.join(bad)+other))
    box=w/'收件';box.mkdir()
    for i,(ver,ri,target,title,off)in enumerate(letters):
        action='CANCEL'if off else'REQUEST'
        if ver==5 and target!=moves[2][0]:action='COUNTER'
        source=cal('METHOD:'+action+'\r\n'+zone()+event(uid,target,ver,ri,ri is None,off,0))
        source=source.replace(b'SUMMARY:',b'ATTENDEE:mailto:room@local.invalid\r\nSUMMARY:')
        if action=='COUNTER':source=source.replace(b'112800Z',b'125600Z')
        data=base64.encodebytes(source).replace(b'\n',b'\r\n')
        subject=(('转发：' if 8<=i<=9 else '')+title).encode()
        body=b'From: office@school.invalid\r\nTo: room@local.invalid\r\nDate: '+dt.date(2026,10,7+i).strftime('%a, %d %b %Y 12:00:00 +0800').encode()+b'\r\nSubject: =?UTF-8?B?'+base64.b64encode(subject)+b'?=\r\nMIME-Version: 1.0\r\nContent-Type: text/calendar; charset=utf-8; method='+action.encode()+b'\r\nContent-Transfer-Encoding: base64\r\n\r\n'+data
        if ver==5:
            body=re.sub(b'Date: [^\r\n]+',b'Date: Fri, 09 Oct 2026 14:32:00 +0800' if action=='COUNTER'else b'Date: Fri, 09 Oct 2026 12:00:00 +0800',body)
        if action=='COUNTER':
            body=body.replace(b'From: office@school.invalid\r\nTo: room@local.invalid',b'From: room@local.invalid\r\nTo: office@school.invalid')
        (box/('%02d.eml'%(i+1))).write_bytes(body)
    (w/'门口屏.log').write_text('离线日历 / 时区数据源 EMBEDDED / 双端同步关闭\\n2026-10-26 柏木教室 首次试导，手机校对差一小时。\\n2026-10-27 个人提醒：柏木提前25分，松木提前10分。\\n2026-12-06 补发明年三月课表，沿用本学期邀请。'.replace('\\n','\n'))
def folded(data):
    raw=data.decode('utf-8-sig').replace('\r','')
    return re.sub(r'\n[ \t]','',raw)
def sections(v,typ='VEVENT'):return re.findall('BEGIN:'+typ+'\n(.*?)\nEND:'+typ,v,re.S|re.I)
def properties(block,key):
    return [(p,w)for p,_,w in (l.partition(':')for l in block.splitlines())if p.split(';')[0].upper()==key]
def one(block,key,default=''):
    values=properties(block,key)
    if len(values)>1:raise ValueError()
    return values[0][1]if values else default
def stamp(p,v):
    flag=re.search(r'(?:^|;)TZID="?([^";]+)',p,re.I)
    zone=UTC if v.endswith('Z')else ZoneInfo(flag[1]if flag else 'Asia/Shanghai')
    return dt.datetime.strptime(v.rstrip('Z'),'%Y%m%dT%H%M%S').replace(tzinfo=zone)
def when(block,k='DTSTART'):
    item=properties(block,k)
    return stamp(*item[0])if item else None
def span(s):
    x=re.fullmatch(r'(-?)P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?',s)
    if not x:raise ValueError()
    a,b,c,d=(int(u or 0) for u in x.groups()[1:])
    return (-1 if x[1]else 1)*dt.timedelta(days=a,hours=b,minutes=c,seconds=d)
def length(rec):
    e=when(rec,'DTEND');return e-when(rec) if e else span(one(rec,'DURATION'))
def trigger(rec):
    alarms=sections(rec+'\n','VALARM')
    return [span(one(item,'TRIGGER'))for item in alarms if one(item,'ACTION')=='DISPLAY']
def rule(t):return dict(x.split('=',1)for x in t.upper().strip().split(';')if '='in x)
def proposed(w,mode):
    messages=[]
    for f in sorted((w/'收件').glob('*.eml')):
        mail=email.message_from_bytes(f.read_bytes(),policy=policy.default)
        text=folded(mail.get_payload(decode=True));episode=sections(text)[0]
        if 'METHOD:COUNTER'in text:
            if mode!='proposal':continue
        elif mode=='proposal'and one(episode,'SEQUENCE')=='5':continue
        messages.append(episode)
    doc=folded((w/'电脑导出.ics').read_bytes());source=sections(doc)
    mainid=one(messages[0],'UID');items={}
    for m in messages:
        k=when(m,'RECURRENCE-ID')
        if k not in items or mode=='latest'or int(one(m,'SEQUENCE'))>=int(one(items[k],'SEQUENCE')):items[k]=m
    if mode=='master':items={None:items[None]}
    if mode=='clock':items[None]=source[0]
    z=sections(text if mode!='oldzone'else doc,'VTIMEZONE')[0]
    output='BEGIN:VTIMEZONE\r\n'+z.replace('\n','\r\n')+'\r\nEND:VTIMEZONE\r\n'
    for k,part in items.items():
        if mode=='remove'and k and one(part,'STATUS')=='CANCELLED':continue
        if k and mode=='flatten':
            part=re.sub(r'RECURRENCE-ID[^\n]*\n','',part).replace('UID:'+mainid,'UID:'+fmt(k)+mainid)
        out='BEGIN:VEVENT\r\n'+part.replace('\n','\r\n')+'\r\n'
        if mode!='reminder'and one(part,'STATUS')!='CANCELLED':out+=alarm(25)
        output+=out+'END:VEVENT\r\n'
    output+='BEGIN:VEVENT\r\n'+source[-1].replace('\n','\r\n')+'\r\nEND:VEVENT\r\n'
    if mode=='duplicate':output+='BEGIN:VEVENT\r\n'+source[1].replace('\n','\r\n')+'\r\nEND:VEVENT\r\n'
    if mode=='october':output=output.replace('FREQ=WEEKLY;BYDAY=SU','FREQ=WEEKLY;BYDAY=SU;BYMONTH=10')
    (w/'修好.ics').write_bytes(cal(output))
def solve(w,seed):proposed(w,'ok')
def mistake(w,seed,tag):proposed(w,tag)
def embedded(doc):
    zones={one(b,'TZID'):b for b in sections(doc,'VTIMEZONE')}
    z=zones.get(NY,'')
    for part,month,day,hour in [('DAYLIGHT',3,'2SU','-0400'),('STANDARD',11,'1SU','-0500')]:
        candidates=sections(z+'\n',part)
        if not candidates:return False
        a=max(candidates,key=lambda t:one(t,'DTSTART','0000'))
        rr=rule(one(a,'RRULE'))
        if rr.get('FREQ')!='YEARLY'or int(rr.get('BYMONTH','0'))!=month or one(a,'TZOFFSETTO')!=hour:return False
        if rr.get('BYDAY')!=day:
            if rr.get('BYDAY')!='SU'or rr.get('BYSETPOS')!=day[0]:return False
    return True
def full_year(rr,anchor):
    """All the documented indefinite weekly forms must still produce each Sunday without other dates."""
    f=rr.get('FREQ')
    unit=int(rr.get('INTERVAL','1'))
    days=set(rr.get('BYDAY','').split(','))-{''}
    if not days and f=='WEEKLY':days={'SU'}
    if f=='DAILY'and unit==7:
        if days and 'SU'not in days:return False
        days={'SU'}
    elif unit!=1 or f not in ('WEEKLY','DAILY','MONTHLY','YEARLY'):return False
    if days!={'SU'}:
        if not(f=='MONTHLY'and days=={str(i)+'SU'for i in range(1,6)}):return False
    if set(rr)-set('FREQ INTERVAL WKST BYDAY BYMONTH BYMONTHDAY BYHOUR BYMINUTE BYSECOND BYSETPOS'.split()):return False
    if 'BYMONTH'in rr and set(map(int,rr['BYMONTH'].split(',')))!=set(range(1,13)):return False
    if 'BYMONTHDAY'in rr and set(map(int,rr['BYMONTHDAY'].split(',')))!=set(range(1,32)):return False
    if 'BYSETPOS'in rr and (f not in ('WEEKLY','DAILY')or not set(rr['BYSETPOS'].split(',')).intersection(('1','-1'))):return False
    return all(k not in rr or int(rr[k])==v for k,v in [('BYHOUR',anchor.hour),('BYMINUTE',anchor.minute),('BYSECOND',anchor.second)])
def check(w,seed):
    labels='main moved autumn back cancel both panel future alarm'.split()
    ok=dict.fromkeys(labels,False);r=Result('K14')
    try:
        uid,first,moves=plan(seed);p=w/'修好.ics'
        if not p.is_file()or p.is_symlink()or p.stat().st_size>400000:raise ValueError()
        doc=folded(p.read_bytes())
        if not doc.strip().upper().startswith('BEGIN:VCALENDAR')or not doc.strip().upper().endswith('END:VCALENDAR'):raise ValueError()
        evs=sections(doc);ours=[o for o in evs if one(o,'UID')==uid]
        defaults=[o for o in ours if not properties(o,'RECURRENCE-ID')];assertion=len(defaults)==1
        if not assertion:raise ValueError()
        master=defaults[0];rr=rule(one(master,'RRULE'));t0=when(master)
        orig=lambda i:first+dt.timedelta(days=7*i)
        def belongs(o):return one(o,'STATUS','CONFIRMED')!='CANCELLED' and length(o)==dt.timedelta(minutes=45)and one(o,'LOCATION')=='柏木教室'
        weekly=bool(t0 is not None and full_year(rr,t0))
        ok['main']=t0==first and all(t0+dt.timedelta(days=7*i)==orig(i)for i in (0,7,22))and weekly and belongs(master)
        exc=collections.defaultdict(list)
        for e in ours:
            if e!=master:exc[when(e,'RECURRENCE-ID')].append(e)
        exclude={stamp(p,z)for p,vals in properties(master,'EXDATE')for z in vals.split(',')}
        others=[e for e in evs if one(e,'UID')not in (uid,'copy-'+uid)]
        def observed(i):
            if orig(i)in exclude:return []
            if orig(i)in exc:return [when(x)for x in exc[orig(i)]if belongs(x)]
            return [t0+dt.timedelta(days=i*7)]if weekly else []
        def loose(t):return any(when(e)==t and one(e,'STATUS')!='CANCELLED'for e in others)
        for i,label in [(1,'moved'),(2,'autumn'),(3,'back'),(4,'cancel'),(5,'both')]:
            expected,seq=moves[i];a=observed(i);e=exc.get(orig(i),[])
            if expected is None:
                ok[label]=not a and (orig(i)in exclude or len(e)==1 and one(e[0],'STATUS')=='CANCELLED')and not loose(orig(i))
            else:
                ok[label]=a==[expected]and len(e)==1 and not loose(expected)and not loose(orig(i))
                if i==3:ok[label]=ok[label]and int(one(e[0],'SEQUENCE','0'))>=seq
                if i==5:ok[label]&=observed(6)==[orig(6)]and not loose(orig(6))
        ok['panel']=embedded(doc)and ok['main']
        ok['future']=weekly and ok['main']and all(one(o,'ORGANIZER').lower()=='mailto:office@school.invalid'for o in ours)and set(exc).issubset({orig(i)for i in moves})and not others and exclude.issubset({orig(4)})and not properties(master,'RDATE')and all(len(exc[orig(i)])==1 and int(one(exc[orig(i)][0],'SEQUENCE','0'))==moves[i][1]for i in (1,2,3,5))
        alt=[o for o in evs if one(o,'UID')=='copy-'+uid]
        ok['alarm']=len(alt)==1 and when(alt[0])==first+dt.timedelta(days=2,hours=3)and one(alt[0],'LOCATION')=='松木教室'and trigger(alt[0])==[dt.timedelta(minutes=-10)]and all(trigger(o)==[dt.timedelta(minutes=-25)]for o in ours if one(o,'STATUS')!='CANCELLED')
    except (OSError,UnicodeError,ValueError,KeyError,IndexError,TypeError,OverflowError,AttributeError):pass
    for k,t in ok.items():r.add(k,t)
    return r.to_dict()
