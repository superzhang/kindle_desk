"""每日一句来源开关、老配置迁移、多来源轮换与内置整首诗词库的回归测试。

四个来源各自一个开关（励志短句 / 哲学家 / 今日诗词 / 整首诗词），勾几个就隔天轮换。
这里只测纯逻辑，不联网：诗词用临时目录伪造缓存，整首诗词读程序自带的词库。
"""
import json,os,re,sys,tempfile,unittest
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import anthology,poetry,quotes,store
from store import atomic_json


class SourceSettingTests(unittest.TestCase):
    """设置层：默认值、旧配置迁移、布尔校验。"""

    def read_with(self,settings):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root=Path(temp.name); (root/'data').mkdir()
        atomic_json(root/'data'/'agenda.json',
                    dict(token='c'*48,revision=0,events=[],todos=[],settings=settings))
        return store.Store(root/'data'/'agenda.json').read()['settings']

    def test_defaults_leave_poetry_off(self):
        saved=self.read_with({})
        self.assertTrue(saved['quote_src_motivation'])
        self.assertTrue(saved['quote_src_philosophy'])
        self.assertFalse(saved['quote_src_poetry'],'诗词要联网，默认不勾')
        self.assertFalse(saved['quote_src_anthology'],'整首诗词会让待机屏整块换成诗，默认不勾')

    def test_legacy_single_source_migrates(self):
        # 旧配置只认一个 quote_source。其中勾着「今日诗词」的换成不联网的「整首诗词」：
        # 那个接口每次只给一句，用户要的是完整的诗。
        cases={'both':((True,True,False),False),'motivation':((True,False,False),False),
               'philosophy':((False,True,False),False),'poetry':((False,False,False),True)}
        for legacy,(expected,poem) in cases.items():
            saved=self.read_with({'quote_source':legacy})
            got=tuple(saved[key] for key in store.QUOTE_SWITCH_KEYS)
            self.assertEqual(got,expected+(poem,),'旧配置 %s 迁移错了：%r'%(legacy,got))

    def test_existing_switches_not_overwritten(self):
        saved=self.read_with({'quote_source':'poetry','quote_src_motivation':False,
                              'quote_src_philosophy':True,'quote_src_poetry':True})
        self.assertEqual(tuple(saved[k] for k in store.QUOTE_SWITCH_KEYS),(False,True,False,True),
                         '已经有新键时不该被旧的 quote_source 覆盖；勾着的今日诗词换成整首诗词')

    def test_anthology_switch_is_never_migrated_twice(self):
        saved=self.read_with({'quote_src_poetry':True,'quote_src_anthology':False})
        self.assertEqual((saved['quote_src_poetry'],saved['quote_src_anthology']),(True,False),
                         '自己选过「整首诗词」以后，读取设置不许再替用户改')

    def test_switch_keys_are_boolean_settings(self):
        for key in store.QUOTE_SWITCH_KEYS:
            self.assertIn(key,store.BOOLEAN_SETTINGS)
            self.assertIs(store.setting_value(key,'1'),True)
            self.assertIs(store.setting_value(key,'0'),False)


class RotationTests(unittest.TestCase):
    """选句层：同日稳定、多来源轮流、诗词缺席时让位。"""

    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.data=Path(temp.name)
        patcher=patch.dict(os.environ,{'KINDLE_DESK_DATA':str(self.data)})
        patcher.start(); self.addCleanup(patcher.stop)
        quotes._CACHE.update(key=None,value=None)

    def test_enabled_sources_order_and_fallback(self):
        self.assertEqual(quotes.enabled_sources({}),['motivation','philosophy'],
                         '老配置全缺时按混合来源')
        self.assertEqual(quotes.enabled_sources({'quote_src_motivation':False,
                                                 'quote_src_philosophy':True,
                                                 'quote_src_poetry':True}),['philosophy','poetry'])
        self.assertEqual(quotes.enabled_sources({'quote_src_motivation':False,
                                                 'quote_src_philosophy':False,
                                                 'quote_src_poetry':False}),['motivation','philosophy'],
                         '一个都不勾按混合算，要关句子用显示总开关')
        self.assertEqual(quotes.enabled_sources(dict(quote_src_motivation=False,quote_src_philosophy=False,
                                                     quote_src_poetry=False,quote_src_anthology=True)),['anthology'])
        self.assertEqual(quotes.enabled_sources(dict(quote_src_motivation=False,quote_src_philosophy=True,
                                                     quote_src_poetry=True,quote_src_anthology=True)),
                         ['philosophy','poetry','anthology'],'勾几个就按勾选顺序轮')

    def test_same_day_stable_next_day_changes(self):
        day=date(2026,12,8)
        first=quotes.quote_of_day(day,['philosophy'])
        self.assertEqual(first,quotes.quote_of_day(day,['philosophy']),'同一天必须同一句')
        self.assertNotEqual(first,quotes.quote_of_day(day+timedelta(days=1),['philosophy']))

    def test_two_sources_alternate_by_day(self):
        start=date(2026,12,8)
        authors=[quotes.quote_of_day(start+timedelta(days=i),['motivation','philosophy'])[1]
                 for i in range(6)]
        self.assertTrue(any(authors),'哲学家来源应该轮到')
        self.assertTrue(any(not author for author in authors),'励志短句应该轮到')
        for left,right in zip(authors,authors[1:]):
            self.assertNotEqual(bool(left),bool(right),'两个来源应隔天交替：%r'%authors)

    def test_poetry_missing_falls_back_to_quoted_line(self):
        text,author=quotes.quote_of_day(date(2026,12,8),['poetry'])
        self.assertTrue(text,'不能留空')
        self.assertTrue(author,'诗词取不到时应退回有出处的句子，而不是随手一句励志语')

    def test_poetry_cache_is_used_when_present(self):
        day=date(2026,12,8)
        poetry.save(poetry.cache_path(self.data),
                    dict(date=day.isoformat(),content='海上生明月',origin='张九龄《望月怀远》',category='唐诗'))
        text,_=quotes.quote_of_day(day,['poetry'])
        self.assertEqual(text,'海上生明月')

    def test_poetry_drops_out_of_rotation_without_cache(self):
        start=date(2026,12,8)
        # 哲学 + 诗词，但没有缓存：诗词退出轮换，每天都该是带作者的句子，且不能崩。
        for offset in range(3):
            text,author=quotes.quote_of_day(start+timedelta(days=offset),['philosophy','poetry'])
            self.assertTrue(text)
            self.assertTrue(author,'没有诗词缓存时不该轮到空白的诗词位')

    def test_empty_source_list_still_returns_a_line(self):
        self.assertTrue(quotes.quote_of_day(date(2026,12,8),[])[0])

    def test_anthology_leaves_rotation_when_library_is_unreadable(self):
        # 只勾了整首诗词而词库读不到：这一路退出轮换，屏上退回有出处的句子，不留空白。
        with patch.object(anthology,'load',return_value=()):
            text,author=quotes.quote_of_day(date(2026,12,8),['anthology'])
        self.assertTrue(text and author)


class AnthologyTests(unittest.TestCase):
    """内置词库：按日期轮换、换一首、文件缺失或损坏都不拖垮看板。"""

    LIBRARY=ROOT/'poems.json'

    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.data=Path(temp.name)/'data'; self.data.mkdir()

    def test_library_is_complete_and_licensed(self):
        payload=json.loads(self.LIBRARY.read_text(encoding='utf-8'))
        poems=anthology.load(self.LIBRARY)
        self.assertGreater(len(poems),600); self.assertEqual(payload['count'],len(poems))
        self.assertIn('MIT',payload['license']); self.assertIn('chinese-poetry',payload['source'])
        for title,author,text in poems:
            self.assertTrue(title and author and '\n' in text,'每一首都要有题目、作者和分行的正文：%r'%((title,author),))
            self.assertIsNone(re.search(r'[ \t\u3000\[\]]',text),'正文里不该有空白或校勘方括号：%s《%s》'%(author,title))
        self.assertEqual(len({(author,text) for _title,author,text in poems}),len(poems),'同一首不该重复收录')

    def test_every_poem_comes_up_once_per_cycle(self):
        total=anthology.count(self.LIBRARY); start=date(2026,1,1)
        seen=[anthology.pick(self.data,start+timedelta(days=offset))['index'] for offset in range(total)]
        self.assertEqual(sorted(seen),list(range(total)),'一个周期里每首正好轮到一次')
        self.assertEqual(anthology.pick(self.data,start),anthology.pick(self.data,start),'同一天必须是同一首')

    def test_bump_moves_to_next_poem_for_today_only(self):
        day=date(2026,12,9); first=anthology.pick(self.data,day)
        second=anthology.bump(self.data,day); third=anthology.bump(self.data,day)
        self.assertEqual(second['index'],(first['index']+1)%first['total'])
        self.assertEqual(third['index'],(first['index']+2)%first['total']); self.assertEqual(third['skipped'],2)
        self.assertEqual(anthology.pick(self.data,day+timedelta(days=1))['skipped'],0,'第二天回到按日期排的那首')
        self.assertTrue((self.data/'anthology-skip.json').is_file())

    def test_missing_or_broken_library_is_empty_not_fatal(self):
        day=date(2026,12,9); missing=self.data/'nope.json'
        self.assertEqual(anthology.count(missing),0)
        self.assertIsNone(anthology.pick(self.data,day,missing)); self.assertIsNone(anthology.bump(self.data,day,missing))
        broken=self.data/'broken.json'
        for raw in ('{"poems":[[1,2],"x",["只有两条"]]}','{"poems":"不是列表"}','not json'):
            broken.write_text(raw,encoding='utf-8'); self.assertEqual(anthology.load(broken,refresh=True),(),raw)
        self.assertTrue(anthology.load(self.LIBRARY),'换一个路径读，不该被上一个路径的空缓存挡住')

    def test_quote_pipeline_serves_whole_poem_by_date(self):
        patcher=patch.dict(os.environ,{'KINDLE_DESK_DATA':str(self.data.parent)})
        patcher.start(); self.addCleanup(patcher.stop)
        for offset in range(5):
            day=date(2026,12,9)+timedelta(days=offset)
            hit=anthology.pick(self.data.parent,day)
            self.assertEqual(quotes.quote_of_day(day,['anthology']),(hit['text'],hit['label']))
            self.assertIn('\n',hit['text'],'取到的必须是整首，不是一句')


if __name__=='__main__':
    unittest.main()
