"""室内环境模块的冒烟测试：本地假 HA 服务器 + 真实出帧 + 点击命中。"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault('KINDLE_SCREEN', '1072x1436')

import app as application
import homeassistant as ha
import renderer as ui
from store import atomic_json

TOKEN = 'test-token-0123456789abcdef'
STATES = {
    'sensor.living_temperature': ('24.6', {'unit_of_measurement': '°C', 'friendly_name': '客厅温度'}),
    'sensor.living_humidity': ('52', {'unit_of_measurement': '%', 'friendly_name': '客厅湿度'}),
    'sensor.living_pm25': ('12', {'unit_of_measurement': 'μg/m³', 'friendly_name': '客厅 PM2.5'}),
    'sensor.living_co2': ('780', {'unit_of_measurement': 'ppm', 'friendly_name': '客厅 CO₂'}),
    'sensor.living_voc': ('0.31', {'unit_of_measurement': 'mg/m³', 'friendly_name': '客厅 VOC'}),
    'sensor.broken': ('unavailable', {'unit_of_measurement': '°C'}),
}


class FakeHA(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get('Authorization') != 'Bearer ' + TOKEN:
            self.send_response(401); self.end_headers(); return
        entity = self.path.rsplit('/api/states/', 1)[-1]
        if entity not in STATES:
            self.send_response(404); self.end_headers(); return
        state, attributes = STATES[entity]
        body = json.dumps({'entity_id': entity, 'state': state, 'attributes': attributes}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), FakeHA)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, 'http://127.0.0.1:%d' % server.server_address[1]


def fixture(settings):
    today = ui.now().date()
    return dict(token='c' * 32, revision=0, city='北京', events=[], todos=[],
                settings=settings)


def build(settings):
    root = Path(tempfile.mkdtemp())
    (root / 'data').mkdir()
    atomic_json(root / 'data' / 'agenda.json', fixture(settings))
    return application.Application(root), root


def install(root, base, entities):
    ha.save_config(root / 'data' / 'home.json', base, TOKEN, entities)


CASES = [
    ('L室内环境', dict(slot_top_left='home', slot_top_right='weather', slot_middle='news', slot_bottom='agenda')),
    ('M室内通栏', dict(slot_top_left='home', slot_top_right='off', slot_middle='news', slot_bottom='agenda')),
    ('N室内底部', dict(slot_top_left='weather', slot_top_right='todo', slot_middle='news', slot_bottom='home')),
]


def main():
    (HERE / 'out').mkdir(parents=True, exist_ok=True)
    server, base = start_server()
    entities = dict(temp='sensor.living_temperature', humidity='sensor.living_humidity',
                    pm25='sensor.living_pm25', co2='sensor.living_co2', voc='sensor.living_voc')

    # 1. 客户端本身
    config = ha.defaults()
    config.update(url=ha.clean_url(base), token=TOKEN, entities=entities)
    assert ha.clean_url('192.168.2.10:8123') == 'http://192.168.2.10:8123', ha.clean_url('192.168.2.10:8123')
    result = ha.fetch(config)
    assert result['error'] == '', result['error']
    assert ha.fmt('temp', result['values']['temp']['value']) == '24.6'
    assert result['values']['co2']['unit'] == 'ppm'
    print('1 读取 5 个传感器 OK：', {k: ha.fmt(k, v['value']) + v['unit'] for k, v in result['values'].items()})

    # 2. 错误路径
    bad = dict(config, token='wrong-token-wrong-token')
    try:
        ha.fetch(bad); raise AssertionError('错误令牌应该失败')
    except ValueError as error:
        assert '令牌' in str(error) or '没读到' in str(error), error
        print('2 错误令牌被拒绝 OK：', str(error)[:40])
    partial = dict(config, entities=dict(entities, co2='sensor.broken', voc='sensor.not_exist'))
    partial_result = ha.fetch(partial)
    assert '部分传感器不可用' in partial_result['error'], partial_result['error']
    assert partial_result['values']['co2']['ok'] is False
    print('3 部分失效仍出数 OK：', partial_result['error'])

    # 4. 分级
    assert ha.grade('pm25', 12) == '优' and ha.grade('pm25', 90) == '轻度污染'
    assert ha.grade('co2', 1600) == '闷，快开窗'
    assert ha.air_grade(result['values']) == '优'
    print('4 AQI/CO₂ 分级 OK')

    # 5. 未配置 / 已配置出帧
    for label, settings in CASES:
        a, root = build(dict(settings))
        image = a.frame(capture=True)
        image.save(HERE / 'out' / ('not-configured-%s.png' % label[0]))
        assert a.state['home']['configured'] is False
        install(root, base, entities)
        a.state['home']['configured'] = True
        a.update_home()
        assert a.state['home']['configured'] is True and a.state['home']['error'] == ''
        image = a.frame(capture=True)
        image.save(HERE / 'out' / ('home-%s.png' % label[0]))
        plan = [(k, m) for k, m, b, w in ui.layout.slots(a.preferences())]
        module, box, wide = ui.layout.module_at(a.preferences(), 'top_left' if plan[0][0] == 'top_left' else plan[0][0])
        hit = a.tap_action((box[0] + box[2]) // 2, (box[1] + box[3]) // 2 - 60)
        print('5 %s 出帧 OK  槽位=%s  点击=%s' % (label, plan, hit))
        if module == 'home':
            assert hit == 'home', hit
            a.handle_action(hit)
            assert a.mode == 'home', a.mode
            a.frame(capture=True).save(HERE / 'out' / ('home-detail-%s.png' % label[0]))
            assert a.tap_action(300, 750) == 'refresh_home'
            assert a.tap_action(100, 750) == 'dashboard'
            a.handle_action('refresh_home')
            print('   详情页 + 刷新按钮 OK')

    # 5b. 只配温度湿度：卡片不该出现「空气 --」，也不该留 PM2.5/CO2/VOC 空位
    a, root = build(dict(CASES[0][1]))
    install(root, base, dict(temp=entities['temp'], humidity=entities['humidity'],
                             pm25='', co2='', voc=''))
    a.state['home']['configured'] = True
    a.update_home()
    assert a.state['home']['error'] == '', a.state['home']['error']
    assert set(a.state['home']['values']) == {'temp', 'humidity'}, list(a.state['home']['values'])
    a.frame(capture=True).save(HERE / 'out' / 'home-only-th-L.png')
    print('5b 只配温湿度 出帧 OK：',
          {k: ha.fmt(k, v['value']) + v['unit'] for k, v in a.state['home']['values'].items()})

    # 6. 手机设置页能渲染出实体字段
    a, root = build(dict(CASES[0][1]))
    install(root, base, entities)
    html = __import__('phone').settings_page(a, '/x').decode('utf-8')
    for name in ('ha_url', 'ha_token', 'ha_temp', 'ha_humidity', 'ha_pm25', 'ha_co2', 'ha_voc'):
        assert 'name="' + name + '"' in html, name
    assert 'sensor.living_temperature' in html
    assert 'value="' + TOKEN + '"' not in html, '令牌不应该回填到页面'
    print('6 手机设置页字段 OK，令牌未回填')

    server.shutdown()
    print('OK 全部通过')


if __name__ == '__main__':
    main()
