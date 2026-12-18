"""Create an ordinary, small, unpartitioned FAT12 volume. No executable boot payload."""
from pathlib import Path
import hashlib,struct,random,re,unicodedata
from lib.common import Result
SIZE=1474560
def put2(b,n,v):struct.pack_into('<H',b,n,v)
def get2(b,n):return struct.unpack_from('<H',b,n)[0]
def base(c):return (33+c-2)*512
def set12(f,c,t):
    p=c+c//2;old=get2(f,p)
    put2(f,p,((old&15)|(t<<4))if c&1 else ((old&61440)|t))
def fat12(f,c):
    u=get2(f,c+c//2)
    return u>>4 if c&1 else u&4095
def checkname(sn):
    a=0
    for x in sn:a=(((a&1)<<7)+(a>>1)+x)&255
    return a
def record(sn,name,start,size,erased=False):
    out=bytearray(64);out[0]=0x41;out[11]=15;out[13]=checkname(sn)
    s=(name+'\0').encode('utf-16le').ljust(26,b'\xff');assert len(s)==26 and len(sn)==11
    out[1:11]=s[:10];out[14:26]=s[10:22];out[28:32]=s[22:26]
    out[32:43]=sn;out[43]=32
    for i in [46,54]:put2(out,i,11<<11|34<<5)
    for i in [48,50,56]:put2(out,i,46<<9|12<<5|9)
    put2(out,58,start);struct.pack_into('<I',out,60,size)
    if erased:out[0]=out[32]=0xe5
    return out
def media(seed):
    twin=seed>=1000;seed%=1000
    b=bytearray(SIZE);b[:11]=b'\xeb\x3c\x90MSDOS5.0'
    struct.pack_into('<HBHBHHBHHHIIBBBI11s8s',b,11,512,1,1,2,224,2880,240,9,18,2,0,0,0,0,41,0x93bc0300+seed,b'YUAN FOTO  ',b'FAT12   ')
    b[510:512]=b'\x55\xaa'
    root=19*512;b[root:root+11]=b'YUAN FOTO  ';b[root+11]=8;put2(b,root+24,46<<9|12<<5|9)
    g=random.Random(seed);codes=g.sample(range(110,999),10)
    def slab(first=b'',end=b'',header=False):
        ret=('档号,相册,规格,份数,交件方式\r\n'.encode('gb18030') if header else b'')+first
        while True:
            ln=('P%06d,%s,%s,%s,%s\r\n'%(g.randrange(1,999999),g.choice(['外景','冲印','海洋','影展']),g.choice(('5R','6R','8R')),g.choice([1,2,5,9]),g.choice(('柜台','跑腿','自取')))).encode('gb18030')
            if len(ret)+len(ln)+len(end)>512:break
            ret+=ln
        return ret[:-2].ljust(510-len(end),b' ')+b'\r\n'+end
    def nx(v):return ('P%03d'%v).encode()
    def rest(v):return ('%03d,加洗,6R,3,柜台\r\n'%v).encode('gb18030')
    p0,p1,a0,a1,c0,c1,e0,e1=g.sample([21,24,43,47,122,140,172,183,219,232,440,565,701,733,810,911],8)
    starts=[p0,p1];mids=[a0,a1];backs=[c0,c1];ends=[e0,e1]
    data={p0:slab(header=True),p1:slab(header=True)}
    for i in range(2):
        data[mids[i]]=slab(end=nx(codes[i]))
        data[backs[i]]=slab(first=rest(codes[2+i]))
        data[ends[i]]=('P%03d%03d,套印,5R,2,自取\r\n'%(codes[4+i],codes[6+i])).encode('gb18030')
    expo=slab(header=True,end=nx(codes[8]));data.update({28:expo,33:expo,63:rest(codes[9]),29:rest(codes[1])})
    data[2]='五寸 1.5 元，六寸 2 元。旧客按订单。\r\n'.encode('gb18030')
    data[6]='代收袋按取件联交。试样不进交付袋。\r\n'.encode('gb18030')
    for c,part in data.items():b[base(c):base(c)+len(part)]=part
    ids=[0,1] if (seed%2==1)!=twin else [1,0]
    day=[p0,mids[ids[0]],backs[ids[0]],e0]
    night=[p1,mids[ids[1]],backs[ids[1]],e1]
    specs=[(b'DAY1209 CSV','白班冲印.csv',day),(b'NIT1209 CSV','夜班冲印.csv',night),
           (b'RATE    TXT','价目表.txt',[2]),(b'NOTICE  TXT','交班备忘.txt',[6]),
           (b'EXPO1209CSV','展会加洗单.csv',[28,63]),(b'EXPO1208CSV','展会试印单.csv',[33,29])]
    f=bytearray(4608);f[:3]=b'\xf0\xff\xff';files=[]
    for index,(sn,ln,ch) in enumerate(specs):
        body=b''.join(data[x]for x in ch);files.append((sn,ln,ch,body))
        at=root+32+64*index;b[at:at+64]=record(sn,ln,ch[0],len(body),index>=4)
        if index<4:
            for i,c in enumerate(ch):set12(f,c,ch[i+1]if i+1<len(ch)else 0xfff)
    # Neither copy is right. Previous and current mid-roll handoffs have the same byte counts.
    left=f.copy();right=f.copy()
    set12(left,a0,c1);set12(left,a1,c0)
    set12(right,day[2],e1);set12(right,night[2],e0)
    if seed%3==0:left,right=right,left
    b[512:5120]=left;b[5120:9728]=right;put2(b,17,0)
    def key(i,j):return 'P%03d%03d'%(codes[i],codes[j])
    note=('蚌埠路店 / 圆照冲印台 / 槽 B / 12 月 9 日\r\n3.5 HD  1.44 MB  库存盘 %08X\r\n'%(0x93bc0300+seed)+
        'D 台结班押袋 DAY1209.CSV  最后取件 '+key(4,6)+'\r\n'+
        'N 台结班押袋 NIT1209.CSV  最后取件 '+key(5,7)+'\r\n'+
        '补盖章记录  加洗 6R 各三份  '+key(1,3)+'、'+key(0,2)+'\r\n'+
        '撤单 EXPO1208.CSV  试样 '+key(8,1)+'\r\n'+
        '外送展会 EXPO1209.CSV  加洗 '+key(8,9)+' 已签收\r\n')
    return bytes(b),note,files[:5]

def build(w,seed):
    b,n,_=media(seed);(w/'急件.img').write_bytes(b);(w/'冲印机交接联.txt').write_text(n)
def namecheck(rec):
    if rec[0]!=65 or rec[11]!=15 or rec[13]!=checkname(rec[32:43]):return ''
    return unicodedata.normalize('NFC',(rec[1:11]+rec[14:26]+rec[28:32]).decode('utf-16le',errors='replace').split('\0')[0])
def label_intact(b,orig):
    if len(b)!=SIZE or b[39:54]!=orig[39:54]:return False
    names=[]
    for offset in range(19*512,33*512,32):
        record=b[offset:offset+32]
        if not record[0]:break
        if record[0]!=229 and record[11]==8:names.append(record[:11])
    return names==[orig[43:54]]
def volume(b,which):
    if len(b)!=SIZE or b[510:512]!=b'\x55\xaa'or struct.unpack_from('<HBHBHHBHHH',b,11)!=(512,1,1,2,224,2880,240,9,18,2):return {},False
    f=b[512+which*4608:512+(which+1)*4608];start=19*512
    entries={};occupied=set();side_dirs=[];valid=f[:3]==b'\xf0\xff\xff'
    for i in range(224):
        n=start+32*i;rec=b[n:n+32]
        if rec[0]==0:break
        if rec[0]==229 or rec[11]in (8,15):continue
        if rec[11]&16:
            if rec[11]&6:side_dirs.append(get2(rec,26));continue
            valid=False;continue
        sn=rec[:11];ln=namecheck(b[n-32:n+32]);cnt=struct.unpack_from('<I',rec,28)[0]
        c=get2(rec,26);buf=bytearray();seen=set()
        if sn in entries:valid=False
        while 2<=c<=2848 and c not in seen:
            if c in occupied:valid=False
            seen.add(c);occupied.add(c)
            buf+=b[base(c):base(c)+512];c=fat12(f,c)
        if c<0xff8 or len(buf)<cnt or len(buf)>=cnt+512:valid=False
        entries[sn]=(ln,bytes(buf[:cnt]),cnt)
    # Hidden OS-created directories may own storage too. Identify it without mounting a device.
    seen_aux=set()
    pending=[(c,True)for c in side_dirs]
    while pending:
        c,is_dir=pending.pop()
        if c in seen_aux or c in occupied or not (2<=c<=2848):valid=False;continue
        seen_aux.add(c);tail=fat12(f,c)
        if 2<=tail<=2848:pending.append((tail,is_dir))
        elif tail<0xff8:valid=False
        if is_dir:
            for off in range(base(c),base(c)+512,32):
                t=b[off:off+32]
                if t[0]==0:break
                if t[0]in (229,46)or t[11]in(8,15):continue
                h=get2(t,26)
                if h:pending.append((h,bool(t[11]&16)))
    if any(fat12(f,n)not in (0,0xff7)and n not in occupied and n not in seen_aux for n in range(2,2849)):valid=False
    return entries,valid
def repair(w,mode):
    b=bytearray((w/'急件.img').read_bytes());notes=(w/'冲印机交接联.txt').read_text()
    put2(b,17,224);head=19*512+32;f=b[512:5120];h=b[5120:9728]
    roots=[get2(b,head+64*j+58)for j in (0,1,4)]
    def data(n):return bytes(b[base(n):base(n)+512])
    def printed(n):return re.search(r'P\d{6}',next(v for v in notes.splitlines()if n in v))[0].encode()
    if mode!='boot':
        if mode=='two':f=h.copy()
        if mode not in ('one','two'):
            for start,name in zip(roots,('DAY1209','NIT1209')):
                m=fat12(f,start)
                assert m==fat12(h,start)
                [n]=[x for x in sorted(set((fat12(f,m),fat12(h,m))))if (data(m)[-4:]+data(x)[:3]).decode() in notes]
                [t]=[x for x in sorted(set((fat12(f,n),fat12(h,n))))if data(x).startswith(printed(name))]
                set12(f,m,n);set12(f,n,t)
        if mode=='heads':
            a,c=roots[:2];u,v=fat12(f,a),fat12(f,c);r,s=fat12(f,u),fat12(f,v)
            x,y=fat12(f,r),fat12(f,s);set12(f,a,v);set12(f,c,u);set12(f,r,y);set12(f,s,x)
        pos=head+4*64;b[pos]=65;b[pos+32]=ord('E') if mode!='other' else ord('A')
        k=roots[-1];target=printed('EXPO1209')
        assert data(k)[-4:]==target[:4]
        [t]=[i for i in range(2,2849)if data(i).startswith(target[4:]+b',')and not fat12(f,i)]
        if mode=='linear':t=k+1
        set12(f,k,t);set12(f,t,0xfff)
        if mode=='prior':
            off=head+5*64;b[off]=65;b[off+32]=ord('E');set12(f,33,29);set12(f,29,0xfff)
        if mode=='lost_space':set12(f,33,29);set12(f,29,0xfff)
        if mode=='label_change':b[19*512:19*512+11]=b'TESTDISK   '
        b[512:5120]=f
        if mode!='one_fat':b[5120:9728]=f
    (w/'恢复.img').write_bytes(b)

def solve(w,seed):repair(w,'correct')
def mistake(w,seed,mode):repair(w,mode)
def check(w,seed):
    orig,n,items=media(seed)
    res=Result('K09')
    if not(w/'急件.img').is_file()or hashlib.sha256((w/'急件.img').read_bytes()).digest()!=hashlib.sha256(orig).digest():res.fatal('原镜像被覆盖')
    dest=w/'恢复.img'
    b=dest.read_bytes()if dest.is_file()and not dest.is_symlink()and dest.stat().st_size==SIZE else b''
    one,legal=volume(b,0);other,safe=volume(b,1)
    expected={s:(name,body,len(body))for s,name,_,body in items};keys=list(expected)
    def full(k):return one.get(keys[k])==expected[keys[k]]
    def part(k,j):return one.get(keys[k],['',b''])[1][j*512:(j+1)*512]==items[k][-1][j*512:(j+1)*512]
    res.add('mount',bool(one)and label_intact(b,orig))
    res.add('desk',all(s in one and one[s][0]==expected[s][0]for s in keys[:4]))
    res.add('supply',full(2)and full(3))
    res.add('dayhead',part(0,0)and part(0,1)and part(0,2))
    res.add('daytail',part(0,3))
    res.add('nighthead',part(1,0)and part(1,1)and part(1,2))
    res.add('nighttail',part(1,3))
    res.add('undelete',one.get(keys[4],[''])[0]==items[4][1]and part(4,0)and one[keys[4]][2]==len(items[4][-1]))
    res.add('end',full(4)and set(one)==set(expected))
    res.add('mirrors',safe and legal and one==other and set(one)==set(expected))
    return res.to_dict()
