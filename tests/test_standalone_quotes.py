"""每日一句来源开关、老配置迁移与多来源轮换的回归测试。

三个来源各自一个开关（励志短句 / 哲学家 / 今日诗词），勾几个就隔天轮换。
这里只测纯逻辑，不联网：诗词用临时目录伪造缓存。
"""
import os,sys,tempfile,unittest
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import poetry,quotes,store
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

    def test_legacy_single_source_migrates(self):
        cases={'both':(True,True,False),'motivation':(True,False,False),
               'philosophy':(False,True,False),'poetry':(False,False,True)}
        for legacy,expected in cases.items():
            saved=self.read_with({'quote_source':legacy})
            got=tuple(saved[key] for key in store.QUOTE_SOURCE_KEYS)
            self.assertEqual(got,expected,'旧配置 %s 迁移错了：%r'%(legacy,got))

    def test_existing_switches_not_overwritten(self):
        saved=self.read_with({'quote_source':'poetry','quote_src_motivation':False,
                              'quote_src_philosophy':True,'quote_src_poetry':True})
        self.assertEqual(tuple(saved[k] for k in store.QUOTE_SOURCE_KEYS),(False,True,True),
                         '已经有新键时不该被旧的 quote_source 覆盖')

    def test_switch_keys_are_boolean_settings(self):
        for key in store.QUOTE_SOURCE_KEYS:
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


if __name__=='__main__':
    unittest.main()
