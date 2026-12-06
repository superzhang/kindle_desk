#!/bin/sh
# 关闭 demo 残留激活标志：只改 activation.finished，改前备份到 /mnt/us
OUT=/mnt/us/fixdemo.log
exec > "$OUT" 2>&1

F=/var/local/java/prefs/com.lab126.demoservice.preferences
BAK=/mnt/us/backup_demoservice.preferences

echo "=== date ==="
date

if [ ! -f "$F" ]; then
    echo "ERROR: $F 不存在"
    eips 3 2 "fixdemo: file missing"
    exit 1
fi

echo "=== 备份 ==="
cp -f "$F" "$BAK" && echo "已备份到 $BAK"
ls -l "$BAK"

echo "=== 修改前 ==="
cat "$F"

echo "=== 修改 ==="
if grep -q '^activation\.finished=true' "$F"; then
    sed 's/^activation\.finished=true$/activation.finished=false/' "$F" > /tmp/ds.new 2>/dev/null
    if [ -s /tmp/ds.new ] && grep -q '^activation\.finished=false' /tmp/ds.new; then
        cat /tmp/ds.new > "$F"
        echo "已用 sed 改为 activation.finished=false"
    else
        grep -v '^activation\.finished=true' "$F" > /tmp/ds.new
        echo 'activation.finished=false' >> /tmp/ds.new
        cat /tmp/ds.new > "$F"
        echo "已用 grep 方式改为 activation.finished=false"
    fi
else
    echo "未找到 activation.finished=true，文件未改动"
fi
rm -f /tmp/ds.new

echo "=== 修改后 ==="
cat "$F"
ls -l "$F"

sync
echo "=== DONE ==="
eips 3 2 "fixdemo done - please restart"
exit 0
