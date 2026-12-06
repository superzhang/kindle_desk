#!/bin/sh
# 一次性收尾：快照 demo 残留 -> 备份 -> 清除 -> 绕过 UI 直接启用无线
# 输出：/mnt/us/fixdemo3.log   备份：/mnt/us/jbbak/
OUT=/mnt/us/fixdemo3.log
exec > "$OUT" 2>&1
JB=/mnt/us/jbbak
mkdir -p "$JB"

echo "############ ROUND $(date '+%m-%d %H:%M:%S') ############"
uptime 2>/dev/null

echo "=== A 状态快照 ==="
for f in /var/local/system/DEMO_MODE /var/local/system/dem_emission_state /mnt/us/.demo/boot.flag; do
    if [ -e "$f" ]; then
        echo "[有] $f"
        ls -l "$f"
        od -c "$f" 2>/dev/null | head -3
    else
        echo "[无] $f"
    fi
done

echo "--- demo prefs ---"
cat /var/local/java/prefs/com.lab126.demoservice.preferences 2>&1

echo "--- dpm 属性 ---"
for p in devicePolicyId getControlStatus isManageWifiSettingsDisabled; do
    printf 'dpm.%s = ' "$p"
    lipc-get-prop com.lab126.dpmManager "$p" 2>&1
done

echo "--- dpmd.conf ---"
cat /etc/upstart/dpmd.conf 2>&1

echo "--- upstart 任务（含 demo/dpm/control）---"
grep -l -i -e demo -e dpm -e devicecontrol /etc/upstart/* 2>/dev/null

echo "--- /var/local/system 列表 ---"
ls -la /var/local/system/ 2>&1

echo "--- /var/local/reg 列表 ---"
ls -la /var/local/reg/ 2>&1

echo "--- 运行中的相关进程 ---"
ps w 2>/dev/null | grep -i -e demo -e dpm -e deviced | grep -v grep

echo ""
echo "=== A2 dpmManager 属性全表 ==="
lipc-probe -a 2>&1 | grep -A 40 "dpmManager" | head -50

echo ""
echo "=== A3 策略数据库导出 ==="
PY=/mnt/us/python3/bin/python3.9
if [ -x "$PY" ]; then
$PY - <<'PYEOF' 2>&1
import sqlite3, glob
for db in ['/var/local/reg/prereg_devicecontrols.db',
           '/var/local/reg/prereg_demoactivator.db']:
    print('=====', db)
    try:
        c = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
        for (n,) in c.execute("select name from sqlite_master where type='table'"):
            print('--table', n)
            try:
                for r in c.execute('select * from "%s" limit 30' % n):
                    print('   ', str(r)[:400])
            except Exception as e:
                print('    err', e)
    except Exception as e:
        print('open err', e)
PYEOF
else
    echo "python3.9 不可用，跳过 sqlite"
fi

echo ""
echo "=== A4 /var/local 中含 demo/control 字样的文本文件 ==="
PY2=/mnt/us/python3/bin/python3.9
if [ -x "$PY2" ]; then
$PY2 - <<'PYEOF2' 2>&1
import os
kws = ('demo', 'devicePolicy', 'controlStatus', 'isManage', 'managed')
for root in ['/var/local/system', '/var/local/reg', '/var/local/java/prefs', '/var/local/todo']:
    if not os.path.isdir(root):
        continue
    for dp, dn, fn in os.walk(root):
        for n in fn:
            p = os.path.join(dp, n)
            try:
                if os.path.getsize(p) > 200000:
                    continue
                data = open(p, 'rb').read()
            except Exception:
                continue
            low = data.lower()
            if any(k.encode() in low for k in kws):
                print('HIT', p, os.path.getsize(p))
                txt = data.decode('utf-8', 'replace')
                for line in txt.splitlines()[:12]:
                    print('    ', line[:200])
PYEOF2
else
    echo "跳过"
fi

echo "--- 电量 ---"
printf 'battLevel = '; lipc-get-prop com.lab126.powerd battLevel 2>&1
printf 'isCharging = '; lipc-get-prop com.lab126.powerd isCharging 2>&1

echo ""
echo "=== B 备份 ==="
for f in /var/local/system/DEMO_MODE \
         /var/local/system/dem_emission_state \
         /var/local/java/prefs/com.lab126.demoservice.preferences \
         /var/local/reg/prereg_devicecontrols.db \
         /var/local/reg/prereg_demoactivator.db; do
    if [ -e "$f" ]; then
        cp -f "$f" "$JB/$(basename "$f")" 2>/dev/null && echo "已备份 $(basename "$f")"
    fi
done
ls -l "$JB"

echo ""
echo "=== C 清除 demo 标志 ==="
if [ -e /var/local/system/DEMO_MODE ]; then
    rm -f /var/local/system/DEMO_MODE && echo "已删除 DEMO_MODE"
else
    echo "DEMO_MODE 本就不存在"
fi
if [ -e /var/local/system/dem_emission_state ]; then
    rm -f /var/local/system/dem_emission_state && echo "已删除 dem_emission_state"
else
    echo "dem_emission_state 本就不存在"
fi
[ -d /mnt/us/.demo ] && { rm -rf /mnt/us/.demo && echo "已删除 /mnt/us/.demo"; }
sed -i 's/^activation\.finished=true/activation.finished=false/' \
    /var/local/java/prefs/com.lab126.demoservice.preferences 2>/dev/null
grep 'activation.finished' /var/local/java/prefs/com.lab126.demoservice.preferences 2>&1

echo ""
echo "=== D 绕过 UI 直接启用无线 ==="
lipc-set-prop com.lab126.cmd wirelessEnable 1 2>&1
sleep 3
for p in enable cmState macAddress state intf; do
    printf 'wifid.%s = ' "$p"
    lipc-get-prop com.lab126.wifid "$p" 2>&1
done
echo "--- /proc/net/wireless ---"
cat /proc/net/wireless 2>&1
echo "--- iwconfig ---"
iwconfig 2>&1 | head -12
echo "--- 可用工具 ---"
command -v wpa_cli wpa_supplicant iwlist iw 2>&1
echo "--- wpa_cli 状态 ---"
wpa_cli -i wlan0 status 2>&1 | head -12
echo "--- 扫描结果（前 20 个 SSID）---"
wpa_cli -i wlan0 scan 2>&1 | head -3
sleep 4
wpa_cli -i wlan0 scan_results 2>&1 | head -20

echo ""
echo "=== E dpm 复查 ==="
for p in devicePolicyId getControlStatus isManageWifiSettingsDisabled; do
    printf 'dpm.%s = ' "$p"
    lipc-get-prop com.lab126.dpmManager "$p" 2>&1
done

echo ""
echo "=== DONE ==="
sync
eips 2 2 "fixdemo3 done"
exit 0
