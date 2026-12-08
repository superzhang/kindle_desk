"""夜间自动熄屏的边界：人还在用的时候不能黑屏。

原来的实现只在夜里 snooze 10 分钟，到点就无条件 enter_standby();
刚点过屏幕也一样熄，接着又被闲置逻辑叫醒，来回折腾。
"""
import sys,tempfile,time,unittest
from datetime import timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app
from store import atomic_json


class NightStandbyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)
        self.a.mode='dashboard'; self.a.updating=False
        # 窗口取「现在前后各两小时」，不依赖测试跑在几点。
        moment=app.now()
        self.set_night((moment-timedelta(hours=2)).strftime('%H:%M'),
                       (moment+timedelta(hours=2)).strftime('%H:%M'))

    def tearDown(self):
        self.a.stop.set(); self.temp.cleanup()

    def set_night(self,start,end,enabled='1'):
        current=self.a.store.read()['revision']
        self.a.store.change(current,'settings',dict(settings=dict(night_enabled=enabled,night_start=start,night_end=end,idle_minutes=15)))
        self.a.config=self.a.store.read()

    def test_snooze_expiry_does_not_sleep_while_the_user_is_touching_it(self):
        self.a.night_snooze_until=time.monotonic()-1
        self.a.last_activity=time.monotonic()
        self.a.maybe_night()
        self.assertFalse(self.a.standby.is_set(),'刚点过屏幕不该黑屏')
        self.assertGreater(self.a.night_defer_until,time.monotonic(),'应该顺延，而不是每轮重算')

    def test_long_idle_after_snooze_still_sleeps(self):
        self.a.night_snooze_until=time.monotonic()-1
        self.a.last_activity=time.monotonic()-20*60
        self.a.maybe_night()
        self.assertTrue(self.a.standby.is_set())
        self.assertTrue(self.a.night_standby)

    def test_recent_touch_right_at_night_start_defers_only_a_minute(self):
        self.a.night_snooze_until=0
        self.a.last_activity=time.monotonic()-5
        self.a.maybe_night()
        self.assertFalse(self.a.standby.is_set(),'正点在屏幕上时不能被关掉')
        self.assertLessEqual(self.a.night_defer_until,time.monotonic()+60.0,'顺延不能改掉 bedtime')
        # 一分钟后再评估：没人碰就照常熄屏，而不是顺延一整个 idle_minutes。
        self.a.night_defer_until=time.monotonic()-1
        self.a.last_activity=time.monotonic()-65
        self.a.maybe_night()
        self.assertTrue(self.a.standby.is_set())

    def test_idle_at_night_start_sleeps(self):
        self.a.night_snooze_until=0
        self.a.last_activity=time.monotonic()-10*60
        self.a.maybe_night()
        self.assertTrue(self.a.standby.is_set())

    def test_outside_the_window_clears_the_snooze_and_stays_awake(self):
        moment=app.now()
        self.set_night((moment+timedelta(minutes=30)).strftime('%H:%M'),
                       (moment+timedelta(minutes=90)).strftime('%H:%M'))
        self.a.night_snooze_until=time.monotonic()+600
        self.a.last_activity=time.monotonic()-60*60
        self.a.maybe_night()
        self.assertFalse(self.a.standby.is_set())
        self.assertEqual(self.a.night_snooze_until,0,'白天的顺延不能带到第二天晚上')

    def test_morning_wake_still_leaves_standby(self):
        moment=app.now()
        self.set_night((moment+timedelta(minutes=30)).strftime('%H:%M'),
                       (moment+timedelta(minutes=90)).strftime('%H:%M'))
        self.a.mode='screensaver'; self.a.standby.set(); self.a.night_standby=True
        self.a.maybe_night()
        self.assertEqual(self.a.mode,'dashboard')
        self.assertFalse(self.a.standby.is_set())
        self.assertFalse(self.a.night_standby)

    def test_disabling_night_mode_while_asleep_does_not_wake_the_screen(self):
        self.a.mode='screensaver'; self.a.standby.set(); self.a.night_standby=True
        self.set_night('23:00','07:00',enabled='0')
        self.a.maybe_night()
        self.assertEqual(self.a.mode,'screensaver','关掉夜间模式只是撤销闹钟，不该把屏幕点亮')
        self.assertFalse(self.a.night_standby)


if __name__=='__main__': unittest.main()
