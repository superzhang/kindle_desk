#!/bin/sh
# 只读诊断 3：dpmManager 设备策略细节
OUT=/mnt/us/diag3.txt
exec > "$OUT" 2>&1
echo "=== dpmManager 属性全表 ==="
lipc-probe -a 2>&1 | grep -A 30 "dpmManager" | head -45
echo "=== dpm 查询 ==="
for p in getControlStatus isManageWifiSettingsDisabled devicePolicyId controlStatus; do
    printf '%s = ' "$p"
    lipc-get-prop com.lab126.dpmManager "$p" 2>&1
done
echo "=== /var/local/reg/flag ==="
cat /var/local/reg/flag 2>&1
echo; echo "=== dpm / policy 相关文件 ==="
find /var/local -maxdepth 4 \( -iname "*dpm*" -o -iname "*policy*" -o -iname "*devicecontrol*" -o -iname "*device_control*" \) 2>/dev/null | head -30
echo "=== prefs 目录 ==="
ls -la /var/local/java/prefs/ 2>&1
echo "=== prefs 中 dpm / policy 内容 ==="
for f in /var/local/java/prefs/*dpm* /var/local/java/prefs/*olicy*; do
    if [ -f "$f" ]; then echo "--- $f ---"; cat "$f" 2>&1; fi
done
echo "=== /var/local/system/ 里 policy 类 ==="
ls -la /var/local/system/ 2>&1 | grep -i -e polic -e dpm -e control
echo "=== 禁用的服务 ==="
lipc-get-prop com.lab126.dpmManager getControlStatus 2>&1
echo "=== DONE ==="
sync
eips 3 2 "diag3 finished" 2>/dev/null
exit 0
