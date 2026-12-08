"""主循环健壮性与 JSON 落盘并发的回归测试。

真机上最难受的故障不是崩溃，而是「还在跑但不动了」：
主循环线程被一条异常带走，屏幕停在最后一帧，触摸继续排队没人消费。
"""
import json,sys,tempfile,threading,time,unittest
from datetime import date
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app,quotes
from store import atomic_json


class DisplayLoopTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)

    def tearDown(self):
        self.a.stop.set()
        self.temp.cleanup()

    def test_single_bad_action_does_not_kill_the_loop(self):
        loop=threading.Thread(target=self.a.display_loop,daemon=True)
        loop.start()
        self.addCleanup(lambda: (self.a.stop.set(),loop.join(2)))
        deadline=time.monotonic()+5
        while time.monotonic()<deadline and not (self.a.data/'preview.png').exists():
            time.sleep(.05)
        original=self.a.handle_action
        def boom(action):
            if action=='__boom__': raise ValueError('模拟 agenda.json 损坏')
            return original(action)
        self.a.handle_action=boom
        self.a.requests.put('__boom__')
        time.sleep(1.2)
        self.assertTrue(loop.is_alive(),'主循环必须吞掉单条动作的异常')
        self.a.handle_action=original
        self.a.requests.put('settings')
        deadline=time.monotonic()+3
        while time.monotonic()<deadline and self.a.mode!='settings': time.sleep(.05)
        self.assertEqual(self.a.mode,'settings','异常之后队列仍要能继续消费')

    def test_loop_keeps_running_after_three_failures(self):
        loop=threading.Thread(target=self.a.display_loop,daemon=True)
        loop.start()
        self.addCleanup(lambda: (self.a.stop.set(),loop.join(2)))
        original=self.a.handle_action
        def boom(action):
            if action=='__boom__': raise RuntimeError('boom')
            return original(action)
        self.a.handle_action=boom
        for _ in range(3):
            self.a.requests.put('__boom__'); time.sleep(.3)
        self.assertTrue(loop.is_alive())


class AtomicJsonTests(unittest.TestCase):
    def setUp(self): self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
    def tearDown(self): self.temp.cleanup()

    def test_concurrent_writers_leave_one_valid_file(self):
        path=self.root/'state.json'; errors=[]
        def worker(worker_id):
            try:
                for index in range(30): atomic_json(path,dict(worker=worker_id,index=index))
            except Exception as error: errors.append(error)
        threads=[threading.Thread(target=worker,args=(n,)) for n in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertEqual(errors,[])
        value=json.loads(path.read_text(encoding='utf-8'))
        self.assertIn(value['worker'],range(4)); self.assertIn(value['index'],range(30))
        self.assertEqual(list(self.root.glob('state.json.*.tmp')),[],'临时文件不能残留')

    def test_failed_write_does_not_leave_temp_file(self):
        path=self.root/'bad.json'
        with self.assertRaises(TypeError): atomic_json(path,{'x':object()})
        self.assertFalse(path.exists())
        self.assertEqual(list(self.root.glob('bad.json.*.tmp')),[])


class QuoteFallbackTests(unittest.TestCase):
    def test_only_poetry_selected_without_cache_still_returns_a_line(self):
        text,author=quotes.quote_of_day(date(2026,12,8),['poetry'])
        self.assertTrue(text)
        self.assertIsInstance(author,str)

    def test_empty_selection_falls_back(self):
        text,_=quotes.quote_of_day(date(2026,12,8),[])
        self.assertTrue(text)


if __name__=='__main__': unittest.main()
