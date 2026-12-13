"""每日一句：励志短句、哲学家、今日诗词、整首诗词四个来源。

各有一个开关，勾几个就轮着来：第 N 天用第 N % 来源数 那个来源，
每个来源内部再按天取句。同一天里始终同一句，过零点才换。

「今日诗词」联网取句，接口每次只给一首诗里的一句；「整首诗词」是随程序自带的
唐诗、宋词三百首，不联网，每天一首整首（见 anthology.py）。

自定义：在设备的 kindle-standalone/data/quotes.txt 里一行写一句，
文件存在且非空时，励志短句这一路只用这份自定义列表；删掉文件就回到内置列表。
"""
from datetime import date
from pathlib import Path
import os
import random

# 来源开关：(设置键, 界面标签, 内部代号, 一句话说明)。顺序即轮换顺序。
SOURCES = (
    ('quote_src_motivation', '励志短句', 'motivation', '内置短句，可用 quotes.txt 换成自己的'),
    ('quote_src_philosophy', '哲学家', 'philosophy', '从下面勾选的哲学家里取'),
    ('quote_src_poetry', '今日诗词', 'poetry', '每天联网取一句，离线时用缓存'),
    ('quote_src_anthology', '整首诗词', 'anthology', '内置唐诗、宋词三百首，每天一首整首'),
)
SOURCE_KEYS = tuple(row[0] for row in SOURCES)
SOURCE_NAMES = tuple(row[2] for row in SOURCES)
# 老配置没有这三个键时（只有一个 quote_source）按混合来源算，与旧版 both 一致。
FALLBACK_SOURCES = ('motivation', 'philosophy')

# 内置语句，控制在 18 字以内，保证首页顶部一行放得下。
BUILTIN = (
    '每天进步一点点，就了不起',
    '山高路远，走下去就到了',
    '慢一点没关系，别停下来',
    '今天的努力，是明天的底气',
    '先完成，再完美',
    '想都是问题，做才是答案',
    '行动是治愈焦虑的良药',
    '路虽远，行则将至',
    '事虽难，做则必成',
    '千里之行，始于足下',
    '不积跬步，无以至千里',
    '锲而不舍，金石可镂',
    '滴水穿石，绳锯木断',
    '宝剑锋从磨砺出',
    '梅花香自苦寒来',
    '有志者，事竟成',
    '天行健，君子以自强不息',
    '地势坤，君子以厚德载物',
    '静以修身，俭以养德',
    '淡泊明志，宁静致远',
    '业精于勤，荒于嬉',
    '天道酬勤，力耕不欺',
    '厚积薄发，水到渠成',
    '一勤天下无难事',
    '世上无难事，只怕有心人',
    '岁月不居，时节如流',
    '一念放下，万般自在',
    '心之所向，素履以往',
    '只管耕耘，不问收获',
    '把简单的事做好，就不简单',
    '把时间花在进步上',
    '把想做的事，写下来',
    '一步一个脚印，踏实走',
    '专注当下，万事可期',
    '沉住气，把事做完',
    '稳住，你能行',
    '别急，好戏在后头',
    '慢慢来，比较快',
    '每天都是新的开始',
    '与其抱怨，不如改变',
    '读书是最低成本的成长',
    '身体是革命的本钱',
    '早睡早起，精神百倍',
    '心若向阳，无畏悲伤',
    '你若盛开，清风自来',
    '心有光芒，必有远方',
    '保持热爱，奔赴山海',
    '所有热爱，都值得坚持',
    '认真生活，就能找到答案',
    '日子是过以后，不是过从前',
    '今天多学一点，明天少求一次',
    '再小的努力，乘以三百六十五',
)

# 哲学家语录。key 只用于设置项存储，名称与出处显示在手机端。
# 只收出处明确的句子：网络流传但存疑的（如大量「尼采说」）一律不收。
AUTHORS = (
    ('laozi', '老子', '《道德经》'),
    ('kongzi', '孔子', '《论语》'),
    ('zhuangzi', '庄子', '《庄子》'),
    ('mengzi', '孟子', '《孟子》'),
    ('wangyangming', '王阳明', '《传习录》'),
    ('zengguofan', '曾国藩', '《家书》'),
    ('nietzsche', '尼采', '《查拉图斯特拉如是说》等'),
    ('kant', '康德', '《实践理性批判》等'),
    ('schopenhauer', '叔本华', '《附录与补遗》等'),
    ('socrates', '苏格拉底', '柏拉图《申辩篇》'),
    ('marcus', '马可·奥勒留', '《沉思录》'),
    ('pascal', '帕斯卡', '《思想录》'),
    ('luxun', '鲁迅', '《热风》《故乡》等'),
)

PHILOSOPHY = {
    'laozi': (
        '上善若水，水善利万物而不争',
        '千里之行，始于足下',
        '知人者智，自知者明',
        '胜人者有力，自胜者强',
        '天下难事，必作于易；天下大事，必作于细',
        '祸兮福之所倚，福兮祸之所伏',
        '知足不辱，知止不殆',
        '大直若屈，大巧若拙，大辩若讷',
        '为学日益，为道日损',
        '柔弱胜刚强',
        '少则得，多则惑',
        '反者道之动，弱者道之用',
    ),
    'kongzi': (
        '学而不思则罔，思而不学则殆',
        '知之为知之，不知为不知，是知也',
        '君子和而不同，小人同而不和',
        '三人行，必有我师焉',
        '敏而好学，不耻下问',
        '己所不欲，勿施于人',
        '不患人之不己知，患不知人也',
        '岁寒，然后知松柏之后凋也',
        '逝者如斯夫，不舍昼夜',
        '君子求诸己，小人求诸人',
        '德不孤，必有邻',
        '工欲善其事，必先利其器',
        '人无远虑，必有近忧',
        '君子坦荡荡，小人长戚戚',
        '见贤思齐焉，见不贤而内自省也',
    ),
    'zhuangzi': (
        '吾生也有涯，而知也无涯',
        '天地与我并生，万物与我为一',
        '相濡以沫，不如相忘于江湖',
        '井蛙不可语海，夏虫不可语冰',
        '人皆知有用之用，而莫知无用之用',
        '大知闲闲，小知间间',
        '至人之用心若镜，不将不迎',
        '泉涸，鱼相与处于陆',
    ),
    'mengzi': (
        '富贵不能淫，贫贱不能移，威武不能屈',
        '尽信书，则不如无书',
        '老吾老，以及人之老',
        '得道者多助，失道者寡助',
        '生于忧患，死于安乐',
        '民为贵，社稷次之，君为轻',
        '穷则独善其身，达则兼善天下',
        '天将降大任于是人也，必先苦其心志',
    ),
    'wangyangming': (
        '知行合一',
        '心即理也',
        '致良知',
        '破山中贼易，破心中贼难',
        '人须在事上磨，方立得住',
        '你未看此花时，此花与汝心同归于寂',
        '无善无恶心之体，有善有恶意之动',
        '此心光明，亦复何言',
        '志不立，天下无可成之事',
        '学须反己',
    ),
    'zengguofan': (
        '不为圣贤，便为禽兽',
        '天下古今之庸人，皆以一惰字致败',
        '凡事皆有极困极难之时，打得通的便是好汉',
        '家俭则兴，人勤则健',
        '读书之法，在循序而渐进，熟读而精思',
        '择友乃人生第一要义',
    ),
    'nietzsche': (
        '那些杀不死我的，使我更强大',
        '与恶龙缠斗过久，自身亦成为恶龙；凝视深渊过久，深渊将回以凝视',
        '一个人知道自己为什么而活，就可以忍受任何一种生活',
        '每一个不曾起舞的日子，都是对生命的辜负',
        '谁终将声震人间，必长久深自缄默',
        '人是一根绳索，架于超人与末人之间',
        '不能听命于自己者，就要受命于他人',
        '一切写作之物，我只喜爱用自己心血写成的',
        '我的时代还没有到来，有些人死后方生',
    ),
    'kant': (
        '有两样东西，我愈思考愈觉神奇：头顶的星空与心中的道德律',
        '要这样行动：永远把人类当作目的，绝不仅仅当作手段',
        '要只按照你同时愿意它成为普遍法则的准则去行动',
        '启蒙是人摆脱自己所加之于自己的不成熟状态',
        '我不得不悬置知识，以便为信仰留出地盘',
        '美是无一切利害关系的愉悦对象',
        '人只有通过教育才能成为人',
    ),
    'schopenhauer': (
        '人生如钟摆，在痛苦与无聊之间来回摆动',
        '一个人只有在独处时才能成为自己',
        '世界是我的表象',
        '读书是让别人代替自己思考',
        '财富像海水，喝得越多越渴',
        '没有相当的孤独，就没有真正的自由',
        '虚荣使人健谈，骄傲却使人沉默',
    ),
    'socrates': (
        '未经审视的人生不值得过',
        '我唯一知道的，就是我一无所知',
        '认识你自己',
        '好人不可能受到伤害，无论生前还是死后',
        '智慧始于惊奇',
    ),
    'marcus': (
        '你所拥有的只有当下这一刻',
        '阻碍行动的会成为行动本身，挡路的石头会变成路',
        '不要浪费时间去争论好人该是什么样，去做一个好人',
        '向内看，善的源泉在你心中',
        '一切都在变化，你自己也在其中',
        '痛苦本身不可怕，可怕的是你以为它不可忍受',
    ),
    'pascal': (
        '人是一根会思想的苇草',
        '人的全部尊严在于思想',
        '人类所有的痛苦都来自不肯独自待在房间里',
        '心有其理，理不知其然',
    ),
    'luxun': (
        '其实地上本没有路，走的人多了，也便成了路',
        '真的猛士，敢于直面惨淡的人生',
        '无穷的远方，无数的人们，都和我有关',
        '愿中国青年都摆脱冷气，只是向上走',
        '从来如此，便对么',
        '希望是本无所谓有，无所谓无的',
    ),
}

_CACHE = {'key': None, 'value': None}


# 节日当天替换成应景的一句（仅在用内置列表时生效）。
FESTIVAL_QUOTES = {
    '元旦': '新的一年，从今天开始',
    '春节': '新春吉祥，万事顺遂',
    '元宵节': '花好月圆，今夜团圆',
    '龙抬头': '抬头见喜，万事开头顺',
    '端午节': '端午安康，日日顺遂',
    '七夕': '愿有情人，终成眷属',
    '中秋节': '但愿人长久，千里共婵娟',
    '重阳节': '登高望远，岁岁安康',
    '腊八节': '腊八一过，年味渐浓',
    '除夕': '旧岁已辞，新岁可期',
    '劳动节': '辛苦了，今天好好歇',
    '青年节': '青春正好，不负韶华',
    '儿童节': '保持童心，快乐常在',
    '教师节': '感念师恩，铭记教诲',
    '国庆节': '山河无恙，人间皆安',
    '妇女节': '愿你被世界温柔以待',
    '植树节': '种一棵树，等它长大',
    '母亲节': '妈妈的爱，从不打烊',
    '父亲节': '父爱无声，重于千钧',
}


def data_dir():
    """设备上的 data 目录；测试用 KINDLE_DESK_DATA 指到临时目录。"""
    return Path(os.environ.get('KINDLE_DESK_DATA', str(Path(__file__).resolve().parent / 'data')))


def quote_file():
    return data_dir() / 'quotes.txt'


def poetry_quote(day):
    """当天缓存的「今日诗词」，返回 (句子, 作者标签)；没缓存就返回 None。

    poetry 模块是懒加载的：不选诗词来源的配置完全不受影响，缺文件也不会炸。
    """
    try:
        import poetry
        return poetry.cached(poetry.cache_path(data_dir()), day)
    except (ImportError, OSError, ValueError, TypeError):
        return None


def anthology_poem(day):
    """内置诗词库里当天那一首，返回 (整首正文, 作者标签)；词库读不到就返回 None。

    和 poetry_quote 一样按数据目录找「换一首」的记录，测试用 KINDLE_DESK_DATA 指到临时目录。
    """
    try:
        import anthology
        hit = anthology.pick(data_dir(), day)
    except (ImportError, OSError, ValueError, TypeError, AttributeError):
        return None
    return (hit['text'], hit['label']) if hit else None


# 当天可能取不到的两个来源：没有内容时它先退出轮换，屏上不会空着。
DAILY_HITS = {'poetry': poetry_quote, 'anthology': anthology_poem}


def custom_quotes():
    """data/quotes.txt 里的自定义语句；没有就用空元组。"""
    path = quote_file()
    try:
        if path.is_file():
            lines = [line.strip() for line in path.read_text(encoding='utf-8').splitlines()]
            return tuple(line for line in lines if line and not line.startswith('#'))[:400]
    except (OSError, UnicodeDecodeError):
        pass
    return ()


def quotes():
    """自定义列表优先，否则内置列表。"""
    return custom_quotes() or BUILTIN


def author_names():
    """(key, 名称, 出处)，供手机端渲染多选。"""
    return tuple(AUTHORS)


def pool(source='both', selected=(), custom=None):
    """按来源与作者筛出的 [(句子, 作者)]。作者留空表示全部哲学家。"""
    merged = []
    if source in ('both', 'motivation'):
        merged += [(line, '') for line in (custom if custom is not None else custom_quotes()) or BUILTIN]
    if source in ('both', 'philosophy'):
        chosen = set(selected or ()) or {key for key, _, _ in AUTHORS}
        for key, name, _ in AUTHORS:
            if key in chosen:
                merged += [(line, name) for line in PHILOSOPHY.get(key, ())]
    return merged


def enabled_sources(settings):
    """手机端勾了哪些来源，按 SOURCES 顺序返回内部代号。

    三个键全缺（老配置）按混合来源处理；一个都不勾也按混合处理——
    要彻底不显示句子，用上面那个「显示」总开关，别让用户猜空勾是什么意思。
    """
    settings = settings or {}
    if not any(key in settings for key in SOURCE_KEYS):
        return list(FALLBACK_SOURCES)
    # 联网取句和内置诗词库默认都不勾：前者要联网，后者会让待机屏整块换成诗。老配置里
    # 勾着「今日诗词」的，读取设置时已经换成了「整首诗词」（store.migrate_quote_anthology）。
    defaults = dict.fromkeys(SOURCE_KEYS, True)
    defaults['quote_src_poetry'] = False
    defaults['quote_src_anthology'] = False
    return [name for key, _label, name, _hint in SOURCES if settings.get(key, defaults[key]) is not False] \
        or list(FALLBACK_SOURCES)


def _source_order(source):
    """把旧的单值 source（'both'/'philosophy'/…）和新的来源列表统一成有序列表。"""
    if isinstance(source, (list, tuple, set)):
        order = [name for name in SOURCE_NAMES if name in source]
    elif source == 'both' or source is None:
        order = list(FALLBACK_SOURCES)
    elif source in SOURCE_NAMES:
        order = [source]
    else:
        order = list(FALLBACK_SOURCES)
    return order or list(FALLBACK_SOURCES)


def quote_of_day(day=None, source='both', selected=(), festivals=()):
    """当天的一句，返回 (句子, 作者)。

    source 既接受单个来源字符串（兼容旧调用），也接受来源列表（手机端勾选）。
    多个来源按天轮换，不是一个池子里混抽——诗词每天更新，混进几百条的池子里
    就几乎轮不到它了。当天没取到诗词时它先退出轮换，屏上不会空着。
    """
    day = day or date.today()
    order = _source_order(source)
    usable = [name for name in order if name not in DAILY_HITS or DAILY_HITS[name](day)]
    if not usable:
        # 只勾了诗词又没取到：退回哲学家——有出处的句子更像「一句诗」，
        # 也比随手一句励志语更经得起天天看。
        order = list(FALLBACK_SOURCES)
        usable = ['philosophy']
    picked = usable[day.toordinal() % len(usable)]
    if picked in DAILY_HITS:
        hit = DAILY_HITS[picked](day)
        if hit: return hit
        picked = next((name for name in usable if name not in DAILY_HITS), 'philosophy')
    custom = custom_quotes()
    if picked == 'motivation' and not custom:
        for name in festivals or ():
            chosen = FESTIVAL_QUOTES.get(name)
            if chosen:
                return chosen, ''
    items = pool(picked, selected, custom) or [(line, '') for line in (custom or BUILTIN)]
    key = (day.toordinal(), tuple(order), picked, tuple(selected), len(items), items[0][0], items[-1][0])
    if _CACHE['key'] == key:
        return _CACHE['value']
    order_items = list(items)
    random.Random(len(order_items) * 7919).shuffle(order_items)
    chosen = order_items[day.toordinal() % len(order_items)]
    _CACHE.update(key=key, value=chosen)
    return chosen


def daily_quote(day=None, festivals=()):
    """兼容旧调用：只要句子。"""
    return quote_of_day(day, 'both', (), festivals)[0]
