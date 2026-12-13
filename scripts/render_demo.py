"""Synthetic screenshots only; never reads private runtime data.

产出 docs/images 下的全部配图：
- 界面图：首页、倒数日、室内环境、日历、番茄钟、天气、模块选择、本机输入
- 待机：大日历（宽版）、月历与整句名言、诗词版式（天气横带 + 整首诗竖排）
- 两张宣传拼图（cover / features），由上面的界面图合成

用法：`python scripts/render_demo.py`。想改分辨率设 KINDLE_SCREEN，默认按实测机
Kindle Voyage 的 1072x1436 出图，比 600x800 的逻辑坐标大一倍多，缩进网页更清楚。
"""
import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'kindle-standalone'))
os.environ.setdefault('KINDLE_SCREEN', '1072x1436')

import anthology
import renderer as ui
import native_input
import store
from tests.test_standalone_layout import fixture, weather

OUT = ROOT / 'docs/images'
OUT.mkdir(parents=True, exist_ok=True)
TODAY = ui.now().date()


def news_items(moment):
    titles = ['人工智能应用加速落地，产业关注持续升温', '全球市场观察：科技与金融动态',
              '新一代模型能力提升，开发者生态持续扩展', '算力需求增长，基础设施建设稳步推进',
              '金融机构探索智能助手与风险管理应用', '更多行业开始部署人工智能工具']
    return [dict(name=name, content=name, time=int((moment - timedelta(hours=i)).timestamp()),
                 source='示例资讯', url='https://example.invalid/' + str(i))
            for i, name in enumerate(titles)]


def home_state(moment):
    """室内环境示例值，形状与 homeassistant 抓取结果一致。"""
    return dict(configured=True, error='', at=moment.timestamp(), values={
        'temp': dict(ok=True, value=23.6, unit='°C'),
        'humidity': dict(ok=True, value=52.0, unit='%'),
        'pm25': dict(ok=True, value=8.0, unit=''),
        'co2': dict(ok=True, value=612.0, unit='ppm'),
        'voc': dict(ok=True, value=0.18, unit=''),
    })


def countdown_rows():
    return [dict(id='c0ffee', title='春节', date=str(TODAY + timedelta(days=62)), note='回家'),
            dict(id='badc0d', title='年度体检', date=str(TODAY + timedelta(days=9)), note=''),
            dict(id='decade', title='朋友婚礼', date=str(TODAY + timedelta(days=21)), note='杭州'),
            dict(id='facade', title='驾照到期', date=str(TODAY + timedelta(days=120)), note='')]


def base_state(moment):
    state = weather()
    # 采样时刻跟着固定 moment 走，截图里不会出现「10:28 更新、23:24 采样」这种自相矛盾
    state.update(weather_at=moment.isoformat(), location=dict(name='北京', source='网络定位'))
    state.update(battery=76, battery_at=moment.isoformat(), charging=False, charging_at='',
                 news=news_items(moment), news_at=moment.isoformat(),
                 home=home_state(moment),
                 pomodoro=dict(state='idle', remaining=2700, duration=2700))
    return state


def config_with(**settings):
    """默认设置 + 少量覆盖，内容全部是合成数据。"""
    data = fixture()
    data['countdowns'] = countdown_rows()
    data['settings'] = dict(store.DEFAULT_SETTINGS)
    data['settings'].update(settings)
    return data


def render_screens(moment):
    state = base_state(moment)
    saved = []

    def save(name, image):
        image.save(OUT / name)
        saved.append(name)

    save('dashboard.png', ui.render(config_with(), state, moment))
    save('dashboard-countdown.png', ui.render(config_with(slot_bottom='countdown'), state, moment))
    save('dashboard-home.png', ui.render(config_with(slot_middle='home'), state, moment))
    save('calendar.png', ui.render_calendar(config_with(), moment.year, moment.month, moment))
    save('timer-setup.png', ui.render_pomodoro(dict(state='idle', remaining=2700, duration=2700)))
    save('timer-running.png', ui.render_pomodoro(dict(state='running', remaining=2025, duration=2700)))
    save('weather.png', ui.render_weather(state, moment))
    save('modules.png', ui.render_module_picker(config_with()))
    form = native_input.NativeForm('todo', 0)
    form.values['title'] = '整理本周阅读笔记'
    save('native-input.png', native_input.render(form))
    # 待机宽版：日程大日历 + 天气带 + 室内环境
    save('standby-calendar.png',
         ui.render_screensaver(config_with(standby_agenda=True, standby_weather=True,
                                          standby_home=True), state, moment))
    return saved


POEM = '秋晚佳晨重物华，高台复帐驻鸣笳。'
POEM_AUTHOR = '宋祁《九日置酒》'
# 整首诗那一张取自内置词库，和设备上每天轮到的是同一份文本（杜甫《登高》，一首七律）。
POEM_WHO = ('杜甫', '登高')


def render_standby_quote(moment):
    """待机的名言版与整首诗版。固定示例内容，脚本不联网、不读本地缓存。"""
    state = base_state(moment)
    original = ui.quote_of_day
    try:
        cfg = config_with(standby_agenda=False, standby_weather=True, standby_home=True)
        ui.quote_of_day = lambda *a, **k: (POEM, POEM_AUTHOR)
        ui.render_screensaver(cfg, state, moment).save(OUT / 'standby-quote.png')
        # 诗词版式：天气横带之下，整首诗竖排（作者印章在右）
        author, title = POEM_WHO
        poem = next(row for row in anthology.load() if (row[1], row[0]) == POEM_WHO)[2]
        cfg = config_with(sleep_display='blocks', standby_weather=True, standby_home=True)
        ui.quote_of_day = lambda *a, **k: (poem, author + '《' + title + '》')
        ui.render_screensaver(cfg, state, moment).save(OUT / 'standby-poem.png')
    finally:
        ui.quote_of_day = original


def build_composites():
    """把界面图拼成两张宣传图：浅色底 + 设备边框 + 少量文字。"""
    from PIL import Image, ImageDraw, ImageFilter

    BG, INK, ACCENT, MUTED = (246, 244, 238), (26, 26, 26), (196, 92, 40), (108, 108, 103)
    W, H = 1086, 1448

    def font_at(size, bold=False):
        # 复用设备字体：ui.font 的参数是逻辑字号，这里换算成像素字号
        return ui.font(size / ui.SCALE, bold)

    def load(name):
        return Image.open(OUT / name).convert('L')

    def device(screen, width, bezel=16, chin=40):
        """设备边框：左右上留窄边，底部留下巴放 kindle 字样。"""
        inner_w = width - bezel * 2
        inner = screen.resize((inner_w, round(screen.height * inner_w / screen.width)), Image.LANCZOS)
        body = Image.new('RGB', (width, inner.height + bezel + chin), (40, 40, 42))
        body.paste(inner, (bezel, bezel))
        d = ImageDraw.Draw(body)
        d.rounded_rectangle((0, 0, width - 1, body.height - 1), radius=9, outline=(28, 28, 30), width=2)
        d.text((width // 2, bezel + inner.height + chin // 2), 'kindle',
               font=font_at(11), fill=(126, 126, 128), anchor='mm')
        return body

    def shadowed(body, blur=18, dy=12, alpha=64):
        pad = blur * 3
        canvas = Image.new('RGBA', (body.width + pad * 2, body.height + pad * 2), (0, 0, 0, 0))
        mask = Image.new('L', body.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, body.width, body.height), radius=10, fill=alpha)
        shadow = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        shadow.paste(Image.new('RGBA', body.size, (0, 0, 0, 255)), (pad, pad + dy), mask)
        canvas = Image.alpha_composite(canvas, shadow.filter(ImageFilter.GaussianBlur(blur)))
        canvas.paste(body.convert('RGBA'), (pad, pad), body.convert('RGBA'))
        return canvas, pad

    # ---------- cover ----------
    cover = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(cover)
    d.text((W // 2, 118), '老 Kindle，重新上岗', font=font_at(84, True), fill=INK, anchor='mm')
    d.text((W // 2, 208), '改造成桌面墨水屏看板', font=font_at(56), fill=(62, 62, 60), anchor='mm')
    d.line((W // 2 - 70, 244, W // 2 + 70, 244), fill=ACCENT, width=5)

    body = device(load('dashboard.png'), 520)
    shot, pad = shadowed(body, blur=20, dy=14)
    top = 296
    cover.paste(shot, (W // 2 - shot.width // 2, top - pad), shot)
    d = ImageDraw.Draw(cover)

    # 要点紧跟设备，别再在中间留一大块空白
    y = top + body.height + 82
    for line in ('四槽位自由布局 · 一屏七条日程',
                 '待机整句名言与今日诗词',
                 '天气、室内环境、倒数日、番茄钟'):
        d.text((W // 2, y), line, font=font_at(29), fill=(46, 46, 44), anchor='mm')
        y += 52
    d.text((W // 2, H - 98), '实测：Kindle Voyage · 固件 5.13.6 · 需越狱与 Python 运行环境',
           font=font_at(23), fill=MUTED, anchor='mm')
    d.text((W // 2, H - 58), '效果示意 · 示例数据', font=font_at(22), fill=MUTED, anchor='mm')
    cover.save(OUT / 'cover.png')

    # ---------- features ----------
    fh = 1160
    feat = Image.new('RGB', (W, fh), BG)
    d = ImageDraw.Draw(feat)
    d.text((W // 2, 88), '一台老 Kindle，六种新用途', font=font_at(70, True), fill=INK, anchor='mm')
    d.text((W // 2, 160), '安装完成后，无需电脑常开', font=font_at(36), fill=(62, 62, 60), anchor='mm')
    d.line((W // 2 - 70, 192, W // 2 + 70, 192), fill=ACCENT, width=5)

    trio = [('dashboard.png', '桌面看板'), ('standby-quote.png', '待机月历'),
            ('standby-poem.png', '整首诗词')]
    slot_w, gap = 318, 34
    x = (W - (slot_w * 3 + gap * 2)) // 2
    trio_top = 226
    for name, label in trio:
        body = device(load(name), slot_w, bezel=10, chin=26)
        shot, pad = shadowed(body, blur=12, dy=8, alpha=52)
        feat.paste(shot, (x - pad, trio_top - pad), shot)
        ImageDraw.Draw(feat).text((x + body.width // 2, trio_top + body.height + 44), label,
                                  font=font_at(25, True), fill=(46, 46, 44), anchor='mm')
        x += slot_w + gap

    d = ImageDraw.Draw(feat)
    feats = [('天气与七天预报', '温度、降水概率，点开看未来'),
             ('日程与日历', '通栏两列七条，按月查看'),
             ('待办与倒数日', '点选完成，自动补位'),
             ('农历与节气', '日期下方，断网可用'),
             ('每日一句', '名言，或每天一首整首诗词'),
             ('资讯与番茄钟', '近 48 小时缓存，圆环计时')]
    list_top = trio_top + body.height + 96
    for i, (title, desc) in enumerate(feats):
        cx = (104, 566)[i % 2]
        cy = list_top + (i // 2) * 100
        d.ellipse((cx, cy, cx + 32, cy + 32), outline=(152, 152, 146), width=2)
        d.line((cx + 9, cy + 16, cx + 15, cy + 23), fill=(120, 120, 114), width=3)
        d.line((cx + 15, cy + 23, cx + 24, cy + 10), fill=(120, 120, 114), width=3)
        d.text((cx + 48, cy + 1), title, font=font_at(26, True), fill=INK)
        d.text((cx + 48, cy + 35), desc, font=font_at(20), fill=MUTED)
    d.text((W // 2, fh - 78), '本机直接输入 · 同一 Wi-Fi 手机管理',
           font=font_at(25), fill=ACCENT, anchor='mm')
    d.text((W // 2, fh - 36), '效果示意 · 示例数据', font=font_at(22), fill=MUTED, anchor='mm')
    feat.save(OUT / 'features.png')


if __name__ == '__main__':
    moment = ui.now().replace(hour=10, minute=28, second=0, microsecond=0)
    names = render_screens(moment)
    render_standby_quote(moment)
    build_composites()
    print('已生成 %d 张界面图 + cover/features 拼图（%dx%d）'
          % (len(names), ui.SCREEN[0], ui.SCREEN[1]))
