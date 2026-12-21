"""Responsive, dependency-free phone control panel. Mutations use CSRF forms."""
import json,time
from html import escape as e
from urllib.parse import quote
from datetime import datetime
import pages,modules,layout,countdowns,quotes,poetry,anthology,homeassistant as ha
from store import STANDBY_BLOCK_CHOICES, STANDBY_BLOCK_LABELS
from renderer import TZ

CSS='''
:root{color-scheme:light;--ink:#182521;--muted:#68756e;--green:#255b47;--line:#dce2d9;--paper:#f4f5ef}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif}main{max-width:860px;margin:auto;padding:24px 20px 108px}a{color:var(--green);text-underline-offset:3px}h1{font-size:30px;line-height:1.2;letter-spacing:-.8px;margin:0 0 10px}.row>.button,.row button{flex:none;white-space:nowrap}.row>div{min-width:0}.badge{white-space:nowrap}.section-nav{position:sticky;top:0;z-index:9;display:flex;gap:8px;overflow-x:auto;background:#fffffff5;backdrop-filter:blur(8px);padding:10px 2px;margin:0 -2px 16px;border-bottom:1px solid var(--line);-webkit-overflow-scrolling:touch;scrollbar-width:none}.section-nav::-webkit-scrollbar{display:none}.section-nav a{flex:none;font-size:13px;font-weight:600;color:var(--muted);text-decoration:none;padding:8px 14px;border-radius:20px;background:#fff;border:1px solid var(--line)}.section-nav a.active{color:#fff;background:var(--green);border-color:var(--green)}section[id]{scroll-margin-top:62px}section:target{animation:card-flash 1.8s ease-out 1}@keyframes card-flash{0%,70%{box-shadow:0 0 0 3px var(--green)}100%{box-shadow:0 0 0 0 transparent}}.poem-details{margin:10px 0}.poem-details summary{color:var(--green);font-weight:600;font-size:14px;cursor:pointer}h2{font-size:20px;margin:0 0 12px}h3{font-size:17px;margin:0 0 8px}p{margin:8px 0}.muted,small{font-size:13px;color:var(--muted)}.eyebrow{font-size:11px;letter-spacing:2px;font-weight:700;color:var(--green);margin-bottom:10px}.masthead{display:flex;align-items:center;justify-content:space-between;margin-bottom:28px}.brand{font-size:15px;font-weight:800;text-decoration:none;letter-spacing:.5px}.badge{font-size:12px;padding:5px 9px;border-radius:20px;background:#e4ebdf}.intro{margin:0 0 24px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:20px;margin:14px 0;word-wrap:break-word;overflow-wrap:anywhere}.grid>.card{margin:0}.metric{font-size:30px;line-height:1.2;font-weight:700}.preview{display:flex;gap:22px;align-items:center}.preview img{width:132px;max-width:42%;border:8px solid #26312d;border-radius:9px;box-shadow:0 7px 16px #18252120}.preview>div{min-width:0}.section{margin:26px 0 13px}.title{font-size:18px;font-weight:700}.notice{background:#e4edde;border:1px solid #c9d8c3;border-radius:12px;padding:13px 15px;margin:16px 0}.error{background:#fff0ed;border-color:#e7c7bd;color:#7b382c}.button,button{display:inline-flex;justify-content:center;align-items:center;gap:8px;min-height:46px;padding:11px 17px;margin:8px 6px 0 0;border:1px solid var(--green);border-radius:11px;background:var(--green);color:white;text-decoration:none;font-family:inherit;font-size:15px;font-weight:600;line-height:1.4;cursor:pointer}.secondary{background:white;color:var(--green);border-color:var(--line)}.danger{background:#fff;color:#9d4031;border-color:#dfc6bd}
.button:disabled,button:disabled{opacity:.42;cursor:not-allowed;filter:grayscale(.35)}
.card>button[type=submit]{margin-top:18px;width:100%;margin-right:0}
.card-actions{display:flex;flex-wrap:wrap;gap:0}
.card-actions form{display:flex;flex:1 1 auto;margin:0}
.card-actions .button,.card-actions button{flex:1 1 auto;min-width:calc(50% - 6px)}
.preview a{display:block;flex:none}
.lede{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.edit-row{border-top:1px solid var(--line);padding-top:14px;margin-top:14px}
.edit-row:first-of-type{border-top:0;padding-top:0;margin-top:0}
details.act{display:inline-block;margin:10px 10px 0 0;vertical-align:top}
details.act>summary{list-style:none;font-size:14px;font-weight:600;color:var(--green);border:1px solid var(--line);border-radius:10px;padding:9px 15px;background:#fff;display:inline-block;cursor:pointer}
details.act>summary::-webkit-details-marker{display:none}
details.act>summary.danger{color:#9d4031;border-color:#dfc6bd}
.picks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:12px 0}
.picks label{display:flex;align-items:center;gap:9px;border:1px solid var(--line);border-radius:11px;background:#fff;padding:10px 12px;margin:0;font-weight:500;font-size:14px;cursor:pointer;min-width:0}
.picks label:has(input:checked){border-color:var(--green);background:#f0f5ec;box-shadow:0 0 0 1px var(--green)}
.picks input{width:16px;height:16px;margin:0;flex:none;accent-color:var(--green)}
.picks small{display:block;font-size:11px;color:var(--muted);font-weight:400;margin-top:2px}
details.act[open]{display:block;margin-right:0}
details.act[open]>summary{margin-bottom:6px}
details.act[open]>form{border-top:1px solid var(--line);padding-top:6px}
.readings{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 0}
.readings span{font-size:13px;background:#eef1e9;border-radius:9px;padding:5px 10px}label{display:block;font-weight:600;font-size:14px;margin:16px 0 7px}input,select,textarea{display:block;width:100%;padding:12px;border:1px solid #cbd4c8;border-radius:10px;background:#fff;color:var(--ink);font-family:inherit;font-size:16px;line-height:1.45;min-width:0}textarea{min-height:90px;resize:vertical}input[type=radio]{display:inline-block;width:18px;height:18px;margin:0 10px 0 0;accent-color:var(--green)}input[type=hidden]{display:none}.choice{display:flex;gap:12px;align-items:flex-start;border:1px solid var(--line);border-radius:13px;background:#fff;padding:15px;margin:10px 0;cursor:pointer}.choice:has(input:checked){border-color:var(--green);background:#f0f5ec;box-shadow:0 0 0 1px var(--green)}.choice input{margin-top:4px;flex:none}.choice span{min-width:0}.choice strong{display:block;font-size:16px}.choice small{display:block;font-weight:400;margin-top:5px}.inline{display:inline}.split{display:inline-block;width:47%;margin-right:2%;vertical-align:top}.nav{position:fixed;bottom:0;left:0;right:0;z-index:10;display:flex;justify-content:center;gap:2px;background:#fffffff5;border-top:1px solid var(--line);padding:10px 10px calc(10px + env(safe-area-inset-bottom));backdrop-filter:blur(10px)}.nav a{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:4px;width:86px;max-width:20%;font-size:11px;text-decoration:none;color:var(--muted);padding:6px 0;border-radius:10px}.nav a.active{color:var(--green);background:#edf3e9;font-weight:700}svg{width:21px;height:21px;vertical-align:middle;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}.photo{width:100%;height:150px;object-fit:contain;background:#fafafa;border-radius:10px}.photo-card .button,.photo-card button{width:100%;margin-right:0;padding:9px;font-size:13px}.progress{background:#e4e9df;height:9px;border-radius:8px;overflow:hidden;margin:8px 0 16px}.progress span{display:block;background:var(--green);height:100%}.code{overflow-wrap:anywhere;font:13px/1.5 monospace;background:#eef1e9;padding:10px;border-radius:8px}details summary{cursor:pointer;font-weight:600}details[open] summary{margin-bottom:12px}.row{display:flex;align-items:center;justify-content:space-between;gap:14px}.text-link{font-size:13px}.footer-note{margin-top:25px;font-size:12px;color:var(--muted)}@media(min-width:700px){main{padding:30px 28px 110px}.preview img{width:170px}.modules-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.choice{margin:0}}@media(max-width:360px){main{padding:20px 14px 100px}.card{padding:16px}.preview{gap:14px}.grid{gap:10px}.button,button{padding:10px 12px}h1{font-size:27px}}
'''
ICONS={
 'home':'<path d="M3 10 12 3l9 7v10H3Z"/><path d="M9 20v-7h6v7"/>',
 'modules':'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
 'calendar':'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v5m10-5v5M3 11h18m-13 5h2m4 0h2"/>',
 'todo':'<path d="m4 6 2 2 3-4m3 3h8M4 13h4m4 0h8M4 19h4m4 0h8"/>',
 'settings':'<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
}
def icon(name): return '<svg viewBox="0 0 24 24" aria-hidden="true">'+ICONS.get(name,ICONS['modules'])+'</svg>'
def nav(prefix,active):
    return '<nav class="nav" aria-label="主导航">'+''.join('<a '+('class="active" aria-current="page" ' if key==active else '')+'href="'+prefix+path+'">'+icon(key)+'<span>'+label+'</span></a>' for key,path,label in [('home','/manage','面板'),('modules','/modules','模块'),('calendar','/','日程'),('todo','/todos','待办'),('settings','/settings','设置')])+'</nav>'
def head_meta(prefix):
    """让手机能把管理页加到主屏，省掉每次输入带 token 的长地址。"""
    return ('<meta name="theme-color" content="#255b47">'
            '<meta name="apple-mobile-web-app-capable" content="yes">'
            '<meta name="mobile-web-app-capable" content="yes">'
            '<meta name="apple-mobile-web-app-status-bar-style" content="default">'
            '<meta name="apple-mobile-web-app-title" content="Kindle Desk">'
            '<link rel="manifest" href="'+prefix+'/manifest.json">'
            '<link rel="apple-touch-icon" href="'+prefix+'/icon-180.png">')
def shell(title,body,prefix,active='home',message='',meta=''):
    top='<div class="masthead"><a class="brand" href="'+prefix+'/manage">Kindle Desk</a><span class="badge">本地管理</span></div>'
    if message: top+='<div class="notice" role="status">'+e(message)+'</div>'
    doc=pages.layout(title,top+body+nav(prefix,active),head_meta(prefix)+meta+'<script src="'+prefix+'/manager.js" defer></script>')
    return doc.decode('utf-8').replace('</head>','<style>'+CSS+'</style></head>').encode('utf-8')
def wrap_legacy(payload,prefix,active):
    text=payload.decode('utf-8').replace('</head>','<style>'+CSS+'</style></head>')
    text=text.replace('<main>','<main><div class="masthead"><a class="brand" href="'+prefix+'/manage">Kindle Desk</a><span class="badge">本地管理</span></div>',1)
    return text.replace('</main>',nav(prefix,active)+'</main>').encode('utf-8')
def form(prefix,csrf,revision,action):
    return '<form method="post" action="'+prefix+'/manage-action">'+pages.hidden('csrf',csrf)+pages.hidden('revision',revision)+pages.hidden('action',action)
def field(name,label,value,kind='text',extra='',uid=''):
    # 同一页可能有多个同名输入（每条记录的编辑表单各一套），id 要能区分，
    # 否则 label 的 for 全部指向第一个，点标签跳错框。
    identity=uid or name
    return '<label for="'+identity+'">'+label+'</label><input id="'+identity+'" name="'+name+'" type="'+kind+'" value="'+e(str(value),quote=True)+'" '+extra+'>'
def select(name,label,value,options):
    return '<label for="'+name+'">'+label+'</label><select id="'+name+'" name="'+name+'">'+''.join('<option value="'+e(str(key),quote=True)+'"'+(' selected' if str(key)==str(value) else '')+'>'+e(title)+'</option>' for key,title in options)+'</select>'
def dated(value):
    value=modules.stamp(value)
    return datetime.fromtimestamp(value,TZ).strftime('%m-%d %H:%M') if value else '尚未同步'

def home(app,prefix,message=''):
    config=app.store.read(); panel=app.panel_view(config); battery=app.state.get('battery')
    wifi,_,_,_=app.wifi_view()
    body='<div class="intro"><div class="eyebrow">YOUR KINDLE, AT A GLANCE</div><h1>我的桌面看板</h1><p class="muted">管理日程与待办，选择你想看的内容。</p></div>'
    stamp=str(int(time.time()))
    body+='<section class="card preview"><a href="'+prefix+'/frame.png?t='+stamp+'" target="_blank" rel="noopener"><img src="'+prefix+'/frame.png?t='+stamp+'" alt="Kindle 当前画面"></a><div><span class="badge">'+e('待机中' if app.standby.is_set() else '正在显示')+'</span><h2 style="margin-top:15px">'+e(panel['title'])+'</h2><p class="muted">'+(str(battery)+'% 电量' if battery is not None else '电量暂未读取')+'</p>'
    body+='<div class="card-actions"><a class="button" href="'+prefix+'/modules">更换模块</a>'+form(prefix,app.csrf,config['revision'],'refresh')+pages.hidden('back','manage')+'<button class="secondary">刷新看板</button></form></div>'
    body+='<p class="muted" style="margin-top:10px">点图片可看大图；时间戳保证每次都取最新画面。</p></div></section>'
    pending=sum(not row.get('done') for row in config['todos'])
    body+='<div class="grid"><a class="card" href="'+prefix+'/" style="text-decoration:none"><div class="muted">已保存日程</div><div class="metric">'+str(len(config['events']))+'</div></a><a class="card" href="'+prefix+'/todos" style="text-decoration:none"><div class="muted">未完成待办</div><div class="metric">'+str(pending)+'</div></a></div>'
    items=countdowns.ordered(config.get('countdowns'))
    nearest=('<span class="muted">最近 · '+e(items[0]['title'])+' '+e(countdowns.label(items[0]['days']))+'</span>') if items else '<span class="muted">还没有倒数日，加一个纪念日或截止日期</span>'
    feeds_rows=app.modules.feeds()
    feed_note=('<span class="muted">'+e('、'.join(row['name'] for row in feeds_rows[:2]))+('…' if len(feeds_rows)>2 else '')+' 共 '+str(len(feeds_rows))+' 个源</span>') if feeds_rows else '<span class="muted">添加常看的博客、周刊或社区</span>'
    body+='<section class="card"><h2>我的内容</h2>'
    body+='<div class="row edit-row"><div><strong>倒数日</strong><div>'+nearest+'</div></div><a class="button secondary" href="'+prefix+'/countdowns">管理</a></div>'
    body+='<div class="row edit-row"><div><strong>RSS 订阅</strong><div>'+feed_note+'</div></div><a class="button secondary" href="'+prefix+'/feeds">管理</a></div>'
    body+='</section>'
    home_state=app.state.get('home') or {}
    home_readings=[]
    if home_state.get('configured') is not False:
        for key,label,unit in ha.FIELDS:
            row=(home_state.get('values') or {}).get(key) or {}
            if row.get('ok'): home_readings.append('<span>'+e(label+' '+ha.fmt(key,row.get('value'))+str(row.get('unit') or ''))+'</span>')
    home_note=('<div class="readings">'+''.join(home_readings)+'</div>') if home_readings else '<p class="muted">接入 Home Assistant 的温度、湿度与空气质量</p>'
    body+='<section class="card"><div class="row"><h2>室内环境</h2><span class="badge">'+('已连接' if home_state.get('configured') else '未连接')+'</span></div>'+home_note
    if home_state.get('error'): body+='<p class="notice error">'+e(home_state['error'])+'</p>'
    body+='<a class="button secondary" href="'+prefix+'/settings#ha">配置 Home Assistant</a></section>'
    body+='<section class="card"><div class="row"><div><h2>一张图片，一种心情</h2><p class="muted">照片、插画、信息卡，都可以留在墨水屏上。</p></div>'+icon('modules')+'</div><a class="button secondary" href="'+prefix+'/photos">管理图片</a></section>'
    body+='<section class="card"><div class="row"><h2>设备</h2><span class="badge">'+('已连接' if wifi.get('connected') else '未连接' if wifi.get('enabled') else '已关闭' if wifi.get('enabled') is False else '读取中')+'</span></div>'
    body+='<p class="metric network-name">'+e(wifi.get('ssid') or '网络名称暂未读取')+'</p><p class="muted">设备地址 · '+e(app.address or wifi.get('address') or '暂未读取')+'</p>'
    body+='<p class="muted">天气城市、刷新频率、自动待机、夜间熄屏与系统休眠都在设置里。</p>'
    body+='<div class="card-actions"><a class="button secondary" href="'+prefix+'/settings">打开设置</a>'+form(prefix,app.csrf,config['revision'],'standby')+pages.hidden('back','manage')+'<button class="secondary">立即待机</button></form></div>'
    body+='</section><p class="footer-note">修改保存在 Kindle 本机。同一 Wi-Fi 下可管理；设备休眠断网或连接 USB 时，请先唤醒并拔线。</p>'
    return shell('Kindle Desk · 我的面板',body,prefix,'home',message)

def countdowns_page(app,prefix,message=''):
    config=app.store.read(); items=countdowns.ordered(config.get('countdowns'))
    body='<div class="intro"><div class="eyebrow">DAYS TO REMEMBER</div><h1>倒数日</h1><p class="muted">纪念日、截止日期、旅行出发，都可以放在墨水屏上天天看。</p></div>'
    if items:
        body+='<section class="card"><h2>已保存</h2>'
        for item in items:
            body+='<div class="edit-row"><div class="row"><div><strong>'+e(item['title'])+'</strong><div class="muted">'+e(item['date'])+((' · '+e(item['note'])) if item.get('note') else '')+'</div></div><span class="badge">'+e(countdowns.label(item['days']))+'</span></div>'
            uid='c'+item['id']+'_'
            body+='<details class="act"><summary>编辑</summary>'+form(prefix,app.csrf,config['revision'],'countdown_save')+pages.hidden('id',item['id'])
            body+=field('title','名称',item['title'],extra='maxlength="40" required',uid=uid+'title')
            body+=field('date','日期',item['date'],kind='date',extra='required',uid=uid+'date')
            body+=field('note','备注（可选）',item.get('note',''),extra='maxlength="60"',uid=uid+'note')
            body+='<button type="submit">保存修改</button></form></details>'
            body+='<details class="act"><summary class="danger">删除</summary>'+form(prefix,app.csrf,config['revision'],'countdown_delete')+pages.hidden('id',item['id'])+'<p class="muted">删除后无法恢复。</p><button class="danger" type="submit">确认删除</button></form></details>'
            body+='</div>'
        body+='</section>'
    body+=form(prefix,app.csrf,config['revision'],'countdown_save')+'<section class="card"><h2>添加一个</h2>'
    body+=field('title','名称','',extra='maxlength="40" placeholder="项目上线 / 妈妈生日"')
    body+=field('date','日期','',kind='date')
    body+=field('note','备注（可选）','',extra='maxlength="60" placeholder="需要准备的东西"')
    body+='<p class="muted">最多保存 12 个；日期填过去的会显示「已过 N 天」。</p><button type="submit">保存倒数日</button></section></form>'
    body+='<p class="footer-note">保存后 Kindle 会自动刷新；待机画面左下角也会显示最近一个倒数日。</p>'
    return shell('Kindle Desk · 倒数日',body,prefix,'modules',message)

def feeds_page(app,prefix,message=''):
    config=app.store.read(); rows=app.modules.feeds()
    body='<div class="intro"><div class="eyebrow">YOUR OWN SOURCES</div><h1>RSS 订阅</h1><p class="muted">把常看的博客、周刊、社区拉到墨水屏上，最多 8 个源。</p></div>'
    if rows:
        body+='<section class="card"><h2>已添加</h2>'
        for row in rows:
            uid='f'+row['id']+'_'
            body+='<div class="edit-row"><strong>'+e(row['name'])+'</strong><div class="code">'+e(row['url'])+'</div>'
            body+='<details class="act"><summary>编辑</summary>'+form(prefix,app.csrf,config['revision'],'feed_save')+pages.hidden('id',row['id'])
            body+=field('name','名称',row['name'],extra='maxlength="40"',uid=uid+'name')
            body+=field('url','订阅地址',row['url'],extra='maxlength="300" required',uid=uid+'url')
            body+='<button type="submit">保存修改</button></form></details>'
            body+='<details class="act"><summary class="danger">删除</summary>'+form(prefix,app.csrf,config['revision'],'feed_delete')+pages.hidden('id',row['id'])+'<p class="muted">删除后无法恢复。</p><button class="danger" type="submit">确认删除</button></form></details>'
            body+='</div>'
        body+='</section>'
    else:
        body+='<div class="notice">还没有订阅源。常见可直接用：少数派 https://sspai.com/feed、阮一峰周刊 https://www.ruanyifeng.com/blog/atom.xml。</div>'
    body+=form(prefix,app.csrf,config['revision'],'feed_save')+'<section class="card"><h2>添加订阅</h2>'
    body+=field('name','名称（可选）','',extra='maxlength="40" placeholder="少数派"')
    body+=field('url','订阅地址','',extra='maxlength="300" placeholder="https://sspai.com/feed"')
    body+='<p class="muted">支持 RSS 2.0 与 Atom；只读取标题、摘要和链接，不打开原文。</p><button type="submit">保存订阅</button></section></form>'
    body+='<p class="footer-note">保存后会自动抓取一次；首页把任意位置设成「RSS 订阅」即可显示。</p>'
    return shell('Kindle Desk · RSS 订阅',body,prefix,'modules',message)

def module_page(app,prefix,message=''):
    config=app.store.read(); settings=config['settings']; panel=app.panel_view(config)
    body='<div class="intro"><div class="eyebrow">MAKE IT YOURS</div><h1>选择中间模块</h1><p class="muted">更换中间区域，天气、待办和日程照常保留。</p></div>'
    body+=form(prefix,app.csrf,config['revision'],'module')+'<div class="modules-grid">'
    for key,title,description,_ in modules.CATALOG:
        body+='<label class="choice"><input type="radio" name="panel_module" value="'+key+'"'+(' checked' if key==modules.selected(config) else '')+'><span><strong>'+e(title)+'</strong><small>'+e(description)+'</small></span></label>'
    body+='</div>'+select('module_interval','联网模块自动更新',settings['module_interval'],[(15,'每 15 分钟'),(30,'每 30 分钟'),(60,'每小时')])+'<p class="muted">仅更新选中的模块；金融资讯每小时更新。Codex 由电脑推送，图片不联网。</p><button type="submit">保存模块</button></form>'
    body+='<section class="card"><div class="row"><h2>当前模块</h2><span class="badge">'+e(panel['title'])+'</span></div><p class="muted">数据时间 · '+dated(panel.get('checked_at'))+'</p>'
    if panel.get('error'): body+='<p class="notice error">'+e(panel['error'])+'</p>'
    if panel['kind']=='usage':
        for key,title in (('deepseek','DeepSeek'),('codex','Codex')):
            account=panel.get('accounts',{}).get(key,{})
            body+='<p class="muted">'+title+' · '+dated(account.get('checked_at'))+'</p>'
            if account.get('error'): body+='<p class="notice error">'+e(account['error'])+'</p>'
    if panel['kind']!='photo':
        body+=form(prefix,app.csrf,config['revision'],'refresh')+'<button class="secondary">'+('更新 DeepSeek 余额' if panel['kind']=='usage' else '立即更新')+'</button></form>'
    body+='</section><section class="card"><h2>Codex 额度</h2><p class="muted">电脑读取已登录账号的额度，并把用量数字同步到 Kindle。电脑离线时显示最后同步时间，不会假装实时更新。</p>'
    for row in app.modules.cache.get('codex',{}).get('windows',[]):
        body+='<p>'+e(row['label']+' · '+row['period'])+'<br><strong>剩余 '+str(row['remaining'])+'%</strong> · 已用 '+str(row['used'])+'%</p><div class="progress"><span style="width:'+str(row['remaining'])+'%"></span></div>'
    body+='<p class="muted">同步助手：codex_usage_sync.py。只传额度，不传登录凭证。</p><details><summary>查看电脑连接地址</summary><p class="muted">在助手中填写当前浏览器地址即可。每次只同步需点击一次，连续同步可保持助手运行。</p></details></section>'
    body+='<section class="card"><h2>DeepSeek API 余额</h2><p class="muted">读取可用余额、赠送余额和充值余额。此接口不提供 Token 消耗总量。</p>'
    has_key=bool(app.modules.credentials().get('deepseek_key'))
    body+='<p><span class="badge">'+('已配置密钥' if has_key else '尚未配置')+'</span></p>'+form(prefix,app.csrf,config['revision'],'deepseek_key')
    body+=field('api_key','API Key · 仅保存在 Kindle', '', 'password','autocomplete="new-password" maxlength="256" required placeholder="'+('填写新密钥以替换' if has_key else 'sk-…')+'"')+'<button>保存密钥</button></form>'
    if has_key: body+=form(prefix,app.csrf,config['revision'],'remove_deepseek_key')+'<button class="danger">移除密钥</button></form>'
    body+='</section><a class="button secondary" href="'+prefix+'/photos">管理模块图片</a>'
    return shell('选择模块 · Kindle Desk',body,prefix,'modules',message)

def setting_card(app,prefix,config,inner,save_label,anchor=''):
    """一张卡片就是一个表单。改哪块存哪块，不必滑到页尾找唯一的保存按钮。

    anchor 是这张卡的锚点：提交后跳回 /settings#锚点，浏览器滚回这张卡并高亮一下，
    用户不会在几百像素深的页面里丢位置。
    """
    return (form(prefix,app.csrf,config['revision'],'settings')
            +(pages.hidden('card',anchor) if anchor else '')
            +'<section class="card"'+(' id="'+anchor+'"' if anchor else '')+'>'+inner
            +'<button type="submit">'+save_label+'</button></section></form>')

def settings_page(app,prefix,message=''):
    config=app.store.read(); settings=config['settings']; wifi,networks,busy,wifi_message=app.wifi_view()
    body='<div class="intro"><div class="eyebrow">A QUIETER DESK</div><h1>面板设置</h1><p class="muted">每张卡片单独保存，改哪块点哪块，不用滑到底部。</p></div>'
    chips=(('time','时间与天气'),('display','待机显示'),('night','夜间'),('quote','每日一句'),('poetry','今日诗词'),('anthology','整首诗词'),('layout','首页布局'),('news','资讯来源'),('ha','传感器'),('wifi','Wi-Fi'),('status','设备'))
    body+='<nav class="section-nav" aria-label="设置分区">'+''.join('<a href="#'+key+'">'+label+'</a>' for key,label in chips)+'</nav>'
    inner='<h2>天气与时间</h2>'+field('city','天气城市 · 留空按网络定位',config.get('city',''),extra='maxlength="80" placeholder="自动定位"')+select('time_format','时间格式',settings['time_format'],[('24','24 小时'),('12','12 小时')])+select('weather_interval','天气更新',settings['weather_interval'],[(15,'每 15 分钟'),(30,'每 30 分钟'),(60,'每小时')])
    body+=setting_card(app,prefix,config,inner,'保存时间设置','time')
    shown_rows=(('calendar','日历','整月格子，今天加重'),('quote','每日一句','名言或诗词（可在上方单选）'),('agenda','今日及以后','待办里的日程列表'),('weather','天气','今明两天与当前温度'),('home','室内环境','温湿度、PM2.5 等传感器'))
    picks=''
    for key,name,hint in shown_rows:
        checked=' checked' if settings['standby_'+key] is True else ''
        picks+='<label><input type="checkbox" name="standby_shown" value="'+key+'"'+checked+'><span>'+e(name)+'<small>'+e(hint)+'</small></span></label>'
    inner='<h2>墨水屏与待机</h2>'+select('full_refresh','消除残影 · 完整刷新',settings['full_refresh'],[(5,'每 5 次变化'),(10,'每 10 次变化'),(20,'每 20 次变化'),(50,'每 50 次变化')])+select('idle_minutes','无操作自动待机',settings['idle_minutes'],[(0,'关闭自动待机'),(5,'5 分钟'),(15,'15 分钟'),(30,'30 分钟'),(60,'60 分钟')])+select('standby_wifi','待机时 Wi-Fi',int(settings['standby_wifi']),[(1,'关闭，唤醒时恢复'),(0,'保持当前设置')])+select('sleep_display','待机画面',settings['sleep_display'],[('calendar','日历版式 · 按下面勾选绘制'),('blocks','诗词版式 · 天气横带 + 大幅诗词'),('photo','选中的图片')])+select('standby_block_bottom','诗词版式 · 内容模块',settings['standby_block_bottom'],[(c,STANDBY_BLOCK_LABELS[c]) for c in STANDBY_BLOCK_CHOICES])+select('standby_quote_source','待机每日一句内容',settings['standby_quote_source'],[('follow','跟随每日一句设置'),('quote','仅名言 · 励志与哲学家'),('poem','仅诗词 · 整首诗词 / 今日诗词')])
    inner+='<label style="margin-top:16px">待机屏上显示 · 勾选即显示</label><input type="hidden" name="standby_shown_present" value="1"><div class="picks">'+picks+'</div>'
    inner+='<p class="muted">默认为日历、每日一句、待办、天气、室内环境全开。关掉日历后句子与日程会占满整屏；关掉每日一句则整块留给日历。「诗词版式」下日历/日程等勾选不再生效：日期头不变，天气横向铺一行（可在待机显示里关掉让诗更大），剩余空间全给内容模块（按上面下拉选择，默认当天的整首诗）；每日一句开关仍决定内容区是否显示诗词；诗竖排、放不下自动转横排。番茄钟计时中保持唤醒，系统深度休眠期间画面静止。</p><a href="'+prefix+'/photos">选择待机图片</a>'
    body+=setting_card(app,prefix,config,inner,'保存显示设置','display')
    inner='<h2>夜间自动熄屏</h2><p class="muted">到点自动进入待机，早上到时间自动回到看板。设备会随系统一起休眠，比整夜亮屏省电。</p>'+select('night_enabled','开关',int(settings['night_enabled']),[(1,'开启'),(0,'关闭')])+field('night_start','熄屏时间',settings['night_start'],kind='time')+field('night_end','回到看板时间',settings['night_end'],kind='time')+'<p class="muted">夜间被手动唤醒后，会先给 10 分钟再判断，不会刚点两下就睡回去。</p>'
    body+=setting_card(app,prefix,config,inner,'保存夜间设置','night')
    chosen_authors=[part for part in str(settings.get('quote_authors') or '').split(',') if part]
    sources=quotes.enabled_sources(settings)
    today_text,today_author=quotes.quote_of_day(datetime.now(TZ).date(),sources,chosen_authors,())
    inner='<h2>每日一句</h2><p class="muted">待机屏和看板顶部的那一句。同一天始终同一句，过零点自动换。下面勾几个来源就轮着来、一天一换；一个都不勾按励志与哲理混合算，要整句不显示请用上面的「显示」。「整首诗词」是每天一首完整的诗，「今日诗词」联网取的只是一首诗里的一句。</p>'
    inner+=select('quote_enabled','显示',int(settings['quote_enabled']),[(1,'显示'),(0,'不显示')])
    inner+='<label style="margin-top:16px">内容来源 · 勾几个就轮着来</label>'
    inner+='<input type="hidden" name="quote_src_present" value="1"><div class="picks">'
    for key,label,_name,hint in quotes.SOURCES:
        checked=' checked' if settings.get(key) is True else ''
        inner+='<label><input type="checkbox" name="quote_src" value="'+e(key)+'"'+checked+'><span>'+e(label)+'<small>'+e(hint)+'</small></span></label>'
    inner+='</div><label style="margin-top:16px">哲学家 · 一个都不勾表示全部</label>'
    inner+='<input type="hidden" name="quote_authors_present" value="1"><div class="picks">'
    for key,name,book in quotes.author_names():
        inner+='<label><input type="checkbox" name="quote_authors" value="'+e(key)+'"'+(' checked' if key in chosen_authors else '')+'><span>'+e(name)+'<small>'+e(book)+'</small></span></label>'
    # 今天这一句：整首诗很长，卡片里只露第一行，全文在下面「整首诗词」卡片里。
    today_lines=today_text.split('\n')
    preview=today_lines[0]+('…' if len(today_lines)>1 else '')
    inner+='</div><p class="muted">今天：'+e(preview+(('　——'+today_author) if today_author else ''))+'</p>'
    body+=setting_card(app,prefix,config,inner,'保存每日一句','quote')
    cached=poetry.load(poetry.cache_path(app.data))
    today=datetime.now(TZ).date().isoformat()
    fresh=bool(cached) and cached.get('date')==today
    if not cached: status='还没有取过'
    elif fresh: status='今天的已取到'
    else: status='缓存是 '+cached['date']+' 的'
    body+='<section class="card" id="poetry"><div class="row"><h2>今日诗词 · 联网</h2><span class="badge">'+e(status)+'</span></div>'
    body+='<p class="muted">来源 v1.jinrishici.com，免令牌，每天只取一次。待机时不联网，所以屏上显示的是当天取到的那句；想换就点下面的按钮。</p>'
    if cached:
        body+='<p class="quote">'+e(cached['content'])+'</p>'
        body+='<p class="muted">'+e(poetry.label(cached)+(' · '+cached['category'] if cached.get('category') else ''))+'</p>'
    else:
        body+='<p class="notice">还没有缓存。在上面「内容来源」里勾上「今日诗词」后，Kindle 联网时会自动取一句。</p>'
    body+=form(prefix,app.csrf,config['revision'],'poetry_refresh')+pages.hidden('card','poetry')+'<button class="secondary" type="submit">换一句诗词</button></form>'
    body+='</section>'
    total=anthology.count()
    poem=anthology.pick(app.data,datetime.now(TZ)) if total else None
    body+='<section class="card" id="anthology"><div class="row"><h2>整首诗词 · 离线</h2><span class="badge">'+e('共 %d 首'%total if total else '词库读不到')+'</span></div>'
    body+='<p class="muted">随程序自带的唐诗三百首、宋词三百首，按日期每天一首、整首显示，不联网。诗长的时候待机屏上的天气会自动让位，不会砍掉半首；「换一首」只在当天有效，明天回到按日期排的那首。</p>'
    if not poem:
        body+='<p class="notice">诗词库文件缺失或损坏，这一路暂时不可用；重新同步一次程序即可恢复。</p>'
    else:
        if 'anthology' not in sources:
            body+='<p class="notice">在上面「内容来源」里勾上「整首诗词」后，待机屏和看板顶部才会显示。</p>'
        poem_lines=poem['text'].split('\n')
        if len(poem_lines)>8:
            # 长诗不整首铺开（石鼓歌有 33 行，会把卡片撑到五屏）：露开头，其余折叠
            body+='<p style="white-space:pre-line">'+e('\n'.join(poem_lines[:4]))+'</p>'
            body+='<details class="poem-details"><summary>展开余下 '+str(len(poem_lines)-4)+' 行</summary><p style="white-space:pre-line">'+e('\n'.join(poem_lines[4:]))+'</p></details>'
        else:
            body+='<p style="white-space:pre-line">'+e(poem['text'])+'</p>'
        body+='<p class="muted">'+e(poem['label'])+' · 第 %d / %d 首'%(poem['index']+1,poem['total'])+(' · 今天已换过 %d 次'%poem['skipped'] if poem['skipped'] else '')+'</p>'
        body+=form(prefix,app.csrf,config['revision'],'anthology_next')+pages.hidden('card','anthology')+'<button class="secondary" type="submit">换一首</button></form>'
    body+='</section>'
    options=[(key,layout.LABELS[key]) for key in layout.MODULES]
    inner='<h2>首页布局</h2><p class="muted">四个位置可以放任意内容（天气、室内环境、待办、日程、倒数日、金融资讯、综合新闻、RSS、微博热搜、抖音热搜、AI 用量、我的图片）；同一项只能放一处，重复时只保留靠前的。想只留一两块，其余选「留空」。</p>'
    for key,label in (('slot_top_left','左上'),('slot_top_right','右上'),('slot_middle','中间'),('slot_bottom','底部')):
        inner+=select(key,label,settings[key],options)
    inner+='<p class="muted">完整视图（微博/抖音双列、额度、图片）放在「中间」时最完整；放在其它位置显示紧凑列表，点一下可看全屏。</p>'
    body+=setting_card(app,prefix,config,inner,'保存布局','layout')
    inner='<h2>新闻来源</h2><p class="muted">四个来源会合并成一条时间线，关掉不看的即可。华尔街见闻与东方财富只取 AI 相关，雪球取热帖，第一财经取要闻。</p>'
    for key,label in layout.NEWS_SOURCES:
        inner+=select(key,label,int(settings.get(key,True)),[(1,'开启'),(0,'关闭')])
    body+=setting_card(app,prefix,config,inner,'保存资讯来源','news')
    config_ha=app.home_config(); home_state=app.state.get('home') or {}
    readings=[]
    if home_state.get('configured') is not False:
        for key,label,unit in ha.FIELDS:
            row=(home_state.get('values') or {}).get(key) or {}
            if row.get('ok'): readings.append(label+' '+ha.fmt(key,row.get('value'))+str(row.get('unit') or ''))
    status=('已连接 · '+' · '.join(readings[:3])) if readings else ('已保存，暂无读数' if home_state.get('configured') else '尚未连接')
    body+='<section class="card" id="ha"><div class="row"><h2>室内环境 · Home Assistant</h2><span class="badge">'+e(status)+'</span></div>'
    body+='<p class="muted">只读取传感器，不会开关任何设备，数据只在你家局域网里。地址形如 http://192.168.2.10:8123；令牌在 HA 的「用户资料 → 安全 → 长期访问令牌」里生成。实体名可以留空，留空的项不会显示。</p>'
    if home_state.get('error'): body+='<p class="notice error">'+e(home_state['error'])+'</p>'
    body+=form(prefix,app.csrf,config['revision'],'ha_save')+pages.hidden('card','ha')
    body+=field('ha_url','HA 地址',config_ha['url'],extra='maxlength="120" placeholder="http://192.168.2.10:8123"')
    body+=field('ha_token','长期访问令牌 · 留空保持不变','','password','autocomplete="new-password" maxlength="512" placeholder="'+('已保存，留空不修改' if config_ha['token'] else 'eyJ0eXAiOiJKV1Qi…')+'"')
    for key,label,_ in ha.FIELDS:
        body+=field('ha_'+key,label+' 实体',config_ha['entities'].get(key,''),extra='maxlength="60" placeholder="sensor.living_room_'+key+'"')
    body+='<p class="muted">温度填 °C 类传感器，PM2.5 填 μg/m³，CO₂ 填 ppm；单位会按 HA 里的原始单位显示。</p><button type="submit">保存并读取</button></form>'
    if config_ha['url']:
        body+=form(prefix,app.csrf,config['revision'],'ha_clear')+pages.hidden('card','ha')+'<button class="danger" type="submit">断开并删除令牌</button></form>'
    body+='</section>'
    body+='<section class="card" id="wifi"><h2>Wi-Fi</h2><p>当前网络 · '+e(wifi.get('ssid') or '未连接')+'</p><p class="muted">'+e(wifi_message or wifi.get('message') or '')+'</p>'
    if app.wifi:
        body+=form(prefix,app.csrf,config['revision'],'wifi_scan')+pages.hidden('card','wifi')+'<button class="secondary"'+(' disabled' if busy else '')+'>扫描网络</button><a class="button secondary" href="'+prefix+'/settings">刷新状态</a></form>'
        if networks: body+='<p class="muted">附近网络：'+e(' / '.join(row.get('ssid','') for row in networks[:8]))+'</p>'
        body+=form(prefix,app.csrf,config['revision'],'wifi_connect')+pages.hidden('card','wifi')+field('ssid','网络名称 SSID','',extra='required maxlength="32" autocomplete="off"')+field('password','Wi-Fi 密码 · 开放网络留空','','password','autocomplete="new-password" maxlength="63"')+'<p class="muted">切换网络会断开本页，请让手机连接新网络后重新扫码。</p><button'+(' disabled' if busy else '')+'>连接网络</button></form>'
    else: body+='<p class="muted">电脑预览时不操作无线网络。</p>'
    body+='</section><section class="card" id="status"><h2>设备状态</h2><p class="muted">电源键通道：'+e(app.power.diagnostics()['backend'] if app.power else '待设备启动')+'</p>'+form(prefix,app.csrf,config['revision'],'standby')+pages.hidden('card','status')+'<button class="secondary">立即待机</button></form><p class="muted">待机会断开连接，之后按 Kindle 电源键唤醒。</p></section>'
    return shell('设置 · Kindle Desk',body,prefix,'settings',message)

def photos_page(app,prefix,message=''):
    config=app.store.read(); photos=app.modules.photos(); settings=config['settings']
    body='<div class="intro"><div class="eyebrow">MEMORIES IN INK</div><h1>我的图片库</h1><p class="muted">最多 12 张。上传后自动转灰度并适配屏幕。</p></div>'
    body+='<section class="card"><h2>添加图片</h2><form id="photo-upload" data-endpoint="'+prefix+'/photo-upload" data-csrf="'+app.csrf+'" data-return="'+prefix+'/photos"><label for="photo-file">选择 JPG、PNG 或 WebP</label><input id="photo-file" type="file" accept="image/jpeg,image/png,image/webp" required><p class="muted">手机会先缩小图片；原图不会被修改。</p><button type="submit" disabled>上传图片</button><p id="upload-status" role="status" class="muted"></p></form><noscript>图片上传需要启用浏览器 JavaScript。</noscript></section>'
    body+='<div class="row section"><h2>我的图片</h2><span class="muted">'+str(len(photos))+' / 12</span></div><div class="grid">'
    for item in photos:
        identity=item['id']; using=[]
        if settings['panel_photo']==identity: using.append('面板图片')
        if settings['standby_photo']==identity: using.append('待机图片')
        body+='<section class="card photo-card"><img class="photo" src="'+prefix+'/photos/'+identity+'.png" alt="'+e(item['name'],quote=True)+'"><h3>'+e(item['name'])+'</h3><p class="muted">'+e(' · '.join(using) or '未使用')+'</p>'
        for target,label in [('panel','用于中间区域'),('standby','用于待机')]:
            body+=form(prefix,app.csrf,config['revision'],'photo_select')+pages.hidden('id',identity)+pages.hidden('target',target)+'<button class="secondary">'+label+'</button></form>'
        if not using:
            body+='<details><summary class="muted">删除图片</summary>'+form(prefix,app.csrf,config['revision'],'photo_delete')+pages.hidden('id',identity)+'<button class="danger">确认删除</button></form></details>'
        body+='</section>'
    body+='</div>'
    if not photos: body+='<p class="muted">还没有图片，从上方添加第一张吧。</p>'
    body+='<a class="button secondary" href="'+prefix+'/modules">返回模块设置</a>'
    return shell('图片库 · Kindle Desk',body,prefix,'modules',message)

SCRIPT=r'''"use strict";
// 提交瞬间禁用按钮：本地局域网虽然快，连点两下仍会撞上修订号冲突。
document.addEventListener('submit',event=>{
 const button=event.submitter||event.target.querySelector('button[type=submit],button:not([type])');
 if(button) setTimeout(()=>{button.disabled=true;},0);
},{capture:true});
// 设置页的分区导航：滚动时高亮当前所在分区。
const chipNav=document.querySelector('.section-nav');
if(chipNav){
 const links=[...chipNav.querySelectorAll('a')];
 const sections=links.map(a=>document.getElementById(decodeURIComponent(a.getAttribute('href').slice(1)))).filter(Boolean);
 const paint=()=>{
  const y=window.scrollY+90; let current=sections[0];
  for(const section of sections){ if(section.offsetTop<=y) current=section; }
  links.forEach(a=>a.classList.toggle('active',current && a.getAttribute('href')==='#'+current.id));
 };
 document.addEventListener('scroll',paint,{passive:true}); paint();
}
const upload=document.getElementById('photo-upload');
if(upload) upload.addEventListener('submit',async event=>{
 event.preventDefault(); const button=upload.querySelector('button');const status=document.getElementById('upload-status');
 const file=document.getElementById('photo-file').files[0];if(!file)return;
 button.disabled=true;status.textContent='正在处理图片…';let url;
 try{
  if(file.size>30*1024*1024)throw Error('原图太大，请选择小于 30 MB 的图片。');
  if(!['image/png','image/jpeg','image/webp'].includes(file.type))throw Error('请选择 JPG、PNG 或 WebP。');
  url=URL.createObjectURL(file);const image=new Image();image.src=url;await image.decode();
  const ratio=Math.min(1,1200/image.width,1600/image.height);const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(image.width*ratio));canvas.height=Math.max(1,Math.round(image.height*ratio));
  const ctx=canvas.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(image,0,0,canvas.width,canvas.height);
  const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.9));if(!blob)throw Error('无法处理这张图片。');
  status.textContent='正在传到 Kindle…';
  const response=await fetch(upload.dataset.endpoint,{method:'POST',headers:{'Content-Type':'application/octet-stream','X-CSRF-Token':upload.dataset.csrf,'X-Photo-Name':encodeURIComponent(file.name)},body:blob});
  const result=await response.json();if(!response.ok)throw Error(result.error||'上传未完成。');
  location.assign(upload.dataset.return+'?message='+encodeURIComponent('图片已保存，选择用途即可显示。'));
 }catch(error){status.textContent=error.message||'连接已断开，请唤醒 Kindle 后重试。';status.className='notice error';}
 finally{button.disabled=false;if(url)URL.revokeObjectURL(url);}
});
if(upload) upload.querySelector('button').disabled=false;
'''
