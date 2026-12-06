#!/bin/sh
OUT=/mnt/us/diag4.txt
exec > "$OUT" 2>&1
echo "=== demoservice 属性 ==="
lipc-probe -a 2>&1 | grep -A 15 "com.lab126.demoservice" | head -20
echo "=== demo booklets ==="
lipc-probe -a 2>&1 | grep -A 8 "booklet.demo" | head -12
echo "=== /etc/upstart 里 demo 相关 ==="
ls -la /etc/upstart/ 2>&1 | grep -i demo
for f in /etc/upstart/*demo*; do
    if [ -f "$f" ]; then echo "--- $f ---"; head -40 "$f"; fi
done
echo "=== powerd 属性全表 ==="
lipc-probe -a 2>&1 | grep -A 45 "com.lab126.powerd" | head -55
echo "=== booklet.home prefs ==="
cat /var/local/java/prefs/com.lab126.booklet.home.preferences 2>&1
echo "=== reader.pref ==="
cat /var/local/java/prefs/reader.pref 2>&1
echo "=== reader.permanent.state ==="
cat /var/local/java/prefs/reader.permanent.state 2>&1
echo "=== sqlite 导出 ==="
PY=/mnt/us/python3/bin/python3.9
$PY - <<'PYEOF' 2>&1
import sqlite3
for db in ['/var/local/reg/prereg_demoactivator.db','/var/local/reg/prereg_devicecontrols.db']:
    print('=====',db)
    try:
        c=sqlite3.connect('file:%s?mode=ro'%db,uri=True)
        for (n,) in c.execute("select name from sqlite_master where type='table'"):
            print('--table',n)
            try:
                for r in c.execute('select * from "%s" limit 20'%n).fetchall():
                    print('   ',str(r)[:300])
            except Exception as e: print('   err',e)
    except Exception as e: print('open err',e)
PYEOF
echo "=== DONE ==="
sync
eips 3 2 "diag4 finished" 2>/dev/null
exit 0
