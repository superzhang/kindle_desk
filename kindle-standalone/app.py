"""Offline agenda, direct weather, local editing and native display on KT2."""
import argparse, copy, errno, hashlib, hmac, io, json, logging, math, os, queue, re, secrets
import signal, socket, ssl, struct, subprocess, sys, threading, time
import http.cookiejar, urllib.parse, urllib.request
from datetime import datetime,timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from renderer import ROOT, TZ, now, render, render_news_detail, render_event_detail, future_events, paginate, news_items, font, Image, ImageDraw
from store import Store, Conflict, atomic_json, CHOICE_SETTINGS, initialize_data, QUOTE_SOURCE_KEYS, QUOTE_SOURCE_LEGACY, QUOTE_SWITCH_KEYS
import pages
import renderer as ui
import native_input
import updater
import modules
import layout
import phone
import homeassistant as ha
import poetry
from device_control import WiFiManager, PowerKeyListener, KindlePower, FrameworkBridge, DeviceControlError

sys.path.insert(0,str(ROOT/'vendor'))
LOG=logging.getLogger('kindle')
PORT=8766
BUILD='1.0.0'
STANDBY_BATTERY_SECONDS=30
BROWSER_UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'
NEWS_PER_SOURCE=20
NEWS_TOTAL=60
AI_KW=re.compile(r'\bAI\b|AIGC|AGI\b|人工智能|大模型|OpenAI|DeepSeek|ChatGPT|智能体|算力|英伟达|NVIDIA|机器人|Anthropic|黄仁勋|具身智能|商汤|智谱|月之暗面|Kimi|豆包|通义|文心|Sora|Copilot',re.I)

class TouchTap:
    """Emit once on finger release, never repeatedly while holding a button.

    驱动之间差异很大：有的只发 BTN_TOUCH，有的只发 ABS_MT_TRACKING_ID=-1，
    有的只报压力。抬起信号必须相互兜底，否则某一类驱动会让 down 永久为真，
    表现为“点屏幕没反应，等一会儿才莫名跳一下”。
    """
    IDLE_RESET=1.5
    WAKE_GUARD=0.9

    def __init__(self):
        self.x=self.y=None
        self.slot=0
        self.tracking={}
        self.button=None
        self.pressure=None
        self.changed=False
        self.type_a=False
        self.down=False
        self.start=None
        self.cancelled=False
        self.last_signal=0.0
        self.drag=35

    def feed(self,kind,code,value,now=None):
        now=time.monotonic() if now is None else now
        if kind or code: self.last_signal=now
        if kind==0 and code==2: self.type_a=True
        if kind==1 and code==330: self.button=bool(value)
        elif kind==3:
            if code==47: self.slot=value
            elif code==57: self.tracking[self.slot]=value
            elif code==24: self.pressure=value
            elif code==0 or (code==53 and self.slot==0): self.x=value; self.changed=True
            elif code==1 or (code==54 and self.slot==0): self.y=value; self.changed=True
        if kind!=0 or code!=0: return None
        contacts=sum(value>=0 for value in self.tracking.values())
        # 追踪号归零是明确的抬起，优先于可能一直没归零的 BTN_TOUCH。
        if self.tracking and not contacts: active=False
        elif self.button is not None: active=self.button
        elif self.type_a: active=self.changed
        elif self.tracking: active=contacts>0
        elif self.pressure is not None: active=self.pressure>0
        else: active=self.changed
        self.changed=False
        point=(self.x,self.y) if self.x is not None and self.y is not None else None
        result=None
        if active:
            if not self.down:
                self.start=point
                self.cancelled=False
            if contacts>1: self.cancelled=True
            if point and self.start and max(abs(point[i]-self.start[i]) for i in (0,1))>self.drag:
                self.cancelled=True
        elif self.down and point and not self.cancelled:
            result=point
        self.down=active
        # 每一轮结束都清掉起点，避免一次丢失的抬起把下一轮的距离基准带偏。
        if not active:
            self.start=None
            self.cancelled=False
        return result

    def idle(self,now=None):
        """select 空转时调用：很久没有任何事件却仍按着，就把状态复位。"""
        now=time.monotonic() if now is None else now
        if not self.down or now-self.last_signal<TouchTap.IDLE_RESET: return False
        self.down=False; self.start=None; self.cancelled=False; self.changed=False
        self.button=None; self.pressure=None; self.tracking.clear()
        return True

TOUCH_DEVICE_ENV='KINDLE_TOUCH_DEVICE'

def _evdev_info(path):
    """返回 (触摸类型, 设备名)。'mt' 为多点协议，'st' 为单点 ABS_X/Y，None 表示不是触摸。"""
    import fcntl
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK)
    except OSError:
        return None,''
    try:
        name=''
        try:
            buf=fcntl.ioctl(fd,0x80000000|(64<<16)|(ord('E')<<8)|0x06,bytes(64))
            name=bytes(buf).split(b'\0')[0].decode('utf-8','replace')
        except (OSError,ValueError):
            pass
        try:
            size=7
            bits=bytes(fcntl.ioctl(fd,0x80000000|(size<<16)|(ord('E')<<8)|0x23,bytes(size)))
        except (OSError,ValueError):
            return None,name
        if len(bits)>=7 and bits[6]&0x20 and bits[6]&0x40: return 'mt',name
        # 有些老机型（Voyage/KT2 的 zforce）只上报单点 ABS_X/ABS_Y。
        if len(bits)>=1 and bits[0]&0x01 and bits[0]&0x02: return 'st',name
        return None,name
    finally:
        try: os.close(fd)
        except OSError: pass

def find_touch_device(fallback='/dev/input/event1'):
    """按能力探测触摸屏节点；KT2 固定为 event1，Voyage/PW 等机型编号不同。"""
    forced=os.environ.get(TOUCH_DEVICE_ENV)
    if forced: return forced
    try: candidates=['/dev/input/'+name for name in sorted(os.listdir('/dev/input')) if name.startswith('event')]
    except OSError: candidates=[]
    found={}
    for path in candidates:
        kind,name=_evdev_info(path)
        found[path]=(kind,name)
        # 开机就把所有输入节点记进日志，真机上出问题时不用猜。
        LOG.info('INPUT %s kind=%s name=%s',path,kind or '-',name or '-')
    for wanted in ('mt','st'):
        for path in candidates:
            if found.get(path,(None,''))[0]==wanted:
                LOG.info('TOUCH_DEVICE %s (%s)',path,wanted)
                return path
    LOG.warning('未探测到触摸设备，回退 %s；可用 %s 手动指定',fallback,TOUCH_DEVICE_ENV)
    return fallback

def command(args,timeout=30):
    result=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
    return result.returncode,result.stdout.decode('utf-8',errors='replace').strip()

def local_network():
    if os.name=='nt': return '127.0.0.1', '255.0.0.0'
    import fcntl
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        name=struct.pack('256s',b'wlan0')
        address=socket.inet_ntoa(fcntl.ioctl(sock.fileno(),0x8915,name)[20:24])
        mask=socket.inet_ntoa(fcntl.ioctl(sock.fileno(),0x891b,name)[20:24])
        return address,mask

class Device:
    def __init__(self,app):
        self.app=app
        self.gui_stopped=False
        self.framework_bridge=FrameworkBridge(logger=LOG)
        self.firewall=None
        self.last_frame_digest=None
        self.updates_since_full=0
        self.full_refreshes=0
        self.frame_updates=0
        self.last_refresh='none'
        self.standby_clear_pending=False
        self.standby_not_before=0
        command(['lipc-set-prop','com.lab126.powerd','preventScreenSaver','1'])

    def stop_gui(self):
        if self.gui_stopped:
            self.framework_bridge.ensure(); return
        command(['lipc-set-prop','com.lab126.appmgrd','stop','com.lab126.browser'])
        self.gui_stopped=True
        command(['initctl','stop','lab126_gui'])
        time.sleep(3)
        result=command(['initctl','status','lab126_gui'])[1]
        if 'stop/waiting' not in result: raise RuntimeError('Kindle 原界面未停止：'+result)
        self.framework_bridge.ensure()
        # The reader/browser may have drawn since we last owned the screen.
        self.last_frame_digest=None

    def framework_ready(self):
        try:
            code,value=command(['lipc-get-prop','com.lab126.kaf','frameworkStarted'],timeout=2)
        except (OSError,subprocess.TimeoutExpired):
            return False
        return code==0 and value.strip()=='1'

    def restore_gui(self):
        """把 Kindle 原生界面拉回来。顺序和等待都不能省，否则会触发整机重启。

        原因：我们用一个 Lua 进程占住了 com.lab126.kaf.frameworkStarted。
        如果服务名还没释放就 initctl start，真框架注册该属性会失败，
        界面栈起不来，系统看门狗会判定界面崩溃并重启整机
        （表现为“点退出按钮有时变成重启”）。
        """
        if not self.gui_stopped: return True
        started=time.monotonic()
        LOG.info('EXIT_RESTORE_BEGIN')
        self.framework_bridge.close()
        # 1. 等 lipc 服务名真正释放（属性读不到即视为已释放）
        for _ in range(24):
            if not self.framework_ready(): break
            time.sleep(.25)
        time.sleep(.5)
        self.gui_stopped=False
        # 2. 启动界面栈，期间保持 preventScreenSaver=1。
        #    实测 Voyage 5.13.6 上 kaf 要 30-40 秒才注册 frameworkStarted，
        #    这段时间 powerd 一直显示开机画面。所以等待窗口给到 90 秒，
        #    并且只在服务确实没跑时才 start —— 对正在启动的任务重复 start
        #    会制造竞态，正是“退出变重启”的元凶。
        for attempt in range(3):
            code,status=command(['initctl','status','lab126_gui'],timeout=3)
            if 'start/running' not in status:
                command(['initctl','start','lab126_gui'])
            ready=False
            deadline=time.monotonic()+90
            next_note=time.monotonic()+15
            while time.monotonic()<deadline:
                code,status=command(['initctl','status','lab126_gui'],timeout=3)
                if 'start/running' in status and self.framework_ready():
                    ready=True; break
                if 'stop/waiting' in status:
                    LOG.warning('GUI_RESTORE_DIED status=%s',status); break
                if time.monotonic()>=next_note:
                    next_note=time.monotonic()+15
                    LOG.info('GUI_RESTORE_WAIT elapsed=%s status=%s',round(time.monotonic()-started),status)
                time.sleep(1)
            if ready:
                LOG.info('GUI_RESTORE_OK attempt=%s elapsed=%s',attempt+1,round(time.monotonic()-started))
                time.sleep(1)
                return True
            LOG.warning('GUI_RESTORE_RETRY attempt=%s status=%s',attempt+1,status)
            time.sleep(2)
        LOG.error('GUI_RESTORE_FAILED')
        return False

    def prepare_standby_refresh(self):
        # Give the OS screensaver transition time to finish before taking
        # ownership of the panel. This delay happens only on entry to standby.
        self.standby_clear_pending=True
        self.standby_not_before=time.monotonic()+1.0
        self.force_full=True

    def cancel_standby_refresh(self):
        self.standby_clear_pending=False
        self.standby_not_before=0

    def display(self,path):
        self.stop_gui()
        digest=hashlib.sha256(Path(path).read_bytes()).digest()
        clear=self.standby_clear_pending and self.app.mode=='screensaver'
        if digest==self.last_frame_digest and not getattr(self,'force_full',False) and not clear: return False
        if clear:
            delay=max(0,self.standby_not_before-time.monotonic())
            if delay: time.sleep(delay)
            # A separate all-white full refresh removes the system wallpaper
            # before the dashboard wallpaper's own full refresh is submitted.
            blank=Path(path).with_name('kindle-standalone-clear.png')
            Image.new('L',ui.SCREEN,255).save(str(blank),'PNG')
            code,output=command(['eips','-f','-g',str(blank)])
            if code: raise RuntimeError('Standby clear failed: '+output)
            self.last_frame_digest=None
            self.force_full=True
            LOG.info('STANDBY_CLEAR_OK')
            time.sleep(.25)
        interval=self.app.preferences().get('full_refresh',10)
        full=getattr(self,'force_full',False) or self.last_frame_digest is None or self.updates_since_full+1>=interval
        args=['eips']+(['-f'] if full else [])+['-g',str(path)]
        code,output=command(args)
        if code: raise RuntimeError('Screen draw failed: '+output)
        # Only successful, changed frames count; failed draws must remain due.
        self.last_frame_digest=digest
        self.force_full=False
        self.frame_updates+=1
        self.updates_since_full=0 if full else self.updates_since_full+1
        self.full_refreshes+=int(full)
        self.last_refresh='full' if full else 'normal'
        if clear: self.cancel_standby_refresh()
        LOG.info('SCREEN_REFRESH kind=%s changes_since_full=%s total=%s',self.last_refresh,self.updates_since_full,self.frame_updates)
        return True

    def refresh_status(self):
        return dict(interval=self.app.preferences().get('full_refresh',10),changes_since_full=self.updates_since_full,
                    full_refreshes=self.full_refreshes,frame_updates=self.frame_updates,last=self.last_refresh)

    def editor(self,url):
        self.restore_gui()
        time.sleep(3)
        code,_=command(['lipc-set-prop','com.lab126.appmgrd','start','app://com.lab126.browser'])
        if code: raise RuntimeError('日程编辑器未能打开。')
        time.sleep(2)
        code,_=command(['lipc-set-prop','com.lab126.browser','gotoURL',url])
        if code:
            code,_=command(['lipc-set-prop','com.lab126.appmgrd','start','app://com.lab126.browser#going?url='+url])
            if code: raise RuntimeError('日程编辑器未能打开。')

    def allow_lan(self,address,mask):
        import ipaddress
        network=str(ipaddress.ip_network(address+'/'+mask,strict=False))
        rule=['INPUT','-i','wlan0','-p','tcp','--dport',str(PORT),'-s',network,'-j','ACCEPT']
        if self.firewall==rule: return
        if self.firewall: command(['iptables','-D']+self.firewall)
        code,_=command(['iptables','-I']+rule)
        self.firewall=rule if code==0 else None
        if code: LOG.warning('Could not open the Wi-Fi editing port')

    def close(self):
        # 先把原生界面恢复起来，再解除防休眠。顺序反了的话，框架启动的
        # 十几秒里设备可能休眠，休眠中拉框架更容易崩，进而触发整机重启。
        self.restore_gui()
        command(['lipc-set-prop','com.lab126.powerd','preventScreenSaver','0'])
        if self.firewall:
            command(['iptables','-D']+self.firewall)
            self.firewall=None

    def touch_loop(self):
        import fcntl,select
        path=find_touch_device()
        try:
            fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK)
        except OSError as error:
            # 打不开就没有触摸，但看板本身还能用手机管理页操作，不能整机装死。
            LOG.warning('TOUCH_UNAVAILABLE %s (%s)；请用手机管理页操作',path,error.strerror or error)
            return
        def limits(codes,fallback):
            for code in codes:
                try:
                    raw=fcntl.ioctl(fd,0x80000000|(24<<16)|(ord('E')<<8)|(0x40+code),bytes(24))
                    values=struct.unpack('6i',raw)
                    if values[2]>values[1]: return values[1],values[2]
                except OSError: continue
            return 0,fallback
        # 多点协议优先，单点 ABS_X/Y 兜底（Voyage 的 zforce 两种都可能出现）。
        xmin,xmax=limits((53,0),599)
        ymin,ymax=limits((54,1),799)
        LOG.info('Touch ranges x=%s:%s y=%s:%s',xmin,xmax,ymin,ymax)
        tap=TouchTap()
        # 拖动阈值按坐标范围给，避免大范围设备(如 0..4095)上轻微抖动就取消点击。
        tap.drag=max(35,round(max(xmax-xmin,ymax-ymin)*0.05))
        last=0
        packet=struct.Struct('<IIHHi')
        pending=b''
        try:
            while not self.app.stop.is_set():
                ready,_,_=select.select([fd],[],[],0.5)
                if not ready:
                    if tap.idle(): LOG.info('TOUCH_IDLE_RESET 抬起信号丢失，已复位按住状态')
                    continue
                pending+=os.read(fd,packet.size*32)
                usable=len(pending)-len(pending)%packet.size
                raw,pending=pending[:usable],pending[usable:]
                for offset in range(0,len(raw),packet.size):
                    _,_,kind,code,value=packet.unpack_from(raw,offset)
                    point=tap.feed(kind,code,value)
                    if point is None: continue
                    x,y=point
                    mode=self.app.mode
                    self.app.note_activity()
                    # 先按原始范围归一化到真实屏幕像素，再换算回 600x800 逻辑坐标：
                    # 渲染是逻辑坐标乘 SCALE 落屏的，直接拿屏幕像素做命中判定会偏右下。
                    sx=(x-xmin)*(ui.SCREEN[0]-1)/max(1,xmax-xmin)
                    sy=(y-ymin)*(ui.SCREEN[1]-1)/max(1,ymax-ymin)
                    px,py=ui.to_logical(sx,sy)
                    action=self.app.tap_action(px,py)
                    if action is None: continue
                    # 只有真正产生动作的点击才占防抖窗口，点空白不该吞掉下一下。
                    if time.monotonic()-last<(0.12 if mode=='form' else 0.9): continue
                    last=time.monotonic()
                    LOG.info('Touch mode=%s x=%s y=%s action=%s',mode,px,py,action)
                    self.app.requests.put(action)
        finally: os.close(fd)

class Pomodoro:
    DURATION=45*60
    MIN_DURATION=5*60
    MAX_DURATION=180*60
    STEP=5*60

    def __init__(self,path):
        self.path=Path(path)
        self.state='idle'; self.duration=self.DURATION; self.remaining=self.duration; self.deadline=0
        try:
            value=json.loads(self.path.read_text(encoding='utf-8'))
            duration=int(value.get('duration',self.DURATION))
            if not self.MIN_DURATION<=duration<=self.MAX_DURATION or duration%self.STEP:
                raise ValueError('Invalid duration')
            self.duration=duration; self.remaining=duration
            state=value.get('state')
            if state=='running':
                left=float(value['until'])-time.time()
                if not math.isfinite(left): raise ValueError('Invalid timer')
                self.remaining=max(0,min(self.duration,left))
                self.state='running' if self.remaining else 'done'
                self.deadline=time.monotonic()+self.remaining
            elif state in ('paused','done'):
                left=float(value.get('remaining',0))
                if not math.isfinite(left): raise ValueError('Invalid timer')
                self.remaining=0 if state=='done' else max(0,min(self.duration,left))
                self.state=state if self.remaining or state=='done' else 'done'
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError): pass

    def view(self):
        left=max(0,self.deadline-time.monotonic()) if self.state=='running' else self.remaining
        return dict(state='done' if self.state=='running' and left<=0 else self.state,remaining=left,duration=self.duration)

    def save(self):
        view=self.view()
        try: atomic_json(self.path,dict(view,until=time.time()+view['remaining'] if view['state']=='running' else None))
        except OSError: LOG.warning('Timer persistence unavailable; continuing in memory',exc_info=True)

    def start(self):
        self.state='running'; self.remaining=self.duration
        self.deadline=time.monotonic()+self.remaining
        self.save()

    def adjust(self,steps):
        if self.state!='idle': return
        self.duration=max(self.MIN_DURATION,min(self.MAX_DURATION,self.duration+steps*self.STEP))
        self.remaining=self.duration; self.save()

    def reset(self):
        self.state='idle'; self.remaining=self.duration; self.deadline=0; self.save()

    def toggle(self):
        if self.state=='running':
            self.remaining=self.view()['remaining']; self.state='paused' if self.remaining else 'done'
        elif self.state=='paused':
            self.deadline=time.monotonic()+self.remaining; self.state='running'
        elif self.state=='idle': self.start(); return
        self.save()

    def tick(self):
        if self.state=='running' and self.view()['remaining']<=0:
            self.state='done'; self.remaining=0; self.save(); return True
        return False


class Application:
    # 会自己重绘的界面。漏掉一个的后果不是“少画一屏”，而是屏幕停在上一屏、
    # 触摸却已按新界面解释——看起来就是“点哪都没反应”（室内环境漏过一次）。
    RENDER_MODES=('dashboard','pair','news','news_history','pomodoro','event',
                  'weather','home','todos','agenda','countdowns','calendar','form',
                  'settings','wifi','screensaver','module','module_picker','photo_picker')

    def __init__(self,root=ROOT,native=False):
        self.root=Path(root)
        self.data=self.root/'data'
        self.store=Store(self.data/'agenda.json')
        self.modules=modules.ModuleManager(self.root)
        self.module_wake=threading.Event()
        self.module_page=0
        self.module_pages=1
        self.system_sleeping=False
        self.system_suspend_pending=False
        self.config=self.store.read()
        self.token=self.config['token']
        self.csrf=secrets.token_hex(24)
        self.lock=threading.RLock()
        self.stop=threading.Event()
        self.weather_wake=threading.Event()
        self.home_wake=threading.Event()
        self.poetry_wake=threading.Event()
        self.news_wake=threading.Event()
        self.network_wake=threading.Event()
        self.standby=threading.Event()
        self.redraw=threading.Event()
        self.requests=queue.Queue()
        self.mode='dashboard'
        self.last_activity=time.monotonic()
        # 用户动过就要顺延 powerd 的屏保计时（见 note_activity / maintain_power）。
        self.power_activity=False
        self.power_pinged=0.0
        self.standby_moment=None
        self.night_standby=False
        self.night_snooze_until=0
        self.night_defer_until=0
        self.standby_restore_wifi=False
        self.power=None
        self.power_available=False
        self.wifi=WiFiManager() if native else None
        self.wifi_lock=threading.Lock()
        self.wifi_busy=False
        self.wifi_message=''
        self.wifi_networks=[]
        self.wifi_status=dict(available=native,enabled=None,connected=False,ssid='',state='',address='',message='')
        self.news_item=None
        self.news_pages=[[]]
        self.detail_lock=threading.Lock()
        self.detail_pending=None
        self.detail_worker=None
        self.detail_generation=0
        self.news_page=0
        self.news_return='dashboard'
        self.news_list_page=0
        self.news_list_total=1
        self.event_item=None
        self.event_confirm=False
        self.event_revision=0
        self.event_message=''
        self.shown_news=[]
        self.shown_panel_kind=''
        self.panel_kind=''
        self.module_return='dashboard'
        self.settings_page='content'
        self.photo_target='panel'
        self.photo_page=0
        self.photo_pages=1
        self.shown_photos=[]
        self.photo_message=''
        self.shown_events=[]
        self.shown_revision=0
        self.shown_todos=[]
        self.list_page=0
        self.list_total=1
        self.agenda_day=None
        self.calendar_year=now().year
        self.calendar_month=now().month
        self.todo_message=''
        self.event_return='dashboard'
        self.drawing=False
        self.touch_guard_until=0.0
        self.form=None
        self.form_return='dashboard'
        self.updating=False
        self.restart_update=False
        self.update_nonce=''
        self.update_until=0
        self.address=None
        self.pomodoro=Pomodoro(self.data/'pomodoro.json')
        if self.pomodoro.view()['state']=='running': self.mode='pomodoro'
        self.news_cache_dirty=False
        cache=self.data/'weather-cache.json'
        try: self.state=json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {}
        except (ValueError,OSError): self.state={}
        if not isinstance(self.state,dict): self.state={}
        self.state.setdefault('error','')
        # 诗词缓存每天都可能过期，先读进来让待机有东西可画，后台再决定要不要重取。
        self.state.setdefault('poetry',poetry.load(poetry.cache_path(self.data)))
        self.state.setdefault('requested_city',self.config.get('city',''))
        news_cache=self.data/'news-cache.json'
        try:
            if news_cache.exists():
                cached=json.loads(news_cache.read_text(encoding='utf-8'))
                if isinstance(cached,dict):
                    cached_at=ui.parsed_time(cached.get('news_at'))
                    self.state['news']=ui.merge_news_history(cached.get('news'),fallback=cached_at.timestamp() if cached_at else None)
                    self.news_cache_dirty=self.state['news']!=cached.get('news')
                    if cached.get('news_at'): self.state['news_at']=cached['news_at']
        except (ValueError,OSError): pass
        self.state.setdefault('news_error','')
        home_cache=self.data/'home-cache.json'
        try:
            if home_cache.exists():
                cached=json.loads(home_cache.read_text(encoding='utf-8'))
                if isinstance(cached,dict): self.state['home']=dict(cached)
        except (ValueError,OSError): pass
        if not isinstance(self.state.get('home'),dict): self.state['home']={}
        self.state['home']['configuring']=False
        # 配置可能在电脑上改过，启动时按文件重新判断一次是否已接入 HA。
        self.state['home']['configured']=ha.configured(self.home_config())
        self.device=Device(self) if native else None

    def home_config(self):
        return ha.read_config(self.data/'home.json')

    def preferences(self):
        return self.config.get('settings',{})

    def news_sources_enabled(self,config=None):
        settings=(config or self.config).get('settings',{})
        return any(settings.get(key,True) for key,_ in layout.NEWS_SOURCES)

    def finance_needed(self,config=None):
        """首页有没有任何槽位要显示金融资讯（或当前模块就是它）。

        不能只看 panel_module：槽位可以直接选「金融资讯」，此时即使当前模块
        是微博/图片，这个槽位也得由 news_loop 负责抓取和刷新。
        """
        config=config or self.store.read()
        settings=config.get('settings') or {}
        return 'finance' in layout.panel_kinds(settings) or modules.selected(config)=='finance'

    def note_activity(self):
        self.last_activity=time.monotonic()
        # 标记“该给 powerd 顺延一次屏保计时了”，由 maintain_power 实际执行。
        self.power_activity=True

    def request_stop(self):
        # 退出时清掉夜间闹钟，避免看板关了设备还被定时叫醒。
        if self.night_standby:
            self.night_standby=False
            self.rtc_alarm(None)
        self.stop.set()
        self.requests.put('quit')
        self.weather_wake.set(); self.news_wake.set(); self.network_wake.set()
        self.module_wake.set()
        self.home_wake.set()
        self.poetry_wake.set()

    def change_setting(self,key,value):
        current=self.store.read()
        updated=self.store.change(current['revision'],'setting',dict(key=key,value=value))
        self.settings_changed(current,updated)

    def fetch_text(self,url,ua='KindleStandaloneDashboard/1.0'):
        context=ssl.create_default_context(cafile=str(self.root/'assets/cacert.pem'))
        request=urllib.request.Request(url,headers={'User-Agent':ua})
        with urllib.request.urlopen(request,context=context,timeout=20) as response:
            data=response.read(2*1024*1024+1)
            if len(data)>2*1024*1024: raise ValueError('Response too large')
            return data.decode('utf-8')

    def fetch_json(self,url):
        return json.loads(self.fetch_text(url))

    def city(self,name):
        query=urllib.parse.urlencode(dict(name=name,count=1,language='zh',format='json'))
        values=self.fetch_json('https://geocoding-api.open-meteo.com/v1/search?'+query).get('results',[])
        if not values: raise ValueError('未找到城市，可试用拼音或英文名。')
        return values[0]

    def update_weather(self,relocate=False):
        config=self.store.read()
        city=config.get('city','')
        with self.lock:
            location=copy.deepcopy(self.state.get('location'))
            old_city=self.state.get('requested_city')
        if not location or old_city!=city or (not city and relocate):
            if city:
                location=self.city(city)
                location['source']='手动城市'
            else:
                result=self.fetch_json('https://ipwho.is/')
                if not result.get('success'): raise ValueError('网络定位暂不可用。')
                name=result.get('city') or result.get('region') or '未知城市'
                try:
                    translated=self.city(name)
                    if abs(translated['latitude']-result['latitude'])<0.5 and abs(translated['longitude']-result['longitude'])<0.5: name=translated['name']
                except Exception: pass
                location=dict(name=name,latitude=result['latitude'],longitude=result['longitude'],source='网络定位')
        params=dict(latitude=location['latitude'],longitude=location['longitude'],current='temperature_2m,apparent_temperature,weather_code,relative_humidity_2m,wind_speed_10m',daily='weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max',timezone='Asia/Shanghai',forecast_days=7)
        weather=self.fetch_json('https://api.open-meteo.com/v1/forecast?'+urllib.parse.urlencode(params))
        if 'current' not in weather or 'daily' not in weather: raise ValueError('天气数据不完整。')
        if self.store.read().get('city','')!=city: return
        with self.lock:
            self.state.update(weather=weather,weather_at=now().isoformat(),location=location,error='',requested_city=city)
            atomic_json(self.data/'weather-cache.json',{key:self.state.get(key) for key in ('weather','weather_at','location','error','requested_city')})
        LOG.info('WEATHER_OK direct_from_kindle=%s',int(bool(self.device)))
        self.redraw.set()

    def weather_loop(self):
        count=0
        while not self.stop.is_set():
            if self.standby.is_set():
                self.weather_wake.wait(); self.weather_wake.clear(); continue
            interval=self.preferences().get('weather_interval',15)
            try: self.update_weather(relocate=(count%max(1,1440//interval)==0))
            except Exception as error:
                with self.lock: self.state['error']=type(error).__name__
                LOG.warning('Weather update unavailable: %s',type(error).__name__)
            finally:
                with self.lock: self.state['weather_refreshing']=False
                if not self.standby.is_set(): self.redraw.set()
            count+=1
            self.weather_wake.wait(interval*60)
            self.weather_wake.clear()

    def home_needed(self):
        """只有当前布局真用到「室内环境」时才去连 HA，避免白白耗电。

        刚在手机上保存过配置（configuring）时例外，先读一次好让页面有回显。
        """
        if self.mode=='home': return True
        if (self.state.get('home') or {}).get('configuring'): return True
        try: return any(module=='home' for _,module,_,_ in layout.slots(self.preferences()))
        except (ValueError,KeyError,TypeError): return False

    def save_home_cache(self):
        value={key:item for key,item in (self.state.get('home') or {}).items() if key!='configuring'}
        try: atomic_json(self.data/'home-cache.json',value)
        except OSError: pass

    def update_home(self):
        config=self.home_config()
        try: value=ha.fetch(config)
        except Exception as error:
            message=str(error) if isinstance(error,ValueError) else '连不上 Home Assistant，检查地址与网络。'
            LOG.warning('Home Assistant unavailable: %s',type(error).__name__)
            with self.lock:
                current=dict(self.state.get('home') or {})
                current.update(configured=ha.configured(config),error=message[:120],configuring=False)
                self.state['home']=current
                self.save_home_cache()
            if not self.standby.is_set(): self.redraw.set()
            return
        with self.lock:
            self.state['home']=dict(value,configured=True,configuring=False)
            self.save_home_cache()
        LOG.info('HOME_OK sensors=%d',len(value.get('values') or {}))
        if not self.standby.is_set(): self.redraw.set()

    def poetry_needed(self):
        """只有勾了「今日诗词」这一路才去联网，没勾的配置一次请求都不发。"""
        return self.preferences().get('quote_src_poetry') is not False

    def refresh_poetry(self,force=False):
        """取当天的今日诗词；同一天已经取到就不再请求，force 给手机上的「换一句」用。"""
        path=poetry.cache_path(self.data)
        current=poetry.load(path)
        today=now().date().isoformat()
        if not force and current.get('date')==today: return False
        # 抽到悼亡、挽歌这类就再要一次，最多三次。中途被限流（403/429）就用已经拿到的那条，
        # 别让「重试」把当天唯一的一次机会也弄丢。
        payload=None
        for _ in range(3):
            try: candidate=poetry.fetch(self.root)
            except Exception:
                if payload: break
                raise
            payload=candidate
            if poetry.acceptable(payload): break
        payload=poetry.save(path,payload)
        with self.lock: self.state['poetry']=payload
        LOG.info('POETRY_OK date=%s origin=%s',payload.get('date'),payload.get('origin'))
        self.quote_changed()
        return True

    def poetry_loop(self):
        while not self.stop.is_set():
            if self.standby.is_set():
                self.poetry_wake.wait(); self.poetry_wake.clear(); continue
            if not self.poetry_needed():
                self.poetry_wake.wait(900); self.poetry_wake.clear(); continue
            try: self.refresh_poetry()
            except Exception:
                # 没网、接口限流都只是「今天暂时没有」，渲染会退回内置名言。
                LOG.warning('Poetry refresh unavailable')
                self.poetry_wake.wait(1800); self.poetry_wake.clear(); continue
            self.poetry_wake.wait(900)
            self.poetry_wake.clear()

    def quote_changed(self):
        """屏上那句变了（手机上点了「换一句」「换一首」）：这是用户点名要换的，待机中也立刻重画一帧。"""
        self.redraw.set()
        if self.standby.is_set(): self.requests.put('standby_refresh')

    def next_poem(self):
        """手机上的「换一首」：内置诗词库当天往后顺一首，过零点回到按日期排的那首。"""
        import anthology
        hit=anthology.bump(self.data,now())
        if hit: self.quote_changed()
        return hit

    def home_loop(self):
        while not self.stop.is_set():
            if self.standby.is_set():
                self.home_wake.wait(); self.home_wake.clear(); continue
            if not self.home_needed():
                self.home_wake.wait(300); self.home_wake.clear(); continue
            if not ha.configured(self.home_config()):
                with self.lock: self.state['home']=dict(self.state.get('home') or {},configured=False,configuring=False)
                self.redraw.set()
                self.home_wake.wait(600); self.home_wake.clear(); continue
            try: self.update_home()
            except Exception: LOG.warning('Home refresh failed',exc_info=True)
            interval=max(5,int(self.preferences().get('module_interval',30) or 30))
            self.home_wake.wait(interval*60)
            self.home_wake.clear()

    def update_battery(self):
        values={'battery':None,'charging':None}
        for prop,key in (('battLevel','battery'),('isCharging','charging')):
            try:
                code,output=command(['lipc-get-prop','com.lab126.powerd',prop],timeout=2)
                output=output.strip()
                if code==0 and output.isdigit() and (key=='battery' or output in ('0','1')):
                    values[key]=max(0,min(100,int(output))) if key=='battery' else output=='1'
                    values[key+'_at']=now().isoformat()
                elif key=='charging': values[key]=None
            except (OSError,subprocess.TimeoutExpired):
                if key=='charging': values[key]=None
        with self.lock:
            changed=any(self.state.get(k)!=v for k,v in values.items() if not k.endswith('_at'))
            self.state.update(values)
        if changed and self.mode=='dashboard':
            self.redraw.set()
        return changed

    def fetch_wallstreetcn(self,ai_only=True):
        data=json.loads(self.fetch_text('https://api-one.wallstcn.com/apiv1/content/lives?channel=global-channel&limit=100',ua=BROWSER_UA))
        items=[]
        for raw in (data.get('data') or {}).get('items') or []:
            name=(raw.get('title') or raw.get('content_text') or '').strip()
            link=(raw.get('uri') or '').strip()
            if not name or not link or (ai_only and not AI_KW.search(name)): continue
            items.append({'name':name,'content':raw.get('content_text') or name,'url':link,'time':raw.get('display_time') or 0,'source':'华尔街见闻'})
            if len(items)>=50: break
        return items

    def fetch_eastmoney(self,ai_only=True):
        param={'uid':'','keyword':'AI 金融','type':['cmsArticleWebOld'],'client':'web','clientType':'web','clientVersion':'curr','param':{'cmsArticleWebOld':{'searchScope':'default','sort':'time','pageIndex':1,'pageSize':20,'preTag':'','postTag':''}}}
        if not ai_only: param['keyword']='新闻'
        raw_text=self.fetch_text('https://search-api-web.eastmoney.com/search/jsonp?cb=cb&param='+urllib.parse.quote(json.dumps(param,ensure_ascii=False)),ua=BROWSER_UA)
        data=json.loads(raw_text[raw_text.index('(')+1:raw_text.rindex(')')])
        items=[]
        for raw in (data.get('result') or {}).get('cmsArticleWebOld') or []:
            name=(raw.get('title') or '').strip()
            link=(raw.get('url') or '').strip()
            if not name or not link: continue
            try: stamp=int(datetime.strptime(raw.get('date',''),'%Y-%m-%d %H:%M:%S').replace(tzinfo=TZ).timestamp())
            except ValueError: stamp=0
            items.append({'name':name,'url':link,'time':stamp,'source':'东方财富'})
        return items[:50]

    XUEQIU_HOME='https://www.xueqiu.com/'
    XUEQIU_HOT='https://www.xueqiu.com/statuses/hot/listV2.json?since_id=-1&max_id=-1&size=20'
    YICAI_LIST='https://www.yicai.com/news/'
    TICKER_RE=re.compile(r'\$[^$]{1,24}\$')

    def xueqiu_opener(self):
        """雪球接口要带首页下发的 xq_a_token，所以用共用 CookieJar 的 opener。"""
        opener=getattr(self,'_xueqiu_opener',None)
        if opener is None:
            context=ssl.create_default_context(cafile=str(self.root/'assets/cacert.pem'))
            opener=urllib.request.build_opener(urllib.request.HTTPSHandler(context=context),
                                               urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            self._xueqiu_opener=opener
            self._xueqiu_ready=False
        return opener

    def fetch_page(self,url,opener):
        headers={'User-Agent':BROWSER_UA,'Accept-Language':'zh-CN,zh;q=0.9','Accept':'application/json, text/plain, */*'}
        with opener.open(urllib.request.Request(url,headers=headers),timeout=20) as response:
            data=response.read(2*1024*1024+1)
            if len(data)>2*1024*1024: raise ValueError('Response too large')
            return data.decode('utf-8','replace')

    @staticmethod
    def tag_text(block,tag):
        matched=re.search(r'<%s[^>]*>(.*?)</%s>'%(tag,tag),block,re.S)
        if not matched: return ''
        return ' '.join(re.sub(r'<[^>]+>','',matched.group(1)).split())

    @staticmethod
    def yicai_time(text,stamp):
        text=' '.join(str(text or '').split())
        if not text: return 0
        if text in ('刚刚','刚才'): return int(stamp)
        matched=re.fullmatch(r'(\d+)\s*分钟前',text)
        if matched: return int(stamp)-int(matched.group(1))*60
        matched=re.fullmatch(r'(\d+)\s*小时前',text)
        if matched: return int(stamp)-int(matched.group(1))*3600
        matched=re.fullmatch(r'(今天|昨天|前天)\s*(\d{1,2}):(\d{2})',text)
        if matched:
            base=datetime.fromtimestamp(stamp,TZ)-timedelta(days={'今天':0,'昨天':1,'前天':2}[matched.group(1)])
            try:
                return int(base.replace(hour=int(matched.group(2)),minute=int(matched.group(3)),
                                        second=0,microsecond=0).timestamp())
            except ValueError: return 0
        matched=re.fullmatch(r'(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?',text)
        if matched:
            base=datetime.fromtimestamp(stamp,TZ)
            try:
                moment=base.replace(month=int(matched.group(1)),day=int(matched.group(2)),
                                    hour=int(matched.group(3) or 0),minute=int(matched.group(4) or 0),
                                    second=0,microsecond=0)
            except ValueError: return 0
            # 榜单里偶尔混进跨年的旧稿，出现「未来时间」就按去年算
            if moment.timestamp()>stamp+86400: moment=moment.replace(year=moment.year-1)
            return int(moment.timestamp())
        return 0

    def fetch_xueqiu(self,ai_only=True):
        opener=self.xueqiu_opener()
        for attempt in (0,1):
            try:
                if not getattr(self,'_xueqiu_ready',False):
                    self.fetch_page(self.XUEQIU_HOME,opener)
                    self._xueqiu_ready=True
                payload=json.loads(self.fetch_page(self.XUEQIU_HOT,opener))
                break
            except (OSError,ValueError):
                # cookie 过期或首页被拦：丢掉会话重来一次
                if attempt: raise
                self._xueqiu_opener=None
                opener=self.xueqiu_opener()
        items=[]
        for entry in payload.get('items') or []:
            status=entry.get('original_status') or entry.get('status') or {}
            title=re.sub(r'<[^>]+>','',status.get('title') or '').strip()
            body=re.sub(r'<[^>]+>','',status.get('description') or '').strip()
            # 没有标题的帖子用正文开头；$股票$ 标记在墨水屏上很占位，统一去掉
            title=self.TICKER_RE.sub(' ',title)
            body=self.TICKER_RE.sub(' ',body)
            title=' '.join(title.split()) or ' '.join(body.split())[:60]
            identity,user=status.get('id'),status.get('user_id')
            if not title or not identity or not user: continue
            try: stamp=int((status.get('created_at') or 0)/1000)
            except (TypeError,ValueError): stamp=0
            items.append({'name':' '.join(title.split()),'content':body[:400],
                          'url':'https://xueqiu.com/%s/%s'%(user,identity),'time':stamp,'source':'雪球'})
            if len(items)>=NEWS_PER_SOURCE: break
        return items

    def fetch_yicai(self,ai_only=True):
        html=self.fetch_text(self.YICAI_LIST,ua=BROWSER_UA)
        stamp=now().timestamp(); items=[]
        for matched in re.finditer(r'<a href="(/news/\d+\.html)"[^>]*class="f-db"[^>]*>(.*?)</a>',html,re.S):
            block=matched.group(2)
            title=self.tag_text(block,'h2')
            if not title: continue
            items.append({'name':title,'content':self.tag_text(block,'p'),
                          'url':'https://www.yicai.com'+matched.group(1),
                          'time':self.yicai_time(self.tag_text(block,'span'),stamp),'source':'第一财经'})
        items.sort(key=lambda item:item['time'],reverse=True)
        return items[:NEWS_PER_SOURCE]

    def fetch_news(self,ai_only=True):
        settings=self.store.read().get('settings',{})
        fetchers={'news_wallstreetcn':self.fetch_wallstreetcn,'news_eastmoney':self.fetch_eastmoney,
                  'news_xueqiu':self.fetch_xueqiu,'news_yicai':self.fetch_yicai}
        errors=[]; collected=[]
        for key,label in layout.NEWS_SOURCES:
            fetcher=fetchers.get(key)
            if not fetcher or not settings.get(key,True): continue
            try:
                items=fetcher() if ai_only else fetcher(ai_only=False)
            except Exception as error:
                errors.append(label+'：'+type(error).__name__); continue
            if not items:
                errors.append(label+'暂无相关资讯'); continue
            collected.extend(items[:NEWS_PER_SOURCE])
        unique={}
        for item in collected:
            unique.setdefault((item.get('url') or '').strip() or item.get('name',''),item)
        rows=sorted(unique.values(),key=lambda item:item.get('time') or 0,reverse=True)[:NEWS_TOTAL]
        if not rows:
            if errors: raise ValueError('资讯获取失败（'+'，'.join(errors)+'）')
            return []
        if errors: LOG.warning('NEWS_PARTIAL %s','，'.join(errors))
        LOG.info('NEWS_MERGE rows=%s sources=%s',len(rows),len({item.get('source') for item in rows}))
        return rows

    def update_news(self):
        config=self.store.read()
        if not self.news_sources_enabled(config):
            with self.lock: self.state.update(news_at=None,news_error='',news_refreshing=False)
            return
        items=news_items(self.fetch_news())
        with self.lock:
            items=ui.merge_news_history(self.state.get('news'),items)
            self.state.update(news=items,news_at=now().isoformat(),news_error='')
            atomic_json(self.data/'news-cache.json',{'news':items,'news_at':self.state['news_at']})
            self.news_cache_dirty=False
        LOG.info('NEWS_OK count=%s',len(items))
        self.redraw.set()

    def prune_news_cache(self):
        if self.modules.prune(): self.redraw.set()
        with self.lock:
            current=ui.merge_news_history(self.state.get('news'))
            changed=current!=self.state.get('news',[])
            if changed or self.news_cache_dirty:
                atomic_json(self.data/'news-cache.json',dict(news=current,news_at=self.state.get('news_at')))
                self.state['news']=current; self.news_cache_dirty=False
        if changed and self.mode in ('dashboard','news_history'): self.redraw.set()

    def news_loop(self):
        while not self.stop.is_set():
            if self.standby.is_set() or not self.finance_needed():
                self.news_wake.wait(); self.news_wake.clear(); continue
            try: self.update_news()
            except Exception as error:
                with self.lock: self.state['news_error']='资讯更新失败：'+type(error).__name__
                LOG.warning('News update unavailable: %s',type(error).__name__)
            finally:
                with self.lock: self.state['news_refreshing']=False
                if not self.standby.is_set(): self.redraw.set()
            self.news_wake.wait(3600)
            self.news_wake.clear()

    def module_loop(self):
        while not self.stop.is_set():
            config=self.store.read()
            kinds=[kind for kind in layout.panel_kinds(config.get('settings') or {}) if kind in ('news','rss','usage')+layout.TREND_KINDS]
            if self.standby.is_set() or not kinds:
                self.module_wake.wait(); self.module_wake.clear(); continue
            for kind in kinds:
                if kind=='usage' and not self.modules.credentials().get('deepseek_key'): continue
                try: self.modules.refresh('deepseek' if kind=='usage' else kind,self)
                except Exception: LOG.warning('Module refresh failed kind=%s',kind,exc_info=True)
            if not self.standby.is_set(): self.redraw.set()
            self.module_wake.wait(config['settings'].get('module_interval',30)*60)
            self.module_wake.clear()

    def panel_view(self,config=None,kind=None):
        config=config or self.store.read()
        panel=self.modules.view(config,kind)
        if panel['kind']=='finance':
            checked=ui.parsed_time(self.state.get('news_at'))
            panel.update(checked_at=checked.timestamp() if checked else None,error=self.state.get('news_error',''))
        if panel['kind']=='photo' and panel.get('photo'):
            try: panel['photo_path']=str(self.modules.photo_path(panel['photo']))
            except ValueError: pass
        return panel

    def panel_views(self,config):
        """首页每个面板类槽位各自的数据快照，key 为 kind。"""
        out={}
        for kind in layout.panel_kinds(config.get('settings') or {}):
            try: out[kind]=self.panel_view(config,kind)
            except Exception:
                LOG.exception('Panel view failed kind=%s',kind)
                out[kind]={'kind':kind,'title':'','items':[]}
        return out

    def open_weibo_detail(self,item,force=False):
        item=copy.deepcopy(item)
        cached=self.modules.weibo_detail(item)
        loading=force or not cached or time.time()-cached['checked_at']>=modules.DETAIL_FRESH
        item['content']=modules.detail_body(item,cached,loading=loading)
        item['detail_loading']=loading
        self.news_item=item
        self.news_pages=paginate(item['content'],size=24,per_page=16)
        self.news_page=0; self.mode='news'; self.redraw.set()
        with self.detail_lock:
            self.detail_generation+=1
            self.detail_pending=(self.detail_generation,item) if loading else None
            if loading and not self.detail_worker:
                self.detail_worker=threading.Thread(target=self.detail_loop,daemon=True,name='weibo-detail')
                self.detail_worker.start()

    def detail_loop(self):
        while True:
            with self.detail_lock:
                task=self.detail_pending; self.detail_pending=None
                if not task or self.stop.is_set(): self.detail_worker=None; return
            generation,item=task
            if self.standby.is_set() or self.updating: continue
            detail=None; error=''
            try: detail=self.modules.load_weibo_detail(item)
            except Exception as failure:
                try: detail=self.modules.weibo_detail(item)
                except (OSError,ValueError): pass
                error=str(failure) if isinstance(failure,ValueError) and not isinstance(failure,json.JSONDecodeError) else '新闻来源暂不可用，请稍后重试。'
                LOG.warning('Weibo related-news detail unavailable: %s',type(failure).__name__)
            item.update(content=modules.detail_body(item,detail,error=error),detail_loading=False)
            if not self.stop.is_set(): self.requests.put(('weibo_detail_result',generation,item))

    def protected_mode(self):
        return self.updating or self.mode=='form' or self.pomodoro.view()['state']=='running'

    def maintain_power(self):
        if not self.power or self.stop.is_set(): return
        # 刚刚有用户操作就立刻顺延一次 powerd 的屏保计时，尤其是唤醒之后：
        # 计时器还停在睡前的到期时刻，不推它一下，几秒后屏幕又被收回待机。
        # 5 秒内的连续点击只算一次，不必每一下都去 lipc。
        force=self.power_activity and time.monotonic()-self.power_pinged>=5
        self.power_activity=False
        if force: self.power_pinged=time.monotonic()
        self.power.maintain(self.protected_mode(),force=force)

    def record_power(self,reason):
        if not self.device or not self.power: return
        try:
            sample=self.power.sample(reason)
            sample.update(at=now().isoformat(),build=BUILD,mode=self.mode,
                          idle_minutes=self.preferences().get('idle_minutes'),
                          radio=self.wifi.radio_state() if self.wifi else None)
            path=self.data/'power-history.jsonl'
            if path.exists() and path.stat().st_size>=128*1024:
                os.replace(path,path.with_name(path.name+'.1'))
            with path.open('a',encoding='utf-8') as output:
                output.write(json.dumps(sample,ensure_ascii=False)+'\n')
            LOG.info('POWER_SAMPLE reason=%s mode=%s state=%s battery=%s charging=%s',
                     reason,self.mode,sample.get('system_state'),sample.get('battery'),sample.get('charging'))
        except (OSError,ValueError,DeviceControlError):
            LOG.warning('POWER_SAMPLE_UNAVAILABLE reason=%s',reason)

    def capture_system_power_log(self):
        # A bounded, read-only copy at launch and exit. This never wakes the
        # device to collect logs, and exports neither agenda nor credentials.
        path=Path('/var/log/messages')
        try:
            with path.open('rb') as source:
                source.seek(0,os.SEEK_END); size=source.tell()
                source.seek(max(0,size-256*1024))
                lines=source.read(256*1024).decode('utf-8',errors='replace').splitlines()
            lines=[line for line in lines if re.search(r'\b(powerd|suspend|resume|wakeup)\b',line,re.I)]
            (self.data/'power-system.log').write_text('\n'.join(lines[-200:])+'\n',encoding='utf-8')
        except OSError: pass

    def settings_changed(self,old,new):
        self.config=new; self.note_activity()
        before=old.get('settings',{}); after=new['settings']
        slot_changed=any(before.get('slot_'+key)!=after.get('slot_'+key) for key in layout.SLOT_KEYS)
        if old.get('city')!=new.get('city') or before.get('weather_interval')!=after['weather_interval']: self.weather_wake.set()
        news_keys=tuple(key for key,_ in layout.NEWS_SOURCES)
        if slot_changed or any(before.get(k)!=after.get(k) for k in ('panel_module',)+news_keys): self.news_wake.set()
        if slot_changed or any(before.get(k)!=after.get(k) for k in ('panel_module','module_interval')+news_keys): self.module_wake.set()
        if slot_changed: self.home_wake.set()
        if any(before.get(k)!=after.get(k) for k in QUOTE_SOURCE_KEYS): self.poetry_wake.set()
        if self.mode in ('module','news_history','news','module_picker'): self.requests.put('dashboard')
        self.redraw.set()
        if self.standby.is_set(): self.requests.put('standby_refresh')

    def snapshot(self):
        config=self.store.read()
        self.config=config
        with self.lock: state=copy.deepcopy(self.state)
        state['news']=ui.enabled_news(config,ui.merge_news_history(state.get('news')))
        state['pomodoro']=self.pomodoro.view()
        state['panels']=self.panel_views(config)
        state['panel']=state['panels'].get(modules.selected(config)) or self.panel_view(config)
        return config,state

    def connection(self):
        address,mask=local_network()
        if self.device: self.device.allow_lan(address,mask)
        if address!=self.address:
            self.address=address
            atomic_json(self.data/'connection.json',dict(address=address,port=PORT,url=self.url(address)))
        return address

    def url(self,address='127.0.0.1'):
        return 'http://'+address+':'+str(PORT)+'/'+self.token+'/'

    def pair_image(self):
        import qrcode
        frame,draw=ui.new_canvas()
        draw.text((30,30),'手机管理面板',font=font(30,True),fill=0,anchor='lt')
        try: address=self.connection()
        except Exception: address=None
        if address:
            qr=qrcode.QRCode(box_size=max(1,round(7*ui.SCALE)),border=3,error_correction=qrcode.constants.ERROR_CORRECT_M)
            qr.add_data(self.url(address)+'manage'); qr.make(fit=True)
            picture=qr.make_image(fill_color='black',back_color='white').convert('L')
            frame.paste(picture,(round((ui.SCREEN[0]-picture.width)/2),round(ui.PAD_Y+135*ui.SCALE)))
            status,_,_,_=self.wifi_view()
            network=status.get('ssid') or '正在读取网络名称'
            draw.text((30,555),ui.fit_text(draw,'Wi-Fi：'+network,20,540),font=font(20,True),fill=0,anchor='lt')
            draw.text((30,586),'手机连同一 Wi-Fi，扫码打开。',font=font(18),fill=0,anchor='lt')
            draw.text((30,612),'设备地址：'+address+':'+str(PORT),font=font(18),fill=0,anchor='lt')
        else:
            draw.text((30,200),'请先让 Kindle 连接 Wi-Fi。',font=font(25),fill=0,anchor='lt')
        draw.text((30,653),'正在更新，请稍候…' if self.updating else '此页开启时，电脑可无线更新看板。',font=font(20),fill=0,anchor='lt')
        draw.text((30,689),'完成后自动返回看板。' if self.updating else '离开此页即关闭更新入口。',font=font(16),fill=70,anchor='lt')
        ui.icon_button(draw,(30,728,570,777),'back')
        return frame

    def wifi_view(self):
        with self.lock:
            return (copy.deepcopy(self.wifi_status),copy.deepcopy(self.wifi_networks),
                    self.wifi_busy,self.wifi_message)

    def start_wifi_operation(self,operation,*args):
        if not self.wifi:
            with self.lock: self.wifi_message='电脑预览不控制本机 Wi-Fi。'
            self.redraw.set(); return
        with self.lock:
            if self.wifi_busy: return
            self.wifi_busy=True
            self.wifi_message={'scan':'正在扫描附近网络…','toggle':'正在切换 Wi-Fi…','connect':'正在连接，请稍候…','status':'正在读取 Wi-Fi 状态…'}.get(operation,'请稍候…')
        self.redraw.set()
        def work():
            status=None; networks=None; message=''
            try:
                with self.wifi_lock:
                    if operation=='scan':
                        status=self.wifi.status()
                        if status.get('enabled') is False: raise DeviceControlError('Wi-Fi 已关闭，请先开启。')
                        networks=self.wifi.scan()
                        status=self.wifi.status()
                        message='扫描完成，找到 '+str(len(networks))+' 个网络。'
                    elif operation=='toggle':
                        enabled=self.wifi.is_enabled()
                        if enabled is None: raise DeviceControlError('无法确认 Wi-Fi 开关状态。')
                        status=self.wifi.set_enabled(not enabled)
                        networks=[] if enabled else self.wifi_networks
                        message='Wi-Fi 已关闭。' if enabled else 'Wi-Fi 已开启，可扫描网络。'
                    elif operation=='connect':
                        status=self.wifi.connect(*args)
                        message='已连接 '+(status.get('ssid') or args[0])+'。'
                    else:
                        status=self.wifi.status(); message='Wi-Fi 状态已更新。'
            except DeviceControlError as error:
                message=str(error)
            except Exception as error:
                LOG.warning('Wi-Fi operation failed: %s',type(error).__name__)
                message='Wi-Fi 操作未完成（'+type(error).__name__+'），请重试。'
            with self.lock:
                if status is not None: self.wifi_status=status
                if networks is not None: self.wifi_networks=copy.deepcopy(networks)
                self.wifi_busy=False; self.wifi_message=message
            self.requests.put('wifi_changed')
        threading.Thread(target=work,daemon=True).start()

    def recover_wifi(self):
        """兜底：按设备上那份凭据重新建一次网络。

        射频关掉再打开会重启 wpa_supplicant；当初用 wpa_cli 加进去、
        没有 save_config 的网络只活在内存里，一重启就没了，这时 reconnect
        无网可连，表现就是「Wi-Fi 开着但永远连不上」。autowifi.sh 是这台
        机器上早已验证过的那条路（读 /mnt/us/wifi.conf 重建 network）。
        """
        script=self.root/'autowifi.sh'
        if not script.is_file(): return False
        LOG.info('WIFI_RECOVER script=%s',script)
        try:
            result=subprocess.run(['sh',str(script)],timeout=40,capture_output=True)
        except (OSError,subprocess.SubprocessError) as error:
            LOG.warning('WIFI_RECOVER_FAILED detail=%s',type(error).__name__); return False
        LOG.info('WIFI_RECOVER_DONE code=%s out=%s',result.returncode,
                 (result.stdout or b'').decode('utf-8','replace').strip()[-120:])
        return result.returncode==0

    def restore_standby_wifi(self,background=True):
        with self.lock:
            if not self.standby_restore_wifi: return
        if not self.wifi: return
        def work():
            try:
                with self.wifi_lock:
                    # A queued wake may be followed immediately by sleep.
                    # Keep the restore request for the next genuine wake;
                    # never switch the radio on after a new sleep has begun.
                    if self.standby.is_set() and not self.stop.is_set(): return
                    with self.lock:
                        if not self.standby_restore_wifi: return
                    # 非严格模式：刚出休眠时 wifid 重启比平时慢，读不到「已开」是常态。
                    # 严格模式会在这里回滚成关，用户看到的就是「唤醒后 Wi-Fi 再也不回来」。
                    status=self.wifi.set_enabled(True,strict=False)
                    if status.get('enabled') is False and not self.stop.is_set():
                        LOG.info('WIFI_RESUME_RETRY')
                        time.sleep(2)
                        status=self.wifi.set_enabled(True,strict=False)
                    with self.lock:
                        self.standby_restore_wifi=False
                        self.wifi_status=status
                        self.wifi_message='Wi-Fi 已恢复。'
                    # 射频开了不等于连上了：主动 reconnect / 续租 DHCP。
                    # 关机流程里不做，省得拖住退出。
                    if not (status.get('connected') and status.get('address')) and not self.stop.is_set():
                        status=self.wifi.ensure_connected(abort=lambda:self.standby.is_set() and not self.stop.is_set(),
                                                          recover=self.recover_wifi)
                        with self.lock:
                            self.wifi_status=status
                            if status.get('connected'):
                                self.wifi_message='Wi-Fi 已连接'+((' '+status['ssid']) if status.get('ssid') else '')+'。'
                            else:
                                self.wifi_message='Wi-Fi 已开启，尚未连上路由器。'
                            LOG.info('WIFI_RESUME connected=%s ssid=%s address=%s state=%s message=%s',
                                     status.get('connected'),status.get('ssid'),status.get('address'),
                                     status.get('state'),status.get('message'))
            except Exception as error:
                LOG.warning('Wi-Fi resume failed: %s',type(error).__name__)
                with self.lock: self.wifi_message='Wi-Fi 尚未恢复，请在设置中手动开启。'
            if self.standby.is_set(): return
            self.weather_wake.set(); self.news_wake.set(); self.network_wake.set()
            self.requests.put('wifi_changed')
        if background: threading.Thread(target=work,daemon=True).start()
        else: work()

    def enter_standby(self,system=False):
        if self.mode=='screensaver' or self.updating: return
        if self.pomodoro.view()['state']=='running':
            self.mode='pomodoro'; self.redraw.set(); return
        if self.mode=='form' and self.form:
            self.form.message='请先保存或取消，再进入待机。'
            self.redraw.set(); return
        self.note_activity()
        if self.device: self.update_battery()
        self.mode='screensaver'; self.standby_moment=now(); self.standby.set()
        self.system_sleeping=system
        self.system_suspend_pending=not system and bool(self.power and self.power.backend=='powerd')
        self.weather_wake.set(); self.news_wake.set(); self.network_wake.set()
        self.module_wake.set()
        self.home_wake.set()
        self.poetry_wake.set()
        if self.device: self.device.force_full=True
        if self.device: self.device.prepare_standby_refresh()
        if self.wifi and self.preferences().get('standby_wifi',True) and not self.wifi_busy:
            try:
                with self.wifi_lock:
                    if self.wifi.is_enabled():
                        status=self.wifi.set_enabled(False)
                        self.standby_restore_wifi=True
                        with self.lock: self.wifi_status=status
            except Exception as error:
                LOG.warning('Could not disable Wi-Fi for standby: %s',type(error).__name__)
        self.record_power('standby_system' if system else 'standby_request')
        self.redraw.set()

    def leave_standby(self,system=False):
        if self.mode!='screensaver': return
        # 叫醒的那一次触摸还没抬指，紧接着抬指会落到刚出现的看板上。
        # 这里先记一个抑制窗口，tap_action 在窗口内直接丢弃点击。
        self.touch_guard_until=time.monotonic()+TouchTap.WAKE_GUARD
        if self.night_standby:
            # 夜间被用户叫醒：先给 10 分钟，别立刻又睡回去。
            self.night_standby=False
            self.rtc_alarm(None)
            self.night_snooze_until=time.monotonic()+600
            self.night_defer_until=0
            LOG.info('NIGHT_SNOOZE')
        if self.system_sleeping and not system and self.power and not self.power.wake():
            LOG.warning('POWER_WAKE_REQUEST_FAILED; restoring dashboard after user input')
        self.system_sleeping=False; self.system_suspend_pending=False
        self.mode='dashboard'; self.standby_moment=None; self.standby.clear()
        self.note_activity()
        if self.device:
            self.device.force_full=True
            self.device.cancel_standby_refresh()
        self.redraw.set()
        self.record_power('wake_system' if system else 'wake_touch')
        self.restore_standby_wifi()
        self.weather_wake.set(); self.news_wake.set(); self.network_wake.set()
        self.module_wake.set()
        self.home_wake.set()
        self.poetry_wake.set()
        if self.device: self.update_battery()

    def toggle_standby(self):
        if self.mode=='screensaver': self.leave_standby()
        else: self.enter_standby()

    def maybe_standby(self):
        if self.mode in ('screensaver','form') or self.updating: return
        if self.pomodoro.view()['state']=='running': return
        minutes=self.preferences().get('idle_minutes',15)
        if minutes and time.monotonic()-self.last_activity>=minutes*60:
            self.enter_standby()

    def night_window(self):
        """返回 (熄屏时刻, 唤醒时刻)；未开启或配置无效时返回 None。"""
        settings=self.preferences()
        if not settings.get('night_enabled'): return None
        try:
            start=datetime.strptime(settings.get('night_start') or '23:00','%H:%M').time()
            end=datetime.strptime(settings.get('night_end') or '07:00','%H:%M').time()
        except ValueError: return None
        return None if start==end else (start,end)

    def in_night(self,moment=None):
        window=self.night_window()
        if not window: return False
        clock=(moment or now()).time().replace(second=0,microsecond=0)
        start,end=window
        return start<=clock<end if start<end else (clock>=start or clock<end)

    def rtc_alarm(self,when=None):
        """给系统挂一个 RTC 闹钟；写不进去就静默放弃（不是所有固件都开这个节点）。"""
        path='/sys/class/rtc/rtc0/wakealarm'
        if not os.path.exists(path): return False
        try:
            with open(path,'w') as handle: handle.write('0')
            if when is not None:
                with open(path,'w') as handle: handle.write(str(int(when.timestamp())))
            return True
        except OSError: return False

    def maybe_night(self):
        """夜间自动熄屏、到点自动回看板。suspend 由现有电源通路负责，这里只定时点。"""
        window=self.night_window()
        if not window:
            self.night_snooze_until=0; self.night_defer_until=0
            if self.night_standby:
                self.night_standby=False; self.rtc_alarm(None)
            return
        night=self.in_night()
        if not night: self.night_snooze_until=0; self.night_defer_until=0
        if self.standby.is_set():
            if self.night_standby and not night:
                self.night_standby=False
                self.rtc_alarm(None)
                LOG.info('NIGHT_WAKE')
                # 系统可能是被 RTC 闹钟从 suspend 里拉起来的，屏幕还黑着，先唤醒。
                if self.power:
                    try: self.power.wake()
                    except Exception: LOG.warning('Night wake request failed')
                self.leave_standby()
            return
        if not night: return
        if self.updating or self.mode not in ('dashboard','pomodoro'): return
        # 被叫醒过就等真的闲下来再熄；到点时刚碰过屏幕只顺延一分钟，不改就寝时间。
        snoozed=self.night_snooze_until>0
        if time.monotonic()<max(self.night_snooze_until,self.night_defer_until): return
        if self.pomodoro.view()['state']=='running': return
        minutes=self.preferences().get('idle_minutes',15) or 15
        grace=minutes*60 if snoozed else 60
        idle=time.monotonic()-self.last_activity
        if idle<grace:
            self.night_defer_until=time.monotonic()+min(grace-idle,60.0)
            return
        moment=now()
        alarm=moment.replace(hour=window[1].hour,minute=window[1].minute,second=0,microsecond=0)
        if alarm<=moment: alarm+=timedelta(days=1)
        self.rtc_alarm(alarm)
        self.night_standby=True
        LOG.info('NIGHT_SLEEP alarm=%s rtc=%s',alarm.strftime('%m-%d %H:%M'),os.path.exists('/sys/class/rtc/rtc0/wakealarm'))
        self.enter_standby()

    def slot_action(self,x,y):
        """首页四块内容都可以换位置，命中区域一律由 layout 现算。"""
        settings=self.preferences()
        for slot_key,module,box,wide in layout.slots(settings):
            x0,y0,x1,y1=box
            if not (x0<=x<x1 and y0-4<=y<y1+4): continue
            if module=='weather': return 'weather'
            if module=='home': return 'home'
            head=layout.header(box)
            if module=='todo':
                if y<head[3]: return 'todos'
                for index,row in enumerate(layout.rows(box,'todo',wide)):
                    if row[0]<=x<row[2] and row[1]<=y<row[3]:
                        if index<len(self.shown_todos):
                            item=self.shown_todos[index]
                            if x<row[0]+44: return ('todo_state',item['id'],'1',self.shown_revision)
                            return 'todos'
                        return 'todos'
                return 'todos'
            if module=='agenda':
                if y<head[3]: return 'agenda'
                for index,row in enumerate(layout.rows(box,'agenda',wide)):
                    if row[0]<=x<row[2] and row[1]<=y<row[3]:
                        if index<len(self.shown_events): return ('event',index)
                        return None
                return 'agenda'
            if module=='countdown':
                return 'countdowns'
            if module=='news':
                kind=layout.panel_kind(settings,module)
                if slot_key=='middle': return self.panel_action(x,y,box,kind)
                # 图片/额度没有紧凑列表，非中间槽位只显示标题，点开全屏查看。
                if kind in ('photo','usage'): return ('panel_detail',kind)
                if y<head[3]: return ('panel_detail',kind) if kind else 'panel_detail'
                for index,row in enumerate(layout.rows(box,'news',wide)):
                    if row[0]<=x<row[2] and row[1]<=y<row[3]:
                        if index<len(self.shown_news): return ('news',index)
                        return None
                return ('panel_detail',kind) if kind else 'panel_detail'
            kind=layout.panel_kind(settings,module)
            if kind:
                # 面板类模块放在非中间槽位时只显示紧凑列表，点任意位置看该模块全屏。
                if slot_key=='middle': return self.panel_action(x,y,box,kind)
                return ('panel_detail',kind)
        return None

    def panel_action(self,x,y,box=None,kind=None):
        """中间槽位的完整模块视图（金融资讯、微博双列、额度、图片）。"""
        kind=kind or modules.selected(self.config)
        # 非金融类面板由 modules.paint_panel 按固定的中间区域绘制（不跟随 box），
        # 所以命中判定必须用同一个矩形，否则「只有一个中间槽位」时点不中条目。
        box=layout.BOXES['middle'] if kind!='finance' else (box or layout.BOXES['middle'])
        x0,y0,x1,y1=box
        if x0<=x<x0+415 and y0+4<=y<y0+44: return ('panel_detail',kind)
        if x0+415<=x<x0+485 and y0+4<=y<y0+44: return 'module_picker'
        if x0+485<=x<x0+550 and y0+4<=y<y0+44: return ('panel_refresh',kind)
        # 截图时记下的列表属于哪个 kind；不一致时不按下标猜，直接给全屏列表。
        if getattr(self,'shown_panel_kind','')!=kind: return ('panel_detail',kind)
        if kind=='finance':
            # 金融资讯按 layout.rows() 的 25 像素步进排版（与 paint_middle_panel 共用）。
            for index,row in enumerate(layout.rows(box,'news',True)):
                if row[0]<=x<row[2] and row[1]<=y<row[3]:
                    return ('news',index) if index<len(self.shown_news) else None
            return None
        if kind in ('news','rss')+layout.TREND_KINDS:
            # 非金融面板由 modules.paint_panel 固定画在 386 起、步进 27 的 5 行里，
            # 热榜是左右两列（左列 0..4，右列 5..9），命中必须按这份几何来。
            if not (386<=y<386+27*5): return None
            if kind in layout.TREND_KINDS and x0+260<=x<x0+282: return None
            index=(y-386)//27
            if kind in layout.TREND_KINDS and x>=x0+282: index+=5
            return ('news',index) if index<len(self.shown_news) else None
        return ('panel_detail',kind)

    def tap_action(self,x,y):
        if self.updating: return None
        mode=self.mode
        # 待机时点屏幕只表达“醒过来”，不能表达“翻转电源状态”：唤醒后 mode 已变，
        # 再按当前模式翻转就会立刻睡回去并关掉 Wi-Fi。这里也先于 drawing 判断，
        # 待机屏正在整屏刷新时点一下同样能唤醒。
        if mode=='screensaver': return 'wake'
        if self.drawing: return None
        # 唤醒的那次触摸可能在抬指前就已切换成看板，这一小段窗口内不吃任何点击。
        if time.monotonic()<self.touch_guard_until: return None
        if mode=='form':
            action=native_input.tap(self.form,x,y)
            return ('form',action) if action else None
        if mode=='dashboard':
            if 30<=x<368 and 25<=y<130: return 'calendar_today'
            if 368<=x<570 and 55<=y<130: return 'pomodoro'
            # 三个无边框图标的热区紧贴成一条，直接判定即可（36x44 一块）。
            if ui.inside(x,y,ui.MAIN_PHONE): return 'pair'
            if ui.inside(x,y,ui.MAIN_SETTINGS): return 'settings'
            if ui.inside(x,y,ui.MAIN_EXIT): return 'quit'
            action=self.slot_action(x,y)
            if action: return action
        elif mode=='module_picker':
            bottom=ui.PICKER_TOP+len(modules.CATALOG)*ui.PICKER_STEP
            if 30<=x<570 and ui.PICKER_TOP<=y<bottom:
                index=(y-ui.PICKER_TOP)//ui.PICKER_STEP
                if index<len(modules.CATALOG): return ('select_module',modules.CATALOG[index][0])
            if 30<=x<202 and 728<=y<777: return self.module_return
            if 214<=x<386 and 728<=y<777: return 'pair'
        elif mode=='photo_picker':
            for i,box in enumerate(ui.PHOTO_BOXES):
                if ui.inside(x,y,box) and i<len(self.shown_photos): return ('photo_select',self.shown_photos[i]['id'])
            if 670<=y<710:
                if 30<=x<182: return 'photo_prev'
                if 418<=x<570: return 'photo_next'
            if 728<=y<777:
                if 30<=x<202: return 'settings'
                if 214<=x<386: return 'pair'
        elif mode=='countdowns':
            if 728<=y<777:
                if 30<=x<202: return 'dashboard'
                if 214<=x<386: return 'pair'
        elif mode=='module':
            if 670<=y<710:
                if 30<=x<182: return 'module_prev'
                if 418<=x<570: return 'module_next'
            if 728<=y<777:
                if 30<=x<202: return 'dashboard'
                if 214<=x<386: return 'pair'
                if 398<=x<570: return 'panel_refresh'
        elif mode=='news_history':
            if 30<=x<570 and 125<=y<635:
                index=(y-125)//85
                if index<len(self.shown_news): return ('news',index)
            if 670<=y<710:
                if 30<=x<182 and self.news_list_page>0: return 'history_prev'
                if 418<=x<570 and self.news_list_page+1<self.news_list_total: return 'history_next'
            if 30<=x<202 and 728<=y<777: return 'dashboard'
        elif mode=='pomodoro':
            if self.pomodoro.state=='idle':
                if ui.inside(x,y,ui.POMO_MINUS): return 'pomodoro_less'
                if ui.inside(x,y,ui.POMO_PLUS): return 'pomodoro_more'
            if 728<=y<777:
                if 30<=x<202: return 'dashboard'
                if 214<=x<386 and self.pomodoro.state!='done': return 'pomodoro_toggle'
                if 398<=x<570 and self.pomodoro.state!='idle': return 'pomodoro_reset'
        elif mode in ('todos','agenda'):
            if 30<=x<570 and 125<=y<635:
                index=(y-125)//85
                if mode=='todos' and index<len(self.shown_todos):
                    item=self.shown_todos[index]
                    if x<80: return ('todo_state',item['id'],'0' if item.get('done') else '1',self.shown_revision)
                    return ('todo_edit',item['id'])
                if mode=='agenda' and index<len(self.shown_events): return ('event',index)
            if 670<=y<710:
                if 30<=x<182 and self.list_page>0: return 'page_prev'
                if 418<=x<570 and self.list_page+1<self.list_total: return 'page_next'
            if 728<=y<777:
                if 30<=x<202: return 'calendar' if mode=='agenda' and self.agenda_day else 'dashboard'
                if 214<=x<386: return 'todo_editor' if mode=='todos' else 'editor'
                if 398<=x<570 and mode=='agenda': return 'calendar'
        elif mode=='calendar':
            if 30<=x<569 and 165<=y<621:
                day=ui.month_days(self.calendar_year,self.calendar_month)[(y-165)//76][(x-30)//77]
                if day: return ('day',f'{self.calendar_year:04d}-{self.calendar_month:02d}-{day:02d}')
            if 660<=y<707:
                if 30<=x<202: return 'month_prev'
                if 214<=x<386: return 'month_now'
                if 398<=x<570: return 'month_next'
            if 728<=y<777:
                if 30<=x<202: return 'dashboard'
                if 214<=x<386: return 'editor'
                if 398<=x<570: return 'agenda'
        elif mode=='weather' and 728<=y<777:
            if 30<=x<202: return 'dashboard'
            if 214<=x<386: return 'refresh_weather'
        elif mode=='home' and 728<=y<777:
            if 30<=x<202: return 'dashboard'
            if 214<=x<386: return 'refresh_home'
        elif mode=='settings':
            for box,action in ui.settings_hitboxes(self.settings_page):
                if ui.inside(x,y,box): return action
            if 30<=x<202 and 728<=y<777: return 'dashboard'
        elif mode=='wifi':
            if 30<=x<202 and 728<=y<777: return 'settings'
            if self.wifi_busy: return None
            if ui.inside(x,y,ui.WIFI_SCAN): return 'wifi_scan'
            if ui.inside(x,y,ui.WIFI_TOGGLE): return 'wifi_toggle'
            if ui.inside(x,y,ui.WIFI_MANUAL): return 'wifi_manual'
            for i,box in enumerate(ui.WIFI_LIST_BOXES):
                if ui.inside(x,y,box) and i<len(self.wifi_networks): return ('wifi_select',i)
        elif mode=='pair' and 728<=y<777 and 30<=x<570: return 'dashboard'
        elif mode=='news':
            if 516<=x<580 and 8<=y<62 and self.news_item and self.news_item.get('source') in layout.TREND_LABELS.values(): return 'weibo_detail_refresh'
            if 728<=y<777:
                if 30<=x<202: return 'news_back'
                if 214<=x<386: return 'news_prev'
                if 398<=x<570: return 'news_next'
        elif mode=='event' and 728<=y<777:
            if 30<=x<202: return 'event_back'
            if 214<=x<386: return 'event_edit'
            if 398<=x<570: return 'event_delete'
        return None

    def icon(self,size):
        """主屏图标：纯几何绘制，不依赖设备字体，生成一次就常驻内存。"""
        cache=self.__dict__.setdefault('_icons',{})
        if size not in cache:
            image=Image.new('RGB',(size,size),'#255b47')
            draw=ImageDraw.Draw(image); white='#ffffff'
            margin=round(size*0.235); top=round(size*0.22); bottom=round(size*0.78)
            draw.rounded_rectangle((margin,top,size-margin,bottom),radius=max(2,round(size*0.055)),
                                   outline=white,width=max(2,round(size*0.035)))
            for index in range(3):
                y=round(size*(0.335+index*0.13))
                left=margin+round(size*0.075)
                wide=(size-2*margin-round(size*0.15))*(0.94 if index<2 else 0.58)
                draw.rounded_rectangle((left,y,left+round(wide),y+max(2,round(size*0.034))),
                                       radius=max(1,round(size*0.017)),fill=white)
            buffer=io.BytesIO(); image.save(buffer,'PNG')
            cache[size]=buffer.getvalue()
        return cache[size]

    def manifest(self):
        prefix='/'+self.token
        return json.dumps(dict(
            name='Kindle Desk',short_name='Kindle Desk',
            description='Kindle 桌面看板的手机管理页',
            start_url=prefix+'/manage',scope=prefix+'/',
            display='standalone',background_color='#f4f5ef',theme_color='#255b47',
            icons=[dict(src=prefix+'/icon-180.png',sizes='180x180',type='image/png'),
                   dict(src=prefix+'/icon-512.png',sizes='512x512',type='image/png',purpose='any maskable')],
        ),ensure_ascii=False).encode('utf-8')

    def frame(self,capture=False):
        if self.mode=='form' and self.form: return native_input.render(self.form)
        if self.mode=='pair': return self.pair_image()
        if self.mode=='pomodoro': return ui.render_pomodoro(self.pomodoro.view())
        config,state=self.snapshot()
        current=now()
        time_format=self.preferences().get('time_format','24')
        if self.mode=='screensaver':
            if config['settings'].get('sleep_display')=='photo':
                try: photo=self.modules.photo_path(config['settings'].get('standby_photo',''))
                except ValueError: photo=None
                if photo: return ui.render_sleep_photo(photo,self.system_sleeping or self.system_suspend_pending)
            state['system_sleep']=self.system_sleeping or self.system_suspend_pending
            return ui.render_screensaver(config,state,self.standby_moment if self.system_sleeping else current,power_available=self.power_available)
        if self.mode=='module_picker': return ui.render_module_picker(config)
        if self.mode=='photo_picker':
            photos=self.modules.photos()
            total=max(1,(len(photos)+3)//4); page=min(self.photo_page,total-1)
            selected=photos[page*4:page*4+4]
            paths={}
            for row in selected:
                try: paths[row['id']]=self.modules.photo_path(row['id'])
                except ValueError: pass
            if capture:
                self.photo_page=page; self.photo_pages=total; self.shown_photos=copy.deepcopy(selected)
            return ui.render_photo_picker(selected,paths,config,self.photo_target,page,total,self.photo_message)
        if self.mode=='module':
            image,total=modules.detail_image(self.panel_view(config,self.panel_kind or None),self.module_page)
            if capture: self.module_pages=total
            return image
        if self.mode=='settings':
            status,_,_,_=self.wifi_view()
            return ui.render_settings(config,state,status,power_available=self.power_available,page=self.settings_page,photos=self.modules.photos())
        if self.mode=='wifi':
            status,networks,busy,message=self.wifi_view()
            return ui.render_wifi(status,networks,busy,message)
        if self.mode=='news' and self.news_item:
            return render_news_detail(self.news_item,self.news_page,self.news_pages,time_format=time_format)
        if self.mode=='event' and self.event_item:
            return render_event_detail(self.event_item,self.event_confirm,message=self.event_message,time_format=time_format)
        if self.mode=='news_history':
            panel=self.panel_view(config,self.panel_kind or None)
            feed=panel.get('items',[]) if panel['kind'] in ('news','rss')+layout.TREND_KINDS else state['news']
            selected,page,total=ui.page_slice(feed,self.news_list_page)
            if capture:
                self.news_list_page=page; self.news_list_total=total
                self.shown_news=copy.deepcopy(selected)
            return ui.render_news_history(feed,page,state.get('news_refreshing',False),time_format=time_format,title=panel['title'],history=panel['kind'] not in layout.TREND_KINDS)
        if self.mode=='countdowns': return ui.render_countdowns(config,current)
        if self.mode=='weather': return ui.render_weather(state,current,time_format=time_format)
        if self.mode=='home': return ui.render_home(state,current,time_format=time_format)
        if self.mode=='calendar': return ui.render_calendar(config,self.calendar_year,self.calendar_month,current)
        if self.mode in ('todos','agenda'):
            items=ui.todo_items(config) if self.mode=='todos' else ui.all_events(config,self.agenda_day)
            selected,page,total=ui.page_slice(items,self.list_page)
            if capture:
                self.list_page=page; self.list_total=total
                self.shown_revision=config['revision']
                if self.mode=='todos': self.shown_todos=copy.deepcopy(selected)
                else: self.shown_events=copy.deepcopy(selected)
            if self.mode=='todos': return ui.render_todos(config,page,self.todo_message)
            return ui.render_agenda(config,page,self.agenda_day,time_format=time_format)
        try: result=render(config,state,current=current)
        except (ValueError,TypeError,KeyError,IndexError,OverflowError,AttributeError):
            LOG.exception('Feed layout failed; keeping the local agenda available')
            state.update(weather=None,news=[],news_at=None,news_error='资讯暂不可用')
            result=render(config,state,current=current)
        if capture:
            # 中间槽位可能显示与「当前模块」不同的面板，按下标点击要用它自己的列表。
            settings=config.get('settings') or {}
            middle=next(((box,layout.panel_kind(settings,module)) for key,module,box,wide in layout.slots(settings)
                         if key=='middle' and module in layout.PANEL_VALUES),None)
            mid_box,mid_kind=middle if middle else (None,None)
            panel=(state.get('panels') or {}).get(mid_kind) or state['panel']
            self.shown_panel_kind=panel.get('kind','')
            if panel['kind']=='finance':
                # 金融资讯与 paint_middle_panel 同源：同样先按来源开关过滤，条数也跟着行数走。
                rows=layout.rows(mid_box or layout.BOXES['middle'],'news',True)
                feed=ui.enabled_news(config,news_items(state.get('news')))[:len(rows)]
            elif panel['kind'] in ('news','rss')+layout.TREND_KINDS:
                feed=panel.get('items',[])[:10 if panel['kind'] in layout.TREND_KINDS else 5]
            elif panel['kind'] in ('photo','usage'):
                feed=[]
            else:
                feed=ui.enabled_news(config,news_items(state.get('news')))[:6]
            self.shown_news=copy.deepcopy(feed)
            self.shown_events=copy.deepcopy(future_events(config,current)[:max(1,layout.capacity(config.get('settings') or {},'agenda'))])
            self.shown_todos=copy.deepcopy(ui.todo_items(config,False)[:max(1,layout.capacity(config.get('settings') or {},'todo'))])
            self.shown_revision=config['revision']
        return result

    def handle_action(self,action):
        if isinstance(action,tuple) and action[0]=='weibo_detail_result':
            if (not self.updating and self.mode=='news' and action[1]==self.detail_generation
                    and self.news_item and self.news_item.get('source') in layout.TREND_LABELS.values()
                    and self.modules.detail_key(self.news_item)==self.modules.detail_key(action[2])):
                self.news_item=action[2]
                self.news_pages=paginate(self.news_item['content'],size=24,per_page=16)
                self.news_page=min(self.news_page,len(self.news_pages)-1)
                self.redraw.set()
            return
        if action=='update_restart':
            self.restart_update=True; self.stop.set(); return
        if self.updating: return
        if action=='quit': self.stop.set(); return
        if action=='standby_refresh':
            if self.mode=='screensaver': self.redraw.set()
            return
        if action=='system_sleep':
            # 记录是谁让屏幕睡下去的：powerd 自己的屏保计时器 vs 我们的空闲判定。
            # idle 远小于 idle_minutes 就说明是固件抢先熄屏，不是看板的错。
            if self.mode!='screensaver':
                LOG.info('STANDBY_SYSTEM idle=%.0fs idle_minutes=%s event=%s',
                         time.monotonic()-self.last_activity,
                         self.preferences().get('idle_minutes',15),
                         getattr(self.power,'last_event','') or '-')
            if self.protected_mode():
                if self.power: self.power.wake(); self.power.maintain(True,force=True)
                if self.pomodoro.view()['state']=='running': self.mode='pomodoro'
                if self.device: self.device.force_full=True
                self.redraw.set(); return
            if self.mode=='screensaver': self.system_sleeping=True; self.system_suspend_pending=False
            else: self.enter_standby(system=True)
            self.network_wake.set(); return
        if action=='system_wake':
            self.leave_standby(system=True)
            if self.device: self.device.force_full=True
            self.redraw.set(); return
        if (self.pomodoro.view()['state']=='running' and action not in
                ('pomodoro','pomodoro_toggle','pomodoro_reset','pomodoro_less','pomodoro_more','wifi_changed')):
            self.mode='pomodoro'; self.redraw.set(); return
        if action=='wake':
            # 幂等：powerd 可能已经先把画面叫醒了，这时点屏幕只算一次唤醒。
            self.leave_standby()
            return
        if action=='power_toggle': self.toggle_standby(); return
        if self.mode=='screensaver': return
        if action=='wifi_changed': self.redraw.set(); return
        if action=='standby': self.enter_standby(); return
        self.note_activity()
        if isinstance(action,tuple) and action[0]=='select_module':
            old=self.store.read()
            try: new=self.store.change(old['revision'],'setting',dict(key='panel_module',value=action[1]))
            except (ValueError,Conflict): return
            self.mode=self.module_return; self.settings_changed(old,new); return
        if action=='module_picker':
            self.module_return='settings' if self.mode=='settings' else 'dashboard'
            self.mode='module_picker'; self.redraw.set(); return
        if isinstance(action,tuple) and action[0]=='settings_tab':
            if action[1] in ui.SETTINGS_TABS: self.settings_page=action[1]
            self.redraw.set(); return
        if isinstance(action,tuple) and action[0]=='photos':
            self.photo_target=action[1]; self.photo_page=0; self.photo_message=''
            self.mode='photo_picker'; self.redraw.set(); return
        if action in ('photo_prev','photo_next'):
            self.photo_page=max(0,min(self.photo_pages-1,self.photo_page+(-1 if action=='photo_prev' else 1)))
            self.photo_message=''; self.redraw.set(); return
        if isinstance(action,tuple) and action[0]=='photo_select':
            old=self.store.read()
            try:
                with self.modules.lock:
                    self.modules.photo_path(action[1])
                    changes={'panel_photo':action[1],'panel_module':'photo'} if self.photo_target=='panel' else {'standby_photo':action[1],'sleep_display':'photo'}
                    new=self.store.change(old['revision'],'settings',dict(settings=changes))
                self.mode='settings'; self.settings_changed(old,new)
            except (ValueError,Conflict):
                self.photo_message='图片或设置已更新，请重新选择。'; self.redraw.set()
            return
        if action=='panel_detail' or (isinstance(action,tuple) and action[0]=='panel_detail'):
            kind=action[1] if isinstance(action,tuple) else modules.selected(self.store.read())
            self.panel_kind=kind
            self.news_list_page=0; self.module_page=0
            self.mode='news_history' if kind in ('finance','news','rss')+layout.TREND_KINDS else 'module'
            self.redraw.set(); return
        if action in ('module_prev','module_next'):
            self.module_page=max(0,min(self.module_pages-1,self.module_page+(-1 if action=='module_prev' else 1)))
            self.redraw.set(); return
        if action=='panel_refresh' or (isinstance(action,tuple) and action[0]=='panel_refresh'):
            kind=action[1] if isinstance(action,tuple) else modules.selected(self.store.read())
            if kind=='finance': action='refresh_news'
            elif kind in ('news','rss','usage')+layout.TREND_KINDS: self.module_wake.set(); self.redraw.set(); return
            elif kind=='photo': self.mode='module'; self.redraw.set(); return
            else: self.mode='module'; self.redraw.set(); return
        if self.mode=='form' and action=='dashboard' and self.form:
            self.form.message='正在填写内容，请先保存或取消。'
            self.redraw.set()
            return
        if action=='city_editor':
            config=self.store.read()
            self.form_return='settings'
            self.form=native_input.NativeForm('city',config['revision'],{'title':config.get('city','')})
            self.mode='form'; self.redraw.set(); return
        if action=='wifi':
            self.mode='wifi'; self.start_wifi_operation('scan'); self.redraw.set(); return
        if action in ('wifi_scan','wifi_toggle'):
            self.start_wifi_operation('scan' if action=='wifi_scan' else 'toggle'); return
        if action=='wifi_manual' or (isinstance(action,tuple) and action[0]=='wifi_select'):
            if self.wifi_busy: return
            entry=None
            if isinstance(action,tuple):
                if action[1]>=len(self.wifi_networks): return
                entry={'title':self.wifi_networks[action[1]].get('ssid',''),'note':''}
            self.form_return='wifi'
            self.form=native_input.NativeForm('wifi',0,entry)
            self.mode='form'; self.redraw.set(); return
        if isinstance(action,tuple) and action[0] in ('setting','setting_value','setting_cycle'):
            key=action[1]
            current=self.store.read()
            settings=current.get('settings',{})
            if action[0]=='setting': value=not settings.get(key,False)
            elif action[0]=='setting_value': value=action[2]
            else:
                choices=CHOICE_SETTINGS.get(key,())
                if not choices: return
                try: index=choices.index(settings.get(key))
                except ValueError: index=-1
                value=choices[(index+1)%len(choices)]
            if key=='sleep_display' and value=='photo':
                try: self.modules.photo_path(settings.get('standby_photo',''))
                except ValueError: self.handle_action(('photos','standby')); return
            try: self.change_setting(key,value)
            except (Conflict,ValueError):
                self.config=self.store.read(); self.redraw.set()
            return
        if action=='calendar_today':
            self.calendar_year,self.calendar_month=now().year,now().month
            self.agenda_day=None; self.mode='calendar'; self.redraw.set(); return
        if action in ('pomodoro','pomodoro_toggle','pomodoro_reset','pomodoro_less','pomodoro_more'):
            if action=='pomodoro':
                self.mode='pomodoro'
            elif action=='pomodoro_toggle': self.pomodoro.toggle()
            elif action=='pomodoro_reset': self.pomodoro.reset()
            else: self.pomodoro.adjust(-1 if action=='pomodoro_less' else 1)
            if self.pomodoro.view()['state']=='running': self.mode='pomodoro'
            self.redraw.set(); return
        if action=='news_history':
            self.news_list_page=0; self.mode='news_history'; self.redraw.set(); return
        if action in ('history_prev','history_next') and self.mode=='news_history':
            self.news_list_page=max(0,min(self.news_list_total-1,self.news_list_page+(-1 if action=='history_prev' else 1)))
            self.redraw.set(); return
        if action=='news_back' and self.mode=='news':
            self.mode=self.news_return; self.redraw.set(); return
        if action in ('editor','todo_editor','event_edit') or (isinstance(action,tuple) and action[0]=='todo_edit'):
            kind='todo' if action=='todo_editor' or isinstance(action,tuple) else 'event'
            entry=None
            config=self.store.read()
            revision=config['revision']
            if action=='event_edit':
                if self.event_confirm or self.event_message or not self.event_item: return
                entry=self.event_item
                revision=self.event_revision
            elif isinstance(action,tuple):
                entry=next((item for item in self.shown_todos if item['id']==action[1]),None)
                if entry is None: return
                revision=self.shown_revision
            self.form_return=self.event_return if self.mode=='event' else self.mode
            self.form=native_input.NativeForm(kind,revision,entry,self.agenda_day)
            self.mode='form'
            self.redraw.set()
        elif isinstance(action,tuple) and action[0]=='form' and self.mode=='form':
            self.form_action(action[1])
        elif isinstance(action,tuple) and action[0]=='todo_state':
            try:
                self.store.change(action[3],'todo_state',dict(id=action[1],done=action[2]))
                self.todo_message=''
            except (Conflict,ValueError,OSError):
                LOG.warning('Todo change rejected',exc_info=True)
                self.mode='todos'
                self.todo_message='内容有更新或暂不能保存，请核对后再点。'
            self.redraw.set()
        elif action=='refresh_weather':
            with self.lock: self.state['weather_refreshing']=True
            self.weather_wake.set()
            self.redraw.set()
        elif action=='refresh_home':
            with self.lock: self.state['home']=dict(self.state.get('home') or {},configuring=True)
            self.home_wake.set()
            self.redraw.set()
        elif action=='refresh_news':
            if not self.news_sources_enabled(self.store.read()):
                with self.lock: self.state.update(news_refreshing=False,news_at=None,news_error='')
            else:
                with self.lock: self.state['news_refreshing']=True
                self.news_wake.set()
            self.redraw.set()
        elif isinstance(action,tuple) and action[0]=='news':
            if 0<=action[1]<len(self.shown_news):
                self.news_return=self.mode
                self.news_item=self.shown_news[action[1]]
                if self.news_item.get('source') in layout.TREND_LABELS.values():
                    self.open_weibo_detail(self.news_item); return
                body=self.news_item.get('content') or self.news_item.get('name') or ''
                # 只有摘要的条目（东财、第一财经）在设备上补一句引导，别让人以为这就是全文
                if len(body)<240:
                    body+='\n\n（来自 '+str(self.news_item.get('source') or '资讯')+' 的摘要，完整内容请用手机打开资讯列表点原文。）'
                self.news_pages=paginate(body,size=24,per_page=16)
                self.news_page=0; self.mode='news'; self.redraw.set()
        elif action=='weibo_detail_refresh' and self.mode=='news':
            if self.news_item and not self.news_item.get('detail_loading'):
                self.open_weibo_detail(self.news_item,force=True)
        elif action=='news_prev' and self.mode=='news':
            if self.news_page>0: self.news_page-=1; self.redraw.set()
        elif action=='news_next' and self.mode=='news':
            if self.news_page<len(self.news_pages)-1: self.news_page+=1; self.redraw.set()
        elif isinstance(action,tuple) and action[0]=='event':
            if 0<=action[1]<len(self.shown_events):
                self.event_return=self.mode
                self.event_item=self.shown_events[action[1]]
                self.event_confirm=False; self.event_revision=self.shown_revision; self.event_message=''
                self.mode='event'; self.redraw.set()
        elif action=='event_back' and self.mode=='event':
            if self.event_confirm: self.event_confirm=False
            else: self.mode=self.event_return
            self.redraw.set()
        elif action=='event_delete' and self.mode=='event':
            if self.event_message: return
            if not self.event_confirm: self.event_confirm=True
            else:
                try:
                    self.store.change(self.event_revision,'delete',{'id':self.event_item.get('id','')})
                    self.mode=self.event_return
                except (Conflict,ValueError,OSError):
                    LOG.warning('Event delete failed',exc_info=True)
                    self.event_confirm=False
                    self.event_message='未删除：日程可能已在其他入口更新，请返回后重新打开。'
            self.redraw.set()
        elif isinstance(action,tuple) and action[0]=='day':
            self.agenda_day=action[1]; self.list_page=0; self.mode='agenda'; self.redraw.set()
        elif action in ('page_prev','page_next') and self.mode in ('todos','agenda'):
            self.list_page=max(0,min(self.list_total-1,self.list_page+(-1 if action=='page_prev' else 1)))
            self.redraw.set()
        elif action in ('month_prev','month_next','month_now'):
            self.agenda_day=None
            if action=='month_now': self.calendar_year,self.calendar_month=now().year,now().month
            else:
                index=self.calendar_year*12+self.calendar_month-1+(-1 if action=='month_prev' else 1)
                if 12<=index<120000: self.calendar_year,self.calendar_month=index//12,index%12+1
            self.redraw.set()
        elif action in ('dashboard','pair','weather','home','todos','agenda','countdowns','calendar','settings'):
            self.mode=action
            if action in ('todos','agenda'):
                self.list_page=0; self.todo_message=''
            if action=='agenda': self.agenda_day=None
            self.redraw.set()

    def form_action(self,action):
        form=self.form
        op,value=action
        if op=='cancel':
            if form.dirty and not form.cancel_confirm:
                form.cancel_confirm=True; form.delete_confirm=False
                form.message='内容未保存；再点左下角叉号放弃。'
            else: self.mode=self.form_return; self.form=None
        elif op in ('save','delete'):
            if op=='save' and form.composition:
                form.message='请先点候选字，完成拼音输入后保存。'
            elif op=='delete' and not form.delete_confirm:
                form.delete_confirm=True; form.cancel_confirm=False
                form.message='再点右上角勾号，确认删除这条内容。'
            else:
                if form.kind=='wifi' and op=='save':
                    try:
                        form.validate()
                        ssid=form.values['title']; password=form.values['note']
                        self.mode='wifi'; self.form=None
                        self.start_wifi_operation('connect',ssid,password)
                    except ValueError as error: form.message=str(error)
                    self.redraw.set(); return
                operation='city' if form.kind=='city' else ('todo_' if form.kind=='todo' else '')+op
                values={'city':form.values['title'].strip()} if form.kind=='city' else dict(form.values,id=form.identity)
                try:
                    if op=='save': form.validate()
                    try: self.store.change(form.revision,operation,values)
                    except Conflict:
                        # Another item may have changed while this draft was open.
                        # Retry only when this item's original fields still match.
                        current=self.store.read()
                        entries=current['todos'] if form.kind=='todo' else current['events']
                        existing=next((e for e in entries if e['id']==form.identity),None)
                        unchanged=existing is not None and all(str(existing.get(k,''))==v for k,v in form.original.items())
                        if not form.identity or (op=='save' and unchanged):
                            self.store.change(current['revision'],operation,values)
                        else: raise
                    self.config=self.store.read()
                    if form.kind=='city': self.weather_wake.set()
                    self.mode=self.form_return; self.form=None
                except Conflict:
                    form.message='此条内容已被修改或删除；草稿保留，请核对。'
                    form.conflict=True
                except ValueError as error: form.message=str(error)
                except OSError: form.message='暂未保存，请检查存储；草稿仍保留。'
        else: form.action(action)
        self.redraw.set()

    def storage_available(self):
        try: return (self.data/'agenda.json').exists()
        except OSError as error:
            # USB export may invalidate the mounted filesystem before it
            # disappears. Treat this like missing storage, not an app crash.
            if error.errno in (errno.EIO,errno.ENODEV,getattr(errno,'ESTALE',116)): return False
            raise

    def request_pending_suspend(self):
        if not self.system_suspend_pending or not self.power: return
        self.system_suspend_pending=False
        self.system_sleeping=self.power.sleep()
        if self.system_sleeping:
            if self.device: self.device.prepare_standby_refresh()
        else:
            LOG.warning('POWER_SUSPEND_REQUEST_FAILED; touch standby remains available')
            self.redraw.set()
        self.network_wake.set()

    def display_loop(self):
        previous_minute=None
        previous_timer=None
        next_cache_prune=0
        next_idle_check=0
        next_night_check=0
        self.redraw.set()
        while not self.stop.is_set():
            if self.device and Path('/tmp/kindle-standalone-show').exists():
                Path('/tmp/kindle-standalone-show').unlink()
                if self.mode=='screensaver': self.leave_standby()
                self.requests.put('dashboard')
            action=None
            try:
                action=self.requests.get(timeout=STANDBY_BATTERY_SECONDS if self.standby.is_set() else 0.5)
                self.handle_action(action)
                self.maintain_power()
                if self.stop.is_set(): break
            except queue.Empty: pass
            except Exception:
                # 一条动作出错只丢这一条。循环线程一死，屏幕就停在最后一帧，
                # 触摸还在往队列里塞，只能重开看板才能恢复。
                LOG.exception('Action failed action=%r',action)
            if not self.storage_available():
                # Hand the device back completely. Leaving an 'editor' session
                # alive here makes background power maintenance block sleep in
                # the native library even after USB is unplugged.
                LOG.info('USB_STORAGE_UNAVAILABLE exiting dashboard')
                self.request_stop()
                break
            if not self.standby.is_set():
                if self.pomodoro.tick():
                    self.note_activity()  # Show completion before restarting the idle countdown.
                    self.redraw.set()
                timer=self.pomodoro.view()
                timer_stamp=(timer['state'],math.ceil(timer['remaining']/(15 if self.mode=='pomodoro' else 60)))
                if timer_stamp!=previous_timer:
                    if self.mode in ('dashboard','pomodoro'): self.redraw.set()
                    previous_timer=timer_stamp
                if time.monotonic()>=next_cache_prune:
                    try: self.prune_news_cache()
                    except OSError: LOG.warning('News cache cleanup unavailable')
                    next_cache_prune=time.monotonic()+60
                if time.monotonic()>=next_idle_check:
                    self.maybe_standby()
                    next_idle_check=time.monotonic()+1
            if time.monotonic()>=next_night_check:
                try: self.maybe_night()
                except Exception: LOG.exception('Night schedule failed')
                next_night_check=time.monotonic()+5
            moment=now()
            stamp=self.display_stamp(moment)
            if self.mode in self.RENDER_MODES and (stamp!=previous_minute or self.redraw.is_set()):
                try:
                    self.drawing=True
                    self.redraw.clear()
                    if self.device: self.device.stop_gui()
                    # Menu/automatic standby must let the system wallpaper
                    # switch first, just like physical power-button standby.
                    self.request_pending_suspend()
                    frame=self.frame(capture=True)
                    path=Path('/tmp/kindle-standalone.png') if self.device else self.data/'preview.png'
                    frame.save(str(path),'PNG')
                    if self.device: self.device.display(path)
                    with self.lock:
                        status=dict(display_at=now().isoformat(),weather_at=self.state.get('weather_at'),revision=self.store.read()['revision'],mode=self.mode)
                    if self.device: status['screen_refresh']=self.device.refresh_status()
                    if self.power: status['power']=self.power.diagnostics()
                    atomic_json(self.data/'status.json',status)
                    LOG.info('DISPLAY_OK mode=%s revision=%s',self.mode,status['revision'])
                    previous_minute=stamp
                    updater.confirm(self.root)
                except Exception:
                    LOG.exception('Display failed')
                    self.stop.set()
                finally: self.drawing=False

    def display_stamp(self,moment):
        if self.mode=='screensaver': return 'calendar:'+moment.date().isoformat()
        return moment.strftime('%Y-%m-%d %H:')+str(moment.minute if self.mode=='dashboard' else moment.minute//5)

    def network_loop(self):
        next_wifi_status=0
        while not self.stop.is_set():
            self.maintain_power()
            if self.standby.is_set():
                if self.system_sleeping:
                    self.network_wake.wait(); self.network_wake.clear(); continue
                # Local power status only: never reconnect Wi-Fi or fetch feeds in standby.
                if self.device: self.update_battery()
                self.network_wake.wait(STANDBY_BATTERY_SECONDS); self.network_wake.clear(); continue
            try: self.connection()
            except Exception: pass
            if self.wifi and time.monotonic()>=next_wifi_status:
                self.refresh_wifi_status()
                next_wifi_status=time.monotonic()+30
            if self.device: self.update_battery()
            self.network_wake.wait(15); self.network_wake.clear()

    def refresh_wifi_status(self):
        if not self.wifi or self.standby.is_set() or self.wifi_busy: return
        if not self.wifi_lock.acquire(blocking=False): return
        try:
            status=self.wifi.status()
            with self.lock:
                changed=status!=self.wifi_status
                self.wifi_status=status
            if changed and self.mode in ('pair','settings','wifi'): self.redraw.set()
        except (DeviceControlError,OSError): pass
        finally: self.wifi_lock.release()

    def handler(self):
        app=self
        prefix='/'+self.token
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(15)
            def log_message(self,*args): pass
            def reply(self,code,payload,kind='text/html; charset=utf-8',location=None):
                self.send_response(code)
                self.send_header('Content-Type',kind)
                self.send_header('Content-Length',str(len(payload)))
                self.send_header('Cache-Control','no-store')
                # no-referrer turns ordinary browser form POST Origin into null,
                # which fails our same-origin check. Keep same-device forms
                # working while withholding the private URL from external links.
                self.send_header('Referrer-Policy','same-origin')
                self.send_header('X-Content-Type-Options','nosniff')
                self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; img-src 'self' blob: data:; script-src 'self'; connect-src 'self'; form-action 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'")
                if location: self.send_header('Location',location)
                self.end_headers()
                self.wfile.write(payload)
            def valid_path(self):
                path=urllib.parse.urlsplit(self.path).path
                return path.startswith(prefix+'/')
            def reject_post(self,code,payload,kind='text/plain'):
                # Drain small, already-sent requests before closing. Otherwise
                # Windows/phone clients may see a reset instead of the error.
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if 0<size<=modules.MAX_UPLOAD:
                        self.connection.settimeout(2); self.rfile.read(size)
                except (ValueError,OSError): pass
                return self.reply(code,payload,kind)
            def do_GET(self):
                parsed=urllib.parse.urlsplit(self.path)
                if parsed.path=='/health': return self.reply(200,b'Kindle standalone','text/plain')
                if not self.valid_path(): return self.reply(404,b'Not found','text/plain')
                query=urllib.parse.parse_qs(parsed.query)
                try:
                    path=parsed.path
                    manager_pages={'/manage':phone.home,'/modules':phone.module_page,'/settings':phone.settings_page,'/photos':phone.photos_page,'/countdowns':phone.countdowns_page,'/feeds':phone.feeds_page}
                    for route,view in manager_pages.items():
                        if path==prefix+route: return self.reply(200,view(app,prefix,query.get('message',[''])[0][:180]))
                    if path==prefix+'/manager.js': return self.reply(200,phone.SCRIPT.encode('utf-8'),'text/javascript; charset=utf-8')
                    if path==prefix+'/manager-state.json':
                        info=dict(csrf=app.csrf,build=BUILD)
                        return self.reply(200,json.dumps(info).encode(),'application/json')
                    if path==prefix+'/power-diagnostics.json':
                        info=app.power.probe() if app.power else {'backend':'unavailable'}
                        info=dict(info,build=BUILD,mode=app.mode,protected=app.protected_mode())
                        return self.reply(200,json.dumps(info).encode(),'application/json')
                    if path.startswith(prefix+'/photos/'):
                        identity=path[len(prefix+'/photos/'):]
                        if not re.fullmatch(r'[a-f0-9]{24}\.png',identity): return self.reply(404,b'Not found','text/plain')
                        try: photo=app.modules.photo_path(identity[:-4])
                        except ValueError: return self.reply(404,b'Not found','text/plain')
                        return self.reply(200,photo.read_bytes(),'image/png')
                    if parsed.path==prefix+'/status.json':
                        config=app.store.read()
                        with app.lock:
                            status=dict(native=bool(app.device),mode=app.mode,revision=config['revision'],events=len(config['events']),todos=len(config['todos']),pending_todos=len(ui.todo_items(config,False)),weather_at=app.state.get('weather_at'),weather_error=app.state.get('error',''),news_at=app.state.get('news_at'),news_count=len(ui.enabled_news(config,news_items(app.state.get('news')))),news_error=app.state.get('news_error',''),python=sys.version.split()[0],build=BUILD)
                            status.update(battery=app.state.get('battery'),charging=app.state.get('charging'),pomodoro=app.pomodoro.view(),settings=config['settings'],standby=app.standby.is_set(),power_key=app.power_available)
                            status['panel']=app.modules.view(config)
                            status['power']=app.power.diagnostics() if app.power else {'backend':'unavailable'}
                        display=app.data/'status.json'
                        update_result=app.data/'update-result.json'
                        if update_result.exists(): status['update_result']=json.loads(update_result.read_text(encoding='utf-8'))
                        if display.exists():
                            drawn=json.loads(display.read_text(encoding='utf-8'))
                            status['display_at']=drawn.get('display_at')
                            if 'screen_refresh' in drawn: status['screen_refresh']=drawn['screen_refresh']
                        return self.reply(200,json.dumps(status,ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
                    if parsed.path==prefix+'/update-info.json':
                        with app.lock:
                            if app.mode!='pair' or app.updating:
                                return self.reply(409,b'Open phone connection on Kindle first','text/plain')
                            app.update_nonce=secrets.token_hex(24)
                            app.update_until=time.monotonic()+120
                            info=dict(nonce=app.update_nonce,build=BUILD,protocol=1)
                        return self.reply(200,json.dumps(info).encode(),'application/json')
                    if parsed.path==prefix+'/frame.png':
                        buffer=io.BytesIO(); app.frame().save(buffer,'PNG')
                        return self.reply(200,buffer.getvalue(),'image/png')
                    if parsed.path==prefix+'/manifest.json':
                        return self.reply(200,app.manifest(),'application/manifest+json')
                    if parsed.path in (prefix+'/icon-180.png',prefix+'/icon-512.png'):
                        size=180 if parsed.path.endswith('180.png') else 512
                        return self.reply(200,app.icon(size),'image/png')
                    if parsed.path==prefix+'/news':
                        config=app.store.read()
                        with app.lock:
                            feed_items=ui.enabled_news(config,ui.merge_news_history(app.state.get('news')))
                            news_at=app.state.get('news_at')
                            news_error=app.state.get('news_error','')
                        if not app.news_sources_enabled(config): news_at=None; news_error=''
                        return self.reply(200,pages.news_page(feed_items,news_at,prefix,news_error,app.csrf,query.get('device')==['kindle']))
                    if parsed.path==prefix+'/todos':
                        body=pages.todo_page(app.store.read(),prefix,app.csrf,query.get('device')==['kindle'],query.get('edit',[''])[0],query.get('delete',[''])[0],query.get('message',[''])[0])
                        return self.reply(200,phone.wrap_legacy(body,prefix,'todo'))
                    if parsed.path!=prefix+'/': return self.reply(404,b'Not found','text/plain')
                    body=pages.page(app.store.read(),prefix,app.csrf,query.get('device')==['kindle'],query.get('edit',[''])[0],query.get('delete',[''])[0],query.get('message',[''])[0],query.get('date',[''])[0])
                    self.reply(200,phone.wrap_legacy(body,prefix,'calendar'))
                except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError): self.close_connection=True
                except (OSError,ValueError): self.reply(503,pages.error_page('Kindle 正在通过 USB 连接电脑，请拔线后重试。',prefix))
            def receive_update(self):
                def reject(code,message):
                    # Drain bounded rejected uploads so Windows clients receive
                    # the HTTP error instead of a reset caused by unread bytes.
                    try:
                        size=int(self.headers.get('Content-Length','0'))
                        if 0<size<=updater.MAX_PACKAGE:
                            self.connection.settimeout(2)
                            self.rfile.read(size)
                    except (ValueError,OSError): pass
                    return self.reply(code,message,'text/plain')
                if not self.valid_path(): return reject(404,b'Not found')
                origin=self.headers.get('Origin')
                if origin and urllib.parse.urlsplit(origin).netloc!=self.headers.get('Host'):
                    return reject(403,b'Forbidden')
                with app.lock:
                    nonce=self.headers.get('X-Update-Nonce','')
                    if app.mode!='pair' or app.updating or time.monotonic()>app.update_until or not nonce or not secrets.compare_digest(nonce,app.update_nonce):
                        return reject(403,b'Update unavailable')
                    app.updating=True; app.update_nonce=''; app.redraw.set()
                app.maintain_power()
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=updater.MAX_PACKAGE: raise ValueError('更新包过大或为空。')
                    self.connection.settimeout(60)
                    payload=self.rfile.read(size)
                    if len(payload)!=size: raise ValueError('上传未完成。')
                    staged=updater.stage(payload,app.root)
                except Exception as error:
                    LOG.warning('Wireless stage failed',exc_info=True)
                    with app.lock: app.updating=False
                    app.redraw.set()
                    message=str(error) if isinstance(error,ValueError) else '更新未完成，当前版本保持不变。'
                    return self.reply(400,json.dumps(dict(error=message),ensure_ascii=False).encode(),'application/json')
                try:
                    self.reply(202,json.dumps(dict(id=staged['id'],build=staged['build'],status='restarting')).encode(),'application/json')
                finally: app.requests.put('update_restart')

            def do_POST(self):
                if urllib.parse.urlsplit(self.path).path==prefix+'/update':
                    return self.receive_update()
                if app.updating: return self.reply(503,b'Updating','text/plain')
                if urllib.parse.urlsplit(self.path).path in (prefix+'/manage-action',prefix+'/photo-upload',prefix+'/codex-usage'):
                    return self.receive_manager()
                if not self.valid_path() or urllib.parse.urlsplit(self.path).path!=prefix+'/action': return self.reply(404,b'Not found','text/plain')
                origin=self.headers.get('Origin')
                if origin and urllib.parse.urlsplit(origin).netloc!=self.headers.get('Host'): return self.reject_post(403,b'Forbidden')
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=16384: return self.reply(413,b'Request too large','text/plain')
                    raw=urllib.parse.parse_qs(self.rfile.read(size).decode('utf-8'),keep_blank_values=True)
                    values={k:v[0] for k,v in raw.items()}
                    if not secrets.compare_digest(values.get('csrf','').encode('utf-8'),app.csrf.encode('ascii')): return self.reply(403,pages.error_page('页面已过期，请重新打开。',prefix))
                    action=values.get('action','')
                    app.note_activity()
                    if action=='refresh_news':
                        if app.news_sources_enabled(app.store.read()) and not app.standby.is_set():
                            with app.lock: old_at=app.state.get('news_at')
                            app.news_wake.set()
                            for _ in range(16):
                                time.sleep(0.5)
                                with app.lock: changed=app.state.get('news_at')!=old_at
                                if changed or app.stop.is_set(): break
                        location=prefix+'/news'
                        if values.get('device')=='kindle': location+='?device=kindle'
                        self.reply(303,b'',location=location)
                        return
                    if action=='display':
                        if app.standby.is_set(): return self.reply(409,pages.error_page('看板正在待机，请先轻触 Kindle 屏幕唤醒。',prefix))
                        self.reply(200,pages.layout('返回看板','<h1>正在返回看板…</h1>'))
                        timer=threading.Timer(1,lambda:app.requests.put('dashboard')); timer.daemon=True; timer.start()
                        return
                    app.config=app.store.change(values.get('revision','-1'),action,values)
                    app.redraw.set()
                    if app.standby.is_set(): app.requests.put('standby_refresh')
                    if action=='city': app.weather_wake.set()
                    if action=='setting' and values.get('key','').startswith('news_'): app.news_wake.set()
                    if action=='setting' and values.get('key')=='weather_interval': app.weather_wake.set()
                    query={'message':'已保存，Kindle 会自动更新。'}
                    if values.get('device')=='kindle': query['device']='kindle'
                    self.reply(303,b'',location=prefix+('/todos?' if action.startswith('todo_') else '/?')+urllib.parse.urlencode(query))
                except Conflict as error: self.reply(409,pages.error_page(str(error),prefix))
                except (ValueError,UnicodeError): self.reply(400,pages.error_page('请检查内容，标题最多 100 字、备注最多 200 字。日程日期为年-月-日，时间为时:分。',prefix))
                except OSError: self.reply(503,pages.error_page('Kindle 正在通过 USB 连接电脑，请拔线后重试。',prefix))

            def receive_manager(self):
                def fail(code,message):
                    return self.reply(code,json.dumps(dict(error=message),ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
                origin=self.headers.get('Origin')
                if origin and urllib.parse.urlsplit(origin).netloc!=self.headers.get('Host'): return self.reject_post(403,b'{"error":"Origin rejected"}','application/json')
                path=urllib.parse.urlsplit(self.path).path
                try:
                    maximum=modules.MAX_UPLOAD if path.endswith('/photo-upload') else 32768
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=maximum: return fail(413,'上传内容过大或为空。')
                    binary=path!=prefix+'/manage-action'
                    if binary and not hmac.compare_digest(self.headers.get('X-CSRF-Token','').encode(),app.csrf.encode()): return self.reject_post(403,json.dumps(dict(error='页面已过期，请重新打开。'),ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
                    body=self.rfile.read(size)
                    if len(body)!=size: return fail(400,'上传不完整。')
                    if path==prefix+'/photo-upload':
                        identity=app.modules.add_photo(body,urllib.parse.unquote(self.headers.get('X-Photo-Name','图片')))
                        return self.reply(201,json.dumps(dict(id=identity)).encode(),'application/json')
                    if path==prefix+'/codex-usage':
                        app.modules.import_codex(json.loads(body.decode('utf-8')))
                        app.redraw.set()
                        return self.reply(200,b'{"saved":true}','application/json')
                    parsed=urllib.parse.parse_qs(body.decode('utf-8'),keep_blank_values=True)
                    values={k:v[0] for k,v in parsed.items()}
                    if not hmac.compare_digest(values.get('csrf','').encode(),app.csrf.encode()): return fail(403,'页面已过期，请重新打开。')
                    old=app.store.read(); action=values.get('action'); updates={}; target='/modules'; message='已保存，Kindle 会自动更新。'
                    if action=='module': updates={k:values.get(k) for k in ('panel_module','module_interval')}
                    elif action=='settings':
                        fields=('time_format','weather_interval','full_refresh','idle_minutes','standby_wifi','sleep_display','standby_quote_source','news_wallstreetcn','news_eastmoney','news_xueqiu','news_yicai','night_enabled','night_start','night_end','quote_enabled','quote_source',
                                'slot_top_left','slot_top_right','slot_middle','slot_bottom','standby_block_bottom')
                        updates={k:values[k] for k in fields if k in values}
                        # 待机显示项是多选复选框：整组一个都不勾也要能存成「全不显示」，
                        # 所以靠隐藏字段判断这组到底有没有提交过。
                        if 'standby_shown_present' in values:
                            chosen=set(parsed.get('standby_shown',[]))
                            for key in ('calendar','quote','agenda','weather','home'):
                                updates['standby_'+key]='1' if key in chosen else '0'
                        # 哲学家是多选复选框：勾选全空也要能存成「不限」，所以靠隐藏字段判断有没有提交这一组。
                        if 'quote_authors_present' in values:
                            updates['quote_authors']=','.join(parsed.get('quote_authors',[]))
                        # 来源开关同理：一个都不勾也要能存下去（渲染层按混合处理）。
                        if 'quote_src_present' in values:
                            chosen=set(parsed.get('quote_src',[]))
                            for key in QUOTE_SWITCH_KEYS:
                                updates[key]='1' if key in chosen else '0'
                        elif 'quote_source' in values:
                            # 旧表单只提交一个「内容」下拉：按旧值铺开成三个开关，免得两套字段各自为政。
                            flags=QUOTE_SOURCE_LEGACY.get(str(values['quote_source']),(1,1,0))
                            for key,on in zip(QUOTE_SOURCE_KEYS,flags):
                                updates[key]='1' if on else '0'
                        target='/settings'
                        if updates.get('sleep_display')=='photo' and not old['settings'].get('standby_photo'): raise ValueError('请先在图片库选一张待机图片。')
                    elif action=='photo_select':
                        identity=values.get('id',''); app.modules.photo_path(identity)
                        if values.get('target')=='panel': updates=dict(panel_photo=identity,panel_module='photo')
                        elif values.get('target')=='standby': updates=dict(standby_photo=identity,sleep_display='photo')
                        else: raise ValueError('图片用途无效。')
                        target='/photos'
                    elif action=='photo_delete':
                        if int(values.get('revision',-1))!=old['revision']: raise Conflict('设置已更新，请刷新页面。')
                        app.modules.delete_photo(values.get('id',''),old); target='/photos'
                    elif action=='deepseek_key': app.modules.save_key(values.get('api_key','')); app.module_wake.set()
                    elif action=='remove_deepseek_key': app.modules.save_key('',remove=True); app.redraw.set()
                    elif action in ('countdown_save','countdown_delete'):
                        payload={key:values.get(key,'') for key in ('id','title','date','note')}
                        app.store.change(values.get('revision',-1),action,payload)
                        app.redraw.set()
                        target='/countdowns'
                        message='已保存倒数日。' if action=='countdown_save' else '已删除倒数日。'
                    elif action in ('feed_save','feed_delete'):
                        if action=='feed_save': app.modules.save_feed(values.get('name',''),values.get('url',''),edit_id=values.get('id',''))
                        else: app.modules.save_feed('','',values.get('id',''))
                        app.module_wake.set(); app.redraw.set()
                        target='/feeds'
                        message='已保存订阅，稍后自动抓取。' if action=='feed_save' else '已删除订阅。'
                    elif action in ('ha_save','ha_clear'):
                        if action=='ha_clear':
                            for name in ('home.json','home-cache.json'):
                                try: (app.data/name).unlink()
                                except OSError: pass
                            with app.lock: app.state['home']=dict(configured=False,configuring=False,error='')
                            app.redraw.set()
                            if app.standby.is_set(): app.requests.put('standby_refresh')
                            target='/settings'; message='已断开 Home Assistant，令牌同时删除。'
                        else:
                            previous=app.home_config()
                            entities={key:values.get('ha_'+key,'') for key,_,_ in ha.FIELDS}
                            token=values.get('ha_token','').strip() or previous.get('token','')
                            ha.save_config(app.data/'home.json',values.get('ha_url',''),token,entities)
                            with app.lock: app.state['home']=dict(app.state.get('home') or {},configured=True,configuring=True,error='')
                            app.home_wake.set(); app.redraw.set()
                            target='/settings'; message='已保存，正在读取传感器，稍后刷新本页看结果。'
                    elif action=='poetry_refresh':
                        try: changed=app.refresh_poetry(force=True)
                        except Exception:
                            message='没取到新的，检查 Wi-Fi 或稍后再试。'
                        else:
                            message='已换成新的一句。' if changed else '今天这句已经在用。'
                        target='/settings'
                    elif action=='anthology_next':
                        try: hit=app.next_poem()
                        except Exception:
                            message='没换成，请稍后再试。'
                        else:
                            message=('已换成 '+hit['label']+'。') if hit else '诗词库读不到，换不了。'
                        target='/settings'
                    elif action=='refresh':
                        if not app.standby.is_set():
                            if app.finance_needed(old): app.news_wake.set()
                            if any(kind in ('news','rss','usage')+layout.TREND_KINDS
                                   for kind in layout.panel_kinds(old.get('settings') or {})):
                                app.module_wake.set()
                        message='已请求更新，请稍后刷新本页。'
                        # 首页和模块页都有这个按钮，回到点它的那一页。白名单避免任意跳转。
                        if values.get('back')=='manage': target='/manage'
                    elif action in ('wifi_scan','wifi_connect'):
                        if not app.wifi: raise ValueError('此设备不支持 Wi-Fi 配置。')
                        if app.wifi_busy: raise ValueError('正在处理 Wi-Fi，请稍后再试。')
                        if action=='wifi_connect':
                            ssid=values.get('ssid',''); password=values.get('password','')
                            app.wifi._validate(ssid,password)
                            app.start_wifi_operation('connect',ssid,password)
                        else: app.start_wifi_operation('scan')
                        target='/settings'; message='正在处理 Wi-Fi，稍后刷新状态查看结果。'
                    elif action=='standby':
                        if app.protected_mode(): raise ValueError('请先结束或暂停番茄钟，并保存正在填写的内容。')
                        app.requests.put('standby'); target='/settings'; message='已请求待机，按 Kindle 电源键可唤醒。'
                        if values.get('back')=='manage': target='/manage'
                    else: raise ValueError('未知操作。')
                    if updates:
                        payload=dict(settings=updates)
                        # 设置页拆成了多张卡片，各自独立提交。只有天气那张带 city，
                        # 无条件写入会让保存其它卡片时把城市清空。
                        if action=='settings' and 'city' in values: payload['city']=values.get('city','')
                        new=app.store.change(values.get('revision',-1),'settings',payload)
                        app.settings_changed(old,new)
                    location=prefix+target+'?'+urllib.parse.urlencode(dict(message=message))
                    # 带锚点的表单（设置页各卡片、诗词卡、HA、Wi-Fi）跳回原来的那张卡，
                    # 别让用户在近十屏长的设置页里丢位置。锚点值只认我们自己的命名。
                    card=str(values.get('card') or '')
                    if re.fullmatch(r'[a-z][a-z0-9_-]{0,39}',card): location+='#'+card
                    return self.reply(303,b'',location=location)
                except Conflict as error: return self.reply(409,phone.shell('内容已更新','<h1>请刷新后重试</h1><p>'+pages.escape(str(error))+'</p><a href="'+prefix+'/manage">返回面板</a>',prefix))
                except (ValueError,UnicodeError,DeviceControlError) as error:
                    message=str(error) if isinstance(error,(ValueError,DeviceControlError)) else '内容格式不正确。'
                    if path==prefix+'/manage-action':
                        return self.reply(400,phone.shell('暂未保存','<h1>暂未保存</h1><p>'+pages.escape(message)+'</p><a href="'+prefix+'/manage">返回面板</a>',prefix))
                    return fail(400,message)
                except OSError: return fail(503,'设备存储暂不可用，请拔下 USB 后重试。')
        return Handler

    def run(self,port=PORT):
        server=ThreadingHTTPServer(('0.0.0.0' if self.device else '127.0.0.1',port),self.handler())
        server.daemon_threads=True
        for target in (server.serve_forever,self.weather_loop,self.news_loop,self.module_loop,self.network_loop,self.home_loop,self.poetry_loop):
            threading.Thread(target=target,daemon=True).start()
        if self.device:
            def touch():
                try: self.device.touch_loop()
                except Exception: LOG.exception('Touch input failed')
            threading.Thread(target=touch,daemon=True).start()
            try:
                self.power=KindlePower(lambda action:self.requests.put(action),self.stop,logger=LOG)
                self.power_available=self.power.start()
                self.maintain_power()
                self.record_power('startup')
                self.capture_system_power_log()
            except Exception:
                LOG.exception('Power key input failed')
                self.power_available=False
        try: self.display_loop()
        finally:
            self.stop.set(); self.weather_wake.set(); self.news_wake.set(); self.network_wake.set()
            self.home_wake.set()
            self.module_wake.set()
            self.poetry_wake.set()
            if self.system_sleeping and self.power: self.power.wake()
            if self.power: self.power.close()
            self.restore_standby_wifi(background=False)
            server.shutdown(); server.server_close()
            if self.device: self.capture_system_power_log()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--self-test',action='store_true')
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    initialize_data(ROOT/'data/agenda.json')
    if args.self_test:
        application=Application(native=False)
        image=application.frame()
        assert image.size==ui.SCREEN and image.mode=='L'
        for mode in ('todos','agenda','calendar','weather','news_history','pomodoro','settings','wifi','screensaver','module_picker','module','photo_picker'):
            application.mode=mode
            assert application.frame().size==ui.SCREEN and application.frame().mode=='L'
        for page in ui.SETTINGS_TABS:
            application.mode='settings'; application.settings_page=page
            assert application.frame().size==ui.SCREEN
        for kind in ('event','city','wifi'):
            assert native_input.render(native_input.NativeForm(kind,0)).size==ui.SCREEN
        assert native_input.pinyin_candidates('nihao')
        assert ui.clock_text(datetime(2026,10,24,14,30,tzinfo=TZ),'12')=='02:30 PM'
        assert ui.event_time('14:30','12')=='02:30 PM'
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            photo_root=Path(folder)/'photo-check'; (photo_root/'data').mkdir(parents=True)
            photo_manager=modules.ModuleManager(photo_root)
            pixels=io.BytesIO(); Image.new('RGB',(90,120),'white').save(pixels,'PNG')
            identity=photo_manager.add_photo(pixels.getvalue(),'check.png')
            assert ui.render_sleep_photo(photo_manager.photo_path(identity),True).size==ui.SCREEN
            photo_manager.delete_photo(identity,{'settings':{}})
            # Boot preflight must not conflict with or change a persisted active timer.
            application.pomodoro=Pomodoro(Path(folder)/'pomodoro.json')
            application.mode='dashboard'; application.handle_action('standby')
            assert application.mode=='screensaver' and application.standby.is_set()
            assert application.frame().size==ui.SCREEN
            application.handle_action('power_toggle')
            assert application.mode=='dashboard' and not application.standby.is_set()
            path=Path(folder)/'agenda.json'
            atomic_json(path,dict(token='self-test',revision=0,events=[],todos=[],city=''))
            store=Store(path)
            changed=store.change(0,'setting',dict(key='time_format',value='12'))
            assert changed['settings']['time_format']=='12'
            assert store.read()['settings']['time_format']=='12'
            store.change(1,'setting',dict(key='news_wallstreetcn',value=False))
            store.change(2,'setting',dict(key='news_eastmoney',value=False))
            store.change(3,'setting',dict(key='news_xueqiu',value=False))
            store.change(4,'setting',dict(key='news_yicai',value=False))
            assert not ui.enabled_news(store.read(),[dict(name='AI',source=label) for _,label in layout.NEWS_SOURCES])
            assert Application.yicai_time('12分钟前',1000000)==1000000-720
            assert Application.yicai_time('1小时前',1000000)==1000000-3600
            assert Application.yicai_time('12-06 09:30',datetime(2026,12,6,14,0,tzinfo=TZ).timestamp())==int(datetime(2026,12,6,9,30,tzinfo=TZ).timestamp())
        import PIL, qrcode
        assert qrcode.make('Kindle standalone self-test').convert('L').width>0
        ssl.create_default_context(cafile=str(ROOT/'assets/cacert.pem'))
        print('SELF_TEST_OK Python='+sys.version.split()[0]+' Pillow='+PIL.__version__,flush=True)
        return
    application=Application(native=not args.preview)
    for signum in (signal.SIGTERM,signal.SIGINT): signal.signal(signum,lambda *unused:application.request_stop())
    try: application.run()
    finally:
        if application.device: application.device.close()
    if application.restart_update: sys.exit(75)

if __name__=='__main__': main()
