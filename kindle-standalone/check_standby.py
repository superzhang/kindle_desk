"""待机画面「只留日历与名言」模式的回归：设置项能存能清 + 两种版式的绘制内容。

判定方式不靠肉眼看图：临时接管 new_canvas，把画面上每一段文字连同坐标记下来，
再断言宽版画了「今日及以后」、紧凑版没画，名言在紧凑版里换到居中大字的位置。
"""
import copy, os, sys, tempfile, threading, urllib.error, urllib.parse, urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('KINDLE_SCREEN', '1072x1436')

import app as application
import renderer as ui
import store
from store import atomic_json

TZ = ui.TZ

ENV_STATE = {
    'weather': {
        'current': dict(temperature_2m=26.4, weather_code=2),
        'daily': dict(time=['2026-12-06', '2026-12-07'], weather_code=[2, 61],
                      temperature_2m_min=[18.2, 16.9], temperature_2m_max=[27.6, 24.2],
                      precipitation_probability_max=[10, 80]),
    },
    'weather_at': datetime(2026, 12, 6, 20, 5).isoformat(),
    'home': {
        'configured': True, 'error': '',
        'at': datetime(2026, 12, 6, 20, 11, tzinfo=TZ).timestamp(),
        'values': {
            'temp': {'ok': True, 'value': 28.0, 'unit': '°C', 'entity': 'sensor.t'},
            'humidity': {'ok': True, 'value': 38.5, 'entity': 'sensor.h'},
            'pm25': {'ok': True, 'value': 7.0, 'entity': 'sensor.p'},
        },
    },
}

EVENTS = [
    dict(id='a1', date='2026-12-06', time='14:00', title='产品评审会', note=''),
    dict(id='a2', date='2026-12-08', time='19:30', title='和小林吃饭', note=''),
]

BASE = dict(settings=dict(store.DEFAULT_SETTINGS), events=copy.deepcopy(EVENTS),
            countdowns=[dict(id='c1', title='春节', date='2027-02-06', note='')])


class Recorder:
    """把 text() 调用记下来，其余属性直接转给真正的绘图对象。"""

    def __init__(self, inner):
        self.inner = inner
        self.calls = []
        self.rects = []

    def rectangle(self, xy, **kwargs):
        self.rects.append(tuple(xy))
        return self.inner.rectangle(xy, **kwargs)

    def text(self, xy, text, **kwargs):
        size = getattr(kwargs.get('font'), 'size', None)
        self.calls.append((round(xy[0]), round(xy[1]), str(text), kwargs.get('anchor'), size))
        return self.inner.text(xy, text, **kwargs)

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def find(self, needle):
        return [call for call in self.calls if needle in call[2]]


def render(config, moment=None, extra_state=None):
    """渲染一帧并返回 (image, 文字录制器)。"""
    box = {}
    original = ui.new_canvas

    def patched():
        image, draw = original()
        box['recorder'] = Recorder(draw)
        return image, box['recorder']

    ui.new_canvas = patched
    try:
        state = dict(battery=62, battery_at=datetime(2026, 12, 6, 20, 5).isoformat())
        state.update(extra_state or {})
        image = ui.render_screensaver(config, state,
                                      moment or datetime(2026, 12, 6, 20, 5, tzinfo=TZ))
    finally:
        ui.new_canvas = original
    return image, box['recorder']


def config_with(**patch):
    config = copy.deepcopy(BASE)
    config['settings'].update(patch)
    return config


def build_server():
    root = Path(tempfile.mkdtemp())
    (root / 'data').mkdir()
    atomic_json(root / 'data' / 'agenda.json',
                dict(token='c' * 32, revision=0, city='北京', events=[], todos=[], settings={}))
    application_ = application.Application(root)
    server = ThreadingHTTPServer(('127.0.0.1', 0), application_.handler())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return application_, server, 'http://127.0.0.1:%d' % server.server_address[1]


def main():
    application_, server, base = build_server()
    prefix = '/' + application_.token
    csrf = application_.csrf

    def get_page(path):
        with urllib.request.urlopen(base + path, timeout=10) as response:
            return response.status, response.read().decode('utf-8')

    def submit(**values):
        payload = dict(csrf=csrf, revision=str(application_.store.read()['revision']))
        payload.update(values)
        body = urllib.parse.urlencode(payload, doseq=True).encode()
        request = urllib.request.Request(base + prefix + '/manage-action', data=body, method='POST')
        request.add_header('Content-Type', 'application/x-www-form-urlencoded')
        opener = urllib.request.build_opener(urllib.request.HTTPRedirectHandler())
        try:
            with opener.open(request, timeout=10) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    # 1. 手机设置页出现待机显示项的勾选组，默认五项全开
    status, html = get_page(prefix + '/settings')
    assert status == 200, status
    assert 'name="standby_shown"' in html, '设置页缺少待机显示项勾选组'
    for label in ('日历', '每日一句', '今日及以后', '天气', '室内环境'):
        assert label in html, '勾选项缺少「%s」' % label
    defaults = application_.store.read()['settings']
    for key in ('standby_calendar', 'standby_quote', 'standby_agenda', 'standby_weather', 'standby_home'):
        assert defaults[key] is True, '默认应勾选 %s，实际 %r' % (key, defaults[key])
    print('1 设置页出现待机显示勾选组，默认五项全开 OK')

    # 2. 勾选组能存能清：只勾两项时其余必须关闭；一个都不勾也要能存成「全不显示」
    assert submit(action='settings', standby_shown_present='1',
                  standby_shown=['calendar', 'quote']) == 200
    saved = application_.store.read()['settings']
    assert saved['standby_calendar'] is True and saved['standby_quote'] is True, '勾了的没存上'
    assert saved['standby_agenda'] is False and saved['standby_weather'] is False and saved['standby_home'] is False, '没勾的应当关闭'
    assert submit(action='settings', standby_shown_present='1') == 200
    cleared = application_.store.read()['settings']
    assert not any(cleared[key] for key in ('standby_calendar', 'standby_quote', 'standby_agenda', 'standby_weather', 'standby_home')), '一个都不勾应全部关闭'
    # 恢复全开，后面的版式测试按默认组合走
    assert submit(action='settings', standby_shown_present='1',
                  standby_shown=['calendar', 'quote', 'agenda', 'weather', 'home']) == 200
    print('2 勾选组可存可清，全不勾也能保存 OK')

    # 3. 默认（显示日程）版式：还在画「今日及以后」，名言是一行小字挨着日期；顶部不再画电量
    image, record = render(config_with(quote_src_motivation=False, quote_src_philosophy=True))
    assert record.find('今日及以后'), '宽版应该画今日及以后'
    assert record.find('项'), '宽版应该画条数'
    assert not record.find('电量') and not record.find('62%'), '待机顶部不应再画电量：%r' % [c[2] for c in record.calls]
    quotes = [call for call in record.calls if call[2].startswith('——')]
    assert quotes and quotes[0][1] == 92, '宽版名言基线应上移到 92，实际 %r' % quotes[:1]
    _, sleep_rec = render(config_with(quote_src_motivation=False, quote_src_philosophy=True),
                          extra_state=dict(system_sleep=True))
    assert sleep_rec.find('电源键唤醒') and not sleep_rec.find('电量'), '系统休眠页脚不应再提电量'
    print('3 宽版仍画「今日及以后」，顶部去电量且整体上移 OK')

    # 4. 紧凑版：不画日程区，名言换到居中的大字位置（x=300，顶端上移到 86）
    image, record = render(config_with(standby_agenda=False, quote_src_motivation=False, quote_src_philosophy=True,
                                       quote_authors='kongzi'))
    assert not record.find('今日及以后'), '紧凑版不该再画今日及以后'
    assert not record.find(' 项'), '紧凑版不该再画条数'
    body = [call for call in record.calls if call[1] == 86 and call[3] == 'mt']
    assert body, '紧凑版名言应该居中起始于 y=86，实际 %r' % record.calls[:6]
    assert all(call[0] == 300 for call in body), '名言该水平居中到 300，实际 %r' % body
    author = [call for call in record.calls if call[2].startswith('——')]
    assert author and author[0][0] == 300 and author[0][1] > 116, '作者应居中排在名言下方：%r' % author
    print('4 紧凑版只留日历与名言，名言上移并居中放大 OK（%s）' % body[0][2])

    # 5. 名言也关掉时，紧凑版只剩日历，不能留下空洞的横线
    image, record = render(config_with(standby_agenda=False, quote_enabled=False))
    assert not record.find('今日及以后') and not record.find('——'), '关掉名言后不该再有作者行'
    print('5 紧凑版同时关名言只留日历 OK')

    # 6. 一整年逐月出帧：4/5/6 周的月份都不能炸，格子不能越出画布
    for month in range(1, 13):
        for mode in (True, False):
            moment = datetime(2027, month, 15, 9, 0, tzinfo=TZ)
            image, record = render(config_with(standby_agenda=mode), moment)
            assert image.size == (1072, 1436), image.size
            # 格子是按 top/bottom 均分的，底线必须落在预留位置，不能压到页脚
            cells = [rect for rect in record.rects if rect[2] - rect[0] == 77]
            assert cells, '%d 月 mode=%s 没画出日历格' % (month, mode)
            floor = 517 if mode else 736
            tallest = max(rect[3] for rect in cells)
            assert tallest <= floor, '%d 月 mode=%s 最后一格压到 %d，应不超过 %d' % (month, mode, tallest, floor)
            assert min(rect[1] for rect in cells) >= 120, '%d 月 mode=%s 网格顶到了头部' % (month, mode)
    print('6 全年 12 个月 × 两种版式出帧 OK')

    # 7. 环境带：天气 + 室内各一块，都带采样时刻；开关默认打开，但没有数据时不能画空带
    config = config_with(standby_agenda=False, standby_weather=True, standby_home=True)
    image, record = render(config)
    assert not record.find('室内'), '没有传感器数据时不该显示室内环境'
    assert not record.find('更新'), '没有数据时不该显示环境带时间戳'

    _, record = render(config_with(standby_agenda=False, standby_weather=True, standby_home=True),
                       extra_state=ENV_STATE)
    assert record.find('今天 18°~28°'), '左栏应是今天的高低与采样时刻：%r' % [call[2] for call in record.calls]
    assert record.find('明天 17°~24°'), '右栏应是明天的高低温'
    assert record.find('降水 80%'), '明天要给降水概率'
    assert record.find('多云') and record.find('雨'), '今天/明天各自的天气词都要有'
    home_line = [call for call in record.calls if call[2].startswith('室内')]
    assert home_line and home_line[0][1] < 60, '室内环境应上移到顶栏右侧（y<60），实际 %r' % home_line[:1]
    assert '…' not in home_line[0][2], '去掉电量后顶栏空间充裕，室内环境不该被截断：%r' % home_line[:1]
    print('7 开启天气与室内后左今天右明天、室内上移顶栏且不截断 OK')

    # 8. 只开天气或只开室内，另一块不能偷偷冒出来
    _, record = render(config_with(standby_agenda=False, standby_weather=True, standby_home=False),
                       extra_state=ENV_STATE)
    assert record.find('多云') and not record.find('室内'), '只开天气时不该出现室内'
    _, record = render(config_with(standby_agenda=False, standby_weather=False, standby_home=True),
                       extra_state=ENV_STATE)
    assert record.find('室内') and not record.find('多云'), '只开室内时不该出现天气带'
    cells = [rect for rect in record.rects if rect[2] - rect[0] == 77]
    assert max(rect[3] for rect in cells) == 736, '只有室内单行时不该压缩日历'
    print('8 单独开启天气或室内互不串台 OK')

    # 9. 开了但没有数据时不画空带子，日历也不能莫名缩短
    image, record = render(config_with(standby_agenda=False, standby_weather=True, standby_home=True))
    assert not record.find('室内') and not record.find('多云'), '没数据不该画带子'
    cells = [rect for rect in record.rects if rect[2] - rect[0] == 77]
    assert max(rect[3] for rect in cells) == 736, '没有环境带时日历应撑到底部'
    print('9 没有天气/室内数据时不画空带子 OK')

    # 10. 有带子时宽版日程从 3 条减到 2 条，且都在日历下方
    _, record = render(config_with(standby_agenda=True, standby_weather=True, standby_home=True),
                       extra_state=ENV_STATE)
    cells = [rect for rect in record.rects if rect[2] - rect[0] == 77]
    grid_bottom = max(rect[3] for rect in cells)
    assert grid_bottom <= 602, '宽版日历应停在 602 以内，实际 %d' % grid_bottom
    rows = sorted({call[1] for call in record.calls
                   if call[2] in ('产品评审会', '和小林吃饭', '交季度报表')
                   and call[1] > grid_bottom})
    assert len(rows) == 2, '带子占了位置，宽版日程只该留两条，实际 %r' % rows
    assert min(rows) > grid_bottom, '日程必须落在日历下方'
    _, record = render(config_with(standby_agenda=False, standby_weather=True, standby_home=True),
                       extra_state=ENV_STATE)
    cells = [rect for rect in record.rects if rect[2] - rect[0] == 77]
    assert 715 <= max(rect[3] for rect in cells) <= 736, '紧凑版有天气带时日历应在底栏上方居中填满，实际 %d' % max(rect[3] for rect in cells)
    print('10 有天气带时宽版日程减到两条、紧凑版日历仍填满底部 OK')

    # 11. 天气在日历上方，且模块整体放大；日历格子压到日程版那个量级
    for month in (12, 1, 5):
        _, record = render(config_with(standby_agenda=False, standby_weather=True, standby_home=True),
                           moment=datetime(2027, month, 15, 20, 5, tzinfo=TZ), extra_state=ENV_STATE)
        cells = [rect for rect in record.rects if rect[2] - rect[0] == 77]
        grid_top = min(rect[1] for rect in cells)
        band = [call for call in record.calls if call[2] in ('26°', '24°')]
        assert len(band) == 2, '%d 月天气两块都该画，实际 %r' % (month, [c[2] for c in record.calls])
        assert all(call[1] < grid_top for call in band), '%d 月天气应在日历上方' % month
        assert max(call[1] for call in band) <= 180, '%d 月天气带该上移顶在日期行下面，实际 %r' % (month, [c[1] for c in band])
        assert max(call[4] for call in band) >= round(58 * ui.SCALE) - 1, '%d 月天气数字应放大到 58 号，实际字号 %r' % (month, [c[4] for c in band])
        tallest = max(rect[3] - rect[1] for rect in cells)
        assert 56 <= tallest <= 80, '%d 月格子高度应在 56~80，实际 %d' % (month, tallest)
        assert max(rect[3] for rect in cells) <= 738, '%d 月日历压到页脚了，实际 %d' % (month, max(rect[3] for rect in cells))
    print('11 紧凑版天气上移并进一步放大、格子收到 56~80 OK')

    # 12. 宽版（有日程）同样把天气放在日历上方并放大
    for month in (12, 1, 5):
        _, record = render(config_with(standby_agenda=True, standby_weather=True, standby_home=True),
                           moment=datetime(2027, month, 15, 20, 5, tzinfo=TZ), extra_state=ENV_STATE)
        cells = [rect for rect in record.rects if rect[2] - rect[0] == 77]
        grid_top = min(rect[1] for rect in cells)
        band = [call for call in record.calls if call[2] in ('26°', '24°')]
        assert band and all(call[1] < grid_top for call in band), '%d 月宽版天气应在日历上方' % month
        assert max(call[4] for call in band) >= round(56 * ui.SCALE) - 1, '%d 月宽版天气数字应放大到 56 号，实际字号 %r' % (month, [c[4] for c in band])
        assert max(rect[3] for rect in cells) <= 602, '%d 月宽版日历压到日程区了' % month
        heads = [call for call in record.calls if call[2] == '今日及以后']
        assert heads and heads[0][1] > max(rect[3] for rect in cells), '%d 月「今日及以后」应在日历下方' % month
    print('12 宽版天气上移并放大、日程区跟着排布 OK')

    # 13. 句子不许砍：两行以内照旧；更长的按句断行并留着日历；连 16 号都排不下才让日历让位
    poem = ('秋晚佳晨重物华，高台复帐驻鸣笳。邃阁清尊留客久，层城画角警霜多。'
            '疏林小彴高通马，浅水残阳细度鸦。白发更堪时节换，黄花长负岁寒花。')
    longer = '\n'.join('第%d联的上句写在这里，下句也写在这里。' % number for number in range(1, 13))
    original = ui.quote_of_day
    try:
        ui.quote_of_day = lambda *args, **kwargs: (poem, '宋祁《九日置酒》')
        _, record = render(config_with(standby_agenda=False, standby_weather=True, standby_home=True),
                           extra_state=ENV_STATE)
        _, bare = render(config_with(standby_agenda=False, standby_weather=False, standby_home=False),
                         extra_state=ENV_STATE)
        ui.quote_of_day = lambda *args, **kwargs: (longer, '测试《长诗》')
        _, yielded = render(config_with(standby_agenda=False, standby_weather=True, standby_home=True),
                            extra_state=ENV_STATE)
    finally:
        ui.quote_of_day = original
    _, short = render(config_with(standby_agenda=False, quote_src_motivation=False, quote_src_philosophy=True), extra_state=ENV_STATE)

    def cells(rec):
        return [rect for rect in rec.rects if rect[2] - rect[0] == 77]
    drawn = sorted([call for call in record.calls if call[2] in poem and call[3] == 'mt'], key=lambda call: call[1])
    assert ''.join(call[2] for call in drawn) == poem, '长句要一字不漏，实际 %r' % [call[2] for call in drawn]
    assert len(drawn) == 4 and all(call[2].endswith('。') for call in drawn), \
        '八句诗应按联排成四行、一行一联，不从句子中间折断，实际 %r' % [call[2] for call in drawn]
    assert cells(record) and cells(bare), '四行的诗排得下，有没有天气都应该留着日历'
    assert not [call for call in record.calls if '…' in call[2]], '不该出现省略号'
    author = [call for call in record.calls if call[2].startswith('——')]
    assert author and author[0][1] > drawn[-1][1], '作者应排在最后一行诗下面：%r' % author[:1]
    band = [call for call in record.calls if call[2] in ('26°', '24°')]
    assert band and max(call[1] for call in band) < drawn[0][1], '诗应在天气带下方，不能压上去'
    assert drawn[0][1] >= 212, '诗的首行应落在天气带下面，实际 %d' % drawn[0][1]
    assert min(rect[1] for rect in cells(record)) > author[0][1] + 27, '日历要排在诗块下面'
    assert max(rect[3] for rect in cells(record)) <= 738, '留着诗的日历不能压到页脚'
    # 连 16 号都排不下的长诗：日历整块让位，天气带还留着，诗一字不漏
    shown = sorted([call for call in yielded.calls if call[2] in longer and call[3] == 'mt'], key=lambda call: call[1])
    assert ''.join(call[2] for call in shown) == longer.replace('\n', ''), '让位后的长诗要一字不漏'
    assert not cells(yielded), '排不下的长诗，日历该整块让位'
    assert [call for call in yielded.calls if call[2] in ('26°', '24°')], '日历让位后天气带还留着'
    assert yielded.find('省电待机') and not yielded.find('省电日历'), '没画日历时页脚应是省电待机'
    assert cells(short), '两行以内的名言仍应保留日历'
    assert short.find('省电日历'), '画了日历时页脚应是省电日历'
    print('13 长句按句断行并留着日历，排不下才让日历让位，一字不漏 OK（%d 行）' % len(drawn))

    # 14. 日历/待办/句子任意组合：关哪块就少哪块，剩下的重新排版且不越界
    _, record = render(config_with(standby_calendar=False, standby_agenda=True, standby_quote=True,
                                   standby_weather=False, standby_home=False))
    assert not [rect for rect in record.rects if rect[2] - rect[0] == 77], '关掉日历后不该再画格子'
    assert record.find('今日及以后'), '关掉日历但留着待办时应画日程'
    assert not record.find('2026年12月'), '没有日历时不该再画月名'
    date_calls = [call for call in record.calls if call[2].startswith('今天 ')]
    assert date_calls and date_calls[0][1] == 18, '无日历时日期行应顶到 y=18，实际 %r' % date_calls[:1]
    rows = sorted(call[1] for call in record.calls if call[2] in ('产品评审会', '和小林吃饭'))
    assert len(rows) == 2, '两条日程都要在，实际 %r' % rows
    assert max(rows) + 35 < 748, '无日历时日程不能压到页脚，实际 %r' % rows

    # 这两组要验「作者行在不在」，所以钉死用哲学家来源：励志短句本来就没有作者。
    _, record = render(config_with(standby_calendar=False, standby_agenda=False, standby_quote=True,
                                   standby_weather=False, standby_home=False,
                                   quote_src_motivation=False, quote_src_philosophy=True))
    assert not [rect for rect in record.rects if rect[2] - rect[0] == 77], '关掉日历又关待办时不该有格子'
    assert not record.find('今日及以后'), '关掉待办后不该再有列表'
    assert [call for call in record.calls if call[2].startswith('——')], '只剩句子时作者行仍要在'

    _, record = render(config_with(standby_calendar=True, standby_agenda=True, standby_quote=False,
                                   standby_weather=False, standby_home=False,
                                   quote_src_motivation=False, quote_src_philosophy=True))
    assert [rect for rect in record.rects if rect[2] - rect[0] == 77], '关掉句子后日历该在'
    assert record.find('今日及以后'), '关掉句子后待办该在'
    assert not [call for call in record.calls if call[2].startswith('——')], '关掉句子后不该有作者行'

    image, record = render(config_with(standby_calendar=False, standby_agenda=False, standby_quote=False,
                                       standby_weather=False, standby_home=False))
    assert image.size == (1072, 1436), image.size
    assert record.find('省电待机'), '五项全关时页脚应退回省电待机'
    assert any(call[2] == '6' and call[4] >= round(88 * ui.SCALE) - 1 for call in record.calls), '无日历无待办应画超大撕页日号'

    # 15. 方案 A（无日历无待办）：撕页日历头 + 右侧室内块 + 纵向对称大双栏天气 + 下半屏名言/长诗
    _, record = render(config_with(standby_calendar=False, standby_agenda=False, standby_quote=True,
                                   standby_weather=True, standby_home=True,
                                   quote_src_motivation=False, quote_src_philosophy=True),
                       extra_state=ENV_STATE)
    assert any(call[2] == '6' and call[4] >= round(88 * ui.SCALE) - 1 for call in record.calls), '方案 A 应画大号日期数字'
    assert record.find('室内环境') and record.find('28°C') and record.find('空气优'), '方案 A 顶栏右侧应显示室内环境块'
    temps = [call for call in record.calls if call[2] in ('26°', '24°')]
    assert len(temps) == 2 and all(call[4] >= round(72 * ui.SCALE) - 1 for call in temps), '方案 A 天气主温度应放大到 74 号：%r' % temps
    assert record.find('18°~28°') and record.find('17°~24°') and record.find('降水 80%'), '方案 A 应保留今明温差与降水信息'
    authors = [call for call in record.calls if call[2].startswith('——')]
    assert authors and authors[0][1] >= 440, '方案 A 名言应落在天气区下方（y>=440）：%r' % authors[:1]

    # 长诗在方案 A 下也要整首完整上屏、不截断、不压到天气或页脚
    original = ui.quote_of_day
    ui.quote_of_day = lambda *args, **kwargs: (poem, '宋祁《九日置酒》')
    try:
        _, poem_rec = render(config_with(standby_calendar=False, standby_agenda=False, standby_quote=True,
                                         standby_weather=True, standby_home=True),
                             extra_state=ENV_STATE)
    finally:
        ui.quote_of_day = original
    poem_lines = sorted([call for call in poem_rec.calls if call[2] in poem and call[3] == 'mt'], key=lambda c: c[1])
    assert ''.join(c[2] for c in poem_lines) == poem, '方案 A 长诗要一字不漏'
    assert poem_lines[0][1] >= 438, '方案 A 长诗不能压到天气分割线：%r' % poem_lines[:1]
    print('14 日历/待办/句子可任意组合，无日历无待办采用方案 A 撕页大天气版式 OK')

    server.shutdown()
    print('OK 全部通过')


if __name__ == '__main__':
    main()
