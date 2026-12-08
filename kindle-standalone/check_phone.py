"""手机管理页的端到端回归：真发 HTTP 表单，验证拆分后的设置页不会互相覆盖。

重点盯两件事：
1. 设置页拆成 5 个表单后，保存其中一块不能把其他块的字段冲掉（尤其 city）。
2. 倒数日/RSS 的编辑走的是保存接口，不能变成新增一条。
"""
import io, json, os, sys, tempfile, threading, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('KINDLE_SCREEN', '1072x1436')

import app as application
from store import atomic_json


def build(settings=None):
    root = Path(tempfile.mkdtemp())
    (root / 'data').mkdir()
    atomic_json(root / 'data' / 'agenda.json',
                dict(token='c' * 32, revision=0, city='北京', events=[], todos=[],
                     settings=dict(settings or {})))
    application_ = application.Application(root)
    server = ThreadingHTTPServer(('127.0.0.1', 0), application_.handler())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return application_, server, 'http://127.0.0.1:%d' % server.server_address[1]


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=10) as response:
        return response.status, response.read()


def post(base, path, values):
    body = urllib.parse.urlencode(values).encode()
    request = urllib.request.Request(base + path, data=body, method='POST')
    request.add_header('Content-Type', 'application/x-www-form-urlencoded')
    opener = urllib.request.build_opener(urllib.request.HTTPRedirectHandler())
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def main():
    application_, server, base = build()
    prefix = '/' + application_.token
    csrf = application_.csrf

    def state():
        return application_.store.read()

    def submit(**values):
        payload = dict(csrf=csrf, revision=str(state()['revision']))
        payload.update(values)
        return post(base, prefix + '/manage-action', payload)

    def submit_pairs(pairs):
        payload = [('csrf', csrf), ('revision', str(state()['revision']))] + list(pairs)
        body = urllib.parse.urlencode(payload).encode()
        request = urllib.request.Request(base + prefix + '/manage-action', data=body, method='POST')
        request.add_header('Content-Type', 'application/x-www-form-urlencoded')
        opener = urllib.request.build_opener(urllib.request.HTTPRedirectHandler())
        try:
            with opener.open(request, timeout=10) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    # 1. 设置页拆成 6 个独立表单
    status, html = get(base, prefix + '/settings')
    html = html.decode('utf-8')
    assert status == 200
    blocks = html.count('name="action" value="settings"')
    assert blocks == 6, '设置页应有 6 个独立表单，实际 %d' % blocks
    for key in ('city', 'time_format', 'weather_interval'):
        assert 'name="%s"' % key in html, key
    print('1 设置页 6 个独立表单 OK')

    # 2. 保存「夜间」卡不该清空城市 —— 拆表单最容易踩的坑
    status, _ = submit(action='settings', night_enabled='1', night_start='23:00', night_end='07:00')
    assert status == 200, status
    current = state()
    assert current['city'] == '北京', '保存夜间设置把城市清空了：%r' % current['city']
    assert current['settings']['night_start'] == '23:00', current['settings']['night_start']
    print('2 保存夜间卡不清空 city OK（city=%s, 熄屏=%s）' % (current['city'], current['settings']['night_start']))

    # 3. 天气卡可以改城市，且不影响夜间设置
    status, _ = submit(action='settings', city='上海', time_format='12', weather_interval='60')
    assert status == 200, status
    current = state()
    assert current['city'] == '上海', current['city']
    assert current['settings']['night_start'] == '23:00', '天气卡把夜间设置冲掉了'
    assert current['settings']['time_format'] == '12'
    print('3 天气卡改城市且不冲掉夜间设置 OK')

    # 4. 倒数日：新增后用同 id 保存应变成修改，而不是多一条
    status, _ = submit(action='countdown_save', title='项目上线', date='2027-01-01', note='')
    assert status == 200, status
    rows = state()['countdowns']
    assert len(rows) == 1, rows
    identity = rows[0]['id']
    status, _ = submit(action='countdown_save', id=identity, title='项目上线（延期）', date='2027-02-01', note='等测试')
    assert status == 200, status
    rows = state()['countdowns']
    assert len(rows) == 1 and rows[0]['title'] == '项目上线（延期）' and rows[0]['date'] == '2027-02-01', rows
    print('4 倒数日编辑是修改而非新增 OK')

    # 5. RSS：编辑订阅不能变成新增
    status, _ = submit(action='feed_save', name='少数派', url='https://sspai.com/feed')
    assert status == 200, status
    feeds = application_.modules.feeds()
    assert len(feeds) == 1, feeds
    feed_id = feeds[0]['id']
    status, _ = submit(action='feed_save', id=feed_id, name='少数派', url='https://sspai.com/feed/rss')
    assert status == 200, status
    feeds = application_.modules.feeds()
    assert len(feeds) == 1 and feeds[0]['url'].endswith('/rss'), feeds
    print('5 RSS 编辑是修改而非新增 OK')

    # 6. 删除要走二次确认：删除表单必须收在 details 里
    status, html = get(base, prefix + '/countdowns')
    page = html.decode('utf-8')
    assert 'details class="act"' in page and 'countdown_delete' in page
    assert page.count('确认删除') >= 1
    print('6 倒数日删除收在展开区里 OK')

    # 7. 首页：缩略图带时间戳、刷新按钮回首页
    status, html = get(base, prefix + '/manage')
    home = html.decode('utf-8')
    assert '/frame.png?t=' in home, '缩略图没有加时间戳，会被浏览器缓存'
    assert 'value="manage"' in home and '刷新看板' in home
    print('7 首页缩略图防缓存 + 刷新按钮 OK')

    status, _ = submit(action='refresh', back='manage')
    assert status == 200, status
    print('   刷新动作回到首页 OK')

    # 8. 主屏图标与 manifest
    status, payload = get(base, prefix + '/manifest.json')
    assert status == 200
    manifest = json.loads(payload)
    assert manifest['start_url'] == prefix + '/manage', manifest['start_url']
    assert manifest['display'] == 'standalone'
    from PIL import Image
    for size in (180, 512):
        status, payload = get(base, prefix + '/icon-%d.png' % size)
        assert status == 200, status
        assert Image.open(io.BytesIO(payload)).size == (size, size)
    print('8 manifest 与主屏图标 OK（start_url=%s）' % manifest['start_url'])

    # 9. 二级页导航高亮归到「模块」，不再错标成「面板」
    status, html = get(base, prefix + '/feeds')
    page = html.decode('utf-8')
    modules_link = 'href="%s/modules"' % prefix
    start = page.find(modules_link)
    assert start > 0, '导航里找不到模块入口'
    assert 'class="active"' in page[max(0, start - 90):start], '订阅页导航没有高亮模块'
    home_link = 'href="%s/manage"' % prefix
    home_start = page.find(home_link, page.find('<nav'))
    assert 'class="active"' not in page[max(0, home_start - 90):home_start], '订阅页错标成了面板'
    print('9 二级页导航高亮 OK')

    # 10. 每日一句：多选作者能存能清，且不影响其他卡片
    status, html = get(base, prefix + '/settings')
    page = html.decode('utf-8')
    import quotes
    # 「内容」不再是单选下拉，而是三个来源各一个勾选框
    assert 'name="quote_source"' not in page, '旧的「内容」下拉应已被来源勾选组替换'
    assert 'name="quote_src_present"' in page, '缺少来源组提交标记'
    for key, label, _name, _hint in quotes.SOURCES:
        assert 'name="quote_src" value="%s"' % key in page, '缺少来源开关 %s' % label

    for key, name, _ in quotes.author_names():
        assert 'name="quote_authors" value="%s"' % key in page, '缺少哲学家 %s 的勾选框' % key
    assert 'name="quote_authors_present"' in page, '缺少多选提交标记'

    # 勾上「哲学家 + 今日诗词」，励志短句取消
    status = submit_pairs([('action', 'settings'), ('quote_enabled', '1'),
                           ('quote_src_present', '1'),
                           ('quote_src', 'quote_src_philosophy'), ('quote_src', 'quote_src_poetry'),
                           ('quote_authors_present', '1'),
                           ('quote_authors', 'laozi'), ('quote_authors', 'kant')])
    assert status == 200, status
    settings = state()['settings']
    assert settings['quote_src_motivation'] is False, '没勾的励志短句应当关闭'
    assert settings['quote_src_philosophy'] is True and settings['quote_src_poetry'] is True, settings
    assert settings['quote_authors'] == 'laozi,kant', settings['quote_authors']
    assert state()['city'] == '上海', '保存每日一句把城市冲掉了'

    # 一个来源都不勾 => 三个开关全关（渲染层按混合处理，不会空白）
    status = submit_pairs([('action', 'settings'), ('quote_src_present', '1')])
    assert status == 200, status
    settings = state()['settings']
    assert not any(settings[key] for key in ('quote_src_motivation', 'quote_src_philosophy', 'quote_src_poetry')), \
        '一个都不勾应全部关闭，实际 %r' % settings

    # 一个哲学家都不勾 => 存成空串 = 全部哲学家
    status = submit_pairs([('action', 'settings'), ('quote_enabled', '1'),
                           ('quote_src_present', '1'), ('quote_src', 'quote_src_philosophy'),
                           ('quote_authors_present', '1')])
    assert status == 200, status
    settings = state()['settings']
    assert settings['quote_authors'] == '', '取消全部勾选应存成空串，实际 %r' % settings['quote_authors']
    print('10 每日一句：来源开关与作者多选都可存可清 OK')

    # 11. 清理
    submit(action='countdown_delete', id=identity)
    submit(action='feed_delete', id=feed_id)
    assert state()['countdowns'] == [] and application_.modules.feeds() == []
    print('11 删除倒数日与订阅 OK')

    server.shutdown()
    print('OK 全部通过')


if __name__ == '__main__':
    main()
