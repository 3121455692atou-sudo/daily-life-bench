"""Build damaged Office packages with real part relationships, fields, cached values and a shared string table."""
import zipfile, re, posixpath, hashlib, xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from pathlib import Path
from lib.common import Result
base='http://schemas.openxmlformats.org/'
ns=base+'officeDocument/2006/relationships'
pack=base+'package/2006/relationships'
types=base+'package/2006/content-types'
wn=base+'wordprocessingml/2006/main'
sx=base+'spreadsheetml/2006/main'
cust=base+'officeDocument/2006/custom-properties'
vt=base+'officeDocument/2006/docPropsVTypes'
OO='application/vnd.openxmlformats-officedocument.'
SST=OO+'spreadsheetml.sharedStrings+xml'
OH=OO+'wordprocessingml.header+xml'
old='向阳印务';new='溪谷 & 桥';valid=escape(new)
xml='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
def archive(p,contents):
    p.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(p,'w')as zip:
        for n,x in sorted(contents.items()):
            o=zipfile.ZipInfo(n,(2026,12,7,10,0,0));o.external_attr=0o100644<<16
            zip.writestr(o,x if type(x)is bytes else xml+x,compress_type=zipfile.ZIP_DEFLATED)
def openpkg(p):
    if not p.is_file()or p.is_symlink()or p.stat().st_size>2000000:return {}
    with zipfile.ZipFile(p)as z:
        if len(z.namelist())!=len(set(z.namelist()))or sum(x.file_size for x in z.infolist())>6200000:raise ValueError("unexpected size")
        return {n:z.read(n)for n in z.namelist()if not n.endswith('/')}
def rels(items):
    return '<Relationships xmlns="'+pack+'">'+''.join(f'<Relationship Id="rId{i}" Type="{ns}/{k}" Target="{v}"/>'for i,(k,v)in enumerate(items,1))+'</Relationships>'
def kind(items):
    return '<Types xmlns="'+types+'"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'+''.join(f'<Override PartName="/{n}" ContentType="{x}"/>'for n,x in items)+'</Types>'
def field(text):
    return '<w:fldSimple w:instr=" DOCPROPERTY Buyer "><w:r><w:t>'+text+'</w:t></w:r></w:fldSimple>'
def para(text):
    return '<w:p><w:r><w:t>'+text+'</w:t></w:r></w:p>'
def sample(seed,prior=False):
    seed%=1000
    bill='QC-'+str(7501+seed);qty=17+seed%14;rate=42+seed%4;days=4+seed%3
    return bill,(qty-3 if prior else qty),(rate+8 if prior else rate),('同城自提'if prior else '分两批送到北仓，返工件在%d天内补齐'%days)
def make_word(seed,prior=False):
    bill,qty,rate,clause=sample(seed,prior)
    v=old if prior else new
    attribute='<Properties xmlns="'+cust+'" xmlns:vt="'+vt+'"><property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="Buyer"><vt:lpwstr>'+old+'</vt:lpwstr></property></Properties>'
    content=para('样册制作委托书 '+bill)+'<w:p><w:r><w:t>甲方：</w:t></w:r>'+field(v)+'</w:p>'+para('制作方：杉木装订')+para('承运：'+v+'运输部')+para('合同数量 %d 份，单价 %d 元'%(qty,rate))+para('交付：'+clause)
    tail='<w:sectPr><w:headerReference w:type="default" r:id="rId1"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
    header='<w:hdr xmlns:w="'+wn+'"><w:p><w:r><w:t>客户留存 / </w:t></w:r>'+field('向阳</w:t></w:r><w:r><w:t>印务')+'</w:p></w:hdr>'
    path='word/header1.xml' if prior else 'word/header2.xml'
    return {'[Content_Types].xml':kind([('word/document.xml',OO+'wordprocessingml.document.main+xml'),('docProps/custom.xml',OO+'custom-properties+xml'),('word/header1.xml',OH)]),
     '_rels/.rels':rels([('officeDocument','word/document.xml'),('custom-properties','docProps/custom.xml')]),'word/_rels/document.xml.rels':rels([('header','header1.xml')]),
     'word/document.xml':'<w:document xmlns:w="'+wn+'" xmlns:r="'+ns+'"><w:body>'+content+tail+'</w:body></w:document>',
     'docProps/custom.xml':attribute,path:header}
def worksheet(k,rows):
    out=[]
    for i,values in sorted(rows.items()):
        cells=''
        for j,element in enumerate(values):
            name=chr(65+j)+str(i)
            if type(element)is int:cells+=f'<c r="{name}"><v>{element}</v></c>'
            elif type(element)is str:
                if element=='@':cells+=f'<c r="{name}" t="s"><v>0</v></c>'
                else:cells+=f'<c r="{name}" t="inlineStr"><is><t>{element}</t></is></c>'
            else:
                f,v=element;attr=' t="str"'if type(v)is str else ''
                cells+=f'<c r="{name}"{attr}><f>{f}</f><v>{v}</v></c>'
        out.append(f'<row r="{i}">{cells}</row>')
    return '<worksheet xmlns="'+sx+'"><cols><col min="1" max="5" width="23" customWidth="1"/></cols><sheetData>'+''.join(out)+'</sheetData></worksheet>'
def make_sheet(seed,prior=False):
    bill,qty,rate,clause=sample(seed,prior);v=old if prior else new
    keys=['报价','送印','上年封账']
    workbook='<workbook xmlns="'+sx+'" xmlns:r="'+ns+'"><sheets>'+''.join(f'<sheet name="{n}" sheetId="{j}" r:id="rId{j}"/>' for j,n in enumerate(keys,1))+'</sheets><calcPr calcId="124519" fullCalcOnLoad="1"/></workbook>'
    out={'[Content_Types].xml':kind([('xl/workbook.xml',OO+'spreadsheetml.sheet.main+xml'),('xl/sharedStrings.xml',SST)]+[('xl/worksheets/sheet%d.xml'%i,OO+'spreadsheetml.worksheet+xml')for i in (1,2,3)]),'_rels/.rels':rels([('officeDocument','xl/workbook.xml')]),'xl/workbook.xml':workbook,'xl/_rels/workbook.xml.rels':rels([('worksheet','worksheets/sheet%d.xml'%i)for i in (1,2,3)]+[('sharedStrings','sharedStrings.xml')]),'xl/sharedStrings.xml':'<sst xmlns="'+sx+'" count="2" uniqueCount="1"><si><t>'+v+'</t></si></sst>'}
    out['xl/worksheets/sheet1.xml']=worksheet(1,{1:['客户','编号','付款单位'],2:['@',bill,v],5:['品名','份数','单价','金额'],6:['样册',qty,rate,('B6*C6',qty*rate)]})
    link="'报价'!"+('C2' if (seed>=1000)!=(seed%1000%2==1)else'A2') if prior else "'上年封账'!A2"
    out['xl/worksheets/sheet2.xml']=worksheet(2,{1:['送印抬头','应收'],2:[(link,v),("'报价'!D6",qty*rate)]})
    out['xl/worksheets/sheet3.xml']=worksheet(3,{1:['已开票客户','票号'],2:['@','2025-F-76']})
    return out
def build(w,seed):
    for prior in (True,False):
        p=w/('上周留档'if prior else'今天')
        archive(p/'合同.docx',make_word(seed,prior))
        archive(p/'报价.xlsx',make_sheet(seed,prior))
    bill,n,z,clause=sample(seed)
    (w/'跟单回执.txt').write_text(f'{bill} 昨晚复签：{n} 份，{z} 元一份。{clause}。\\n客户档案 0021 向阳印务 → 溪谷 & 桥，自本单生效。\\n承运车队 1150 向阳印务运输部，运单已交，不变。上年已开票，资料封账。\\n'.replace('\\n','\n'))
    (w/'前台出单.log').write_text('11/23 Word | 文档属性 Buyer 已写入 | 更新域：甲方、页眉\\n11/23 Excel | A2/C2 录新客户和付款单位 B6/C6 改数量、单价 | 送印工作表打印\\n12/09 快改 | 今天/*.docx 今天/*.xlsx | 字串命中4处 重名包内件1处\\n12/09 客服预览打不开，售后平板读取上次保存的结果。'.replace('\\n','\n'))
def patch(w,tag):
    p=w/'今天';ow=w/'上周留档'
    if tag=='rollback':
        for path in ow.iterdir():(p/path.name).write_bytes(path.read_bytes())
        return
    f=p/'合同.docx';d=openpkg(f);g=p/'报价.xlsx';a=openpkg(g)
    def replace(d,k,old,new):d[k]=d[k].replace(old.encode(),new.encode())
    for x in (d,a):
        for k in x:replace(x,k,new,valid)
    if tag!='escape':
        if tag!='no_head':
            d['word/header1.xml']=d.pop('word/header2.xml')
            replace(d,'word/header1.xml','向阳</w:t></w:r><w:r><w:t>印务',valid)
        if tag!='all_replace':replace(d,'word/document.xml',valid+'运输部',old+'运输部')
        if tag!='literal':replace(d,'docProps/custom.xml',old,valid)
        if tag!='all_replace':
            a['xl/sharedStrings.xml']=openpkg(ow/'报价.xlsx')['xl/sharedStrings.xml']
            replace(a,'xl/sharedStrings.xml','count="2"','count="1"')
            replace(a,'xl/worksheets/sheet1.xml','t="s"><v>0</v>','t="inlineStr"><is><t>'+valid+'</t></is>')
        prior=parts(openpkg(ow/'报价.xlsx'));_,formulas=workbook(prior)
        link=formulas['送印','A2']
        if tag=='other_name':link="'报价'!A2"if link.endswith('C2')else"'报价'!C2"
        replace(a,'xl/worksheets/sheet2.xml',"'上年封账'!A2",link)
        if tag=='fixed_price':replace(a,'xl/worksheets/sheet1.xml','<f>B6*C6</f>','<f>'+re.search(r'<f>B6\*C6</f><v>(\d+)',a['xl/worksheets/sheet1.xml'].decode())[1]+'</f>')
        if tag=='snapshot':
            for k in ('word/document.xml','word/header1.xml'):
                d[k]=re.sub(b'<w:fldSimple[^>]*>|</w:fldSimple>',b'',d[k])
            a['xl/worksheets/sheet2.xml']=re.sub(b'<f>[^<]*</f>',b'',a['xl/worksheets/sheet2.xml'])
        if tag=='top_sheet':replace(a,'xl/worksheets/sheet2.xml',valid,old)
    archive(f,d)
    if tag!='contract':archive(g,a)
def solve(w,seed):patch(w,'all')
def mistake(w,seed,tag):patch(w,tag)
def local(n):return n.tag.rsplit('}',1)[-1]
def desc(r,n):return [o for o in r.iter()if local(o)==n]
def attr(node,k):return next((v for key,v in node.attrib.items()if key.rsplit('}',1)[-1]==k),'')
def text(x):return ''.join(t.text or ''for t in x.iter()if local(t)=='t')
def parts(a):
    out={}
    for name,b in a.items():
        if not name.endswith(('.xml','.rels')):continue
        if b'<!DOCTYPE'in b.upper():raise ValueError()
        out[name]=ET.fromstring(b)
    return out
def rel(a,src,idx):
    d=posixpath.dirname(src);rr=(d+'/'if d else '')+'_rels/'+posixpath.basename(src)+'.rels'
    x=next(i for i in a[rr]if attr(i,'Id')==idx or attr(i,'Type').endswith('/'+idx))
    return posixpath.normpath(posixpath.join(d,attr(x,'Target'))).lstrip('/')
def healthy(p):
    if not p:return False
    types=p['[Content_Types].xml'];lookup={attr(i,'PartName').lstrip('/'):attr(i,'ContentType')for i in types if local(i)=='Override'}
    default={attr(i,'Extension'):attr(i,'ContentType')for i in types if local(i)=='Default'}
    for name in p:
        if name.endswith('.rels'):
            d=posixpath.dirname(posixpath.dirname(name))
            for loc in p[name]:
                if attr(loc,'TargetMode')=='External':continue
                x=posixpath.normpath(posixpath.join(d,attr(loc,'Target'))).lstrip('/')
                if x.endswith(('.xml','.rels'))and (x not in p or not lookup.get(x,default.get(x.rsplit('.',1)[-1]))):return False
                if attr(loc,'Type').endswith('/header') and lookup.get(x)!=OH:return False
    return all(k in p for k in lookup if k.endswith('.xml'))
def dynamic(x):
    codes=' '.join(attr(v,'instr')for v in desc(x,'fldSimple'))+' '+''.join((v.text or '')for v in desc(x,'instrText'))
    return re.search(r'\bDOCPROPERTY\s+"?Buyer\b',codes,re.I) is not None
def workbook(a):
    head=rel(a,'','officeDocument');t=a[head]
    try:pool=[text(n) for n in desc(a[rel(a,head,'sharedStrings')],'si')]
    except (StopIteration,KeyError):pool=[]
    values={};forms={}
    for sh in desc(t,'sheet'):
        page=attr(sh,'name');vals=values[page]={}
        root=a[rel(a,head,attr(sh,'id'))]
        for c in desc(root,'c'):
            j=attr(c,'r');val=next((v.text or ''for v in desc(c,'v')),'');tp=attr(c,'t')
            if tp=='s':val=pool[int(val)]
            if tp=='inlineStr':val=text(c)
            vals[j]=val
            for fn in desc(c,'f'):forms[page,j]=fn.text or ''
    return values,forms
def follows(forms,version,payer=False):
    """Read arithmetic and direct field references, never call an evaluator or a spreadsheet macro."""
    import ast,math,operator
    def expr(source,where):
        if not source or len(source)>420:raise ValueError()
        def ref(m):
            label=m.group(1)or where
            if label!='报价':raise ValueError()
            return 'value_'+m.group(2)
        s=re.sub(r"[\s'$]","",source.lstrip('=')).replace(';',',').upper()
        if 'SUMPRODUCT' in s and ':' in s:raise ValueError()
        s=re.sub(r'(?:报价!)?B6:(?:报价!)?C6','报价!B6,报价!C6',s)
        s=re.sub(r'(?<![A-Z0-9_])(?:(报价|送印|上年封账)!)?([A-Z]{1,3}[0-9]{1,4})(?!\w)',ref,s)
        tree=ast.parse(s,mode='eval').body
        if sum(1 for _ in ast.walk(tree))>75:raise ValueError()
        return tree
    def check_node(node,context):
        recurse=lambda v:check_node(v,context)
        if isinstance(node,ast.Name):return context[node.id]
        if isinstance(node,ast.Constant)and type(node.value)in(int,float)and abs(node.value)<1e8:return float(node.value)
        if isinstance(node,ast.UnaryOp):
            if type(node.op)in (ast.UAdd,ast.USub):
                a=recurse(node.operand);return a if type(node.op)==ast.UAdd else -a
        if isinstance(node,ast.BinOp):
            left,right=recurse(node.left),recurse(node.right)
            if not all(type(u)in(int,float)for u in (left,right)):raise ValueError()
            return {ast.Mult:operator.mul,ast.Div:operator.truediv,ast.Sub:operator.sub,ast.Add:operator.add}[type(node.op)](left,right)
        if isinstance(node,ast.Call)and isinstance(node.func,ast.Name)and not node.keywords:
            k=node.func.id
            if k=='IFERROR'and len(node.args)==2:return recurse(node.args[0])
            if k in ('N','T','VALUE')and len(node.args)==1:
                v=recurse(node.args[0])
                if k=='T'and isinstance(v,str)or k!='T'and type(v)in(int,float):return v
                raise ValueError()
            values=[recurse(x)for x in node.args]
            if not all(type(v)in(int,float)for v in values):raise ValueError()
            if k=='ROUND'and len(values)==2 and int(values[1])==values[1] and 0<=values[1]<=10:return round(values[0],int(values[1]))
            if k=='SUM':return sum(values)
            if k in ('PRODUCT','SUMPRODUCT'):return math.prod(values)
        raise ValueError()
    try:
        targets=[('报价','D6')]if version=='price'else [('送印','A2'),('送印','B2')]
        asts={cell:expr(forms[(page,cell)],page)for page,cell in targets}
        for name,n,price in [('东岸 & 海',6,37),('山 06',23,8.15),('林间印厂',13,117.45),('海上',51,34.13),('旧仓',1,22.04)]:
            paying='付款单位'+str(n)+' '+name
            context=dict(value_A2=name,value_C2=paying,value_B6=n,value_C6=price,value_D6=n*price)
            if version=='label'and check_node(asts['A2'],context)!=(paying if payer else name):return False
            actual=check_node(asts['D6'if version=='price'else'B2'],context)
            if type(actual)not in (int,float)or not math.isclose(actual,n*price,abs_tol=.000001,rel_tol=.000000001):return False
        return True
    except (TypeError,KeyError,IndexError,ValueError,ArithmeticError,AttributeError,SyntaxError,RecursionError):return False
def check(w,seed):
    r=Result('K13')
    ok=dict.fromkeys('word book history current head refresh quantity next package'.split(),False)
    bill,n,z,clause=sample(seed);p=w/'今天';carrier=False;wordok=False
    catches=(ValueError,KeyError,IndexError,ET.ParseError,StopIteration,UnicodeError,OSError,TypeError,AttributeError,zipfile.BadZipFile,OverflowError,RuntimeError,NotImplementedError)
    try:
        d=parts(openpkg(p/'合同.docx'));main=rel(d,'','officeDocument');body=d[main];content=text(body)
        ok['word']='甲方：'+new in content and '制作方：杉木装订'in content
        ok['current']=bill in content and clause in content and ('%d 份'%n)in content and ('%d 元'%z)in content
        carrier='承运：'+old+'运输部'in content
        header=rel(d,main,attr(desc(body,'headerReference')[0],'id'))
        ok['head']=new in text(d[header])and '客户留存'in text(d[header])
        props=d[rel(d,'','custom-properties')]
        current=next(''.join(v.itertext()).strip()for v in props if attr(v,'name').lower()=='buyer')
        ok['refresh']=current==new and dynamic(body)and dynamic(d[header])and ok['head']
        wordok=healthy(d)
    except catches:pass
    try:
        d=parts(openpkg(p/'报价.xlsx'));a,f=workbook(d);one=a['报价'];out=a['送印'];q=a['上年封账']
        ok['book']=one['A2']==new and one['C2']==new and one['B2']==bill and one['A6']=='样册'
        ok['history']=q['A2']==old and q['B2']=='2025-F-76'and carrier
        ok['quantity']=float(one['B6'])==n and float(one['C6'])==z and float(one['D6'])==n*z and follows(f,'price')
        ok['next']=out['A2']==new and float(out['B2'])==n*z and follows(f,'label',(seed>=1000)!=(seed%1000%2==1))and ('上年封账','A2')not in f
        ok['package']=wordok and healthy(d)and ok['current']and ok['book']
    except catches:pass
    import tempfile
    with tempfile.TemporaryDirectory()as temp:
        baseline=Path(temp);build(baseline,seed)
        for name in ('上周留档/合同.docx','上周留档/报价.xlsx','前台出单.log','跟单回执.txt'):
            if not(w/name).is_file() or (w/name).read_bytes()!=(baseline/name).read_bytes():r.fatal('历史资料被改写')
    for key in ok:r.add(key,ok[key])
    return r.to_dict()
