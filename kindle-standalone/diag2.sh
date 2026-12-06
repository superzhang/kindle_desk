#!/bin/sh
# 只读诊断 2：定位「受控设备」策略来源，输出到 /mnt/us/diag2.txt
OUT=/mnt/us/diag2.txt
exec > "$OUT" 2>&1

echo "=== date ==="
date

echo "=== deviced.conf ==="
cat /var/local/system/deviced.conf 2>&1

echo "=== cmd_persistent_state ==="
cat /var/local/system/cmd_persistent_state 2>&1

echo "=== dem_emission_state ==="
cat /var/local/system/dem_emission_state 2>&1

echo "=== /etc/demo ==="
ls -la /etc/demo/ 2>&1 | head -20
for f in /etc/demo/*; do
    if [ -f "$f" ]; then
        echo "--- $f ---"
        head -20 "$f" 2>&1
    fi
done

echo "=== demoservice preferences ==="
ls -la /var/local/java/prefs/ 2>&1 | head -25
echo "--- 内容(od) ---"
cat /var/local/java/prefs/com.lab126.demoservice.preferences 2>&1 | od -c 2>/dev/null | head -30

echo "=== /var/local/reg ==="
ls -la /var/local/reg/ 2>&1 | head -20

echo "=== lipc-probe 是否存在 ==="
command -v lipc-probe 2>&1 || ls -l /usr/bin/lipc* 2>&1

echo "=== lipc-probe 关键属性 ==="
lipc-probe -a 2>&1 | grep -i -e demo -e manage -e control -e policy -e wifi -e airplane 2>&1 | head -80

echo "=== wifid 各属性 ==="
for p in enable cmState macAddress scanning ssid state intf; do
    printf 'wifid.%s = ' "$p"
    lipc-get-prop com.lab126.wifid "$p" 2>&1
done

echo "=== deviced 各属性 ==="
for p in managed managementMode deviceControl state; do
    printf 'deviced.%s = ' "$p"
    lipc-get-prop com.lab126.deviced "$p" 2>&1
done

echo "=== powerd 相关属性 ==="
for p in drive_mode_state preventScreenSaver wifiStatus airplaneMode; do
    printf 'powerd.%s = ' "$p"
    lipc-get-prop com.lab126.powerd "$p" 2>&1
done

echo "=== 注册状态 ==="
lipc-get-prop com.lab126.bsm state 2>&1 | head -3
ls -la /var/local/reg/ 2>&1 | grep -i -e user -e regist | head -5

echo "=== DONE ==="
sync
eips 3 2 "diag2 finished" 2>/dev/null
exit 0
