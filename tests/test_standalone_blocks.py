"""诗词版式（sleep_display=blocks）的回归：横向天气带 + 大幅诗词、内容模块可换、设置校验。

复用 test_standalone_poems 的录制器与示例数据，判定不靠看图。
"""
import sys,tempfile,unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kindle-standalone'))
sys.path.insert(0,str(ROOT/'tests'))
import anthology,app,phone,renderer as ui,store
from store import atomic_json

pm=__import__('test_standalone_poems')   # 复用录制器与示例数据
DAY=pm.DAY


def overlap(a,b): return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]


def tidy(record,label):
    """整帧通用检查：任意两段文字不相交、线不穿字、文字不出屏。"""
    texts=[call for call in record.texts if call[1]]
    for call in texts:
        x0,y0,x1,y1=call[2]
        assert 0<=x0 and x1<=600 and 0<=y0 and y1<=800,'%s：文字出屏 %r (%.0f,%.0f)-(%.0f,%.0f)'%(label,call[1][:12],x0,y0,x1,y1)
    for i,a in enumerate(texts):
        for b in texts[i+1:]:
            assert not overlap(a[2],b[2]),'%s：两段文字压在一起 %r 与 %r'%(label,a[1][:10],b[1][:10])
    for call in texts:
        for x0,y0,x1,y1 in record.lines:
            inside=(call[2][1]<y0<call[2][3] and call[2][0]<max(x0,x1) and min(x0,x1)<call[2][2]) if y0==y1 else \
                    (call[2][0]<x0<call[2][2] and call[2][1]<max(y0,y1) and min(y0,y1)<call[2][3]) if x0==x1 else False
            assert not inside,'%s：线穿过文字 %r'%(label,call[1][:10])


def poem(title):
    for row in anthology.load():
        if row[0]==title: return row[1],row[2]
    raise AssertionError('词库里没有《%s》'%title)


class PoemLayoutTests(unittest.TestCase):
    def setUp(self):
        self.restore=[(name,pm.tag(name)) for name in pm.QUOTE_DRAWERS]

    def tearDown(self):
        for name,original in self.restore: setattr(ui,name,original)

    def show(self,**settings):
        """诗词版式出一帧（诗固定为《登高》），返回文字录制器。"""
        author,text=poem('登高')
        opts=dict(sleep_display='blocks',standby_weather=True,standby_home=True)
        opts.update(settings)
        with patch.object(ui,'quote_of_day',return_value=(text,author+'《登高》')):
            record=pm.capture(lambda:ui.render_screensaver(pm.config_with(**opts),pm.STATE,DAY))
        tidy(record,str(settings))
        return record

    def test_default_frame_is_band_plus_vertical_poem(self):
        record=self.show()
        texts={call[1] for call in record.texts}
        for need in ('26°','24°','杜','甫','《登高》'):
            self.assertIn(need,texts,'诗词版式缺 %r：%r'%(need,sorted(texts)[:12]))
        for first in ('风','渚','无','不','万','百','艰','潦'):
            self.assertIn(first,texts,'竖排从左往右，八个句首都要在')
        self.assertNotIn('2026年12月',texts,'月历不该再出现在诗词版式')
        for ch in ('杜','甫'):
            calls=[call for call in record.texts if call[1]==ch]
            self.assertTrue(calls and calls[0][2][1]>660,'%s 应在底部落款里：%r'%(ch,calls))
        wind=[call for call in record.texts if call[1]=='风']
        self.assertTrue(wind and 292<wind[0][2][1]<520,'竖排诗应在天气带下方居中：%r'%wind)
        self.assertIn('省电待机',[call[1] for call in record.texts if call[2][1]>=765])

    def test_weather_off_gives_the_poem_the_whole_content_area(self):
        record=self.show(standby_weather=False)
        texts=[call[1] for call in record.texts]
        self.assertNotIn('26°',texts,'关掉天气后不该再画天气带')
        wind=[call for call in record.texts if call[1]=='风']
        self.assertTrue(wind and 148<wind[0][2][1]<400,'诗应从头部下方排起并居中：%r'%wind)

    def test_long_poem_falls_back_to_horizontal_and_stays_whole(self):
        author,text=poem('石鼓歌')
        with patch.object(ui,'quote_of_day',return_value=(text,author+'《石鼓歌》')):
            record=pm.capture(lambda:ui.render_screensaver(
                pm.config_with(sleep_display='blocks',standby_weather=True,standby_home=True),pm.STATE,DAY))
        tidy(record,'石鼓歌')
        pm.whole(record,text)   # 一字不漏、不出界、署名一行
        texts=[call[1] for call in record.texts]
        self.assertIn('26°',texts,'天气带还在')
        self.assertNotIn('2026年12月',texts,'月历不在诗词版式里')

    def test_the_longest_library_poem_still_fits_whole(self):
        # 琵琶引 704 字是词库上限：竖排列数不够转横排，保底字号也要放得下，不许出省略号
        author,text=poem('琵琶引')
        with patch.object(ui,'quote_of_day',return_value=(text,author+'《琵琶引》')):
            record=pm.capture(lambda:ui.render_screensaver(
                pm.config_with(sleep_display='blocks',standby_weather=True,standby_home=True),pm.STATE,DAY))
        tidy(record,'琵琶引')
        pm.whole(record,text)
        self.assertNotIn('…',[call[1] for call in record.texts if not call[1].startswith('——')])

    def test_quote_disabled_falls_back_to_agenda(self):
        record=self.show(standby_quote=False)
        bottom=[call for call in record.texts if call[1]=='今日及以后' and call[2][1]>150]
        self.assertTrue(bottom,'没有句子时内容区应退回「今日及以后」')

    def test_missing_weather_data_still_renders(self):
        author,text=poem('登高')
        with patch.object(ui,'quote_of_day',return_value=(text,author+'《登高》')):
            record=pm.capture(lambda:ui.render_screensaver(
                pm.config_with(sleep_display='blocks',standby_weather=True,standby_home=True),dict(battery=None),DAY))
        tidy(record,'无天气数据')
        texts=[call[1] for call in record.texts]
        self.assertNotIn('26°',texts,'没有数据不画天气带')
        self.assertIn('风',texts,'诗照常整首')

    def test_content_module_can_be_swapped(self):
        self.assertIn('室内环境',[call[1] for call in self.show(standby_block_bottom='indoor').texts])
        self.assertIn('今日及以后',[call[1] for call in self.show(standby_block_bottom='agenda').texts])
        self.assertIn('风',[call[1] for call in self.show(standby_block_bottom='nonsense').texts],'无效值退回每日一句')

    def test_stored_calendar_or_weather_slots_are_ignored(self):
        # 老配置里可能存着 'weather'/'calendar'：这两个模块已不在诗词版式里，读取时退回每日一句
        record=self.show(standby_block_bottom='calendar')
        self.assertIn('风',[call[1] for call in record.texts])

    def test_vertical_title_never_overlaps_rightmost_column(self):
        for title in ('凤栖梧·蝶恋花','古从军行','关山月','同从弟销南斋玩月忆山阴崔少府'):
            author,text=poem(title)
            with patch.object(ui,'quote_of_day',return_value=(text,author+'《'+title+'》')):
                record=pm.capture(lambda:ui.render_screensaver(
                    pm.config_with(sleep_display='blocks',standby_weather=True,standby_home=True),pm.STATE,DAY))
            tidy(record,title)


class BlockSettingTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name); (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        patcher=patch.dict(__import__('os').environ,{'KINDLE_DESK_DATA':str(self.root/'data')})
        patcher.start(); self.addCleanup(patcher.stop)
        self.a=app.Application(self.root)

    def test_block_settings_validate_and_round_trip(self):
        from store import setting_value
        for good,bad in (('quote','weather'),('agenda','calendar'),('countdown','')):
            self.assertEqual(setting_value('standby_block_bottom',good),good)
            with self.assertRaises(ValueError): setting_value('standby_block_bottom',bad)
        with self.assertRaises(ValueError): setting_value('standby_block_left','quote')   # 左右槽位已废弃
        self.assertEqual(setting_value('sleep_display','blocks'),'blocks')
        self.a.store.change(0,'settings',dict(settings=dict(sleep_display='blocks',standby_block_bottom='agenda')))
        self.assertEqual(self.a.store.read()['settings']['standby_block_bottom'],'agenda')

    def test_settings_page_lists_the_poem_layout_and_content_module(self):
        class Fixed(datetime):
            @classmethod
            def now(cls,tz=None): return datetime(2026,12,12,21,0,tzinfo=ui.TZ)
        with patch.object(phone,'datetime',Fixed):
            html=phone.settings_page(self.a,'/panel').decode('utf-8')
        self.assertIn('诗词版式',html)
        self.assertIn('name="standby_block_bottom"',html)
        self.assertNotIn('standby_block_left',html,'左右槽位下拉应已移除')
        self.assertNotIn('standby_block_right',html)


if __name__=='__main__': unittest.main()
