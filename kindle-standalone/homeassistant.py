"""读本机 Home Assistant 的传感器状态。

只用标准库，只发 GET，不做任何写操作：看板永远不会去点亮灯或改空调。
地址与长期令牌保存在 data/home.json（0600），不进 agenda.json，
这样手机端读日程的接口不会顺带把令牌吐出来。
"""
import json, os, re, ssl, time, urllib.parse, urllib.request

MAX_BYTES = 96 * 1024
TIMEOUT = 6
# (键, 中文名, 默认单位)。顺序就是卡片和详情页的显示顺序。
FIELDS = (
    ('temp', '温度', '°'),
    ('humidity', '湿度', '%'),
    ('pm25', 'PM2.5', ''),
    ('co2', 'CO2', 'ppm'),
    ('voc', 'VOC', ''),
)
LABELS = {key: label for key, label, _ in FIELDS}
UNITS = {key: unit for key, _, unit in FIELDS}
ENTITY_RE = re.compile(r'^[a-z_]+\.[a-z0-9_]+$')
# 墨水屏字体没有下标数字，HA 里的 CO₂、PM₂.₅ 会画成方框，显示前统一换成普通数字。
SUBSCRIPT = str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')
# 友好名称里可能带 emoji 或箭头，墨水屏同样没有字形。
NOISE = re.compile('[\U0001F000-\U0001FAFF\u2190-\u21FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200d]')
HOST_RE = re.compile(r'^[A-Za-z0-9._-]+$')
SCHEME_RE = re.compile(r'^https?://', re.I)


def defaults():
    return dict(url='', token='', entities={key: '' for key, _, _ in FIELDS})


def clean_url(value):
    text = str(value or '').strip()
    if not text:
        return ''
    if not SCHEME_RE.match(text):
        text = 'http://' + text
    parts = urllib.parse.urlsplit(text)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('地址格式不对，示例：http://192.168.2.10:8123')
    if not HOST_RE.match(parts.hostname):
        raise ValueError('地址只能填 IP 或主机名，不要带路径和空格。')
    try:
        parts.port
    except ValueError:
        raise ValueError('端口必须是数字，示例：8123')
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip('/'), '', ''))


def clean_entity(value):
    text = str(value or '').strip().lower()
    if not text:
        return ''
    if not ENTITY_RE.match(text):
        raise ValueError('实体名形如 sensor.living_room_temperature')
    return text


def read_config(path):
    value = defaults()
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return value
    if not isinstance(raw, dict):
        return value
    try:
        value['url'] = clean_url(raw.get('url', ''))
    except ValueError:
        value['url'] = ''
    value['token'] = str(raw.get('token') or '')[:512]
    entities = raw.get('entities') if isinstance(raw.get('entities'), dict) else {}
    for key, _, _ in FIELDS:
        try:
            value['entities'][key] = clean_entity(entities.get(key, ''))
        except ValueError:
            value['entities'][key] = ''
    return value


def save_config(path, url, token, entities):
    value = dict(url=clean_url(url), token=str(token or '').strip()[:512], entities={})
    for key, _, _ in FIELDS:
        try:
            value['entities'][key] = clean_entity((entities or {}).get(key, ''))
        except ValueError:
            value['entities'][key] = ''
    if not value['url']:
        raise ValueError('请填写 Home Assistant 地址。')
    if len(value['token']) < 20:
        raise ValueError('长期访问令牌看起来不对，应该在「用户资料 → 安全」里生成。')
    if not any(value['entities'].values()):
        raise ValueError('至少填一个实体，例如 sensor.living_room_temperature。')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.flush()
        os.fsync(output.fileno())
    os.replace(str(temporary), str(path))
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass
    return value


def configured(config):
    return bool(config and config.get('url') and config.get('token')
                and any((config.get('entities') or {}).values()))


def _opener(scheme):
    # HA 就在局域网里，必须绕开 http_proxy/https_proxy。设备上若有代理环境变量，
    # urllib 会把发往 192.168.x 的请求丢给代理，结果是 502 而不是 401。
    handlers = [urllib.request.ProxyHandler({})]
    if scheme == 'https':
        # 局域网里自签名证书很常见。地址是用户自己填的本机 HA，这里不校验证书；
        # 令牌只会发往这一个地址，不会跟随跳转。
        context = ssl._create_unverified_context()
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers)


def clean_text(value, limit=40):
    text = NOISE.sub('', str(value or '').translate(SUBSCRIPT))
    return ' '.join(text.split())[:limit]


def _number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float('inf') else None


def _reason(error):
    if isinstance(error, ValueError):
        return str(error)[:40]
    if isinstance(error, urllib.error.HTTPError):
        return '令牌无效' if error.code in (401, 403) else 'HTTP '+str(error.code)
    # URLError 包着连接被拒，socket.timeout 就是 TimeoutError，两者都算够不着。
    if isinstance(error, (urllib.error.URLError, OSError)):
        return '连不上 HA'
    return type(error).__name__


def _read_state(opener, base, entity, token):
    url = base + '/api/states/' + urllib.parse.quote(entity, safe='.')
    request = urllib.request.Request(url, headers={
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/json',
        'User-Agent': 'KindleDesk/1.0',
    })
    with opener.open(request, timeout=TIMEOUT) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('返回内容过大')
    payload = json.loads(raw.decode('utf-8'))
    attributes = payload.get('attributes') if isinstance(payload.get('attributes'), dict) else {}
    state = str(payload.get('state', '')).strip()
    return state, attributes


def fetch(config, timeout=TIMEOUT):
    """返回 {'values': {键: 读数}, 'at': 时间戳, 'error': 提示}；全部失败时抛 ValueError。"""
    if not configured(config):
        raise ValueError('还没有填写 Home Assistant 地址和令牌。')
    base = config['url']
    opener = _opener(urllib.parse.urlsplit(base).scheme)
    values = {}
    failed = []
    for key, label, default_unit in FIELDS:
        entity = (config.get('entities') or {}).get(key, '')
        if not entity:
            continue
        row = dict(entity=entity, ok=False, value=None, raw='', unit=default_unit, name='', note='')
        try:
            state, attributes = _read_state(opener, base, entity, config['token'])
            numeric = _number(state)
            row['raw'] = state[:16]
            row['unit'] = clean_text(attributes.get('unit_of_measurement') or default_unit, 10)
            row['name'] = clean_text(attributes.get('friendly_name'), 40)
            if state in ('unknown', 'unavailable', ''):
                row['note'] = '不可用'
            elif numeric is None:
                row['raw'] = state[:16]
                row['note'] = state[:16] or '非数值'
            else:
                row['ok'] = True
                row['value'] = numeric
        except Exception as error:
            row['note'] = _reason(error)
        if not row['ok']:
            failed.append(label)
        values[key] = row
    if not any(row['ok'] for row in values.values()):
        # 整批失败时，把共同原因直接说清楚，别让用户以为是实体名写错了。
        notes = {row['note'] for row in values.values() if row['note']}
        if notes == {'令牌无效'}:
            raise ValueError('令牌无效，请在 Home Assistant 里重新创建长期访问令牌。')
        if notes == {'连不上 HA'}:
            raise ValueError('连不上 Home Assistant，检查地址和网络。')
        raise ValueError('全部传感器都没读到：' + ('、'.join(failed) or '请检查实体名'))
    error = '部分传感器不可用：' + '、'.join(failed) if failed else ''
    return dict(values=values, at=time.time(), error=error)


def fmt(key, value):
    """墨水屏上够短的数字写法：温度留一位小数，其余取整。"""
    if value is None:
        return '--'
    try:
        number = float(value)
    except (TypeError, ValueError):
        return '--'
    if key == 'temp':
        text = f'{number:.1f}'
        return text[:-2] if text.endswith('.0') else text
    if key in ('humidity', 'pm25', 'co2'):
        return str(int(round(number)))
    text = f'{number:.2f}'
    return text.rstrip('0').rstrip('.') or '0'


def grade(key, value):
    """按国内常用口径给一句人话结论，墨水屏上没有颜色，只能靠文字。"""
    if value is None:
        return ''
    if key == 'pm25':
        if value <= 35: return '优'
        if value <= 75: return '良'
        if value <= 115: return '轻度污染'
        if value <= 150: return '中度污染'
        if value <= 250: return '重度污染'
        return '严重污染'
    if key == 'co2':
        if value < 800: return '空气清新'
        if value < 1000: return '尚可'
        if value < 1500: return '建议通风'
        return '闷，快开窗'
    if key == 'temp':
        if value < 18: return '偏冷'
        if value <= 26: return '舒适'
        if value <= 28: return '偏热'
        return '很热'
    if key == 'humidity':
        if value < 35: return '干燥'
        if value <= 65: return '适宜'
        if value <= 80: return '偏潮'
        return '很潮'
    return ''


def air_grade(values):
    """卡片上只留一句空气质量结论，优先 PM2.5，其次 CO₂。"""
    for key in ('pm25', 'co2'):
        row = (values or {}).get(key) or {}
        text = grade(key, row.get('value')) if row.get('ok') else ''
        if text:
            return text
    return ''
