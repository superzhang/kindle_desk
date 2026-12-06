#!/bin/sh
OUT=/mnt/us/diag5.txt
exec > "$OUT" 2>&1
echo "=== 当前前台应用 ==="
lipc-get-prop com.lab126.appmgrd activeApp 2>&1
echo "=== /mnt/us/system ==="
ls -la /mnt/us/system/ 2>&1
echo "=== /var/local/system/powerd ==="
ls -la /var/local/system/powerd/ 2>&1
echo "=== factory_fresh ==="
cat /var/local/system/factory_fresh 2>&1; cat /var/local/system/factory_fresh_authentication 2>&1
echo "=== mtime 扫描（定位 demo 激活写的文件）==="
PY=/mnt/us/python3/bin/python3.9
$PY - <<'PYEOF' 2>&1
import os, time
START = time.mktime(time.strptime('2026-12-06 03:50', '%Y-%m-%d %H:%M'))
END   = time.mktime(time.strptime('2026-12-06 04:10', '%Y-%m-%d %H:%M'))
for root in ['/var/local', '/mnt/us/system', '/mnt/us/.demo']:
    if not os.path.isdir(root):
        print('(skip)', root); continue
    print('=====', root)
    for dp, dn, fn in os.walk(root):
        for n in fn:
            p = os.path.join(dp, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if START <= st.st_mtime <= END:
                print('  %s %8d %s' % (time.strftime('%H:%M:%S', time.localtime(st.st_mtime)), st.st_size, p))
PYEOF
echo "=== DONE ==="
sync
eips 3 2 "diag5 finished" 2>/dev/null
exit 0
