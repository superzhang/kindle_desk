"""磁盘锁超时的回归测试。

以前 change() 用的是无超时 flock：电脑端编辑器或另一份看板拿着锁不放，
change() 就一直挂着——而它在主循环里，屏幕上的表现就是「点什么都没反应」。
"""
import json,sys,tempfile,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
from store import Store,Busy,atomic_json,disk_lock


class LockTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        self.path=self.root/'agenda.json'
        self.lock_path=self.path.with_suffix('.lock')
        atomic_json(self.path,dict(token='c'*48,revision=0,events=[],todos=[]))
        self.store=Store(self.path,lock_timeout=0.3)

    def tearDown(self): self.temp.cleanup()

    def held(self):
        """模拟另一个入口（电脑端编辑器）持锁不放。"""
        return disk_lock(self.lock_path,0.0)

    def test_change_gives_up_instead_of_waiting_forever(self):
        with self.held():
            started=time.monotonic()
            with self.assertRaises(Busy):
                self.store.change(0,'setting',dict(key='time_format',value='12'))
            spent=time.monotonic()-started
        self.assertGreaterEqual(spent,0.25)
        self.assertLess(spent,3.0,'必须到点放弃，不能像以前那样挂住')
        value=json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(value['revision'],0,'拿不到锁就不能动数据')
        self.assertEqual(value['events'],[])

    def test_write_succeeds_once_the_lock_is_released(self):
        with self.held():
            with self.assertRaises(Busy):
                self.store.change(0,'setting',dict(key='time_format',value='12'))
        changed=self.store.change(0,'setting',dict(key='time_format',value='12'))
        self.assertEqual(changed['settings']['time_format'],'12')

    def test_busy_is_an_oserror_so_http_handlers_map_it_to_503(self):
        # app.py 的两个写入入口都用 except OSError 兜底成 503，别让 Busy 漏成 500。
        self.assertTrue(issubclass(Busy,OSError))

    def test_lock_is_released_when_the_body_raises(self):
        with self.assertRaises(RuntimeError):
            with disk_lock(self.lock_path,0.2): raise RuntimeError('boom')
        with disk_lock(self.lock_path,0.2):
            pass


if __name__=='__main__': unittest.main()
