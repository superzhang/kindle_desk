"""倒数日数据：存在 agenda.json 的 countdowns 字段里，随其他内容一起备份。

只做纯函数，不碰文件；读写交给 store，渲染交给 renderer。
"""
import re
from datetime import date, datetime

MAX_ITEMS = 12
MAX_TITLE = 40
MAX_NOTE = 60
DATE_RE = re.compile(r'\d{4}-\d{2}-\d{2}')


def _clean(value, limit):
    return ' '.join(str(value or '').split())[:limit]


def normalize(rows):
    """把未知来源的列表洗成可用条目，坏数据直接丢掉而不是让整页崩掉。"""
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
        try:
            when = datetime.strptime(str(row.get('date') or ''), '%Y-%m-%d').date()
        except ValueError:
            continue
        title = _clean(row.get('title'), MAX_TITLE)
        if not title:
            continue
        seen.add(identity)
        out.append(dict(id=identity, title=title, date=when.isoformat(), note=_clean(row.get('note'), MAX_NOTE)))
        if len(out) >= MAX_ITEMS:
            break
    return out


def ordered(rows, today=None):
    """按「离今天最近」排序：今天与未来升序，已过去的排后面。"""
    today = today or date.today()
    items = []
    for row in normalize(rows):
        when = datetime.strptime(row['date'], '%Y-%m-%d').date()
        items.append(dict(row, days=(when - today).days))
    items.sort(key=lambda item: (item['days'] < 0, abs(item['days'])))
    return items


def label(days):
    if days == 0:
        return '就是今天'
    if days > 0:
        return '还有 %d 天' % days
    return '已过 %d 天' % -days


def short(days):
    if days == 0:
        return '今天'
    return ('%d 天' % days) if days > 0 else ('-%d 天' % -days)
