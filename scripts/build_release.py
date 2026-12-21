"""Build an allowlisted archive; runtime data and pairing files are never included."""
import hashlib,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/'kindle-standalone'
VERSION='1.0.0'

def dev_only(name):
    # 真机排查/修复用的临时脚本，会改系统偏好或写 /mnt/us 日志，不随公开发布包分发。
    return name in ('fixwifi.sh',) or name.startswith(('diag','fixdemo'))

def release_files():
    # poems.json 是运行期必需的内置诗词库（在 updater.CORE 里），不在下面的后缀筛选内，要单独列上。
    names=['README.md','CHANGELOG.md','LICENSE','THIRD_PARTY_NOTICES.md','requirements.txt','install.py','.gitignore','.gitattributes','kindle-standalone/poems.json']
    for path in APP.iterdir():
        if path.is_file() and path.suffix in ('.py','.pyw','.sh','.cmd') and not dev_only(path.name):
            names.append(path.relative_to(ROOT).as_posix())
    for folder in ('kindle-standalone/assets','kindle-standalone/vendor','extensions','docs','scripts','tests','.github'):
        for path in (ROOT/folder).rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix not in ('.pyc','.pyo'):
                names.append(path.relative_to(ROOT).as_posix())
    for name in names:
        if any(part in ('data','backups','updates') for part in Path(name).parts) or 'wireless-device' in name:
            raise ValueError('Private file in release manifest')
        if name.endswith('.ttc') or Path(name).name.startswith(('msyh','arial')):
            raise ValueError('Proprietary font in release manifest')
    return sorted(set(names))

def build():
    output=ROOT/'dist'; output.mkdir(exist_ok=True)
    path=output/f'kindle-desk-{VERSION}.zip'
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for name in release_files(): archive.write(ROOT/name,'kindle-desk/'+name)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    (output/'SHA256SUMS.txt').write_text(digest+'  '+path.name+'\n',encoding='utf-8')
    print(path.name, path.stat().st_size, 'bytes')
    print('SHA256',digest)

if __name__=='__main__': build()
