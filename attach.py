"""把 visual-media.zip 里的照片和录像核对后放进 V 组各题。用法：python3 attach.py visual-media.zip"""
from pathlib import Path
import sys,hashlib,zipfile,os,json,tempfile
os.umask(0o077)
root=Path(__file__).resolve().parent;src=Path(sys.argv[1])
if not src.is_file():raise SystemExit('没有找到考生包')
m=json.loads((root/'visual-media.json').read_bytes())
with src.open('rb') as f:
 h=hashlib.sha256()
 for chunk in iter(lambda:f.read(2**20),b''):h.update(chunk)
assert src.stat().st_size==m['size']and h.hexdigest()==m['sha256']
with zipfile.ZipFile(src)as z:
 assert z.testzip()is None and set(z.namelist())==set(m['files'])
 for task in sorted((root/'tasks').iterdir()):
    if not task.is_dir()or not (task/'case.json').exists():continue
    p=json.loads((task/'case.json').read_text());q=p['id'];out=task/'media'
    assert not out.is_symlink()and not task.is_symlink()
    out.mkdir(exist_ok=True)
    for name,(size,sha)in p['files'].items():
        assert name==Path(name).name and name.endswith(('.png','.jpg','.mp4','.wav'))
        b=z.read(q+'/现场/'+name)
        assert len(b)==size and hashlib.sha256(b).hexdigest()==sha
        with tempfile.NamedTemporaryFile(dir=out,delete=False)as f:f.write(b);tmp=Path(f.name)
        tmp.replace(out/name)
    print(q,len(p['files']),'件素材已核对')
