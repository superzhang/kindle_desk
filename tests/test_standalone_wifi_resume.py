"""唤醒后 Wi-Fi 必须真的连回来。

射频关掉再打开会让 wpa_supplicant 重启：控制通道最初一两秒不存在
（wpa_cli 只会报 non-global ctrl_ifname），当初用 wpa_cli 加进内存、
没有 save_config 的网络也会一起消失，这时 reconnect 无网可连。
真机日志里就是「射频已开、WIFI_RESUME connected=False」，之后再没网。
"""
import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app,device_control
from store import atomic_json


class FakeClock:
    def __init__(self): self.now=0.0
    def __call__(self): return self.now
    def sleep(self,seconds): self.now+=seconds


class WifiResumeTests(unittest.TestCase):
    def setUp(self):
        self.clock=FakeClock()
        self.calls=[]; self.recover_calls=[]
        self.ctrl_up_at=0.0      # 控制通道何时可用（秒）
        self.reconnect_ok=True   # reconnect 是否有网可连
        self.linked=False
        self.recovered=False

    def runner(self,args,timeout=3):
        self.calls.append(args)
        if args[0]=='lipc-get-prop': return 0,'1'
        if args[0]=='wpa_cli':
            if self.clock.now<self.ctrl_up_at:
                return 1,'Failed to connect to non-global ctrl_ifname: wlan0  error: No such file or directory'
            action=args[-1]
            if action=='ping': return 0,'PONG'
            if action=='reconnect':
                if self.reconnect_ok: self.linked=True
                return (0,'OK') if self.reconnect_ok else (1,'FAIL')
            if action=='status':
                return 0,('wpa_state=COMPLETED\nssid=home\nip_address=192.0.2.7' if self.linked
                          else 'wpa_state=DISCONNECTED')
        return 0,''

    def manager(self): return device_control.WiFiManager(runner=self.runner,sleep=self.clock.sleep,monotonic=self.clock)

    def recover(self):
        self.recover_calls.append(self.clock.now)
        self.linked=True
        return True

    def test_reconnects_once_the_ctrl_socket_is_back(self):
        self.ctrl_up_at=6.0
        status=self.manager().ensure_connected(timeout=30,recover=self.recover)
        self.assertTrue(status['connected'])
        self.assertEqual(self.recover_calls,[],'控制通道回来后能自己连上，不该动用兜底脚本')

    def test_recover_runs_when_reconnect_has_no_network_to_join(self):
        self.reconnect_ok=False
        status=self.manager().ensure_connected(timeout=30,recover=self.recover)
        self.assertTrue(status['connected'])
        self.assertEqual(len(self.recover_calls),1,'supplicant 里网络没了，只能按凭据重建')
        self.assertTrue(any(args[-1]=='reconnect' for args in self.calls),'先试 reconnect 再兜底')

    def test_recover_runs_even_when_reconnect_returns_ok_without_associating(self):
        """真机 wpa_supplicant 即使空配置，reconnect 也会返回 OK；兜底不能被无限推后。"""
        original=self.runner
        def empty_supplicant(args,timeout=3):
            if args[0]=='wpa_cli' and args[-1]=='reconnect':
                self.calls.append(args)
                return 0,'OK'
            return original(args,timeout)
        wifi=device_control.WiFiManager(runner=empty_supplicant,sleep=self.clock.sleep,monotonic=self.clock)
        status=wifi.ensure_connected(timeout=30,recover=self.recover)
        self.assertTrue(status['connected'])
        self.assertEqual(len(self.recover_calls),1,'reconnect 返回 OK 但未关联时必须触发兜底脚本')

    def test_recover_waits_for_ctrl_socket_instead_of_firing_early(self):
        """控制通道晚于 8 秒才起来时，兜底不能在通道未就绪时提前空跑浪费掉。"""
        self.ctrl_up_at=10.0
        self.reconnect_ok=False
        status=self.manager().ensure_connected(timeout=30,recover=self.recover)
        self.assertTrue(status['connected'])
        self.assertEqual(len(self.recover_calls),1)
        self.assertGreaterEqual(self.recover_calls[0],10.0)

    def test_recover_failure_is_swallowed_and_status_is_returned(self):
        self.reconnect_ok=False
        def broken(): raise RuntimeError('autowifi.sh 挂了')
        status=self.manager().ensure_connected(timeout=30,recover=broken)
        self.assertFalse(status['connected'])
        self.assertTrue(status['enabled'],'兜底失败也不能关射频')

    def test_sleeping_again_cancels_both_reconnect_and_recover(self):
        self.reconnect_ok=False
        status=self.manager().ensure_connected(timeout=30,abort=lambda:self.clock.now>3,recover=self.recover)
        self.assertFalse(status['connected'])
        self.assertEqual(self.recover_calls,[],'用户又让它睡下去时，别再花十几秒重建网络')

    def test_no_recover_callback_still_returns_within_the_deadline(self):
        self.reconnect_ok=False
        wifi=self.manager()
        status=wifi.ensure_connected(timeout=5)
        self.assertFalse(status['connected'])
        self.assertLessEqual(self.clock.now,6.0)

    def test_ctrl_down_does_not_raise_or_look_connected(self):
        self.ctrl_up_at=999
        status=self.manager().ensure_connected(timeout=6,recover=self.recover)
        self.assertFalse(status['connected'])
        self.assertIsNone(status['state'])


class RecoverScriptTests(unittest.TestCase):
    """兜底走设备上那份 autowifi.sh，不把 Wi-Fi 凭据搬进程序里。"""
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)

    def tearDown(self):
        self.a.stop.set(); self.temp.cleanup()

    def test_runs_the_script_that_ships_with_the_device(self):
        script=self.root/'autowifi.sh'
        script.write_text('#!/bin/sh\necho recovered > "%s"\n'%(self.root/'recovered.txt'),encoding='utf-8')
        self.assertTrue(self.a.recover_wifi())
        self.assertEqual((self.root/'recovered.txt').read_text(encoding='utf-8').strip(),'recovered')

    def test_missing_script_is_not_an_error(self):
        self.assertFalse(self.a.recover_wifi())

    def test_failing_script_returns_false_instead_of_raising(self):
        (self.root/'autowifi.sh').write_text('#!/bin/sh\nexit 1\n',encoding='utf-8')
        self.assertFalse(self.a.recover_wifi())


if __name__=='__main__': unittest.main()
