"""槽位自由布局的冒烟测试：真实 Application 出帧 + 点击命中 + 详情跳转。"""
import os, sys, tempfile, time
from pathlib import Path
from datetime import timedelta

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('KINDLE_SCREEN', '1072x1436')

import app as application
from store import atomic_json
import renderer as ui
import layout

TREND_TOPICS = ('城市夜景灯光秀上新', '冬季第一杯热饮', '老字号点心做成年货礼盒', '机器人送餐进社区',
                '高校宿舍改造自习室', '周末短途露营路线', '国产动画新片定档', '县城咖啡店排队')


def trend_items(source, prefix):
    now = int(time.time())
    return [dict(name=prefix + topic, content=prefix + topic + '\n热度：%d.%d万' % (120 - i * 7, i),
                 url='https://example.com/%d' % i, time=now, source=source, rank=i + 1)
            for i, topic in enumerate(TREND_TOPICS)]


def fixture():
    today = ui.now().date()
    return dict(token='c' * 32, revision=0, city='北京',
                events=[dict(id='e%d' % i, date=(today + timedelta(days=i)).isoformat(),
                             time='23:59', title=t, note='')
                        for i, t in enumerate(['项目讨论', '阅读分享'])],
                todos=[dict(id='t%d' % i, title=t, note='', done=False, completed_at='')
                       for i, t in enumerate(['整理笔记', '确认行程'])])


def build(overrides=None):
    root = Path(tempfile.mkdtemp())
    (root / 'data').mkdir()
    atomic_json(root / 'data' / 'agenda.json', fixture())
    a = application.Application(root)
    if overrides:
        config = a.store.read()
        settings = dict(config['settings'])
        settings.update(overrides)
        atomic_json(root / 'data' / 'agenda.json', dict(config, settings=settings, revision=config['revision'] + 1))
        a.config = a.store.read()
    a.modules.cache['weibo'] = dict(items=trend_items('微博热搜', '#'), checked_at=time.time(), source='微博')
    a.modules.cache['douyin'] = dict(items=trend_items('抖音热搜', '♪'), checked_at=time.time(), source='抖音')
    img = a.frame(capture=True)
    return a, img


def probe(label, overrides):
    a, img = build(overrides)
    plan = layout.slots(a.preferences())
    print('--- ' + label, [(k, m) for k, m, b, w in plan])
    for key, module, box, wide in plan:
        cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        action = a.tap_action(cx, cy)
        print('    %-9s %-8s 点击=> %s' % (key, module, action))
        if action:
            a.handle_action(action)
            print('       -> mode=%s panel_kind=%s' % (a.mode, getattr(a, 'panel_kind', '')))
            a.mode = 'dashboard'
    img.save(HERE / 'out' / ('app-%s.png' % label.split()[0]))
    return a


def icon_hit_check():
    """右下三个图标：不画外框，热区紧贴、够点、不压页脚线，图形间距还要均匀。"""
    boxes = [ui.MAIN_PHONE, ui.MAIN_SETTINGS, ui.MAIN_EXIT]
    for box in boxes:
        w, h = box[2] - box[0], box[3] - box[1]
        assert w >= 34 and h >= 44, '热区太小，手指点不准：%dx%d' % (w, h)
        assert box[3] <= 767, '热区越过页脚分隔线'
    for a, b in zip(boxes, boxes[1:]):
        assert a[2] == b[0], '三块热区应紧贴无缝：%r / %r' % (a, b)
    # 图形按间隙均匀排：手机 20 宽、滑杆约 20、退出 26，缝都该在 12~16 之间
    widths = (20, 20, 26)
    gaps = [ui.ICON_CX[i + 1] - ui.ICON_CX[i] - (widths[i] + widths[i + 1]) / 2 for i in range(2)]
    for gap in gaps:
        assert 11 <= gap <= 17, '图标间隙不匀：%r' % (gaps,)
    # 每个图形都要落在自己的热区里
    for cx, box in zip(ui.ICON_CX, boxes):
        assert box[0] + 4 <= cx <= box[2] - 4, '图形 %d 偏离热区 %r' % (cx, box)
    assert ui.inside(0, 0, ui.MAIN_SETTINGS) is False
    cx, cy = ui._box_center(ui.MAIN_SETTINGS)
    assert ui.inside(cx, cy, ui.MAIN_SETTINGS), '热区中心应命中'
    print('按钮检查 OK：无外框、图形间隙 %.0f/%.0f、热区 %dx%d 紧贴'
          % (gaps[0], gaps[1], boxes[0][2] - boxes[0][0], boxes[0][3] - boxes[0][1]))


def capacity_check():
    """下半屏容量：日程一条一行、列表绕开右下角三个按钮，条目数要够用。"""
    bottom = layout.BOXES['bottom']
    cells = layout.rows(bottom, 'agenda', True)
    assert len(cells) == 7, '通栏日程应该挤进 7 条，实际 %d' % len(cells)
    for cell in cells:
        assert not layout.icon_clash(cell), '日程格子压到右下角按钮上：%r' % (cell,)
        assert cell[3] <= bottom[3], '日程格子越出槽位：%r' % (cell,)
    # 两列排布：同一行右列在下，读起来是从左到右
    assert cells[0][0] < cells[1][0] and cells[0][1] == cells[1][1], '第一行应是左右两格'
    for module, least in (('news', 4), ('todo', 4), ('countdown', 4)):
        for key in ('middle', 'bottom'):
            box = layout.BOXES[key]
            got = len(layout.rows(box, module, True))
            assert got >= least, '%s 槽位的 %s 应至少 %d 条，实际 %d' % (key, module, least, got)
    # 通栏列表的下沿要在按钮上方
    news = layout.rows(bottom, 'news', True)
    assert news[-1][3] <= layout.ICON_ZONE[1], '资讯列表压到按钮了：%r' % (news[-1],)
    print('容量检查 OK：日程 %d 条（两列）、资讯/待办/倒数日下槽各 %d 条'
          % (len(cells), len(news)))
    icon_hit_check()


if __name__ == '__main__':
    (HERE / 'out').mkdir(parents=True,exist_ok=True)
    capacity_check()
    probe('A默认', dict(slot_top_left='weather', slot_top_right='todo', slot_middle='news', slot_bottom='agenda'))
    probe('B微博图片', dict(slot_top_left='weibo', slot_top_right='todo', slot_middle='photo', slot_bottom='agenda'))
    probe('C用量综合', dict(slot_top_left='usage', slot_top_right='general', slot_middle='agenda', slot_bottom='weather'))
    probe('D全空', dict(slot_top_left='off', slot_top_right='off', slot_middle='off', slot_bottom='off'))
    probe('E仅微博', dict(slot_top_left='off', slot_top_right='off', slot_middle='off', slot_bottom='weibo'))
    probe('F重复', dict(slot_top_left='finance', slot_top_right='finance', slot_middle='weibo', slot_bottom='todo'))
    probe('G抖音中间', dict(slot_top_left='todo', slot_top_right='weather', slot_middle='douyin', slot_bottom='agenda'))
    probe('H抖音小槽', dict(slot_top_left='douyin', slot_top_right='todo', slot_middle='finance', slot_bottom='weather'))
    probe('I微博加抖音', dict(slot_top_left='douyin', slot_top_right='off', slot_middle='weibo', slot_bottom='off'))
    probe('J倒数日RSS', dict(slot_top_left='countdown', slot_top_right='rss', slot_middle='douyin', slot_bottom='agenda'))
    probe('K仅中间RSS', dict(slot_top_left='off', slot_top_right='off', slot_middle='rss', slot_bottom='off'))
    probe('L室内窄', dict(slot_top_left='home', slot_top_right='weather', slot_middle='news', slot_bottom='agenda'))
    probe('M室内宽', dict(slot_top_left='home', slot_top_right='off', slot_middle='agenda', slot_bottom='countdown'))
    print('OK 全部组合出帧与点击无异常')
