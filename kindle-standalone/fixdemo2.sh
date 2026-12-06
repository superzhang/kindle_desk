#!/bin/sh
# 清除 demo 模式权威标志 /var/local/system/DEMO_MODE（改前备份）
OUT=/mnt/us/fixdemo2.log
exec > "$OUT" 2>&1

D=/var/local/system/DEMO_MODE
echo "=== date ==="
date

echo "=== DEMO_MODE 当前状态 ==="
if [ -e "$D" ]; then
    ls -l "$D"
    echo "--- 内容(od) ---"
    od -c "$D" 2>/dev/null | head -5
    echo "=== 备份 ==="
    cp -f "$D" /mnt/us/backup_DEMO_MODE && echo "已备份到 /mnt/us/backup_DEMO_MODE"
    echo "=== 删除 ==="
    rm -f "$D" && echo "已删除 $D"
    RESULT=removed
else
    echo "DEMO_MODE 不存在（策略来源在别处，见下方 dpmd.conf）"
    RESULT=absent
fi

echo "=== 相关标志文件核查 ==="
for f in /var/local/system/DEMO_MODE /var/local/system/no_transitions /mnt/us/.demo/boot.flag; do
    if [ -e "$f" ]; then echo "存在: $f"; else echo "  无: $f"; fi
done

echo "=== /var/local/system 中 demo/transition ==="
ls -la /var/local/system/ 2>&1 | grep -i -e demo -e transition

echo "=== dpmd.conf ==="
cat /etc/upstart/dpmd.conf 2>&1

echo "=== 结果 ==="
echo "RESULT=$RESULT"
sync
if [ "$RESULT" = removed ]; then
    eips 3 2 "DEMO_MODE removed - restart now"
else
    eips 3 2 "DEMO_MODE absent - see log"
fi
exit 0
