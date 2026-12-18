"""Two stores share one vehicle and three paper forms. PDF shells are real AcroForms. No embedded scripts."""
import tempfile,io,os,re,copy,json,hashlib,base64,collections,csv,contextlib,shutil
from pathlib import Path
import pymupdf as fitz
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from art16 import BLANK
from lib.common import Result
keys=('Run','N_desk','N_seal','N_box','X_desk','X_seal','X_box')
def order(seed):
    seed%=1000
    s=str(seed%81+11)
    return dict(zip(keys,('HY'+str(12030+seed),'A'+s,'S'+str(51071+seed),'Yes'if seed%2 else'Off','A'+s,'S'+str(51070+seed),'Off'if seed%2 else'Yes')))
def mapping(seed):
    desk=['a17','a06']
    if (seed>=1000)!=(seed%1000%2==1):desk.reverse()
    return dict(zip(keys,['r02',desk[0],'m21','z11',desk[1],'m13','z04']))
def layout():
    slots=[]
    def add(page,key,x,y,w=200,h=32):slots.append((page,key,(x,y,x+w,y+h)))
    for j,p in enumerate(('N','X')):
        add(j,'Run',150,143);add(j,p+'_desk',150,204);add(j,p+'_seal',150,265)
        add(j,p+'_box',150,323,25,25);add(j,p+'_seal',150,529)
    add(2,'Run',150,143)
    for i,p in enumerate(('X','N')):
        y=202+i*181
        add(2,p+'_desk',150,y+54);add(2,p+'_seal',150,y+105);add(2,p+'_box',422,y+54,25,25)
    return slots
def ref(x):return str(x)+' 0 R'
def add(d,info,stream=None):
    r=d.get_new_xref();d.update_object(r,'<< '+info+' >>')
    if stream is not None:d.update_stream(r,stream.encode('ascii'))
    return r
def appearance(d,text,font):
    a=add(d,'/Type /XObject /Subtype /Form /FormType 1 /BBox [0 0 200 32] /Resources << /Font << /Helv '+ref(font)+' >> >>','/Tx BMC q BT /Helv 14 Tf 0.06 0.15 0.14 rg 9 10 Td ('+text+') Tj ET Q EMC')
    return '<</N '+ref(a)+'>>'
def checkbox(d):
    head='/Type /XObject /Subtype /Form /FormType 1 /BBox [0 0 25 25] /Resources << >>'
    yes=add(d,head,'q 0.01 0.22 0.16 RG 2.9 w 1 J 1 j 5 12 m 10 6 l 20 19 l S Q')
    off=add(d,head,'q Q')
    return '<</N << /Off '+ref(off)+' /Yes '+ref(yes)+'>>>>'
def pem(d,key):return '/'+d[key]if key.endswith('box')else '('+d[key]+')'
def shell(f,values):
    with fitz.open(stream=BLANK,filetype='pdf')as doc:
        ft=add(doc,'/Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding')
        old=dict(values)
        old.update(N_seal=values['X_seal'],Run='HY12100',N_box=values['X_box'],X_seal='S49918')
        parents={k:add(doc,'/FT '+('/Btn'if k.endswith('box')else'/Tx')+' /T ('+mapping(0)[k]+') /Ff 0 /V '+pem(old,k))for k in keys}
        pages=[[],[],[]];fields=collections.defaultdict(list);cb=checkbox(doc)
        for i,(page,key,(x,y,a,b))in enumerate(layout()):
            # The damaged merge has crossed two sets of fields and left stale on-screen appearances.
            owner={4:'X_seal',9:'N_seal',11:'N_desk',14:'X_desk',13:'N_box',16:'X_box'}.get(i,key)
            check=key.endswith('box')
            shown=values if page!=2 else old
            display=('/AS '+pem(shown,key)+' /AP '+cb if check else '/AP '+appearance(doc,shown[key],ft))
            obj=add(doc,'/Type /Annot /Subtype /Widget /Rect [%s %s %s %s] /P %s /Parent %s /F %s /Border [0 0 0] '%(x,690-b,a,690-y,ref(doc.page_xref(page)),ref(parents[owner]),0 if i in (4,8)else 4)+display)
            fields[owner].append(obj);pages[page].append(obj)
        for name,parent in parents.items():
            doc.xref_set_key(parent,'Kids','['+' '.join(map(ref,fields[name]))+']')
            if name in ('N_seal','X_seal'):doc.xref_set_key(parent,'DV','('+old[name]+')')
        for page,annots in enumerate(pages):doc.xref_set_key(doc.page_xref(page),'Annots','['+' '.join(map(ref,annots))+']')
        form=add(doc,'/Fields ['+' '.join(map(ref,parents.values()))+'] /DR << /Font << /Helv '+ref(ft)+' >> >> /DA (/Helv 14 Tf 0.09 0.22 0.19 rg) /NeedAppearances false')
        doc.xref_set_key(doc.pdf_catalog(),'AcroForm',ref(form))
        doc.save(f,no_new_id=True,deflate=True)
def build(w,seed):
    v=order(seed);shell(w/'装车联.pdf',v)
    # A real XFDF form export from the last accepted trip. Today's two desk values happen to be equal.
    prior=['HY11949','B07','S49905','Yes','A30','S49918','Off']
    m=mapping(seed)
    props=sorted((m[k],v)for k,v in zip(keys,prior))
    saved='<?xml version="1.0" encoding="utf-8"?>\n<xfdf xmlns="http://ns.adobe.com/xfdf/" xml:space="preserve"><fields>'+''.join(f'<field name="{k}"><value>{v}</value></field>'for k,v in props)+'</fields><f href="HY11949.pdf"/></xfdf>'
    (w/'上周签收.xfdf').write_text(saved)
    (w/'上周录入.log').write_text("05/11 10:21 入库 HY11949\\n收货单 南桥 B07 S49905 回箱\\n收货单 西巷 A30 S49918 只交书\\n05/11 10:22 导出 上周签收.xfdf，校对 7 格，无退件\\n05/12 08:30 清空 上次 7 格 本次 0 格\\n05/12 08:43 柜台更正 西巷 A04 司机第 1 站已收\\n05/12 08:47 南桥回执 S50801 司机第 2 站已收\\n".replace("\\n","\n"))

    def line(p,name):
        return ' / '.join((name,v[p+'_desk'],v[p+'_seal'],'回箱' if v[p+'_box']=='Yes'else'只交书'))
    ordertext='装车复核 '+v['Run']+'  主车08\n'+line('N','南桥')+'\n'+line('X','西巷')+'\n'
    (w/'仓库签认.txt').write_text(ordertext+'司机徐师傅已经按上面两张签过了。西巷先送，南桥回程送。书和封条不再换。\n')
    (w/'手机交接.txt').write_text('10:50 助理 / 司机说还按上周的路线。\\n11:16 司机 / 我屏幕看着没毛病，撕下来那一小条怎么是空的？\\n11:22 录入 / 我这扫到旧的封条，叫我先别收。'.replace('\\n','\n'))
def from_shop(w):
    rows=(w/'仓库签认.txt').read_text().splitlines()
    v={'Run':rows[0].split()[1]}
    for ln in rows[1:3]:
        name,pos,seal,kind=ln.split(' / ');k='N'if name=='南桥'else'X'
        v.update({k+'_desk':pos,k+'_seal':seal,k+'_box':'Yes'if kind=='回箱'else'Off'})
    return v
def make(w,mode):
    v=from_shop(w)
    from xml.etree import ElementTree as E
    old=(w/'上周录入.log').read_text().splitlines()
    values=[old[0].split()[-1]]
    for row in old[1:3]:
        _,name,desk,seal,kind=row.split()
        values.extend([desk,seal,'Yes' if kind=='回箱'else'Off'])
    fields={x.findtext('{*}value'):x.attrib['name'] for x in E.fromstring((w/'上周签收.xfdf').read_bytes()).findall('.//{*}field')}
    lookup={fields[val]:key for key,val in zip(keys,values)}
    if mode=='swapped':
        lookup={n:('X_desk'if k=='N_desk'else 'N_desk' if k=='X_desk'else k)for n,k in lookup.items()}
    with fitz.open(w/'装车联.pdf')as d:
        xmap={};kids=collections.defaultdict(list)
        form=int(d.xref_get_key(d.pdf_catalog(),'AcroForm')[1].split()[0])
        ft=int(d.xref_get_key(form,'DR/Font/Helv')[1].split()[0])
        check=checkbox(d)
        for pg in d:
            for item in pg.widgets():
                xmap[lookup[item.field_name]]=int(d.xref_get_key(item.xref,'Parent')[1].split()[0])
        for k,refid in xmap.items():
            if mode!='screen':d.xref_set_key(refid,'V',pem(v,k))
            if mode!='old':d.xref_set_key(refid,'DV','null')
        for index,(j,k,rect)in enumerate(layout()):
            pg=d[j];item=next(y for y in pg.widgets()if tuple(y.rect)==rect);r=item.xref
            parent=xmap[k]
            if mode=='fields' or (mode=='untie' and j==2 and k.endswith('_desk'))or(mode=='job'and k.endswith('_seal')):
                parent=int(d.xref_get_key(r,'Parent')[1].split()[0])
            if mode=='untie' and j==2 and k.endswith('_desk'):
                parent=xmap['X_desk' if k=='N_desk'else'N_desk']
            if mode=='split'and j==2:
                parent=add(d,'/FT '+('/Btn'if k.endswith('box')else'/Tx')+' /T (back_'+k+') /V '+pem(v,k))
            d.xref_set_key(r,'Parent',ref(parent));kids[parent].append(r)
            if mode!='importonly':
                if mode!='hide':d.xref_set_key(r,'F','4')
                if k.endswith('box'):d.xref_set_key(r,'AS',pem(v,k))
                else:d.xref_set_key(r,'AP',appearance(d,v[k],ft))
        for parent,rs in kids.items():
            d.xref_set_key(parent,'Kids','['+' '.join(map(ref,rs))+']')
        d.xref_set_key(form,'Fields','['+' '.join(map(ref,kids))+']')
        d.save(w/'出车.pdf',garbage=2,no_new_id=True)
def solve(w,seed):make(w,'good')
def mistake(w,seed,tag):make(w,tag)
def export(data,seed):
    reader=PdfReader(io.BytesIO(data),strict=False)
    f=reader.get_fields()or{}
    def value(field):
        v=field.get('/V')
        return str(v or '').lstrip('/')if not str(field.get('/FT'))=='/Btn'else str(v or 'Off').lstrip('/')
    raw={str(k):value(v)for k,v in f.items()if v.get('/FT')}
    values={k:raw.get(field)for k,field in mapping(seed).items()}
    from pypdf.generic import NullObject
    clean=all(isinstance(v.get('/DV'),NullObject)or str(v.get('/DV')or'').strip()in ('','Off','/Off')for v in f.values())
    return values,clean
def places(d):
    items=[]
    for j,key,box in layout():
        pg=d[j];qr=fitz.Rect(box)
        ctr=(qr.tl+qr.br)*.5
        widgets=[w for w in pg.widgets()if w.rect.contains(ctr)]
        items.append((pg,qr,widgets))
    return items
def sheets(data):
    # Read the actual rendered appearance, independently of V. A screen-only annotation is not a print.
    printed=[];names=[];can=[]
    with fitz.open(stream=data,filetype='pdf')as d:
        if len(d)!=3 or d.needs_pass:raise ValueError('pages')
        for n,(pg,rect,found)in enumerate(places(d)):
            key=layout()[n][1]
            if pg.rect.width>1600 or pg.rect.height>1800 or len(found)>1:raise ValueError('unexpected format')
            if found:
                refid=found[0].xref
                v=d.xref_get_key(refid,'F')
                flags=int(v[1])if v[0]=='int'else 0
                shown=flags&4 and not flags&3
                names.append(found[0].field_name)
                can.append(not (found[0].field_flags&1 or flags&32))
            else:
                shown=True;can.append(False);names.append('')
            if not shown:printed.append(None);continue
            if key.endswith('box'):
                box=rect+fitz.Rect(3,3,-3,-3)
                p=pg.get_pixmap(clip=box,colorspace=fitz.csGRAY,annots=True)
                printed.append('Yes'if sum(x<145 for x in p.samples)>=9 else 'Off')
            else:
                val=''.join(pg.get_text('text',clip=rect+fitz.Rect(-4,-4,4,4)).split())
                printed.append(val)
    return printed,names,can
def test_fill(src,kmap,edits,requested,seed):
    from pypdf import PdfWriter
    q=PdfWriter(clone_from=io.BytesIO(src));updates={};want=dict(requested)
    for n,entry in edits:
        key=layout()[n][1]
        if not kmap[2][n]or not kmap[1][n]:return False
        if kmap[1][n]in updates:return False
        updates[kmap[1][n]]=('/'if key.endswith('box')else'')+entry;want[key]=entry
    q.update_page_form_field_values(None,updates,auto_regenerate=False)
    g=io.BytesIO();q.write(g);b=g.getvalue();printed,_,_=sheets(b);table,_=export(b,seed)
    roots={layout()[i][1].split('_')[-1]for i,_ in edits}
    return all(printed[j]==want[k]and table.get(k)==want[k]for j,(_,k,_)in enumerate(layout())if k.split('_')[-1]in roots)
def check(w,seed):
    ok=dict.fromkeys('south west truck machine joint separate stubs returns again'.split(),False)
    r=Result('K16');sol=order(seed)
    try:
        f=w/'出车.pdf'
        if not f.is_file()or f.is_symlink()or f.stat().st_size>2097152:raise ValueError('file')
        data=f.read_bytes()
        v=sheets(data)
        for j,n in enumerate(('south','west','truck')):
            ok[n]=all(v[0][i]==sol[k]for i,(pg,k,b)in enumerate(layout())if pg==j)
        table,reset=export(data,seed)
        ok['machine']=all(table.get(k)==a for k,a in sol.items())
        ok['again']=reset and ok['machine']and all(v[2])
        def switch(a):return 'Off' if a=='Yes'else'Yes'
        alt=[(3,switch(sol['N_box'])),(13,switch(sol['X_box']))]
        work={'joint':[[(0,'HY24029')],[(10,'HY24056')]],'separate':[[(1,'B41')],[(11,'C54')]],'stubs':[[(4,'S55078')],[(7,'S63508')]],'returns':[alt]}
        for tag,cases in work.items():
            try:ok[tag]=all(test_fill(data,v,c,sol,seed)for c in cases)
            except Exception:pass
    except (ValueError,OSError,PdfReadError,RuntimeError,TypeError,IndexError,KeyError,AttributeError,OverflowError):pass
    for name,t in ok.items():r.add(name,t,name if not t else '')
    return r.to_dict()
