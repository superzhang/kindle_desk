"""每个可进入的界面都必须真的会重绘。

`display_loop` 只重绘白名单里的界面。漏掉一个不会报错，但屏幕会停在上一屏，
而触摸已经按新界面解释——表现为「点一下之内没问题，之后点哪都没反应」。
室内环境就漏过一次。
"""
import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app
from store import atomic_json

# 底部按钮能直接跳到的界面。
NAVIGABLE=('dashboard','pair','weather','home','todos','agenda','countdowns','calendar','settings')


class RenderModes(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)

    def tearDown(self): self.temp.cleanup()

    def test_every_navigable_mode_is_redrawn(self):
        for action in NAVIGABLE:
            self.a.mode='dashboard'
            self.a.handle_action(action)
            self.assertEqual(self.a.mode,action,msg=action)
            self.assertIn(self.a.mode,app.Application.RENDER_MODES,
                          msg=f'{action} 进入了但不会重绘，屏幕会停在上一屏')

    def test_every_render_mode_produces_a_frame(self):
        for mode in app.Application.RENDER_MODES:
            self.a.mode=mode
            image=self.a.frame()
            self.assertEqual(image.size,(600,800),msg=mode)

    def test_home_mode_shows_its_own_screen_not_the_dashboard(self):
        self.a.mode='dashboard'; self.a.handle_action('home')
        self.assertEqual(self.a.mode,'home')
        home=self.a.frame()
        self.a.mode='dashboard'
        dashboard=self.a.frame()
        self.assertNotEqual(home.tobytes(),dashboard.tobytes())

    def test_home_mode_can_go_back(self):
        self.a.mode='dashboard'; self.a.handle_action('home')
        self.assertEqual(self.a.tap_action(100,750),'dashboard')
        self.a.handle_action('dashboard')
        self.assertEqual(self.a.mode,'dashboard')


if __name__=='__main__': unittest.main()
