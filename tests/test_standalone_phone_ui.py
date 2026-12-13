"""手机面板 UI 优化项的回归：保存后跳回原卡片、设置分区导航、长诗折叠、提交防双击。"""
import copy,shutil,sys,tempfile,unittest,urllib.parse,urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kindle-standalone'))
os_names=__import__('os').environ.setdefault('KINDLE_SCREEN','1072x1436')
import app,anthology,phone
from store import atomic_json


def build_server():
    root=Path(tempfile.mkdtemp()); (root/'data').mkdir()
    atomic_json(root/'data/agenda.json',
                dict(token='c'*32,revision=0,city='北京',events=[],todos=[],countdowns=[],settings={}))
    application=app.Application(root)
    server=ThreadingHTTPServer(('127.0.0.1',0),application.handler())
    threading=__import__('threading')
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return root,application,server,'http://127.0.0.1:%d'%server.server_address[1]


class PanelUITests(unittest.TestCase):
    def setUp(self):
        self.root,self.application_,self.server,self.base=build_server()
        self.prefix='/'+self.application_.token
        self.addCleanup(shutil.rmtree,self.root,True)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)

    def get(self,path):
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(self.base+self.prefix+path,timeout=10) as response:
            return response.status,response.read().decode('utf-8')

    def post(self,values):
        payload=dict(csrf=self.application_.csrf,revision=str(self.application_.store.read()['revision']))
        payload.update(values)
        request=urllib.request.Request(self.base+self.prefix+'/manage-action',data=urllib.parse.urlencode(payload).encode(),
                                       method='POST')
        # 不跟随重定向：要断言的就是 303 之后的 Location
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs): return None
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
        try:
            with opener.open(request,timeout=10) as response:
                return response.status,response.headers.get('Location','')
        except urllib.error.HTTPError as error:
            return error.code,error.headers.get('Location','')

    def test_settings_has_section_nav_and_card_anchors(self):
        status,html=self.get('/settings')
        self.assertEqual(status,200)
        self.assertIn('class="section-nav"',html,'设置页应有粘性分区导航')
        for anchor,label in (('time','时间与天气'),('display','待机显示'),('quote','每日一句'),
                             ('anthology','整首诗词'),('ha','传感器'),('wifi','Wi-Fi')):
            self.assertIn('href="#%s">%s<'%(anchor,label),html,'分区导航缺 %s'%anchor)
            self.assertIn('id="%s"'%anchor,html,'设置页缺锚点卡片 %s'%anchor)
        self.assertIn('name="card" value="display"',html,'卡片表单应带上锚点字段')

    def test_long_poem_collapses_in_the_anthology_card(self):
        author,text=next((row[1],row[2]) for row in anthology.load() if row[0]=='石鼓歌')
        hit=dict(title='石鼓歌',author=author,text=text,label=author+'《石鼓歌》',index=0,total=635,skipped=0)
        with patch.object(anthology,'pick',return_value=hit),patch.object(anthology,'count',return_value=635):
            html=self.get('/settings')[1]
        self.assertIn('展开余下 29 行',html,'33 行的长诗应折叠')
        head,tail=html.split('展开余下',1)
        self.assertIn('张生手持石鼓文',head,'折叠后开头要露前几行')
        self.assertNotIn('石鼓之歌止于此',head,'开头不该带出整首')
        self.assertIn('石鼓之歌止于此',tail,'完整诗在折叠区里，一字不少')
        short=dict(hit,text='白日依山尽，黄河入海流。\n欲穷千里目，更上一层楼。',label=author+'《登鹳雀楼》')
        with patch.object(anthology,'pick',return_value=short),patch.object(anthology,'count',return_value=635):
            html=self.get('/settings')[1]
        self.assertNotIn('展开余下',html,'短诗不该出现折叠')

    def test_save_redirects_back_to_the_card(self):
        status,location=self.post(dict(action='settings',time_format='12',card='display'))
        self.assertEqual(status,303,status)
        self.assertTrue(location.endswith('#display'),'保存后应跳回原卡片：%r'%location)
        status,location=self.post(dict(action='settings',time_format='24',card='../../evil'))
        self.assertEqual(status,303)
        self.assertNotIn('evil',location,'非法锚点不能进跳转地址')

    def test_manager_js_guards_submit_and_highlights_sections(self):
        status,js=self.get('/manager.js')
        self.assertEqual(status,200)
        self.assertIn("addEventListener('submit'",js,'manager.js 应有提交防双击')
        self.assertIn('section-nav',js,'manager.js 应有分区滚动高亮')

    def test_legacy_pages_drop_the_duplicate_buttons(self):
        for path,active in (('/','calendar'),('/todos','todo')):
            status,html=self.get(path)
            self.assertEqual(status,200)
            self.assertNotIn('返回看板',html,'旧按钮应由导航覆盖：%s'%path)
            self.assertIn('本地管理',html,'旧页面仍要包上面板外壳：%s'%path)


if __name__=='__main__': unittest.main()
