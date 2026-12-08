"""Power-saving regressions: native radio control, transitions and evidence."""
import errno,json,queue,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app,device_control
from store import atomic_json

class RadioControl(unittest.TestCase):
    def setUp(self):
        self.radio={'com.lab126.cmd':1,'com.lab126.wifid':1}
        self.calls=[]; self.fail=None
        def runner(args,timeout=3):
            self.calls.append(args)
            if args[0]=='lipc-get-prop':
                return (0,str(self.radio[args[-2]])) if self.radio else (1,'unsupported')
            if args[0]=='lipc-set-prop':
                if (args[-3],args[-1])==self.fail: return 1,'failed'
                self.radio[args[-3]]=int(args[-1]); return 0,''
            if args[0]=='wpa_cli':
                return (0,'wpa_state=COMPLETED\nssid=test\nip_address=192.0.2.1') if args[-1]=='status' else (0,'OK')
            return 0,''
        self.wifi=device_control.WiFiManager(runner=runner)
        self.wifi._read_flags=Mock(return_value=True)
    def writes(self): return [x for x in self.calls if x[0]=='lipc-set-prop']

    def test_off_disables_firmware_radio_and_never_calls_interface_tools(self):
        status=self.wifi.set_enabled(False)
        self.assertFalse(status['enabled']); self.assertFalse(status['connected'])
        self.assertEqual([c[-3:] for c in self.writes()],
                         [['com.lab126.wifid','enable','0'],['com.lab126.cmd','wirelessEnable','0']])
        self.assertFalse(any(c[0] in ('wpa_cli','ifconfig','ip') for c in self.calls))

    def test_wake_restores_wireless_before_wifi(self):
        self.radio={key:0 for key in self.radio}
        status=self.wifi.set_enabled(True)
        self.assertTrue(status['enabled']); self.assertTrue(status['connected'])
        self.assertEqual([c[-3:] for c in self.writes()],
                         [['com.lab126.cmd','wirelessEnable','1'],['com.lab126.wifid','enable','1']])

    def test_partial_failure_restores_original_radio_instead_of_fake_success(self):
        self.fail=('com.lab126.cmd','0')
        with self.assertRaises(device_control.DeviceControlError): self.wifi.set_enabled(False)
        self.assertEqual(set(self.radio.values()),{1})
        self.assertFalse(any(c[0] in ('ifconfig','ip') for c in self.calls))

    def test_interface_down_does_not_masquerade_as_radio_off(self):
        self.wifi._read_flags.return_value=False
        self.assertTrue(self.wifi.is_enabled())

    def test_unsupported_firmware_preserves_legacy_interface_control(self):
        self.radio={}
        self.wifi.set_enabled(False)
        self.assertIn(['wpa_cli','-i','wlan0','disconnect'],self.calls)
        self.assertIn(['ifconfig','wlan0','down'],self.calls)

    def test_async_radio_change_can_settle_without_rollback(self):
        enabled={'com.lab126.cmd':1,'com.lab126.wifid':1}
        mixed={'com.lab126.cmd':1,'com.lab126.wifid':0}
        disabled={key:0 for key in enabled}
        with patch.object(self.wifi,'radio_state',side_effect=[enabled,mixed,mixed,disabled]),patch.object(self.wifi,'sleep') as wait:
            self.assertTrue(self.wifi._set_radio(False))
        self.assertEqual(wait.call_count,2)
        self.assertEqual(len(self.writes()),2)
        self.assertEqual(set(self.radio.values()),{0})

    def test_radio_confirmation_timeout_is_bounded_and_restores_switches(self):
        enabled=dict(self.radio)
        with patch.object(self.wifi,'radio_state',return_value=enabled),patch.object(self.wifi,'sleep') as wait,patch.object(self.wifi,'monotonic',return_value=0):
            with self.assertRaises(device_control.DeviceControlError): self.wifi._set_radio(False)
        self.assertEqual(wait.call_count,20)
        self.assertEqual(set(self.radio.values()),{1})

    def test_wake_restore_never_rolls_radio_back_off(self):
        """唤醒时固件慢半拍读不到「已开」，不能把手刚打开的射频又关回去。"""
        stuck={key:0 for key in self.radio}
        self.radio={key:0 for key in self.radio}
        with patch.object(self.wifi,'radio_state',return_value=stuck),patch.object(self.wifi,'sleep'),patch.object(self.wifi,'monotonic',side_effect=[0,100]):
            status=self.wifi.set_enabled(True,strict=False)
        self.assertEqual([c[-3:] for c in self.writes()],
                         [['com.lab126.cmd','wirelessEnable','1'],['com.lab126.wifid','enable','1']])
        self.assertEqual({c[-1] for c in self.writes()},{'1'},'唤醒恢复不该出现回滚写入')
        self.assertTrue(status['available'])

    def test_ensure_connected_reconnects_when_supplicant_stays_disconnected(self):
        """射频已开但 wpa_supplicant 停在 DISCONNECTED：要主动 reconnect。"""
        self.connected=False; self.calls=[]
        def runner(args,timeout=3):
            self.calls.append(args)
            if args[0]=='lipc-get-prop': return 0,'1'
            if args[0]=='wpa_cli':
                if args[-1]=='reconnect': self.connected=True; return 0,'OK'
                if args[-1]=='status':
                    if self.connected: return 0,'wpa_state=COMPLETED\nssid=home\nip_address=192.0.2.7'
                    return 0,'wpa_state=DISCONNECTED'
                return 0,'OK'
            return 0,''
        wifi=device_control.WiFiManager(runner=runner)
        with patch.object(wifi,'sleep'):
            status=wifi.ensure_connected(timeout=5)
        self.assertTrue(status['connected']); self.assertEqual(status['ssid'],'home')
        self.assertIn(['wpa_cli','-i','wlan0','reconnect'],self.calls)

    def test_ensure_connected_stops_when_device_sleeps_again(self):
        """用户又让设备睡下去时，别继续握着射频等连网。"""
        self.connected=False; self.calls=[]
        def runner(args,timeout=3):
            self.calls.append(args)
            if args[0]=='lipc-get-prop': return 0,'1'
            if args[0]=='wpa_cli' and args[-1]=='status': return 0,'wpa_state=DISCONNECTED'
            return 0,''
        wifi=device_control.WiFiManager(runner=runner)
        with patch.object(wifi,'sleep'):
            status=wifi.ensure_connected(timeout=60,abort=lambda:True)
        self.assertFalse(status['connected'])
        self.assertLessEqual(len([c for c in self.calls if c[0]=='wpa_cli' and c[-1]=='status']),2)

    def test_ensure_connected_renews_lease_when_associated_without_address(self):
        """关联上了但没 IP：补一次 DHCP，别让天气一直刷不出来。"""
        self.dhcp=False; self.calls=[]
        def runner(args,timeout=3):
            self.calls.append(args)
            if args[0]=='lipc-get-prop': return 0,'1'
            if args[0]=='udhcpc': self.dhcp=True; return 0,''
            if args[0]=='wpa_cli' and args[-1]=='status':
                return 0,('wpa_state=COMPLETED\nssid=home\nip_address=192.0.2.9' if self.dhcp
                          else 'wpa_state=COMPLETED\nssid=home')
            return 0,''
        wifi=device_control.WiFiManager(runner=runner)
        with patch.object(wifi,'sleep'):
            status=wifi.ensure_connected(timeout=5)
        self.assertEqual(status['address'],'192.0.2.9')
        self.assertTrue(any(c[0]=='udhcpc' for c in self.calls),'关联成功但没地址时必须补 DHCP')

class SleepMaintenance(unittest.TestCase):
    def setUp(self):
        self.calls=[]; self.events=[]; self.state='active'
        def runner(args,timeout=3):
            self.calls.append(args)
            if args[0]=='lipc-get-prop':
                return 0,{'state':self.state,'battLevel':'62','isCharging':'0','status':'Powerd state: Screen Saver'}.get(args[-1],'0')
            if args[-2]=='powerButton': self.state='screenSaver'
            return 0,''
        self.p=device_control.KindlePower(self.events.append,threading.Event(),runner=runner)
        self.p.backend='powerd'
    def test_missed_sleep_event_does_not_send_fake_activity(self):
        for state in ('screenSaver','readyToSuspend','suspended'):
            self.calls.clear(); self.p.sleeping=False; self.state=state
            self.p.maintain(False,force=True)
            self.assertTrue(self.p.sleeping)
            self.assertFalse(any(c[0]=='lipc-set-prop' for c in self.calls))
        self.assertEqual(self.events,['system_sleep']*3)

    def test_sleeping_has_no_periodic_lipc_work(self):
        self.p.sleeping=True
        self.p.maintain(False,force=True)
        self.assertEqual(self.calls,[])

    def test_sleep_request_and_maintenance_are_serialized(self):
        started=threading.Event()
        def maintain(): started.set(); self.p.maintain(False,force=True)
        with self.p.command_lock:
            thread=threading.Thread(target=maintain); thread.start()
            self.assertTrue(started.wait(1))
            self.assertTrue(self.p.sleep())
        thread.join(2); self.assertFalse(thread.is_alive())
        self.assertFalse(any(c[0]=='lipc-set-prop' and c[-2]=='touchScreenSaverTimeout' for c in self.calls))

    def test_battery_sample_is_read_only_and_handles_unsupported_boottime(self):
        with patch.object(device_control.time,'clock_gettime',create=True,side_effect=OSError):
            sample=self.p.sample('wake_system')
        self.assertEqual(sample['battery'],62); self.assertEqual(sample['charging'],0)
        self.assertIsNone(sample['boottime'])
        self.assertTrue(all(c[0]=='lipc-get-prop' for c in self.calls))

class AppPowerSaving(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='never-include-secret',revision=0,events=[],todos=[]))
        self.a=app.Application(self.root); self.a.wifi=Mock()
        self.a.wifi.is_enabled.return_value=True
        self.a.wifi.set_enabled.return_value=dict(enabled=False)
    def tearDown(self): self.temp.cleanup()

    def test_queued_restore_cannot_reenable_radio_after_new_sleep(self):
        self.a.standby_restore_wifi=True
        with patch.object(app.threading,'Thread') as thread:
            self.a.restore_standby_wifi()
            worker=thread.call_args.kwargs['target']
        self.a.enter_standby(system=True)
        worker()
        self.a.wifi.set_enabled.assert_called_once_with(False)
        self.assertTrue(self.a.standby_restore_wifi)
        self.a.standby.clear(); worker()
        self.assertEqual(self.a.wifi.set_enabled.call_args.args,(True,))
        self.assertFalse(self.a.wifi.set_enabled.call_args.kwargs.get('strict',True))
        self.assertFalse(self.a.standby_restore_wifi)

    def test_reentering_standby_keeps_pending_radio_restore(self):
        self.a.standby_restore_wifi=True; self.a.wifi.is_enabled.return_value=False
        self.a.enter_standby(system=True)
        self.assertTrue(self.a.standby_restore_wifi)

    def test_shutdown_restores_radio_even_when_sleep_page_was_open(self):
        self.a.standby.set(); self.a.standby_restore_wifi=True; self.a.stop.set()
        self.a.restore_standby_wifi(background=False)
        self.a.wifi.set_enabled.assert_called_once_with(True,strict=False)

    def test_system_sleep_blocks_network_without_polling_battery(self):
        self.a.enter_standby(system=True); self.a.device=Mock()
        self.a.network_wake.wait=Mock(side_effect=lambda:self.a.stop.set())
        with patch.object(self.a,'update_battery') as battery,patch.object(self.a,'connection') as network:
            self.a.network_loop()
        battery.assert_not_called(); network.assert_not_called()
        self.a.network_wake.wait.assert_called_once_with()

    def test_power_history_is_bounded_and_excludes_private_config(self):
        self.a.device=Mock(); self.a.power=Mock()
        self.a.power.sample.return_value=dict(battery=62,charging=0,system_state='screensaver')
        self.a.wifi.radio_state.return_value={'com.lab126.cmd':0,'com.lab126.wifid':0}
        self.a.record_power('standby_system')
        path=self.root/'data/power-history.jsonl'
        self.assertNotIn('never-include-secret',path.read_text())
        data=json.loads(path.read_text()); self.assertEqual(data['battery'],62)
        path.write_text('x'*(128*1024))
        self.a.record_power('wake_system')
        self.assertTrue(path.with_name(path.name+'.1').exists())
        self.assertLess(path.stat().st_size,2048)

    def test_usb_stale_handle_is_temporary_unavailable_storage(self):
        with patch.object(Path,'exists',side_effect=OSError(getattr(errno,'ESTALE',116),'Stale file handle')):
            self.assertFalse(self.a.storage_available())
        self.assertTrue(self.a.storage_available())

    def test_usb_transition_stops_dashboard_for_full_cleanup(self):
        self.a.device=Mock()
        original=Path.exists
        def exists(path):
            if path==self.a.data/'agenda.json': raise OSError(getattr(errno,'ESTALE',116),'Stale file handle')
            return original(path)
        with patch.object(Path,'exists',exists),patch.object(self.a.requests,'get',side_effect=[queue.Empty,'quit']):
            self.a.display_loop()
        # run/main cleanup releases the power listener before restoring GUI.
        self.a.device.restore_gui.assert_not_called()
        self.assertTrue(self.a.stop.is_set())
        self.assertNotEqual(self.a.mode,'editor')
        self.a.device.display.assert_not_called()

    def test_storage_permission_error_is_not_silently_treated_as_usb(self):
        with patch.object(Path,'exists',side_effect=PermissionError(errno.EACCES,'denied')):
            with self.assertRaises(PermissionError): self.a.storage_available()

class ActivityRefresh(unittest.TestCase):
    """powerd 的屏保计时必须比它自己的期限更快被顺延。"""

    def setUp(self):
        self.calls=[]; self.state='active'
        def runner(args,timeout=3):
            self.calls.append(list(args))
            if args[0]=='lipc-get-prop':
                return 0,{'state':self.state,'preventScreenSaver':'0'}.get(args[-1],'')
            return 0,''
        self.power=device_control.KindlePower(lambda event: None,threading.Event(),runner=runner)
        self.power.backend='powerd'
        self.power.maintain(False)      # 先把 protected 从 None 收敛到 False
        self.calls.clear()

    def pings(self):
        return [c for c in self.calls
                if c[0]=='lipc-set-prop' and c[-2]=='touchScreenSaverTimeout']

    def test_refresh_happens_well_inside_the_screensaver_window(self):
        # 真机上 powerd 用 60 秒一档的计时，原来每 60 秒顺延一次正好踩点。
        self.assertLessEqual(device_control.KindlePower.REFRESH_SECONDS,30)

    def test_stale_timer_is_pushed_again(self):
        self.power.last_maintain=device_control.time.monotonic()\
            -device_control.KindlePower.REFRESH_SECONDS-1
        self.power.maintain(False)
        self.assertEqual(len(self.pings()),1)

    def test_recent_refresh_is_not_repeated(self):
        self.power.last_maintain=device_control.time.monotonic()-5
        self.power.maintain(False)
        self.assertEqual(self.pings(),[])

    def test_forced_refresh_always_pushes(self):
        self.power.last_maintain=device_control.time.monotonic()-5
        self.power.maintain(False,force=True)
        self.assertEqual(len(self.pings()),1)


class AppActivityPing(unittest.TestCase):
    """有用户操作就要立刻顺延，否则唤醒后几秒又被收回待机。"""

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='c'*48,revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)
        self.a.wifi=Mock(); self.a.wifi.is_enabled.return_value=False
        self.a.power=Mock()

    def tearDown(self): self.temp.cleanup()

    def test_wake_forces_a_refresh(self):
        self.a.mode='screensaver'
        self.a.leave_standby()
        self.a.maintain_power()
        self.assertTrue(self.a.power.maintain.call_args.kwargs.get('force'))

    def test_repeated_taps_within_the_floor_do_not_repeat_lipc(self):
        self.a.mode='screensaver'; self.a.leave_standby()
        self.a.maintain_power()
        self.assertTrue(self.a.power.maintain.call_args.kwargs.get('force'))
        self.a.power.reset_mock()
        self.a.note_activity()          # 1 秒后又点了一下
        self.a.maintain_power()
        self.assertFalse(self.a.power.maintain.call_args.kwargs.get('force'))


if __name__=='__main__': unittest.main()
