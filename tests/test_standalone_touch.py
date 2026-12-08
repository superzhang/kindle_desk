"""触摸解析、点击防抖与唤醒语义的回归测试。

覆盖三类真机问题：
1. 驱动只给 ABS_MT_TRACKING_ID=-1、不给 BTN_TOUCH=0 时，点击不能丢；
2. 抬起信号彻底丢失时，不能永久卡在“按住”状态；
3. 待机时点屏幕必须是“醒过来”，不能变成“翻转电源状态”而立刻睡回去。
"""
import sys,tempfile,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app
from store import atomic_json

EV_SYN,EV_KEY,EV_ABS=0,1,3
BTN_TOUCH,ABS_X,ABS_Y,ABS_PRESSURE=330,0,1,24
ABS_MT_SLOT,ABS_MT_TRACKING_ID,ABS_MT_POSITION_X,ABS_MT_POSITION_Y=47,57,53,54


class TouchTapTests(unittest.TestCase):
    def run_events(self,sequence,now=0.0):
        tap=app.TouchTap(); points=[]
        for kind,code,value in sequence:
            point=tap.feed(kind,code,value,now=now)
            if point is not None: points.append(point)
        return tap,points

    def test_button_protocol_emits_once(self):
        tap,points=self.run_events([
            (EV_ABS,ABS_MT_SLOT,0),(EV_ABS,ABS_MT_TRACKING_ID,100),
            (EV_ABS,ABS_MT_POSITION_X,300),(EV_ABS,ABS_MT_POSITION_Y,400),
            (EV_KEY,BTN_TOUCH,1),(EV_SYN,0,0),
            (EV_ABS,ABS_MT_TRACKING_ID,-1),(EV_KEY,BTN_TOUCH,0),(EV_SYN,0,0)])
        self.assertEqual(points,[(300,400)]); self.assertFalse(tap.down)

    def test_tracking_release_without_button_clear_still_taps(self):
        # 某些驱动抬起只发 TRACKING_ID=-1，BTN_TOUCH 一直停在 1。
        tap,points=self.run_events([
            (EV_ABS,ABS_MT_SLOT,0),(EV_ABS,ABS_MT_TRACKING_ID,100),
            (EV_ABS,ABS_MT_POSITION_X,300),(EV_ABS,ABS_MT_POSITION_Y,400),
            (EV_KEY,BTN_TOUCH,1),(EV_SYN,0,0),
            (EV_ABS,ABS_MT_TRACKING_ID,-1),(EV_SYN,0,0)])
        self.assertEqual(points,[(300,400)])
        self.assertFalse(tap.down)

    def test_single_touch_axis_protocol_still_taps(self):
        tap,points=self.run_events([
            (EV_ABS,ABS_X,300),(EV_ABS,ABS_Y,400),(EV_SYN,0,0),(EV_SYN,0,0)])
        self.assertEqual(points,[(300,400)])

    def test_small_jitter_is_not_a_swipe(self):
        tap,points=self.run_events([
            (EV_ABS,ABS_X,300),(EV_ABS,ABS_Y,400),(EV_SYN,0,0),
            (EV_ABS,ABS_X,318),(EV_ABS,ABS_Y,408),(EV_SYN,0,0),(EV_SYN,0,0)])
        self.assertEqual(points,[(318,408)])

    def test_large_drag_cancels_the_tap(self):
        tap,points=self.run_events([
            (EV_ABS,ABS_X,300),(EV_ABS,ABS_Y,400),(EV_SYN,0,0),
            (EV_ABS,ABS_X,420),(EV_ABS,ABS_Y,400),(EV_SYN,0,0),(EV_SYN,0,0)])
        self.assertEqual(points,[])

    def test_lost_release_is_recovered_by_idle(self):
        # 只报压力、且抬起不归零：超时后必须自己复位，不能一直按着。
        tap,_=self.run_events([
            (EV_ABS,ABS_X,300),(EV_ABS,ABS_Y,400),(EV_ABS,ABS_PRESSURE,500),(EV_SYN,0,0)],now=0.0)
        self.assertTrue(tap.down)
        self.assertFalse(tap.idle(now=0.4))
        self.assertTrue(tap.idle(now=app.TouchTap.IDLE_RESET+0.1))
        self.assertFalse(tap.down); self.assertIsNone(tap.start)

    def test_tap_after_recovery_uses_fresh_start_point(self):
        tap,_=self.run_events([
            (EV_ABS,ABS_X,100),(EV_ABS,ABS_Y,100),(EV_ABS,ABS_PRESSURE,500),(EV_SYN,0,0)],now=0.0)
        tap.idle(now=app.TouchTap.IDLE_RESET+0.1)
        # 复位后在远处点一下，不应因为旧起点被判成滑动。
        points=[]
        for event in [(EV_ABS,ABS_X,400),(EV_ABS,ABS_Y,500),(EV_ABS,ABS_PRESSURE,500),
                      (EV_SYN,0,0),(EV_ABS,ABS_PRESSURE,0),(EV_SYN,0,0)]:
            point=tap.feed(*event,now=app.TouchTap.IDLE_RESET+1.0)
            if point is not None: points.append(point)
        self.assertEqual(points,[(400,500)])

    def test_release_clears_start_for_the_next_tap(self):
        self.run_events([(EV_ABS,ABS_X,300),(EV_ABS,ABS_Y,400),(EV_SYN,0,0),(EV_SYN,0,0)])
        tap,points=self.run_events([
            (EV_KEY,BTN_TOUCH,1),(EV_ABS,ABS_X,500),(EV_ABS,ABS_Y,600),(EV_SYN,0,0),
            (EV_KEY,BTN_TOUCH,0),(EV_SYN,0,0)])
        self.assertEqual(points,[(500,600)])


class TouchWakeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)

    def tearDown(self): self.temp.cleanup()

    def test_standby_tap_expresses_wake_only(self):
        self.a.enter_standby()
        self.assertEqual(self.a.tap_action(300,400),'wake')

    def test_wake_action_leaves_standby(self):
        self.a.enter_standby()
        self.a.handle_action('wake')
        self.assertEqual(self.a.mode,'dashboard'); self.assertFalse(self.a.standby.is_set())

    def test_repeated_wake_never_sleeps_again(self):
        # powerd 已经叫醒画面时，队列里那句 wake 不能再把看板翻回待机。
        self.a.enter_standby()
        self.a.handle_action('wake')
        self.a.handle_action('wake')
        self.assertEqual(self.a.mode,'dashboard'); self.assertFalse(self.a.standby.is_set())

    def test_wake_after_powerd_wake_is_a_noop(self):
        self.a.mode='dashboard'
        self.a.handle_action('wake')
        self.assertEqual(self.a.mode,'dashboard')

    def test_touch_that_woke_the_screen_cannot_click_the_dashboard(self):
        self.a.enter_standby()
        self.a.handle_action('wake')
        # 抬指落在右下角退出按钮上，抑制窗口内必须被忽略。
        self.assertIsNone(self.a.tap_action(541,740))

    def test_guard_window_expires(self):
        self.a.touch_guard_until=0.0
        self.assertEqual(self.a.tap_action(541,740),'quit')

    def test_screensaver_tap_wakes_during_full_refresh(self):
        self.a.enter_standby(); self.a.drawing=True
        self.assertEqual(self.a.tap_action(300,400),'wake')

    def test_dashboard_taps_ignored_while_redrawing(self):
        self.a.mode='dashboard'; self.a.touch_guard_until=0.0; self.a.drawing=True
        self.assertIsNone(self.a.tap_action(541,740))

    def test_guard_is_armed_on_leaving_standby(self):
        before=time.monotonic()
        self.a.enter_standby(); self.a.handle_action('wake')
        self.assertGreaterEqual(self.a.touch_guard_until,before+app.TouchTap.WAKE_GUARD)


class TouchCoordinateTests(unittest.TestCase):
    """触摸必须换算回 600x800 逻辑坐标。

    渲染是逻辑坐标乘 SCALE 放大后落屏的；直接把屏幕像素当逻辑坐标交给
    热区判定，点击会整体偏右下——真机上表现为「点天气跳到金融资讯」。
    """
    DEVICE=(1072,1436,3)   # 真机 fb 尺寸与上下留边

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        self.a=app.Application(self.root); self.a.mode='dashboard'; self.a.touch_guard_until=0.0
        self.ui=sys.modules['renderer']
        self.saved=(self.ui.SCREEN,self.ui.SCALE,self.ui.PAD_Y)
        width,height,pad=self.DEVICE
        self.ui.SCREEN=(width,height)
        self.ui.SCALE=width/self.ui.LOGICAL_W
        self.ui.PAD_Y=pad

    def tearDown(self):
        self.ui.SCREEN,self.ui.SCALE,self.ui.PAD_Y=self.saved
        self.temp.cleanup()

    def screen_point(self,logical_x,logical_y):
        """视觉上的逻辑点 → 原始触摸值（触屏 0:1071 / 0:1447）→ 换算出的屏幕像素。"""
        raw_x=logical_x*self.ui.SCALE
        raw_y=logical_y*self.ui.SCALE+self.ui.PAD_Y
        return (raw_x*(self.ui.SCREEN[0]-1)/1071,raw_y*(self.ui.SCREEN[1]-1)/1447)

    def tap_at(self,logical_x,logical_y):
        sx,sy=self.screen_point(logical_x,logical_y)
        return self.a.tap_action(*self.ui.to_logical(sx,sy))

    def test_round_trip_is_identity(self):
        # 触屏报 0:1447 而 fb 是 1436，往返会差几个像素（越靠下越明显），属可接受误差。
        for logical_x,logical_y in [(0,0),(163,238),(300,400),(599,799)]:
            x,y=self.ui.to_logical(*self.screen_point(logical_x,logical_y))
            self.assertAlmostEqual(x,logical_x,delta=8)
            self.assertAlmostEqual(y,logical_y,delta=8)

    def test_weather_card_opens_weather_not_finance(self):
        # 天气块（top_left）中心：曾经被算成中间面板的坐标，落到金融资讯。
        self.assertEqual(self.tap_at(163,238),'weather')

    def test_todo_card_opens_todos(self):
        self.assertEqual(self.tap_at(440,238),'todos')

    def test_bottom_icons_stay_inside_the_screen(self):
        self.assertEqual(self.tap_at(556,740),'quit')
        self.assertEqual(self.tap_at(520,740),'settings')
        self.assertEqual(self.tap_at(484,740),'pair')

    def test_off_screen_input_is_clamped(self):
        self.assertEqual(self.ui.to_logical(-50,-50),(0,0))
        self.assertEqual(self.ui.to_logical(5000,5000),(self.ui.LOGICAL_W-1,self.ui.LOGICAL_H-1))

    def test_full_screen_width_reaches_last_column(self):
        self.assertEqual(self.ui.to_logical(self.ui.SCREEN[0]-1,self.ui.SCREEN[1]-1),
                         (self.ui.LOGICAL_W-1,self.ui.LOGICAL_H-1))


if __name__=='__main__': unittest.main()
