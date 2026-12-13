"""Shared, versioned agenda storage for Kindle, browsers and USB editing."""
import copy, errno, json, os, secrets, threading, time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import countdowns
import quotes
from contextlib import contextmanager

# 另一个入口持锁时最多等这么久。以前是无超时 flock，电脑端编辑器或另一份看板
# 拿着锁不放，change() 就会一直挂着——它在主循环里，等于又一次「点什么都没反应」。
LOCK_TIMEOUT=5.0

class Busy(OSError):
    """数据文件正被另一个进程占用，本次写入放弃。"""

@contextmanager
def disk_lock(path,timeout=LOCK_TIMEOUT):
    with Path(path).open('a+b') as handle:
        if os.name=='nt':
            import msvcrt
            if handle.tell()==0: handle.write(b'0'); handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            deadline=time.monotonic()+max(0.0,timeout)
            while True:
                try:
                    fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except OSError as error:
                    if error.errno not in (errno.EACCES,errno.EAGAIN): raise
                    if time.monotonic()>=deadline:
                        raise Busy(errno.EBUSY,'数据文件正被另一个程序占用，请稍后重试。')
                    time.sleep(0.05)
        try: yield
        finally:
            if os.name=='nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(handle.fileno(),fcntl.LOCK_UN)

DEFAULT_SETTINGS={
    'time_format':'24',
    'news_wallstreetcn':True,
    'news_eastmoney':True,
    'news_xueqiu':True,
    'news_yicai':True,
    'idle_minutes':15,
    'standby_wifi':True,
    'weather_interval':15,
    'full_refresh':10,
    'panel_module':'finance',
    'module_interval':30,
    'sleep_display':'calendar',
    'panel_photo':'',
    'standby_photo':'',
    'slot_top_left':'weather',
    'slot_top_right':'todo',
    'slot_middle':'news',
    'slot_bottom':'agenda',
    'night_enabled':False,
    'night_start':'23:00',
    'night_end':'07:00',
    'quote_enabled':True,
    'quote_source':'both',          # 旧版单值，只用于把老配置迁移成下面三个开关
    'quote_src_motivation':True,
    'quote_src_philosophy':True,
    'quote_src_poetry':False,
    'quote_src_anthology':False,   # 内置整首诗词；勾着「今日诗词」的老配置读取时自动换成它
    'quote_authors':'',
    # 待机画面按「显示什么」逐项勾选，默认日历/名言/待办都在，天气与室内环境也算常显示项。
    'standby_calendar':True,
    'standby_quote':True,
    'standby_quote_source':'follow',   # 待机每日一句内容：follow 跟随每日一句 / quote 仅名言 / poem 仅诗词
    'standby_agenda':True,
    'standby_weather':True,
    'standby_home':True,
    # 诗词版式（sleep_display=blocks）：横向天气带之下，内容区放哪个模块。
    'standby_block_bottom':'quote',
}
BOOLEAN_SETTINGS={'news_wallstreetcn','news_eastmoney','news_xueqiu','news_yicai','standby_wifi','night_enabled','quote_enabled','quote_src_motivation','quote_src_philosophy','quote_src_poetry','quote_src_anthology','standby_calendar','standby_quote','standby_agenda','standby_weather','standby_home'}
QUOTE_SOURCE_KEYS=('quote_src_motivation','quote_src_philosophy','quote_src_poetry')
# 手机页「内容来源」勾选组提交的全部开关：三个老来源，加上后加的整首诗词。
QUOTE_SWITCH_KEYS=QUOTE_SOURCE_KEYS+('quote_src_anthology',)
# 旧版只有「内容」一个下拉，升级成三个开关时按原值铺开，别把诗词用户打回默认。
QUOTE_SOURCE_LEGACY={'both':(1,1,0),'motivation':(1,0,0),'philosophy':(0,1,0),'poetry':(0,0,1)}


def migrate_quote_sources(settings):
    """老配置缺三个新键时，用旧的 quote_source 还原出开关状态；幂等，已有键就跳过。"""
    if any(key in settings for key in QUOTE_SOURCE_KEYS): return settings
    flags=QUOTE_SOURCE_LEGACY.get(str(settings.get('quote_source','both')),(1,1,0))
    for key,on in zip(QUOTE_SOURCE_KEYS,flags): settings[key]=bool(on)
    return settings

def migrate_quote_anthology(settings):
    """老配置勾着联网「今日诗词」的，换成内置的「整首诗词」；幂等，已有新键就跳过。

    那个接口每次只给一首诗里的一句，屏上从来不是一首完整的诗。联网单句保留着，
    想继续看的人在手机上再勾回来即可。
    """
    if 'quote_src_anthology' in settings: return settings
    settings['quote_src_anthology']=settings.get('quote_src_poetry') in (True,'1','true','on')
    if settings['quote_src_anthology']: settings['quote_src_poetry']=False
    return settings
# 四个首页槽位可放同一份模块清单：天气/待办/日程/面板类模块/留空。
SLOT_CHOICES=('weather','home','todo','agenda','countdown','news','finance','general','rss','weibo','douyin','usage','photo','off')
# 三块版式可放的模块；渲染与点击都按这份清单来。
STANDBY_BLOCK_CHOICES=('agenda','quote','todo','countdown','indoor')
STANDBY_BLOCK_LABELS=dict(agenda='今日及以后',quote='每日一句',todo='待办',countdown='倒数日',indoor='室内环境')
CHOICE_SETTINGS={
    'time_format':('12','24'),
    'idle_minutes':(0,5,15,30,60),
    'weather_interval':(15,30,60),
    'full_refresh':(5,10,20,50),
    'panel_module':('finance','news','rss','weibo','douyin','usage','photo'),
    'module_interval':(15,30,60),
    'sleep_display':('calendar','photo','blocks'),
    'standby_block_bottom':STANDBY_BLOCK_CHOICES,
    'standby_quote_source':('follow','quote','poem'),
    'slot_top_left':SLOT_CHOICES,
    'slot_top_right':SLOT_CHOICES,
    'slot_middle':SLOT_CHOICES,
    'slot_bottom':SLOT_CHOICES,
    'quote_source':('both','motivation','philosophy','poetry'),
}

def setting_value(key,value):
    if key=='panel_module' and value in ('codex','deepseek'): value='usage'
    if key in ('panel_photo','standby_photo'):
        import re
        if isinstance(value,str) and (not value or re.fullmatch(r'[a-f0-9]{24}',value)): return value
    elif key in ('night_start','night_end'):
        import re
        text=str(value or '').strip()
        matched=re.fullmatch(r'(\d{1,2}):(\d{1,2})',text)
        if matched:
            hour,minute=int(matched.group(1)),int(matched.group(2))
            if 0<=hour<24 and 0<=minute<60: return '%02d:%02d'%(hour,minute)
    elif key=='quote_authors':
        # 逗号分隔的作者 key；空串表示「全部哲学家」，未知 key 直接丢弃。
        valid={row[0] for row in quotes.AUTHORS}
        picked=[]
        for part in str(value or '').split(','):
            part=part.strip()
            if part in valid and part not in picked: picked.append(part)
        return ','.join(picked)
    elif key in BOOLEAN_SETTINGS:
        if value in (True,'1','true','on'): return True
        if value in (False,'0','false','off'): return False
    elif key in CHOICE_SETTINGS:
        choices=CHOICE_SETTINGS[key]
        for choice in choices:
            if value==choice or str(value)==str(choice): return choice
    else: raise ValueError('未知设置项。')
    raise ValueError('设置值无效。')

class Conflict(ValueError):
    pass

def event_fields(data):
    date=datetime.strptime(str(data.get('date','')).strip(),'%Y-%m-%d').date().isoformat()
    clock=str(data.get('time','')).strip()
    if clock: clock=datetime.strptime(clock,'%H:%M').strftime('%H:%M')
    title=str(data.get('title','')).strip()
    note=str(data.get('note','')).strip()
    if not title: raise ValueError('请填写日程内容。')
    if len(title)>100 or len(note)>200: raise ValueError('内容最多 100 字，备注最多 200 字。')
    return dict(date=date,time=clock,title=title,note=note)

def atomic_json(path, value):
    path=Path(path)
    # 临时名带到进程和线程，两个入口同时写同一个 json 时不会互相踩掉临时文件
    # （踩掉后 os.replace 会拿到一个已被换走的文件）。
    temporary=path.with_name('%s.%d.%d.tmp'%(path.name,os.getpid(),threading.get_ident()))
    try:
        with temporary.open('w',encoding='utf-8',newline='\n') as output:
            json.dump(value,output,ensure_ascii=False,indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(str(temporary),str(path))
    finally:
        if temporary.exists():
            try: temporary.unlink()
            except OSError: pass

class Store:
    def __init__(self,path,lock_timeout=LOCK_TIMEOUT):
        self.path=Path(path)
        self.lock=threading.RLock()
        self.lock_timeout=lock_timeout

    def read(self):
        with self.lock:
            result=json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(result.get('events'),list): raise ValueError('日程文件格式不正确。')
            result.setdefault('revision',0)
            result.setdefault('todos',[])
            if not isinstance(result['todos'],list): raise ValueError('待办文件格式不正确。')
            result.setdefault('countdowns',[])
            if not isinstance(result['countdowns'],list): raise ValueError('倒数日数据格式不正确。')
            result['countdowns']=countdowns.normalize(result['countdowns'])
            settings=result.setdefault('settings',{})
            if not isinstance(settings,dict): raise ValueError('设置文件格式不正确。')
            migrate_quote_sources(settings)
            migrate_quote_anthology(settings)
            for key,default in DEFAULT_SETTINGS.items():
                settings[key]=setting_value(key,settings.get(key,default))
            return result

    def change(self,revision,action,data):
        with self.lock, disk_lock(self.path.with_suffix('.lock'),self.lock_timeout):
            value=self.read()
            if int(revision)!=value['revision']:
                raise Conflict('内容已在另一入口更新，请重新打开页面后再修改。')
            if action in ('save','delete'):
                identity=str(data.get('id',''))
                old=next((e for e in value['events'] if e['id']==identity),None)
                if identity and old is None: raise Conflict('这条日程已被删除，请刷新列表。')
                if action=='delete':
                    if not identity: raise ValueError('未指定日程。')
                    value['events']=[e for e in value['events'] if e['id']!=identity]
                else:
                    entry=event_fields(data)
                    entry['id']=identity or secrets.token_hex(6)
                    value['events']=[e for e in value['events'] if e['id']!=identity]+[entry]
            elif action in ('todo_save','todo_state','todo_delete'):
                identity=str(data.get('id',''))
                old=next((e for e in value['todos'] if e['id']==identity),None)
                if identity and old is None: raise Conflict('这条待办已被删除，请刷新列表。')
                if action=='todo_save':
                    title=str(data.get('title','')).strip()
                    note=str(data.get('note','')).strip()
                    if not title or len(title)>100 or len(note)>200:
                        raise ValueError('请填写待办内容，最多 100 字；备注最多 200 字。')
                    entry=dict(old) if old else dict(id=secrets.token_hex(6),done=False,completed_at='')
                    entry.update(title=title,note=note)
                    if old: value['todos']=[entry if e['id']==identity else e for e in value['todos']]
                    else: value['todos'].append(entry)
                elif not old: raise ValueError('未指定待办。')
                elif action=='todo_delete': value['todos']=[e for e in value['todos'] if e['id']!=identity]
                else:
                    if str(data.get('done','')) not in ('0','1'): raise ValueError('待办状态无效。')
                    done=str(data['done'])=='1'
                    if old.get('done',False)==done: return copy.deepcopy(value)
                    old['done']=done
                    old['completed_at']=datetime.now(timezone(timedelta(hours=8))).isoformat() if done else ''
            elif action in ('countdown_save','countdown_delete'):
                identity=str(data.get('id',''))
                rows=value.get('countdowns',[])
                if action=='countdown_delete':
                    if not identity: raise ValueError('未指定倒数日。')
                    value['countdowns']=[row for row in rows if row.get('id')!=identity]
                else:
                    title=str(data.get('title','')).strip()
                    note=str(data.get('note','')).strip()
                    try: when=datetime.strptime(str(data.get('date','')).strip(),'%Y-%m-%d').date()
                    except ValueError: raise ValueError('请选择倒数日的日期。') from None
                    if not title: raise ValueError('请填写倒数日的名称。')
                    if len(title)>countdowns.MAX_TITLE or len(note)>countdowns.MAX_NOTE:
                        raise ValueError('名称最多 40 字，备注最多 60 字。')
                    if identity and not any(row.get('id')==identity for row in rows):
                        raise Conflict('这条倒数日已被删除，请刷新页面。')
                    entry=dict(id=identity or secrets.token_hex(4),title=title,date=when.isoformat(),note=note)
                    rows=[row for row in rows if row.get('id')!=entry['id']]+[entry]
                    if len(rows)>countdowns.MAX_ITEMS: raise ValueError('最多 12 个倒数日，请先删除不用的。')
                    value['countdowns']=rows
            elif action=='city':
                city=str(data.get('city','')).strip()
                if len(city)>80: raise ValueError('城市名称太长。')
                value['city']=city
            elif action=='settings':
                updates=data.get('settings')
                if not isinstance(updates,dict) or not updates: raise ValueError('请选择要修改的设置。')
                for key,item in updates.items():
                    if key not in DEFAULT_SETTINGS: raise ValueError('未知设置项。')
                    value['settings'][key]=setting_value(key,item)
                if 'city' in data:
                    city=str(data['city']).strip()
                    if len(city)>80: raise ValueError('城市名称太长。')
                    value['city']=city
            elif action=='setting':
                key=str(data.get('key',''))
                if key not in DEFAULT_SETTINGS: raise ValueError('未知设置项。')
                updated=setting_value(key,data.get('value'))
                if value['settings'][key]==updated: return copy.deepcopy(value)
                value['settings'][key]=updated
            else: raise ValueError('不支持的操作。')
            value['revision']+=1
            atomic_json(self.path.with_suffix('.backup.json'),self.read())
            atomic_json(self.path,value)
            return copy.deepcopy(value)


def initialize_data(path):
    """First boot only: each installation gets its own random pairing credential."""
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    # 开机自检比写入更值得等：给多一份耐心，仍然有上限，不会永远挂着。
    with disk_lock(path.with_suffix('.lock'),30.0):
        if path.exists():
            value=Store(path).read()
            if not isinstance(value.get('token'),str) or len(value['token'])<32:
                raise ValueError('已有配置的连接凭据无效，请从备份恢复；不会覆盖原数据。')
            return False
        atomic_json(path,dict(revision=0,token=secrets.token_hex(24),city='',events=[],todos=[]))
        return True
