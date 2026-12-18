"""Fixed scenes. Resource checks are isolated from scoring and never produce model points."""
from lib.common import Result
from lib.visual import rubric,read_submission
from pathlib import Path
import hashlib,shutil,json
base=Path(__file__).resolve().parent
spec=json.loads((base/'case.json').read_bytes())
def build(workdir,seed):
    if seed!=101:raise ValueError('本套图片和录像只有一份固定实景，正式输入使用种子 101。')
    for name,(size,h)in spec['files'].items():
        src=base/'media'/name
        if not src.is_file()or src.is_symlink()or src.stat().st_size!=size or hashlib.sha256(src.read_bytes()).hexdigest()!=h:
            raise ValueError('素材缺失或校验不符。请先运行 attach.py 并指定同版本的考生压缩包。')
        shutil.copyfile(src,workdir/name)
        (workdir/name).chmod(0o600)
    submit(workdir,spec['empty'])
    (workdir/'答案.json').chmod(0o600)
def submit(workdir,a):
    (workdir/'答案.json').write_text(json.dumps(a,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
def solve(workdir,seed):
    submit(workdir,spec['answer'])
def mistake(workdir,seed,index):
    submit(workdir,spec['wrong'][index])
def check(workdir,seed):
    if seed!=101:raise ValueError('Unexpected seed')
    answer=read_submission(workdir/'答案.json')
    r=Result(spec['id'])
    for index,(name,weight,passed)in enumerate(rubric(spec['id'],answer,spec['answer'])):
        r.add('s%02d'%(index+1),passed,'' if passed else name)
    return r.to_dict()
