"""RSS / Atom 订阅：只存源地址，抓取与解析都用标准库，不引入第三方依赖。

给人看的字段统一成和新闻一致的形状：name / content / url / time / source，这样
列表、详情页、点击判定都能直接复用，不用为订阅再写一套渲染。
"""
import re
import ssl
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

MAX_FEEDS = 8
MAX_PER_FEED = 8
MAX_BYTES = 512 * 1024
MAX_AGE = 7 * 86400
TZ = timezone(timedelta(hours=8))
ATOM = '{http://www.w3.org/2005/Atom}'


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript', 'iframe'):
            self.hidden.append(tag)
        elif not self.hidden and tag in ('br', 'p', 'div', 'li'):
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in ('p', 'div', 'li'):
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value, limit=600):
    if not isinstance(value, str):
        return ''
    parser = _Text()
    try:
        parser.feed(value)
    except Exception:
        return ''
    return ' '.join(''.join(parser.parts).split())[:limit]


def _link(url):
    url = str(url or '').strip()
    return url if url.startswith(('http://', 'https://')) else ''


def valid_url(url):
    return _link(url)


def normalize(rows):
    out = []
    if not isinstance(rows, list):
        return out
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        identity = str(row.get('id') or '')
        if not re.fullmatch(r'[a-f0-9]{6,16}', identity) or identity in seen:
            continue
        url = _link(row.get('url'))
        if not url:
            continue
        name = ' '.join(str(row.get('name') or '').split())[:40] or url.split('//')[-1][:40]
        seen.add(identity)
        out.append(dict(id=identity, name=name, url=url[:300]))
        if len(out) >= MAX_FEEDS:
            break
    return out


def _stamp(text):
    text = str(text or '').strip()
    if not text:
        return 0
    try:
        return int(parsedate_to_datetime(text).timestamp())
    except (TypeError, ValueError, IndexError):
        pass
    for pattern, default_tz in (('%Y-%m-%dT%H:%M:%S%z', None), ('%Y-%m-%dT%H:%M:%SZ', timezone.utc), ('%Y-%m-%d %H:%M:%S', TZ)):
        try:
            parsed = datetime.strptime(text, pattern)
            if parsed.tzinfo is None and default_tz is not None:
                parsed = parsed.replace(tzinfo=default_tz)
            return int(parsed.timestamp())
        except ValueError:
            continue
    return 0


def parse(payload, source):
    """把 RSS 2.0 / Atom 都摊平成同一份条目列表。"""
    root = ET.fromstring(payload)
    items = []
    rows = root.iter('item')
    if next(root.iter('item'), None) is None:
        if next(root.iter(ATOM + 'entry'), None) is not None:
            rows = root.iter(ATOM + 'entry')
        elif next(root.iter('entry'), None) is not None:
            rows = root.iter('entry')
    for node in rows:
        def text(tag):
            found = node.find(tag)
            if found is None:
                found = node.find(ATOM + tag)
            return found if found is not None else None

        title_node = text('title')
        title = plain(title_node.text if title_node is not None else '', 160)
        link = ''
        link_node = text('link')
        if link_node is not None:
            link = _link(link_node.text) or _link(link_node.get('href'))
        if not link:
            for candidate in node.findall(ATOM + 'link'):
                if candidate.get('href'):
                    link = _link(candidate.get('href'))
                    break
        summary = ''
        for tag in ('description', 'summary', 'content'):
            node_value = text(tag)
            if node_value is not None:
                summary = plain(''.join(node_value.itertext()), 600)
                if summary:
                    break
        when = 0
        for tag in ('pubDate', 'published', 'updated', 'date'):
            node_value = text(tag)
            if node_value is not None and node_value.text:
                when = _stamp(node_value.text) or when
                if when:
                    break
        if not title or not link:
            continue
        items.append(dict(name=title, content=(title + '\n' + summary) if summary else title,
                          url=link[:400], time=when or int(datetime.now(TZ).timestamp()),
                          source=source[:40], rss=True))
        if len(items) >= MAX_PER_FEED:
            break
    return items


def fetch(root, source, url, timeout=15):
    context = ssl.create_default_context(cafile=str(root / 'assets' / 'cacert.pem'))
    request = urllib.request.Request(url, headers={
        'User-Agent': 'KindleDesk/1.0 (+rss)', 'Accept': 'application/rss+xml, application/xml, text/xml'})
    with urllib.request.urlopen(request, context=context, timeout=timeout) as response:
        payload = response.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError('订阅内容过大。')
    return parse(payload, source)
