#!/bin/sh
# 只读诊断：收集电量 / Wi-Fi / 受控模式相关状态，输出到 /mnt/us/diag.txt
# 不写入任何系统文件，只执行 cat / ls / lipc-get-prop / ps / find。
OUT=/mnt/us/diag.txt
exec > "$OUT" 2>&1

echo "=== date ==="
date

echo "=== battery (sysfs) ==="
for f in /sys/class/power_supply/*/capacity /sys/class/power_supply/*/status /sys/class/power_supply/*/voltage_now; do
    [ -r "$f" ] && echo "$f = $(cat "$f" 2>/dev/null)"
done

echo "=== powerd status ==="
lipc-get-prop com.lab126.powerd status 2>&1
lipc-get-prop com.lab126.powerd batteryLevel 2>&1

echo "=== wifid ==="
lipc-get-prop com.lab126.wifid status 2>&1
lipc-get-prop com.lab126.wifid cmState 2>&1
lipc-get-prop com.lab126.wifid enable 2>&1
lipc-get-prop com.lab126.wifid wifidStatus 2>&1

echo "=== processes ==="
(ps w 2>/dev/null || ps 2>/dev/null) | head -45

echo "=== /var/local/system ==="
ls -la /var/local/system/ 2>&1

echo "=== demo / managed 痕迹 ==="
find /var/local /mnt/us/system /etc -maxdepth 4 \( -iname "*demo*" -o -iname "*managed*" -o -iname "*control*" -o -iname "*policy*" -o -iname "*regist*" \) 2>/dev/null | head -40

echo "=== /etc/uks ==="
ls -la /etc/uks/ 2>&1 | head -10

echo "=== /mnt/us 根 ==="
ls -la /mnt/us/ 2>&1 | head -30

echo "=== lipc 属性枚举 ==="
for svc in com.lab126.deviced com.lab126.wifid com.lab126.powerd com.lab126.booklet.home com.lab126.cervantes; do
    echo "--- $svc ---"
    lipc-get-prop -l "$svc" 2>&1 | head -20
done

echo "=== wifid 配置文件 ==="
ls -la /var/local/system/wifid.conf /etc/wpa_supplicant.conf 2>&1
cat /var/local/system/wifid.conf 2>/dev/null | head -20

echo "=== DONE ==="
sync
eips 3 2 "diagnostic finished" 2>/dev/null
exit 0
