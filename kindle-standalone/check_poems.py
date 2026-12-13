"""整首诗词上屏的全量回归：诗库里的每一首 × 每一种待机版式，逐句画全、不出界、不压别的块。

判定不靠肉眼看图：临时接管 new_canvas，把画面上每段文字的实际墨迹范围、每条线和图形的范围记下来。
诗块里的文字（draw_quote_rows / draw_quote / draw_quote_complete 画的）按调用顺序接回去，必须和诗库
正文一字不差；诗的墨迹要落在版心留白里，和其余文字、分隔线、天气图形都不相交。

整库跑一遍约两分钟。用法：python check_poems.py
"""
import copy
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('KINDLE_SCREEN', '1072x1436')
# 「换一首」的记录在数据目录里；指向临时目录，别碰开发机上的真数据。
os.environ['KINDLE_DESK_DATA'] = tempfile.mkdtemp()

import anthology
import quotes
import renderer as ui
import store

TZ = ui.TZ
DAY = datetime(2026, 12, 9, 9, 30, tzinfo=TZ)
WEEKDAYS = tuple('一二三四五六日')
DAY_LABEL = re.compile(r'^(今天|\d{1,2}/\d{1,2})$')

STATE = {
    'weather': {
        'current': dict(temperature_2m=26.4, weather_code=2),
        'daily': dict(time=['2026-12-09', '2026-12-10'], weather_code=[2, 61],
                      temperature_2m_min=[18.2, 16.9], temperature_2m_max=[27.6, 24.2],
                      precipitation_probability_max=[10, 80]),
    },
    'weather_at': datetime(2026, 12, 9, 9, 5, tzinfo=TZ).isoformat(),
    'home': {
        'configured': True, 'error': '',
        'at': datetime(2026, 12, 9, 9, 11, tzinfo=TZ).timestamp(),
        'values': {
            'temp': {'ok': True, 'value': 28.0, 'unit': '°C', 'entity': 'sensor.t'},
            'humidity': {'ok': True, 'value': 38.5, 'entity': 'sensor.h'},
            'pm25': {'ok': True, 'value': 7.0, 'entity': 'sensor.p'},
        },
    },
}


def event(offset, clock, title):
    return dict(id='e%d' % offset, date=(DAY + timedelta(days=offset)).date().isoformat(),
                time=clock, title=title, note='')


EVENTS = [event(0, '09:30', '站会'), event(0, '14:00', '产品评审会'),
          event(1, '19:30', '和小林吃饭，顺便把下周的排期对一下'), event(3, '', '取快递'),
          event(5, '10:00', '牙医复诊'), event(8, '10:00', '季度复盘'),
          event(12, '21:00', '项目收尾材料整理与归档')]

BASE = dict(settings=dict(store.DEFAULT_SETTINGS), events=copy.deepcopy(EVENTS),
            countdowns=[dict(id='c1', title='春节', date='2027-02-06', note='')])

# 待机屏的全部八种组合：日历 × 日程 × 天气（室内环境一律开着，顶栏右侧才有东西）。
LAYOUTS = (
    ('方案A·有天气', dict(standby_calendar=False, standby_agenda=False, standby_weather=True)),
    ('方案A·无天气', dict(standby_calendar=False, standby_agenda=False, standby_weather=False)),
    ('紧凑日历·有天气', dict(standby_calendar=True, standby_agenda=False, standby_weather=True)),
    ('紧凑日历·无天气', dict(standby_calendar=True, standby_agenda=False, standby_weather=False)),
    ('日程·有天气', dict(standby_calendar=False, standby_agenda=True, standby_weather=True)),
    ('日程·无天气', dict(standby_calendar=False, standby_agenda=True, standby_weather=False)),
    ('日历+日程·有天气', dict(standby_calendar=True, standby_agenda=True, standby_weather=True)),
    ('日历+日程·无天气', dict(standby_calendar=True, standby_agenda=True, standby_weather=False)),
)

DEPTH = [0]   # 大于 0 表示此刻画的字属于诗块


def tag(name):
    """给画诗块的函数包一层，它们画出来的文字都记成「诗块里的字」。"""
    original = getattr(ui, name)

    def wrapper(*args, **kwargs):
        DEPTH[0] += 1
        try:
            return original(*args, **kwargs)
        finally:
            DEPTH[0] -= 1
    setattr(ui, name, wrapper)


class Recorder:
    """把每段文字的墨迹范围、每个图形的范围记成逻辑坐标，其余属性转给真正的绘图对象。"""

    def __init__(self, inner):
        self.inner = inner
        self.texts = []   # (锚点 x, 锚点 y, 文字, 墨迹范围, 字号px, 是不是诗块里的字)
        self.shapes = []  # 线、矩形、圆、多边形的范围
        self.lines = []   # 其中每条线的范围

    @staticmethod
    def _points(xy):
        return list(xy) if isinstance(xy[0], (list, tuple)) else list(zip(xy[::2], xy[1::2]))

    def _shape(self, xy):
        points = self._points(xy)
        self.shapes.append((min(p[0] for p in points), min(p[1] for p in points),
                            max(p[0] for p in points), max(p[1] for p in points)))

    def text(self, xy, text, **kwargs):
        face = kwargs.get('font')
        box = face.getbbox(str(text), anchor=kwargs.get('anchor')) if face else (0, 0, 0, 0)
        scale = ui.SCALE
        ink = (xy[0] + box[0] / scale, xy[1] + box[1] / scale, xy[0] + box[2] / scale, xy[1] + box[3] / scale)
        self.texts.append((xy[0], xy[1], str(text), ink, face.size if face else 0, DEPTH[0] > 0))
        return self.inner.text(xy, text, **kwargs)

    def line(self, xy, **kwargs):
        self._shape(xy)
        self.lines.append(self.shapes[-1])
        return self.inner.line(xy, **kwargs)

    def rectangle(self, xy, **kwargs):
        self._shape(xy)
        return self.inner.rectangle(xy, **kwargs)

    def rounded_rectangle(self, xy, **kwargs):
        self._shape(xy)
        return self.inner.rounded_rectangle(xy, **kwargs)

    def ellipse(self, xy, **kwargs):
        self._shape(xy)
        return self.inner.ellipse(xy, **kwargs)

    def polygon(self, xy, **kwargs):
        self._shape(xy)
        return self.inner.polygon(xy, **kwargs)

    def arc(self, xy, **kwargs):
        self._shape(xy)
        return self.inner.arc(xy, **kwargs)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def render(config, state=None, moment=DAY):
    """渲染一帧待机屏，返回文字录制器。"""
    box = {}
    original = ui.new_canvas

    def patched():
        image, draw = original()
        box['recorder'] = Recorder(draw)
        return image, box['recorder']

    ui.new_canvas = patched
    try:
        ui.render_screensaver(config, state or STATE, moment)
    finally:
        ui.new_canvas = original
    return box['recorder']


def config_with(**patch):
    config = copy.deepcopy(BASE)
    config['settings'].update(standby_home=True, standby_quote=True,
                              quote_src_motivation=False, quote_src_philosophy=False, quote_src_poetry=False)
    config['settings'].update(patch)
    return config


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def crosses(line, ink):
    """横线或竖线有没有从一段文字的墨迹中间穿过去（贴着上下沿不算）。"""
    x0, y0, x1, y1 = line
    if y0 == y1:
        return ink[1] < y0 < ink[3] and ink[0] < max(x0, x1) and min(x0, x1) < ink[2]
    if x0 == x1:
        return ink[0] < x0 < ink[2] and ink[1] < max(y0, y1) and min(y0, y1) < ink[3]
    return False


def tidy_frame(label, record):
    """整帧的通用检查：任意两段文字的墨迹不相交，横竖分隔线不穿过文字，文字不出屏。"""
    texts = [call for call in record.texts if call[2]]
    for call in texts:
        x0, y0, x1, y1 = call[3]
        assert 0 <= x0 and x1 <= 600 and 0 <= y0 and y1 <= 800, '%s：文字出了屏幕：%r 画在 (%.0f,%.0f)-(%.0f,%.0f)' % (label, call[2][:12], x0, y0, x1, y1)
    for index, a in enumerate(texts):
        for b in texts[index + 1:]:
            assert not overlaps(a[3], b[3]), '%s：两段文字压在一起：%r 与 %r' % (label, a[2][:12], b[2][:12])
    for call in texts:
        for line in record.lines:
            assert not crosses(line, call[3]), '%s：线穿过文字：%r' % (label, call[2][:12])


def quote_parts(record):
    """(正文的每段文字, 署名行)，都按调用顺序。"""
    body = [call for call in record.texts if call[5] and not call[2].startswith('——')]
    sign = [call for call in record.texts if call[5] and call[2].startswith('——')]
    return body, sign


def verify(text, record, signed=True, complete=True):
    """诗一字不差、不出界、诗块内部和别的块都不相交。返回 (正文文字, 署名行)。

    complete=False 只给超长段落用：画得全最好，截了就必须带省略号。
    """
    body, sign = quote_parts(record)
    shown = ''.join(call[2] for call in body)
    expected = ui.inline(text)
    if complete:
        assert shown == expected, '诗没画全：应有 %d 字，屏上 %d 字' % (len(expected), len(shown))
    else:
        assert shown == expected or shown.endswith('…') and expected.startswith(shown[:-1]), '超长段落截断后没有省略号'
    assert len(sign) == (1 if signed else 0), '署名行应有 %s行，实际 %d 行：%r' % ('一' if signed else '零', len(sign), [c[2] for c in sign])
    blocks = body + sign
    for call in blocks:
        x0, y0, x1, y1 = call[3]
        assert 30 <= x0 and x1 <= 570 and 0 <= y0 and y1 <= 745, '出界：%r 画在 (%.0f,%.0f)-(%.0f,%.0f)' % (call[2][:10], x0, y0, x1, y1)
    for index, a in enumerate(blocks):
        for b in blocks[index + 1:]:
            assert not overlaps(a[3], b[3]), '诗块里的字互相压住：%r 与 %r' % (a[2][:10], b[2][:10])
    others = [call for call in record.texts if not call[5] and call[1] < 750]
    for a in blocks:
        for b in others:
            assert not overlaps(a[3], b[3]), '诗压到了别的文字：%r 与 %r' % (a[2][:10], b[2][:12])
        for shape in record.shapes:
            assert not overlaps(a[3], shape), '诗压到了线或图形：%r 与 %r' % (a[2][:10], tuple(round(v) for v in shape))
    tidy_frame('', record)
    return body, sign


def others(record):
    return [call for call in record.texts if not call[5]]


def describe(patch, record, body):
    """这一帧把诗放在了哪一档：天气画法、日历留没留、日程留了几条。"""
    mine = others(record)
    calendar = any(call[2] in WEEKDAYS for call in mine)
    rows = sum(1 for call in mine if call[0] == 30 and DAY_LABEL.match(call[2]))
    if not patch['standby_calendar'] and not patch['standby_agenda']:
        if not patch['standby_weather']:
            return '没有天气·整块给诗'
        top = min(call[1] for call in body)
        for name, limit in (('大双栏天气', 440), ('紧凑天气带', 306), ('一行天气摘要', 190), ('整屏给诗', 150)):
            if top >= limit:
                return name
    if patch['standby_calendar'] and patch['standby_agenda'] and calendar:
        return '宽版一行放下'
    if patch['standby_calendar']:
        if calendar:
            return '月历留着'
        return '日历让位·留天气带' if patch['standby_weather'] else '日历让位'
    return ('日程 %d 条' % rows) + ('' if patch['standby_weather'] else '')


def main():
    for name in ('draw_quote_rows', 'draw_quote_complete', 'draw_quote'):
        tag(name)

    # 1. 词库本身没坏：条数对得上、没有重复、没有空白和校勘方括号
    poems = anthology.load()
    assert poems, '读不到内置诗库 poems.json'
    payload = json.loads(anthology.LIBRARY.read_text(encoding='utf-8'))
    assert payload.get('count') == len(poems), 'poems.json 的 count 是 %r，实际 %d 首' % (payload.get('count'), len(poems))
    assert payload.get('license') and 'MIT' in payload['license'] and 'JackeyGao' in payload['license'], 'poems.json 缺许可声明'
    seen = set()
    for title, author, text in poems:
        assert title and author and text, '有空题目、作者或正文的条目：%r' % ((title, author),)
        assert (author, text) not in seen, '重复收录：%s《%s》' % (author, title)
        seen.add((author, text))
        assert not re.search(r'[ \t\u3000\[\]]', text), '正文里有空白或方括号：%s《%s》' % (author, title)
    print('1 词库 %d 首：条数、许可、去重、正文干净 OK' % len(poems))

    # 2. 全量：每一首 × 每一种版式
    report = {name: Counter() for name, _ in LAYOUTS}
    smallest = {name: 999 for name, _ in LAYOUTS}
    original = ui.quote_of_day
    started = time.time()
    ui.quote_of_day = lambda day, source, selected, festivals: CURRENT
    try:
        for title, author, text in poems:
            label = author + '《' + title + '》'
            globals()['CURRENT'] = (text, label)
            for name, patch in LAYOUTS:
                record = render(config_with(**patch))
                try:
                    body, sign = verify(text, record)
                    # 署名是「——作者《题目》」；题目长过一行宽度时收尾加省略号（白居易、杜甫各有一首五十多字的题目）。
                    shown = sign[0][2]
                    assert shown in ('——' + label, '——' + author) or ('——' + label).startswith(shown[:-1]) and shown.endswith('…'), '署名不对：%r' % shown
                except AssertionError as error:
                    raise AssertionError('%s 在「%s」版式：%s' % (label, name, error))
                smallest[name] = min(smallest[name], round(min(call[4] for call in body) / ui.SCALE))
                report[name][describe(patch, record, body)] += 1
    finally:
        ui.quote_of_day = original
    print('2 全量 %d 首 × %d 种版式，用时 %.0f 秒，逐句画全、不出界、不压别的块 OK' % (len(poems), len(LAYOUTS), time.time() - started))
    for name, _patch in LAYOUTS:
        print('   %-14s 最小 %2d 号   %s' % (name, smallest[name], ' · '.join('%s %d' % (kind, report[name][kind]) for kind in sorted(report[name], key=lambda kind: -report[name][kind]))))

    # 3. 不是诗的一句话：一行排法放得下照旧；放不下也不再悄悄砍掉后半截，整句画全
    original = ui.quote_of_day
    sentence = '认识自己是一切智慧的开端，未经审视的人生不值得过，' * 3 + '愿你走得慢一些，也走得远一些。'
    assert len(ui.inline(sentence)) > 60
    ui.quote_of_day = lambda day, source, selected, festivals: (sentence, '苏格拉底')
    try:
        for name, patch in LAYOUTS:
            verify(sentence, render(config_with(**patch)))
    finally:
        ui.quote_of_day = original
    print('3 一句话的长名言在每种版式都整句画全 OK')

    # 4. 没有署名的句子：不画署名行，正文照样完整
    original = ui.quote_of_day
    ui.quote_of_day = lambda day, source, selected, festivals: (poems[0][2], '')
    try:
        for name, patch in LAYOUTS:
            verify(poems[0][2], render(config_with(**patch)), signed=False)
    finally:
        ui.quote_of_day = original
    print('4 没有署名时只画正文 OK')

    # 5. 超长段落（诗库里不收）：允许截断，但必须带省略号，并且不出界、不压别的块
    original = ui.quote_of_day
    huge = '。'.join('%s第%d句的内容是这样写的' % (poems[index % len(poems)][1], index) for index in range(160)) + '。'
    ui.quote_of_day = lambda day, source, selected, festivals: (huge, '测试')
    try:
        for name, patch in LAYOUTS:
            try:
                verify(huge, render(config_with(**patch)), complete=False)
            except AssertionError as error:
                raise AssertionError('超长段落在「%s」版式：%s' % (name, error))
    finally:
        ui.quote_of_day = original
    print('5 超长段落带省略号截断，不出界、不压别的块 OK')

    # 5b. 长度扫描：单行的、多行的，从一行放得下到放不下，逐档把边界都过一遍
    unit = '天地玄黄，宇宙洪荒。'
    for count in (1, 12, 30, 50, 60, 61, 70, 80, 90, 100, 110, 120, 140, 160, 180, 200, 220, 240, 260, 300, 400):
        for text in ((unit * 40)[:count].rstrip('，。') or '天。',
                     '\n'.join('第%d行是一句完整的话' % (index + 1) for index in range(count // 10 or 1))):
            ui.quote_of_day = lambda day, source, selected, festivals, hit=(text, '测试'): hit
            for name, patch in LAYOUTS:
                try:
                    verify(text, render(config_with(**patch)), complete=False)
                except AssertionError as error:
                    raise AssertionError('%d 字在「%s」版式：%s' % (count, name, error))
    ui.quote_of_day = original
    print('5b 单行、多行文本从 1 到 400 字逐档扫描 OK')

    # 6. 走真实取词链路（quotes.quote_of_day 按日期取词库）：连续两周、每种版式都整首上屏
    for offset in range(14):
        moment = DAY + timedelta(days=offset)
        text, label = quotes.quote_of_day(moment.date(), ['anthology'], [], {})
        assert text and label, '整首诗词这一路没取到内容：%s' % moment.date()
        for name, patch in LAYOUTS:
            try:
                verify(text, render(config_with(quote_src_anthology=True, **patch), moment=moment))
            except AssertionError as error:
                raise AssertionError('%s 在「%s」版式（%s）：%s' % (label, name, moment.date(), error))
    print('6 按日期取词库，连续 14 天 × %d 种版式整首上屏 OK' % len(LAYOUTS))
    print('OK 全部通过')


if __name__ == '__main__':
    main()
