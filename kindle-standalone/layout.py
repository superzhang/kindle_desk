"""首页槽位布局。

首页被切成四个固定槽位，每个槽位可以从全部模块里任选一项：
天气 / 待办 / 日程 / 金融资讯 / 综合新闻 / 微博热搜 / 抖音热搜 / AI 用量与余额 / 我的图片 / 留空。
`news` 是旧配置里的「资讯 / 当前模块」，跟随 setting 的 panel_module；其余面板项是明确的模块。
槽位矩形与条目几何都在这里定义，渲染层和点击判定共用同一份数据，避免两边各写一套坐标。
"""
SLOT_KEYS = ('top_left', 'top_right', 'middle', 'bottom')
# 面板类模块：完整视图只在中间槽位展开，其它槽位以紧凑列表呈现。
PANEL_KINDS = {'finance': 'finance', 'general': 'news', 'rss': 'rss', 'weibo': 'weibo', 'douyin': 'douyin', 'usage': 'usage', 'photo': 'photo'}
PANEL_VALUES = ('news',) + tuple(PANEL_KINDS)
# 热榜类模块：同一套双列紧凑排版，只有标题与数据源不同。
TREND_KINDS = ('weibo', 'douyin')
TREND_LABELS = {'weibo': '微博热搜', 'douyin': '抖音热搜'}
# 金融资讯的取数来源：(设置键, 显示名)。渲染、设置页与抓取共用这一份，避免各处写死。
NEWS_SOURCES = (
    ('news_wallstreetcn', '华尔街见闻'),
    ('news_eastmoney', '东方财富'),
    ('news_xueqiu', '雪球'),
    ('news_yicai', '第一财经'),
)
NEWS_AI_SOURCES = ('华尔街见闻', '东方财富')


def news_title(settings):
    """启用综合类来源后标题不再强调 AI，避免写着 AI 实际是普通财经。"""
    settings = settings or {}
    if any(settings.get(key, True) for key in ('news_xueqiu', 'news_yicai')):
        return '金融资讯'
    return 'AI 金融资讯'


def news_labels(settings):
    settings = settings or {}
    return [label for key, label in NEWS_SOURCES if settings.get(key, True)]
MODULES = ('weather', 'home', 'todo', 'agenda', 'countdown', 'finance', 'general', 'rss', 'weibo', 'douyin', 'usage', 'photo', 'news', 'off')

LABELS = {
    'weather': '天气',
    'home': '室内环境',
    'todo': '待办事项',
    'agenda': '日程',
    'countdown': '倒数日',
    'news': '资讯 / 当前模块',
    'finance': '金融资讯',
    'general': '综合新闻',
    'rss': 'RSS 订阅',
    'weibo': '微博热搜',
    'douyin': '抖音热搜',
    'usage': 'AI 用量与余额',
    'photo': '我的图片',
    'off': '留空',
}

DEFAULTS = {'top_left': 'weather', 'top_right': 'todo', 'middle': 'news', 'bottom': 'agenda'}

BOXES = {
    'top_left': (30, 147, 296, 330),
    'top_right': (310, 147, 570, 330),
    'middle': (30, 336, 570, 552),
    'bottom': (30, 556, 570, 764),
}
# 上半行只剩一个槽位时，它铺满整行。
WIDE_TOP = (30, 147, 570, 330)

# 首页右下角三个按钮（手机 / 设置 / 退出）占的方块，与 renderer 的 MAIN_* 对应。
# 通栏列表的下沿和两列网格的右下格都要绕开它，否则字会被按钮压住。
ICON_ZONE = (448, 718, 574, 762)


def icon_clash(cell):
    """条目矩形是否压到右下角那排按钮上。"""
    return cell[2] > ICON_ZONE[0] and cell[1] < ICON_ZONE[3] and cell[3] > ICON_ZONE[1]

HEADER_H = 38
MIDDLE_BOX = BOXES['middle']


def value(settings, key):
    name = str((settings or {}).get('slot_' + key) or DEFAULTS[key])
    return name if name in MODULES else 'off'


def panel_kind(settings, name):
    """面板类模块对应的 kind；非面板返回 None。

    `news` 是旧值，含义是「跟随设置里的当前模块」，这里换算成具体 kind，
    这样同一块内容不会被重复摆两次。
    """
    if name == 'news':
        kind = str((settings or {}).get('panel_module', 'finance'))
        if kind in ('codex', 'deepseek'):
            kind = 'usage'
        return kind if kind in ('finance', 'news', 'rss', 'weibo', 'douyin', 'usage', 'photo') else 'finance'
    return PANEL_KINDS.get(name)


def identity(settings, name):
    """去重与渲染判断用的身份：面板项统一折算成 kind。"""
    kind = panel_kind(settings, name)
    return 'panel:' + kind if kind else name


def slots(settings):
    """返回 [(slot_key, module, box, wide), ...]，已剔除留空与重复项。

    同一块内容只能出现一次（`资讯 / 当前模块` 与它对应的具体模块视为同一项）；
    重复时保留靠前的槽位，后面的当作留空。
    """
    chosen = {}
    used = set()
    for key in SLOT_KEYS:
        name = value(settings, key)
        token = identity(settings, name)
        if name != 'off' and token in used:
            name = 'off'
        if name != 'off':
            used.add(token)
        chosen[key] = name
    out = []
    left, right = chosen['top_left'], chosen['top_right']
    if left == 'off' and right == 'off':
        pass
    elif left == 'off':
        out.append(('top_right', right, WIDE_TOP, True))
    elif right == 'off':
        out.append(('top_left', left, WIDE_TOP, True))
    else:
        out.append(('top_left', left, BOXES['top_left'], False))
        out.append(('top_right', right, BOXES['top_right'], False))
    # 上半行整行留空时，宽槽位往上顶；只剩一块时它吃掉整个下半屏。
    wide_keys = [key for key in ('middle', 'bottom') if chosen[key] != 'off']
    middle_top = 336 if out else 147
    if len(wide_keys) == 2:
        boxes = {'middle': (30, middle_top, 570, 552), 'bottom': (30, 556, 570, 764)}
    elif wide_keys:
        boxes = {wide_keys[0]: (30, middle_top, 570, 764)}
    else:
        boxes = {}
    for key in wide_keys:
        out.append((key, chosen[key], boxes[key], True))
    return out


def panel_kinds(settings):
    """首页上实际用到的面板类 kind，按槽位顺序去重；后台按这个清单拉数据。"""
    kinds = []
    for key in SLOT_KEYS:
        kind = panel_kind(settings, value(settings, key))
        if kind and kind not in kinds:
            kinds.append(kind)
    return kinds


def module_at(settings, slot_key):
    for key, module, box, wide in slots(settings):
        if key == slot_key:
            return module, box, wide
    return 'off', BOXES[slot_key], slot_key != 'top_left' and slot_key != 'top_right'


def header(box):
    return (box[0], box[1], box[2], box[1] + HEADER_H)


def rows(box, module, wide):
    """该模块在该槽位里能放下的条目矩形，渲染与点击共用。"""
    x0, y0, x1, y1 = box
    height = y1 - y0
    # 面板类模块（金融资讯/微博/综合新闻/额度/图片）都按资讯的紧凑列表几何排列。
    if module in PANEL_VALUES:
        module = 'news'
    # 底部槽位右下角是手机/设置/退出三个按钮，通栏列表不能压过去；日程是两列排布，
    # 末条落在左半边，所以仍按整高计算（与原来的设计一致）。
    list_bottom = ICON_ZONE[1] - 2 if y1 >= 760 else y1
    if module == 'todo':
        top = y0 + 45
        if wide:
            # 宽槽位排两列，否则右边会空一大片。
            step = 43
            lines = max(0, min(3, (list_bottom - y0 - 45 - 4) // step))
            out = []
            for r in range(lines):
                for c in range(2):
                    left = x0 + 280 * c
                    out.append((left, top + r * step, min(x1, left + 258), top + r * step + step - 2))
            return out[:6]
        step = 43
        count = max(0, min(6, (list_bottom - y0 - 45 - 4) // step))
        return [(x0, top + i * step, x1, top + i * step + step - 2) for i in range(count)]
    if module in ('news', 'countdown'):
        # 行距从 27 收到 25、起点从 48 提到 44：同一条带子里多挤一行出来。
        top = y0 + 44
        step = 25
        count = max(0, min(8, (list_bottom - y0 - 44 - 4) // step))
        return [(x0, top + i * step, x1, top + i * step + step - 1) for i in range(count)]
    if module == 'agenda':
        if wide:
            # 一条一行（日期时间与标题同一行），行高 36 比原来的上下两行省一半高度，
            # 下半屏能放进 4 行 × 2 列；右下角那格留给三个按钮，靠 icon_clash 跳过。
            header, row_h = 36, 36
            lines = max(0, min(5, (height - header) // row_h))
            out = []
            for r in range(lines):
                for c in range(2):
                    left = x0 + 280 * c
                    top = y0 + header + r * row_h
                    cell = (left, top, min(x1, left + 258), top + row_h - 2)
                    if icon_clash(cell):
                        continue
                    out.append(cell)
            return out
        step = 44
        count = max(0, min(3, (height - 42 - 4) // step))
        return [(x0, y0 + 42 + i * step, x1, y0 + 42 + i * step + step - 4) for i in range(count)]
    return []


def capacity(settings, module):
    """首页上该模块一共能显示多少条（用于记录点击下标）。"""
    total = 0
    for key, name, box, wide in slots(settings):
        if name == module:
            total += len(rows(box, module, wide))
    return total
