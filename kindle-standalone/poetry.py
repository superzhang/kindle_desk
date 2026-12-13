"""今日诗词：联网取一条古诗文，按天缓存。

待机时天气、新闻、室内环境那几个循环都会挂起，所以这里不做「每次重绘都请求」，
而是走「每天取一条 → 写 data/poetry-cache.json → 渲染只读缓存」：有网时拿到的是
真正的今日诗词，没网或首日就退回内置名言，待机屏上不会出现空格子。

接口是 https://v1.jinrishici.com/all.json（今日诗词），免令牌，HTTP/HTTPS 都通，
返回 content/origin/author/category 四个字段。同一天只取一次，除非用户点「换一句」。
"""
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

URL = 'https://v1.jinrishici.com/all.json'
# 测试用：指向本地桩服务，别去打扰线上接口。
URL_ENV = 'KINDLE_POETRY_URL'
TIMEOUT = 8
# 只防接口返回整页错误文本之类的异常内容。以前硬截到 60 字，是因为那时只有一行可放；
# 现在待机屏是多行排版，这个长度以内都能整句放下，再截就是把诗砍成半句。
MAX_LEN = 400
USER_AGENT = 'kindle-desk/1.0'
# 待机屏是每天第一眼看到的东西，悼亡、挽歌这类先跳过（最多再要两次，见 app.refresh_poetry）。
# 只拦明显不合适的，不按情绪筛——否则「愁」「孤」这类好句也被误伤。
SKIP = ('悼', '挽', '墓', '棺', '尸', '祭', '哭', '丧', '殇')


def url():
    return os.environ.get(URL_ENV) or URL


def cache_path(root):
    """缓存文件位置。root 既可以是程序目录，也可以直接是 data 目录（测试里常用后者）。"""
    root = Path(root)
    return (root if root.name == 'data' else root / 'data') / 'poetry-cache.json'


def _clean(value, limit=MAX_LEN):
    """压平空白、去掉控制字符，长度只设一个防异常的上限（见 MAX_LEN）。"""
    text = ''.join(char for char in str(value or '') if char >= ' ' or char == '\t')
    return ' '.join(text.split())[:limit]


def _today():
    return date.today().isoformat()


def _opener(root):
    # 设备上没有代理，但开发机上 urllib 会读 http_proxy，把请求丢给代理变成 502。
    handlers = [urllib.request.ProxyHandler({})]
    cafile = Path(root) / 'assets' / 'cacert.pem' if root else None
    try:
        context = ssl.create_default_context(cafile=str(cafile)) if cafile and cafile.is_file() else ssl.create_default_context()
    except (OSError, ssl.SSLError):
        context = ssl.create_default_context()
    handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers)


def fetch(root=None, timeout=TIMEOUT):
    """取一条诗词；网络失败、状态码异常、返回不是诗，都抛异常由调用方兜底。"""
    request = urllib.request.Request(url(), headers={'User-Agent': USER_AGENT})
    try:
        with _opener(root).open(request, timeout=timeout) as response:
            raw = response.read(64 * 1024).decode('utf-8', errors='replace')
    except urllib.error.HTTPError as error:
        # 限流（429）也走这条：调用方只关心「今天没取到」，缓存保持原样。
        raise ValueError('诗词接口返回 %s。' % error.code)
    except (urllib.error.URLError, OSError):
        raise ValueError('连不上诗词接口。')
    try:
        data = json.loads(raw)
    except ValueError:
        raise ValueError('诗词接口返回的不是 JSON。')
    if not isinstance(data, dict):
        raise ValueError('诗词接口返回格式不对。')
    content = _clean(data.get('content'))
    if not content:
        raise ValueError('诗词接口没有返回诗句。')
    return dict(date=_today(), content=content,
                origin=_clean(data.get('origin'), 24), author=_clean(data.get('author'), 16),
                category=_clean(data.get('category'), 24), at=time.time())


def load(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    content = _clean(data.get('content'))
    if not content:
        return {}
    return dict(date=str(data.get('date') or ''), content=content,
                origin=_clean(data.get('origin'), 24), author=_clean(data.get('author'), 16),
                category=_clean(data.get('category'), 24), at=data.get('at') or 0)


def save(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as output:
        json.dump(payload, output, ensure_ascii=False, indent=2)
        output.flush()
        os.fsync(output.fileno())
    os.replace(str(temporary), str(path))
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass
    return payload


def label(payload):
    """作者 + 出处，例如「温庭筠《瑶瑟怨》」。缺哪个就省哪个。"""
    author = (payload or {}).get('author') or ''
    origin = (payload or {}).get('origin') or ''
    if author and origin:
        return author + '《' + origin + '》'
    return author or origin


def acceptable(payload):
    """内容是否适合放在待机屏上：语气过于哀悼的跳过，但不做别的价值判断。"""
    text = ((payload or {}).get('content') or '') + ((payload or {}).get('origin') or '') + ((payload or {}).get('category') or '')
    return not any(word in text for word in SKIP)


def cached(path, day=None):
    """只认当天的缓存，返回 (句子, 作者标签)；过期、损坏、缺失都返回 None。"""
    payload = load(path)
    if not payload:
        return None
    if payload.get('date') != (day or date.today()).isoformat():
        return None
    return payload['content'], label(payload)
