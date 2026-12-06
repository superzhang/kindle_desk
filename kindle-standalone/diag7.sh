#!/bin/sh
OUT=/mnt/us/diag7.txt
exec > "$OUT" 2>&1
echo "=== /usr/bin/demoConfig.sh ==="
cat /usr/bin/demoConfig.sh 2>&1
echo "=== /usr/bin/enableUSBInDemo.sh ==="
cat /usr/bin/enableUSBInDemo.sh 2>&1
echo "=== /var/local/todo ==="
ls -la /var/local/todo/ 2>&1
echo "=== /mnt/us/documents ==="
ls -la /mnt/us/documents/ 2>&1
echo "=== dpm / policy 文件 ==="
find /etc /usr/share /var/local -maxdepth 3 \( -iname "*dpm*" -o -iname "*polcy*" -o -iname "*policy*" \) 2>/dev/null | head -25
echo "=== upstart 中含 demo 的任务 ==="
grep -l -i demo /etc/upstart/* 2>/dev/null | head -10
echo "=== upstart 任务列表 ==="
ls /etc/upstart/ 2>&1 | head -70
echo "=== 当前运行的相关进程 ==="
(ps w 2>/dev/null || ps) | grep -i -e demo -e dpm 2>&1 | head -10
echo "=== DONE ==="
sync
eips 3 2 "diag7 finished" 2>/dev/null
exit 0
