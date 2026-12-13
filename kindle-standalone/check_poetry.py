"""今日诗词（联网）的回归：取词、按天缓存、失败回落、设置能存能清、待机真的画出来。

不碰线上接口：用本地 HTTP 桩服务冒充 v1.jinrishici.com，通过 KINDLE_POETRY_URL 指过去。
"""
import copy, json, os, sys, tempfile, threading, urllib.parse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('KINDLE_SCREEN', '1072x1436')
ROOT = Path(tempfile.mkdtemp())
(ROOT / 'data').mkdir()
os.environ['KINDLE_DESK_DATA'] = str(ROOT / 'data')

import app as application
import poetry
import quotes
import renderer as ui
import store

TZ = ui.TZ
TODAY = date.today()
TODAY_ISO = TODAY.isoformat()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()

PAYLOAD = dict(content='冰簟银床梦不成，碧天如水夜云轻。', origin='瑶瑟怨', author='温庭筠',
               category='古诗文-天气-写云')
STATE = {'mode': 'ok', 'body': None, 'hits': 0}


class FakePoetry(BaseHTTPRequestHandler):
    def do_GET(self):
        STATE['hits'] += 1
        if STATE.get('fail_after') is not None and STATE['hits'] > STATE['fail_after']:
            raw = b'{"error":"forbidden"}'
            self.send_response(403)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        queue = STATE.get('queue') or []
        if queue: STATE['body'] = queue.pop(0)
        mode, body = STATE['mode'], STATE['body']
        if mode == 'ok':
            raw = json.dumps(body if body is not None else PAYLOAD, ensure_ascii=False).encode('utf-8')
            code = 200
        elif mode == 'error':
            raw, code = b'{"error":"too many requests"}', 429
        elif mode == 'html':
            raw, code = b'<html>oops</html>', 200
        else:
            raw, code = b'{}', 200
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


def serve():
    server = ThreadingHTTPServer(('127.0.0.1', 0), FakePoetry)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, 'http://127.0.0.1:%d/all.json' % server.server_address[1]


class Recorder:
    """把 text() 调用记下来，用来断言诗词真的画到了画面上。"""

    def __init__(self, inner):
        self.inner = inner
        self.calls = []

    def text(self, xy, text, **kwargs):
        self.calls.append((round(xy[0]), round(xy[1]), str(text)))
        return self.inner.text(xy, text, **kwargs)

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def find(self, needle):
        return [call for call in self.calls if needle in call[2]]


def render(config, moment=None):
    box = {}
    original = ui.new_canvas

    def patched():
        image, draw = original()
        box['recorder'] = Recorder(draw)
        return image, box['recorder']

    ui.new_canvas = patched
    try:
        moment = moment or datetime(TODAY.year, TODAY.month, TODAY.day, 20, 5, tzinfo=TZ)
        image = ui.render_screensaver(config, dict(battery=62, battery_at=moment.isoformat()), moment)
    finally:
        ui.new_canvas = original
    return image, box['recorder']


def main():
    server, fake = serve()
    os.environ['KINDLE_POETRY_URL'] = fake

    # 1. 取词：字段解析、空白压平、超长截断
    payload = poetry.fetch(ROOT)
    assert payload['content'] == PAYLOAD['content'], payload
    assert payload['origin'] == '瑶瑟怨' and payload['author'] == '温庭筠', payload
    assert payload['date'] == TODAY_ISO, payload
    assert poetry.label(payload) == '温庭筠《瑶瑟怨》', poetry.label(payload)
    STATE['body'] = dict(content='  山重水复疑无路，\n 柳暗花明又一村。  ', origin='游山西村',
                         author='陆游', category='')
    tidy = poetry.fetch(ROOT)
    assert tidy['content'] == '山重水复疑无路， 柳暗花明又一村。', tidy['content']
    assert poetry.label(tidy) == '陆游《游山西村》'
    STATE['body'] = dict(content='甲' * 200, origin='', author='')
    assert poetry.fetch(ROOT)['content'] == '甲' * 200, '整首的长句要原样保留，不能再砍到 60 字'
    STATE['body'] = dict(content='乙' * (poetry.MAX_LEN + 40), origin='', author='')
    assert len(poetry.fetch(ROOT)['content']) == poetry.MAX_LEN, '异常返回才按上限截断'
    assert poetry.label(dict()) == '', '没有作者出处时标签应为空'
    print('1 取词：字段解析、压平空白、长句不砍、异常上限、作者标签 OK')

    # 2. 接口抽风要抛异常，别把错误当诗句
    STATE['body'] = None
    STATE['mode'] = 'error'
    try:
        poetry.fetch(ROOT)
        raise AssertionError('429 应该失败')
    except ValueError:
        pass
    except Exception as error:
        raise AssertionError('异常类型不对：%r' % error)
    STATE['mode'] = 'html'
    try:
        poetry.fetch(ROOT)
        raise AssertionError('非 JSON 应该失败')
    except ValueError:
        pass
    STATE['mode'] = 'empty'
    try:
        poetry.fetch(ROOT)
        raise AssertionError('空内容应该失败')
    except ValueError:
        pass
    STATE['mode'] = 'ok'
    print('2 限流/非 JSON/空内容都当失败，不会写进缓存 OK')

    # 3. 缓存按天：昨天的不算今天
    path = poetry.cache_path(ROOT)
    poetry.save(path, dict(payload, date=TODAY_ISO))
    assert poetry.cached(path) == (PAYLOAD['content'], '温庭筠《瑶瑟怨》')
    poetry.save(path, dict(payload, date=YESTERDAY))
    assert poetry.cached(path) is None, '昨天的缓存不能当今天用'
    assert poetry.cached(path, TODAY) is None
    assert poetry.cached(path, TODAY - timedelta(days=1)) is not None, '按传入日期仍可读到'
    (path).write_text('不是 JSON', encoding='utf-8')
    assert poetry.load(path) == {}, '坏文件要当空缓存'
    print('3 缓存只认当天，坏文件当没缓存 OK')

    # 4. quotes 的 poetry 来源：有当天缓存就给诗词，没有就回落
    poetry.save(path, dict(payload, date=TODAY_ISO))
    text, author = quotes.quote_of_day(TODAY, 'poetry', ())
    assert (text, author) == (PAYLOAD['content'], '温庭筠《瑶瑟怨》'), (text, author)
    poetry.save(path, dict(payload, date=YESTERDAY))
    text, author = quotes.quote_of_day(TODAY, 'poetry', ())
    builtin = quotes.pool('both', ())
    assert (text, author) in builtin, '没取到当天诗词时应回落到内置池：%r' % ((text, author),)
    print('4 诗词来源有缓存用诗词，缓存过期回落内置 OK')

    # 5. 设置项：poetry 在白名单里，瞎写会被拒
    assert store.setting_value('quote_source', 'poetry') == 'poetry'
    try:
        store.setting_value('quote_source', '瞎写')
        raise AssertionError('不在白名单的来源应该被拒')
    except ValueError:
        pass
    assert 'poetry' in store.CHOICE_SETTINGS['quote_source'], store.CHOICE_SETTINGS['quote_source']
    print('5 来源可选 poetry，非法值被拒 OK')

    # 6. App 层：同一天只取一次，force 能换句
    root = Path(tempfile.mkdtemp())
    (root / 'data').mkdir()
    store.atomic_json(root / 'data' / 'agenda.json',
                      dict(token='c' * 32, revision=0, city='北京', events=[], todos=[],
                           settings=dict(store.DEFAULT_SETTINGS, quote_src_motivation=False, quote_src_philosophy=False, quote_src_poetry=True)))
    application_ = application.Application(root)
    before = STATE['hits']
    assert application_.refresh_poetry() is True, '首次应该真的去取'
    assert STATE['hits'] == before + 1, '首次应该发出一次请求'
    assert (root / 'data' / 'poetry-cache.json').is_file(), '缓存文件应落盘'
    assert application_.state['poetry']['content'] == PAYLOAD['content']
    assert application_.refresh_poetry() is False, '同一天第二次不该重复请求'
    assert STATE['hits'] == before + 1, '同一天第二次不该发请求'
    STATE['body'] = dict(content='春风又绿江南岸，明月何时照我还。', origin='泊船瓜洲', author='王安石')
    assert application_.refresh_poetry(force=True) is True, 'force 应该重新取'
    assert application_.state['poetry']['content'].startswith('春风又绿江南岸'), application_.state['poetry']
    STATE['body'] = None
    STATE['mode'] = 'error'
    try:
        application_.refresh_poetry(force=True)
        raise AssertionError('接口 429 时应该抛出去，由界面兜底')
    except ValueError:
        pass
    kept = poetry.load(root / 'data' / 'poetry-cache.json')
    assert kept['content'].startswith('春风又绿江南岸'), '取失败不能把已有缓存冲掉'
    STATE['mode'] = 'ok'
    print('6 App 每天只取一次、force 换句、失败不动旧缓存 OK')

    # 7. 待机画面：选诗词时画出诗句和作者，缓存过期时画内置
    poetry.save(poetry.cache_path(ROOT), dict(payload, date=TODAY_ISO))
    os.environ['KINDLE_DESK_DATA'] = str(ROOT / 'data')
    config = dict(settings=dict(store.DEFAULT_SETTINGS, quote_src_motivation=False, quote_src_philosophy=False, quote_src_poetry=True, standby_agenda=False),
                  events=[], countdowns=[])
    image, record = render(config)
    assert image.size == (1072, 1436), image.size
    assert record.find('冰簟银床梦不成'), '待机应画出诗句：%r' % [c[2] for c in record.calls][:12]
    assert record.find('温庭筠《瑶瑟怨》'), '待机应带作者与出处'

    # 宽版（上面还带今日日程）只有一行 540px：长诗配长署名时要把篇名让出去，
    # 句子必须完整上屏，不能缩到 11 号还被截成省略号。
    poetry.save(poetry.cache_path(ROOT), dict(payload, date=TODAY_ISO,
               content='人生若只如初见，何事秋风悲画扇。等闲变却故人心，却道故人心易变。',
               author='纳兰性德', origin='木兰花·拟古决绝词柬友'))
    wide = dict(config, settings=dict(config['settings'], standby_agenda=True))
    _, wide_record = render(wide)
    assert not wide_record.find('…'), '宽版长诗被截断了：%r' % [c[2] for c in wide_record.calls][:12]
    assert wide_record.find('纳兰性德'), '宽版该保留作者姓名'
    assert not wide_record.find('拟古决绝词'), '一行放不下篇名，应只留姓名'

    poetry.save(poetry.cache_path(ROOT), dict(payload, date=TODAY_ISO))
    poetry.save(poetry.cache_path(ROOT), dict(payload, date=YESTERDAY))
    _, record = render(config)
    assert not record.find('冰簟银床梦不成'), '过期缓存不该上屏'
    assert record.find('——'), '过期时应回落到带作者的内置名言'
    print('7 待机画出今日诗词与作者，过期回落内置 OK')

    # 8. 抽到悼亡、挽歌这类会再要一次；连续抽不到就认最后一条，不空转
    STATE['hits'] = 0
    STATE['queue'] = [
        dict(content='悲怀感物来，泣涕应情陨。', origin='悼亡诗三首', author='潘安', category='古诗文-抒情-悼亡'),
        dict(content='春风又绿江南岸，明月何时照我还。', origin='泊船瓜洲', author='王安石', category='古诗文-天气-写风'),
    ]

    root2 = Path(tempfile.mkdtemp())
    (root2 / 'data').mkdir()
    store.atomic_json(root2 / 'data' / 'agenda.json',
                      dict(token='c' * 32, revision=0, city='北京', events=[], todos=[],
                           settings=dict(store.DEFAULT_SETTINGS, quote_src_motivation=False, quote_src_philosophy=False, quote_src_poetry=True)))
    app2 = application.Application(root2)
    app2.refresh_poetry()
    fresh = poetry.load(poetry.cache_path(root2))
    assert fresh['content'].startswith('春风又绿江南岸'), '悼亡诗应被跳过：%r' % fresh
    assert STATE['hits'] == 2, '应该正好要了两次，实际 %d' % STATE['hits']
    assert poetry.acceptable(dict(content='悼亡诗')) is False
    assert poetry.acceptable(dict(content='春风又绿江南岸')) is True

    # 全是哀悼类时只试三次就收手，写最后一条而不是空着
    STATE['hits'] = 0
    STATE['queue'] = [dict(content='其一悼亡', origin='x', author='y', category='')] * 3
    root3 = Path(tempfile.mkdtemp())
    (root3 / 'data').mkdir()
    store.atomic_json(root3 / 'data' / 'agenda.json',
                      dict(token='c' * 32, revision=0, city='北京', events=[], todos=[],
                           settings=dict(store.DEFAULT_SETTINGS, quote_src_motivation=False, quote_src_philosophy=False, quote_src_poetry=True)))
    app3 = application.Application(root3)
    app3.refresh_poetry()
    assert STATE['hits'] == 3, '最多试三次，实际 %d' % STATE['hits']
    assert poetry.load(poetry.cache_path(root3))['content'] == '其一悼亡', '全是哀悼类时也要存最后一条'
    # 重试途中被限流：第一条已到手（虽然被过滤），照样存下来，别把当天的机会丢掉
    STATE['hits'] = 0
    STATE['fail_after'] = 1
    STATE['queue'] = [dict(content='其一悼亡', origin='x', author='y', category='')]
    root4 = Path(tempfile.mkdtemp())
    (root4 / 'data').mkdir()
    store.atomic_json(root4 / 'data' / 'agenda.json',
                      dict(token='c' * 32, revision=0, city='北京', events=[], todos=[],
                           settings=dict(store.DEFAULT_SETTINGS, quote_src_motivation=False, quote_src_philosophy=False, quote_src_poetry=True)))
    app4 = application.Application(root4)
    app4.refresh_poetry()
    assert poetry.load(poetry.cache_path(root4))['content'] == '其一悼亡', '限流中断时要留住已拿到的'
    assert STATE['hits'] == 2, '第二次就 403，应该停手，实际 %d 次' % STATE['hits']
    STATE.pop('queue', None); STATE['fail_after'] = None
    print('8 哀悼类会跳过重取，最多三次且不留空 OK')

    server.shutdown()
    print('OK 全部通过')


if __name__ == '__main__':
    main()
