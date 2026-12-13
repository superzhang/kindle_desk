"""内置诗词库：唐诗三百首、宋词三百首的整首文本，每天一首。

和 poetry.py 的联网「今日诗词」是两路：那个接口每次只给一首诗里的一句，屏上从来不是
一首完整的诗；这里是随程序自带的 poems.json（见 scripts/build_poems.py），不联网，整首上屏。

第 N 天取第 N % 总数 那首，顺序靠固定种子打乱过，唐宋混着轮，过零点自动换。
手机页的「换一首」在当天往后顺，第二天回到按日期排的那首。词库读不到就返回 None，
调用方按「这一路今天没有内容」处理，看板照常运行。
"""
import json
import os
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIBRARY = ROOT / 'poems.json'
_CACHE = {}   # 词库路径 → 读进来的诗；按路径分开记，测试里换一份词库不会拿到上一份的缓存
_LOCK = threading.Lock()


def load(path=LIBRARY, refresh=False):
    """读一次留在内存里；文件缺失或损坏都当空库，不拖垮看板。"""
    key = str(path)
    if refresh or key not in _CACHE:
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            rows = [row for row in data.get('poems', []) if isinstance(row, list) and len(row) == 3
                    and all(isinstance(part, str) and part for part in row)]
        except (OSError, ValueError, AttributeError):
            rows = []
        _CACHE[key] = tuple(rows)
    return _CACHE[key]


def count(path=LIBRARY):
    return len(load(path))


def skip_path(root):
    """「换一首」的记录放在数据目录：root 既可以是程序目录，也可以直接是 data 目录。"""
    root = Path(root)
    return (root if root.name == 'data' else root / 'data') / 'anthology-skip.json'


def skip(root, day):
    """当天被顺过几次；不是当天的记录不算。"""
    if isinstance(day, datetime):
        day = day.date()
    try:
        data = json.loads(skip_path(root).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict) or data.get('date') != day.isoformat():
        return 0
    try:
        return max(0, int(data.get('skip', 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def pick(root, day, path=LIBRARY):
    """当天那一首：dict(题目, 作者, 正文, 署名, 第几首, 共几首, 今天顺过几次)；空库返回 None。"""
    if isinstance(day, datetime):
        day = day.date()
    rows = load(path)
    if not rows:
        return None
    skipped = skip(root, day)
    index = (day.toordinal() + skipped) % len(rows)
    title, author, text = rows[index]
    return dict(title=title, author=author, text=text, label=author + '《' + title + '》',
                index=index, total=len(rows), skipped=skipped)


def bump(root, day, path=LIBRARY):
    """手机上的「换一首」：当天往后顺一首。返回新的那一首，空库返回 None。"""
    if isinstance(day, datetime):
        day = day.date()
    rows = load(path)
    if not rows:
        return None
    target = skip_path(root)
    temporary = target.with_suffix('.tmp')
    with _LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open('w', encoding='utf-8', newline='\n') as output:
            json.dump(dict(date=day.isoformat(), skip=skip(root, day) + 1), output, ensure_ascii=False, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(str(temporary), str(target))
        try:
            os.chmod(str(target), 0o600)
        except OSError:
            pass
        return pick(root, day, path)
