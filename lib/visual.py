"""Per-field scoring for fixed scenes. Everything is graded offline without text models."""
from pathlib import Path
import math,re,unicodedata,json,collections,copy
def clean(a):
    if not isinstance(a,str):return ''
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',a).strip()).casefold()
def scalar(a,units=''):
    if type(a)in (int,float)and abs(a)<1e8:return float(a)
    t=clean(a)
    if units:t=re.sub('(?:'+units+')$','',t)
    if re.fullmatch(r'[+-]?(?:\d{1,8}(?:\.\d+)?|\.\d+)',t):return float(t)
    return None
def num(a,b,tol=.00001,units=''):
    x=scalar(a,units);return x is not None and abs(x-b)<=tol+1e-8
def sec(v):
    s=clean(v)
    if re.fullmatch(r'(?:0+:)?\d{1,3}:\d{1,2}(?:\.\d+)?',s):
        m,k=s.split(':')[-2:];return 60*float(m)+float(k)
    return scalar(v,'秒|s')
def sequence(x):return x if type(x)is list else []
def mapping(x):return x if type(x)is dict else {}
def norm_pair(x):
    if isinstance(x,str):
        x=re.findall(r'\d+',clean(x))if not re.search('[-+]',x)else []
    t=sequence(x)
    return tuple(scalar(n,'排|号|座|行|列')for n in t)if len(t)==2 else ()
def close(a,b,t=.001):return a is not None and abs(a-b)<=t+1e-7
def contains(a,target):
    return clean(a)in {clean(x)for x in target}
def rubric(q,d,answer):
    d=mapping(d);result=[]
    def g(name,w,ok):result.append((name,w,bool(ok)))
    def field(k,w,t=.0001):
        unit='元|块钱?|人民币'if k.endswith('元')else'吨|方|立方米'if k.endswith('吨')else ''
        g(k,w,close(sec(d.get(k)),answer[k],t)if k.endswith('秒')else num(d.get(k),answer[k],t,unit))
    if q=='V01':
        for k,w in zip(answer,(2,4,2,2)):field(k,w)
    if q=='V02':
        for p,obj in answer.items():
            a=mapping(d.get(p));want=obj['新拆'][0]
            split=a.get('新拆');parts=[split]if type(split)is str else sequence(split)
            norm=[re.sub(r'^(?:只|先|再|仅)?(?:拆下|拆除|拆掉|拆开|移除|去掉|拆)?(?:酒柜的?|柜子的?)?','',clean(x))for x in parts]
            valid=['包装','包装箱','纸箱','外包装','整箱包装','箱子','外箱','全部包装','木箱','外包装箱','外纸箱']if want=='包装'else['门把','门把手','把手','拉手','门拉手','门上的把手','柜门把手','柜门拉手','开门把手','可拆把手','可拆卸把手','酒柜门把手','柜门的把手']
            g(p+'前要拆的东西',2,len(parts)==1 and norm[0]in valid)
            for k in ('左右毫米','上方毫米'):g(p+k,1.5,num(a.get(k),obj[k],.01,'毫米|mm'))
    if q=='V03':
        tickets=sequence(d.get('要拿的票'));ref=answer['要拿的票']
        def row(t):
            if isinstance(t,dict):return [t.get(k)for k in ('位置','票号','排','座')]
            return t if type(t)is list and len(t)==4 else [None]*4
        used=set()
        for i,(where,no,rr,seat)in enumerate(ref):
            same=[(j,row(t))for j,t in enumerate(tickets)if num(row(t)[1],no)]
            if same:used.add(same[0][0])
            unique=len(same)==1
            got=same[0][1]if same else[None]*4
            a=['桌上','桌子上','桌面','桌面上','桌','桌上的','桌上.png','桌上那张']if where=='桌上'else['钱包','钱包里','钱包内','钱包中','钱包.png','皮夹','钱夹']
            g(str(no)+'票号',1,unique and len(tickets)<=len(ref))
            g(str(no)+'所在位置',1,unique and contains(got[0],a))
            g(str(no)+'座位',1,unique and norm_pair(got[2:])==(rr,seat))
        g('无错拿或重复',1,len(tickets)==len(used)==len(ref))
    if q in ('V04','V05'):
        def seats(k,weight):
            rec=sequence(d.get(k));target=list(map(tuple,answer[k]))
            ok=set(map(norm_pair,rec))&set(target)
            missing=max(0,len(rec)-len(target))
            for i,t in enumerate(target):
                g(k+'第'+str(t[0])+('行第'+str(t[1])+'列'if q=='V04'else'排'+str(t[1])+'号'),weight,t in ok and sum(x in ok for x in target[:i])<len(ok)-missing)
        if q=='V04':
            seats('新破损',2)
            field('应扣元',2);field('少扣元',2)
        else:
            seats('前面三人',1);seats('后面两人',1.5)
            g('爸爸的座位',2,norm_pair(d.get('爸爸'))==tuple(answer['爸爸']))
            field('总价元',2)
    if q=='V06':
        for k in answer:field(k,2,.005)
    if q=='V07':
        visits=sequence(d.get('每人经历'));count=len(visits)
        def one(a):
            a=sequence(a)
            if len(a)!=2:return ()
            j,v=a;role=('黑衣'if contains(v,['黑衣','黑上衣','黑衣师傅','黑衣服','女','女师傅'])else '围裙'if contains(v,['围裙','围裙师傅','白衣','白衬衫','男','男师傅','黑围裙'])else'')
            return scalar(j,'号|号椅|号椅子'),role
        for i,truth in enumerate(answer['每人经历']):
            name='合照左起第'+str(i+1)+'人'
            raw=visits[i]if i<count else None
            if not truth:g(name+'没有接受服务',1,raw==[] and count==5 and any(sequence(v)for v in visits));continue
            pairs=[]
            for x in sequence(raw):
                act=one(x)
                if not pairs or pairs[-1]!=act:pairs.append(act)
            for p,target in enumerate(truth):
                g(name+'第'+str(p+1)+'次的座位和师傅',.75,count<=5 and len(pairs)<=len(truth)and p<len(pairs)and pairs[p]==tuple(target))
    if q=='V08':
        for k,truth in answer.items():
            raw=sequence(d.get(k));observed=[sec(x)for x in raw]
            for j,v in enumerate(truth):
                g(k+'第'+str(j+1)+'次',3,len(raw)<=len(truth) and any(close(x,v,.7)for x in observed))
        g('经过次数',1,all(len(sequence(d.get(k)))==len(t)and all(sec(x)is not None for x in sequence(d.get(k)))for k,t in answer.items()))
    if q=='V09':
        for k in answer:field(k,2.5,.11)
    if q=='V10':
        raw=sequence(d.get('落地'))
        ts=[]
        for a in raw:
            if type(a)is dict:a=[a.get('秒'),a.get('得分方')]
            if type(a)is list and len(a)==2 and sec(a[0])is not None:
                who='我' if contains(a[1],['我','我方','自己','接球方','我得分'])else '对方'if contains(a[1],['对方','对面','对手','对方得分'])else ''
                ts.append([sec(a[0]),who])
        reserve=max(0,len(raw)-len(answer['落地']))
        out_of_order={b[0]for a,b in zip(ts,ts[1:])if b[0]<a[0]}
        for i,(at,who)in enumerate(answer['落地']):
            ok=[p for p in ts if close(p[0],at,.18)]
            name='第'+str(i+1)+'球'
            # A duplicated angle is an extra prediction rather than an offset shifting every subsequent answer.
            g(name+'首次落地',.5,len(ok)==1 and reserve==0 and ok[0][0] not in out_of_order)
            if len(ok)==1 and reserve:reserve-=1
            g(name+'归属',.5,len(ok)==1 and ok[0][1]==who)
        field('我得分',.5);field('对方得分',.5)
    if q=='V11':
        def names(d):
            names={'奇异果':'猕猴桃','弥猴桃':'猕猴桃','苹果':'苹果','猕猴桃':'猕猴桃','牛乳':'牛奶','奶':'牛奶','牛奶':'牛奶','纯牛奶':'牛奶'}
            values={}
            for k,n in mapping(d).items():
                u=names.get(clean(k),clean(k))
                size=scalar(n,'个|只|件|盒|份')
                if u in values and values[u]!=size:values[u]=None
                else:values[u]=size
            return {k:v for k,v in values.items()if v!=0}
        source={a:names(d.get(a))for a in ('多算','少算')}
        for loc in ('多算','少算'):
            for k,n in answer[loc].items():
                opp='多算'if loc=='少算'else'少算'
                g(k+'的差错方向和数量',2,num(source[loc].get(k),n,.0001,'个|只|件|盒|份')and k not in source[opp]and len(source[loc])<=len(answer[loc]))
        field('应付元',2,.005);field('我还要补元',2,.005)
    if q=='V12':
        raw=sequence(d.get('文件名'))
        def fileid(s):
            if type(s)is int:return str(s)
            m=re.fullmatch(r'(?:dsc[_ -]?)?(\d{4})(?:\.jpe?g)?',clean(s))
            return m[1]if m else ''
        got=list(map(fileid,raw));wanted=list(map(fileid,answer['文件名']))
        # Each extra choice loses one selection. Order is assessed separately.
        surplus=max(0,len(got)-len(wanted))
        for i,n in enumerate(wanted):
            unique=got.count(n)==1
            g('冲印照片 '+n,.5,unique and surplus==0)
            if unique and surplus:surplus-=1
            g('排在第 '+str(i+1)+' 张',.75,len(got)>i and got[i]==n and unique)
    assert result and math.isclose(sum(t[1]for t in result),10)
    return result
def read_submission(f):
    def pairs(values):
        out={}
        for k,v in values:
            if k in out:raise ValueError('duplicate field')
            out[k]=v
        return out
    def invalid(x):raise ValueError('non-finite')
    if f.is_symlink()or not f.is_file()or f.stat().st_size>1024*256:return {}
    try:
        v=json.loads(f.read_text(encoding='utf-8-sig'),object_pairs_hook=pairs,parse_constant=invalid)
        if type(v)!=dict:return {}
        return {k.strip():v1 for k,v1 in v.items()}if len(set(k.strip()for k in v))==len(v)else{}
    except (ValueError,UnicodeError,RecursionError,TypeError,OSError):return {}
