#!/bin/sh
OUT=/mnt/us/diag6.txt
exec > "$OUT" 2>&1
echo "=== 当前 dpm 策略状态 ==="
printf 'devicePolicyId = '; lipc-get-prop com.lab126.dpmManager devicePolicyId 2>&1
printf 'getControlStatus = '; lipc-get-prop com.lab126.dpmManager getControlStatus 2>&1
printf 'isManageWifiSettingsDisabled = '; lipc-get-prop com.lab126.dpmManager isManageWifiSettingsDisabled 2>&1
echo "=== 当前 demoservice prefs ==="
cat /var/local/java/prefs/com.lab126.demoservice.preferences 2>&1
echo "=== /var/local/log 列表 ==="
ls -la /var/local/log/ 2>&1
echo "=== 日志中 demo/dpm/policy/wifi 相关 ==="
PY=/mnt/us/python3/bin/python3.9
$PY - <<'PYEOF' 2>&1
import glob, gzip
keys = ('demo', 'dpm', 'policy', 'wifid', 'devicecontrol')
for f in sorted(glob.glob('/var/local/log/*')):
    try:
        if f.endswith('.gz'):
            data = gzip.open(f, 'rt', errors='replace').read()
        else:
            data = open(f, 'rt', errors='replace').read()
    except Exception as e:
        print('SKIP', f, e); continue
    hits = [l for l in data.splitlines() if any(k in l.lower() for k in keys)]
    if hits:
        print('=====', f.split('/')[-1], 'hits=%d' % len(hits))
        for l in hits[:120]:
            print('  ', l[:230])
PYEOF
echo "=== DONE ==="
sync
eips 3 2 "diag6 finished" 2>/dev/null
exit 0
