"""整首诗词上屏的回归：待机屏每种版式都把诗一字不漏地画出来，不出界、不压别的块。

词库六百多首的全量核对在 kindle-standalone/check_poems.py；这里长短各抽一些，CI 里几秒跑完。
判定不靠看图：接管 new_canvas，把每段文字的实际墨迹范围、每条线的范围记下来再断言。
"""
import os,re,sys,tempfile,unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import anthology,app,phone,renderer as ui,store
from store import atomic_json

TZ=ui.TZ; DAY=datetime(2026,12,9,9,30,tzinfo=TZ); WEEKDAYS=set('一二三四五六日')
QUOTE_DRAWERS=('draw_quote_rows','draw_quote_complete','draw_quote')   # 诗块里的字都从这三个函数画出来
DEPTH=[0]
WEATHER=dict(current=dict(temperature_2m=26.4,weather_code=2),
             daily=dict(time=['2026-12-09','2026-12-10'],weather_code=[2,61],temperature_2m_min=[18.2,16.9],
                        temperature_2m_max=[27.6,24.2],precipitation_probability_max=[10,80]))
STATE=dict(weather=WEATHER,weather_at=datetime(2026,12,9,9,5,tzinfo=TZ).isoformat(),
           home=dict(values=dict(temp=dict(ok=True,value=28.0,unit='°C'),humidity=dict(ok=True,value=38.5),
                                 pm25=dict(ok=True,value=7.0))))
def event(offset,clock,title):
    return dict(id='e%d'%offset,date=(DAY+timedelta(days=offset)).date().isoformat(),time=clock,title=title,note='')
EVENTS=[event(0,'09:30','站会'),event(0,'14:00','产品评审会'),event(1,'19:30','和小林吃饭'),event(3,'','取快递'),
        event(5,'10:00','牙医复诊'),event(8,'10:00','季度复盘')]
# 待机屏的八种组合：日历 × 日程 × 天气。每项是 (名字, 覆盖的设置)。
SHAPES=(('方案A',dict(standby_calendar=False,standby_agenda=False)),('紧凑日历',dict(standby_calendar=True,standby_agenda=False)),
        ('日程',dict(standby_calendar=False,standby_agenda=True)),('日历+日程',dict(standby_calendar=True,standby_agenda=True)))
LAYOUTS=tuple((name+weather,dict(shape,standby_weather=shown))
              for name,shape in SHAPES for weather,shown in (('·有天气',True),('·无天气',False)))
def layout(name): return next(settings for label,settings in LAYOUTS if label==name)


class Recorder:
    """记下每段文字的墨迹范围和每条线的范围（逻辑坐标），其余属性转给真正的绘图对象。"""

    def __init__(self,inner): self.inner=inner; self.texts=[]; self.lines=[]

    def text(self,xy,text,**kwargs):
        face=kwargs.get('font'); box=face.getbbox(str(text),anchor=kwargs.get('anchor'))
        ink=(xy[0]+box[0]/ui.SCALE,xy[1]+box[1]/ui.SCALE,xy[0]+box[2]/ui.SCALE,xy[1]+box[3]/ui.SCALE)
        self.texts.append((xy[0],str(text),ink,DEPTH[0]>0))
        return self.inner.text(xy,text,**kwargs)

    def line(self,xy,**kwargs):
        points=list(xy) if isinstance(xy[0],(list,tuple)) else list(zip(xy[::2],xy[1::2]))
        self.lines.append((min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points)))
        return self.inner.line(xy,**kwargs)

    def __getattr__(self,name): return getattr(self.inner,name)


def capture(paint):
    """跑一遍画图函数，返回文字录制器。"""
    box={}; original=ui.new_canvas
    def patched():
        image,draw=original(); box['recorder']=Recorder(draw); return image,box['recorder']
    ui.new_canvas=patched
    try: paint()
    finally: ui.new_canvas=original
    return box['recorder']


def tag(name):
    original=getattr(ui,name)
    def wrapper(*args,**kwargs):
        DEPTH[0]+=1
        try: return original(*args,**kwargs)
        finally: DEPTH[0]-=1
    setattr(ui,name,wrapper)
    return original


def config_with(**override):
    settings=dict(store.DEFAULT_SETTINGS,standby_home=True,quote_src_motivation=False,quote_src_philosophy=False,
                  quote_src_poetry=False,quote_src_anthology=True); settings.update(override)
    return dict(settings=settings,events=EVENTS,countdowns=[])


def overlap(a,b): return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]


def whole(record,text,complete=True):
    """诗一字不漏（complete=False 时允许带省略号截断）、不出界，整帧任意两段文字不相交、线不穿字。"""
    poem=[call for call in record.texts if call[3]]; body=[call for call in poem if not call[1].startswith('——')]
    shown=''.join(call[1] for call in body); expected=ui.inline(text)
    if complete: assert shown==expected,'诗没画全：应有 %d 字，屏上 %d 字'%(len(expected),len(shown))
    else: assert shown==expected or shown.endswith('…') and expected.startswith(shown[:-1]),'截断后没有省略号'
    assert len(poem)-len(body)==1,'署名行应该正好一行'
    texts=[call for call in record.texts if call[1]]
    for call in poem:
        x0,y0,x1,y1=call[2]; assert 30<=x0 and x1<=570 and 0<=y0 and y1<= 745,'诗出界：%r'%call[1][:10]
    for index,a in enumerate(texts):
        for b in texts[index+1:]: assert not overlap(a[2],b[2]),'两段文字压在一起：%r 与 %r'%(a[1][:10],b[1][:10])
    for call in texts:
        for x0,y0,x1,y1 in record.lines:
            inside=(call[2][1]<y0<call[2][3] and call[2][0]<max(x0,x1) and min(x0,x1)<call[2][2]) if y0==y1 else \
                    (call[2][0]<x0<call[2][2] and call[2][1]<max(y0,y1) and min(y0,y1)<call[2][3]) if x0==x1 else False
            assert not inside,'线穿过文字：%r'%call[1][:10]
    return body


def others(record): return [call for call in record.texts if not call[3]]
def has_calendar(record): return bool({call[1] for call in others(record)}&WEEKDAYS)
def agenda_rows(record): return sum(1 for call in others(record) if call[0]==30 and re.fullmatch(r'今天|\d{1,2}/\d{1,2}',call[1]))
def footer(record): return [call[1] for call in others(record) if call[2][1]>=765 and call[0]<100]


class PoemLayoutTests(unittest.TestCase):
    def setUp(self):
        self.restore=[(name,tag(name)) for name in QUOTE_DRAWERS]

    def tearDown(self):
        for name,original in self.restore: setattr(ui,name,original)

    def poem(self,title):
        for row in anthology.load():
            if row[0]==title: return row[1],row[2]
        raise AssertionError('词库里没有《%s》'%title)

    def show(self,title,layout_name='方案A·有天气',signed=True):
        """把这首诗放进指定版式的待机屏，返回 (文字录制器, 诗块正文的每段文字)。"""
        author,text=self.poem(title)
        with patch.object(ui,'quote_of_day',return_value=(text,(author+'《'+title+'》') if signed else '')):
            record=capture(lambda:ui.render_screensaver(config_with(**layout(layout_name)),STATE,DAY))
        return record,whole(record,text)

    def test_sampled_poems_are_drawn_whole_in_every_layout(self):
        for index,(title,author,text) in enumerate(anthology.load()):
            if index%29 and title not in ('石鼓歌','琵琶引'): continue   # 每隔 29 首抽一首，再加上最长的两首
            for name,settings in LAYOUTS:
                try:
                    with patch.object(ui,'quote_of_day',return_value=(text,author+'《'+title+'》')):
                        whole(capture(lambda:ui.render_screensaver(config_with(**settings),STATE,DAY)),text)
                except AssertionError as error:
                    raise AssertionError('%s《%s》在「%s」版式：%s'%(author,title,name,error))

    def test_design_a_gives_short_poems_the_large_weather(self):
        _,body=self.show('登鹳雀楼')
        self.assertGreaterEqual(min(call[2][1] for call in body),440,'绝句只占两行，天气留给大双栏')
        _,long_body=self.show('登高')
        short_h=min(call[2][3]-call[2][1] for call in body)
        mid_h=min(call[2][3]-call[2][1] for call in long_body)
        self.assertGreater(short_h,mid_h,'短诗应比律诗用更大的字号填满留白')
        record,body=self.show('石鼓歌')
        self.assertGreaterEqual(min(call[2][1] for call in body),190,'最长的诗压到一行天气摘要，字号不小于 14')
        self.assertGreaterEqual(min(call[2][3]-call[2][1] for call in body),13,'字号不该小于 14')

    def test_compact_calendar_stays_until_the_poem_no_longer_fits(self):
        record,_=self.show('登鹳雀楼','紧凑日历·有天气')
        self.assertTrue(has_calendar(record),'绝句只占两行，月历要留着'); self.assertIn('省电日历',footer(record))
        record,_=self.show('石鼓歌','紧凑日历·有天气')
        self.assertFalse(has_calendar(record),'长诗放不下时月历整块让位')
        self.assertTrue(any(call[1].startswith('今天 ') for call in others(record)),'天气带还留着')
        self.assertIn('省电待机',footer(record))

    def test_agenda_shrinks_then_yields_to_long_poems(self):
        record,_=self.show('登高','日程·有天气')
        self.assertGreaterEqual(agenda_rows(record),2,'律诗下面至少留两条日程')
        record,_=self.show('石鼓歌','日程·有天气')
        self.assertEqual(agenda_rows(record),0,'一条日程都留不下时日程整块让位')
        self.assertFalse(any(call[1]=='今日及以后' for call in others(record)))

    def test_calendar_and_agenda_keep_a_one_line_poem_and_yield_otherwise(self):
        record,body=self.show('相思','日历+日程·有天气')
        self.assertEqual(len(body),1,'一行放得下的诗照旧是宽版的一行小字')
        self.assertTrue(has_calendar(record)); self.assertIn('省电日历',footer(record)); self.assertGreater(agenda_rows(record),0)
        record,_=self.show('登高','日历+日程·有天气')
        self.assertFalse(has_calendar(record),'一行放不下的整首诗：日历让位')
        self.assertGreater(agenda_rows(record),0,'日程留着'); self.assertIn('省电待机',footer(record))

    def test_quote_without_author_leaves_out_the_signature_line(self):
        author,text=self.poem('登鹳雀楼')
        with patch.object(ui,'quote_of_day',return_value=(text,'')):
            for name,settings in LAYOUTS:
                record=capture(lambda:ui.render_screensaver(config_with(**settings),STATE,DAY))
                self.assertFalse(any(call[1].startswith('——') for call in record.texts if call[3]),name)

    def test_long_single_sentence_is_drawn_whole_instead_of_cut(self):
        sentence='认识自己是一切智慧的开端，未经审视的人生不值得过，'*3+'愿你走得慢一些，也走得远一些。'
        with patch.object(ui,'quote_of_day',return_value=(sentence,'苏格拉底')):
            for name,settings in LAYOUTS:
                whole(capture(lambda:ui.render_screensaver(config_with(**settings),STATE,DAY)),sentence)

    def test_prose_quote_wraps_to_multiple_lines_for_larger_font(self):
        quote='要只按照你同时愿意它成为普遍法则的准则去行动'
        with patch.object(ui,'quote_of_day',return_value=(quote,'康德')):
            record=capture(lambda:ui.render_screensaver(config_with(**layout('方案A·有天气')),STATE,DAY))
        body=whole(record,quote)
        self.assertGreaterEqual(len(body),2,'长名言在待机屏应自动换行而不是硬缩成一行小字')
        self.assertGreaterEqual(min(call[2][3]-call[2][1] for call in body),40,'换行后字号应明显放大')

    def test_oversized_paragraph_is_cut_with_ellipsis_and_stays_inside_the_page(self):
        huge='天地玄黄，宇宙洪荒。'*200
        with patch.object(ui,'quote_of_day',return_value=(huge,'测试')):
            for name,settings in LAYOUTS:
                whole(capture(lambda:ui.render_screensaver(config_with(**settings),STATE,DAY)),huge,complete=False)

    def test_standby_quote_source_can_choose_quote_only_or_poem_only(self):
        # 每日一句同时勾了名言与整首诗词时，待机可单独锁定「仅名言」或「仅诗词」。
        mixed=dict(quote_src_motivation=True,quote_src_philosophy=True,quote_src_poetry=False,quote_src_anthology=True)
        for offset in range(6):
            moment=DAY+timedelta(days=offset)
            seen_quote=[]
            with patch.object(ui,'quote_of_day',side_effect=lambda d,src,au,f:(seen_quote.append(list(src)),('知行合一','王阳明'))[1]):
                ui.render_screensaver(config_with(standby_quote_source='quote',**mixed),STATE,moment)
            self.assertEqual(seen_quote,[['motivation','philosophy']])
            seen_poem=[]
            with patch.object(ui,'quote_of_day',side_effect=lambda d,src,au,f:(seen_poem.append(list(src)),('床前明月光，\n疑是地上霜。','李白《静夜思》'))[1]):
                ui.render_screensaver(config_with(standby_quote_source='poem',**mixed),STATE,moment)
            self.assertEqual(seen_poem,[['anthology']])
            # 即使每日一句没勾诗词，待机选「仅诗词」也默认走内置整首诗词。
            seen_fallback=[]
            only_quotes=dict(quote_src_motivation=True,quote_src_philosophy=True,quote_src_poetry=False,quote_src_anthology=False)
            with patch.object(ui,'quote_of_day',side_effect=lambda d,src,au,f:(seen_fallback.append(list(src)),('床前明月光，\n疑是地上霜。','李白《静夜思》'))[1]):
                ui.render_screensaver(config_with(standby_quote_source='poem',**only_quotes),STATE,moment)
            self.assertEqual(seen_fallback,[['anthology']])

    def test_dashboard_header_shows_the_opening_of_a_poem_on_one_line(self):
        text=self.poem('登高')[1]
        with patch.object(ui,'quote_of_day',return_value=(text,'杜甫《登高》')):
            record=capture(lambda:ui.render(config_with(),dict(battery=None),DAY))
        body=[call for call in record.texts if call[3] and not call[1].startswith('——')]
        self.assertEqual(len(body),1,'看板顶部只放得下一行')
        self.assertTrue(ui.inline(text).startswith(body[0][1].rstrip('…')) and body[0][1].endswith('…'),'截断要带省略号')


class NextPoemTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name); (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        # 渲染层取词库、取缓存走 quotes.data_dir()（环境变量，缺省是程序目录下的 data）；
        # 设备上它就是 self.data，这里指到同一个临时目录。
        patcher=patch.dict(os.environ,{'KINDLE_DESK_DATA':str(self.root/'data')}); patcher.start(); self.addCleanup(patcher.stop)
        self.a=app.Application(self.root); self.moment=datetime(2026,12,9,21,0,tzinfo=TZ)
        self.a.store.change(0,'settings',dict(settings=dict(quote_src_motivation='0',quote_src_philosophy='0',
                                                  quote_src_poetry='0',quote_src_anthology='1')))

    def test_next_poem_repaints_standby_with_the_new_poem(self):
        self.a.enter_standby()
        with patch.object(app,'now',return_value=self.moment):
            first=self.a.frame()
            hit=self.a.next_poem()
        self.assertTrue(hit and hit['skipped']==1,'换一首要落在当天')
        self.assertTrue(self.a.redraw.is_set()); self.assertEqual(self.a.requests.get_nowait(),'standby_refresh','待机中也要立刻重画')
        with patch.object(app,'now',return_value=self.moment): second=self.a.frame()
        self.assertNotEqual(first.tobytes(),second.tobytes())
        with patch.object(app,'now',return_value=self.moment+timedelta(days=1)): third=self.a.frame()
        self.assertEqual(anthology.skip(self.a.data,(self.moment+timedelta(days=1)).date()),0,'第二天回到按日期排的那首')
        self.assertNotEqual(second.tobytes(),third.tobytes())

    def test_settings_page_lists_the_whole_poem_and_a_next_button(self):
        class Fixed(datetime):
            @classmethod
            def now(cls,tz=None): return self.moment
        with patch.object(phone,'datetime',Fixed): html=phone.settings_page(self.a,'/panel').decode('utf-8')
        hit=anthology.pick(self.a.data,self.moment.date())
        self.assertIn('整首诗词 · 离线',html); self.assertIn(hit['text'],html); self.assertIn('换一首',html)
        self.assertIn('共 %d 首'%hit['total'],html); self.assertIn('anthology_next',html)
        self.assertNotIn('词库读不到',html)
        self.assertEqual(html.count('<h2>夜间自动熄屏</h2>'),1,'夜间设置卡片不应被拼进每日一句卡片')


if __name__=='__main__': unittest.main()
