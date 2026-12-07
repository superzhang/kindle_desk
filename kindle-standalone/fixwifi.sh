#!/bin/sh
# 绕过被策略锁住的设置界面，直接用 wpa_cli 连接 Wi-Fi
# 依赖：/mnt/us/wifi.conf（SSID=...  PSK=...），可多行 SSID 依次尝试
# 输出：/mnt/us/fixwifi.log
OUT=/mnt/us/fixwifi.log
exec > "$OUT" 2>&1
CONF=/mnt/us/wifi.conf
IF=wlan0
PY=/mnt/us/python3/bin/python3.9

echo "############ $(date '+%m-%d %H:%M:%S') ############"

echo "=== 0 dpm 现状 ==="
printf 'devicePolicyId  = '; lipc-get-prop com.lab126.dpmManager devicePolicyId 2>&1
printf 'getControlStatus= '; lipc-get-prop com.lab126.dpmManager getControlStatus 2>&1
printf 'wifiDisabled    = '; lipc-get-prop com.lab126.dpmManager isManageWifiSettingsDisabled 2>&1

echo ""
echo "=== 0b dpmd 错误日志（策略加载来源）==="
ls -l /tmp/dpmd.err 2>&1
tail -40 /tmp/dpmd.err 2>&1

echo ""
echo "=== 0c 尝试触发策略刷新 ==="
lipc-set-prop com.lab126.dpmManager notifyDeviceControlsStateChange 1 2>&1
sleep 2
printf 'devicePolicyId  = '; lipc-get-prop com.lab126.dpmManager devicePolicyId 2>&1
printf 'wifiDisabled    = '; lipc-get-prop com.lab126.dpmManager isManageWifiSettingsDisabled 2>&1

echo ""
echo "=== 1 读取配置 ==="
if [ ! -f "$CONF" ]; then
    echo "ERROR: 缺少 $CONF"
    eips 2 2 "no wifi.conf"
    exit 1
fi
# 只回显 SSID，密码打码：这个日志经常被发给别人排障，不能带明文 PSK
sed -e 's/^PSK=.*/PSK=***/' "$CONF"
PSK=$(sed -n 's/^PSK=//p' "$CONF" | head -1)
echo "PSK 长度 = ${#PSK}"

echo ""
echo "=== 2 确认射频 ==="
wpa_cli -i $IF ping 2>&1
wpa_cli -i $IF status 2>&1 | head -5

for SSID in $(sed -n 's/^SSID=//p' "$CONF"); do
    echo ""
    echo "=== 3 尝试连接 [$SSID] ==="
    wpa_cli -i $IF remove_network all >/dev/null 2>&1
    NID=$(wpa_cli -i $IF add_network 2>/dev/null | tail -1)
    echo "network id = $NID"
    case "$NID" in
        ''|*[!0-9]*) echo "add_network 失败，跳过"; continue ;;
    esac
    wpa_cli -i $IF set_network $NID ssid "\"$SSID\"" 2>&1
    wpa_cli -i $IF set_network $NID psk "\"$PSK\"" 2>&1
    wpa_cli -i $IF set_network $NID key_mgmt WPA-PSK 2>&1
    wpa_cli -i $IF enable_network $NID 2>&1
    wpa_cli -i $IF select_network $NID 2>&1
    sleep 12
    echo "--- 状态 ---"
    wpa_cli -i $IF status 2>&1
    if wpa_cli -i $IF status 2>&1 | grep -q 'wpa_state=COMPLETED'; then
        echo ">>> 关联成功: $SSID"
        echo "$SSID" > /mnt/us/wifi.active
        break
    fi
    echo ">>> [$SSID] 未关联成功"
done

echo ""
echo "=== 4 DHCP ==="
wpa_cli -i $IF status 2>&1 | grep 'wpa_state'
command -v dhcpcd udhcpc 2>&1
for CMD in "dhcpcd -t 20 $IF" "udhcpc -i $IF -t 5 -b" "dhcpcd $IF"; do
    echo "--- try: $CMD"
    $CMD 2>&1 | head -15 &
    sleep 8
    if ifconfig $IF 2>/dev/null | grep -q 'inet addr'; then
        echo ">>> 已获得 IP"
        break
    fi
done
ifconfig $IF 2>&1 | head -10
echo "--- 路由 ---"
route -n 2>&1 | head -6
echo "--- DNS ---"
cat /etc/resolv.conf 2>&1 | head -6

echo ""
echo "=== 5 连通性测试 ==="
if [ -x "$PY" ]; then
$PY - <<'PYEOF' 2>&1
import socket, urllib.request, ssl, json
def t(label, fn):
    try:
        print(label, '->', fn())
    except Exception as e:
        print(label, '-> ERR', repr(e)[:180])

t('DNS baidu.com', lambda: socket.gethostbyname('www.baidu.com'))
ctx = ssl._create_unverified_context()
t('HTTPS open-meteo', lambda: urllib.request.urlopen(
    'https://api.open-meteo.com/v1/forecast?latitude=39.9042&longitude=116.4074&current=temperature_2m',
    timeout=25, context=ctx).read()[:160])
t('HTTP baidu', lambda: urllib.request.urlopen(
    'http://www.baidu.com', timeout=15).status)
PYEOF
else
    echo "python3.9 不可用"
    ping -c 2 223.5.5.5 2>&1 | tail -3
fi

echo ""
echo "=== DONE ==="
sync
if ifconfig $IF 2>/dev/null | grep -q 'inet addr'; then
    eips 2 2 "WIFI OK - see log"
else
    eips 2 2 "WIFI FAIL - see log"
fi
exit 0
