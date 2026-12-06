#!/bin/sh
BASE=/mnt/us/kindle-standalone
PYTHON=/mnt/us/python3/bin/python3.9
LOCK=/tmp/kindle-standalone.lock
[ "$(id -u)" = 0 ] || exit 1
sleep 3
printf '\nSTANDALONE START %s\n' "$(date)"
if ! mkdir "$LOCK" 2>/dev/null; then
    OLD_PID=$(cat "$LOCK/pid" 2>/dev/null)
    case "$OLD_PID" in
        ''|*[!0-9]*) ;;
        *)
            if [ -r "/proc/$OLD_PID/cmdline" ]; then
                case "$(tr '\000' ' ' < "/proc/$OLD_PID/cmdline")" in
                    *"sh /mnt/us/kindle-standalone/start.sh"*)
                        if [ -f "$BASE/data/restart-required" ]; then
                            kill -TERM "$OLD_PID"
                            WAITED=0
                            while kill -0 "$OLD_PID" 2>/dev/null && [ "$WAITED" -lt 30 ]; do
                                sleep 1
                                WAITED=$((WAITED+1))
                            done
                            if kill -0 "$OLD_PID" 2>/dev/null; then
                                echo 'Previous dashboard is still closing; open again shortly.'
                                exit 4
                            fi
                        else
                            touch /tmp/kindle-standalone-show
                            echo ALREADY_RUNNING
                            exit 0
                        fi
                        ;;
                esac
            fi
            ;;
    esac
    rm -f "$LOCK/pid"
    if [ -d "$LOCK" ]; then rmdir "$LOCK" 2>/dev/null || exit 2; fi
    mkdir "$LOCK" || exit 3
fi
echo $$ > "$LOCK/pid"
# 自动连接 Wi-Fi：设置界面被 demo 策略锁住，只能走命令行（最多等 14 秒，失败不影响启动）
if [ -r "$BASE/autowifi.sh" ]; then
    printf 'AUTOWIFI %s\n' "$(date)"
    sh "$BASE/autowifi.sh"
fi
LAUNCHED=0
cleanup() {
    RESULT=$?
    trap - EXIT INT TERM HUP
    printf 'STANDALONE EXIT %s code=%s\n' "$(date)" "$RESULT"
    if [ "$LAUNCHED" = 1 ]; then
        # 只在界面栈确实停止时才拉起，避免和 app 自己那次 restore_gui 撞车
        # （对同一服务重复 start 会制造竞态，框架起不来就会整机重启）。
        case "$(initctl status lab126_gui 2>/dev/null)" in
            *start/running*) ;;
            *) initctl start lab126_gui 2>/dev/null ;;
        esac
        lipc-set-prop com.lab126.powerd preventScreenSaver 0
    fi
    rm -f "$LOCK/pid" /tmp/kindle-standalone-show
    rmdir "$LOCK" 2>/dev/null
}
trap cleanup EXIT
CHILD=
stop_child() {
    [ -z "$CHILD" ] || kill -TERM "$CHILD" 2>/dev/null
    [ -z "$CHILD" ] || wait "$CHILD"
    exit 0
}
trap stop_child INT TERM HUP
LEGACY_PID=$(cat /tmp/kindle-dashboard.lock/pid 2>/dev/null)
case "$LEGACY_PID" in
    ''|*[!0-9]*) ;;
    *)
        if [ -r "/proc/$LEGACY_PID/cmdline" ]; then
            case "$(tr '\000' ' ' < "/proc/$LEGACY_PID/cmdline")" in
                *"/mnt/us/kindle-dashboard/client"*)
                    echo 'Old dashboard is still running; exit it first.'
                    exit 4
                    ;;
            esac
        fi
        ;;
esac
export PYTHONHOME=/mnt/us/python3
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export TZ=CST-8
# 屏幕尺寸：优先沿用环境变量；否则先读可见分辨率，再按 framebuffer 尺寸折算，最后回退默认。
# 注意 /sys/class/graphics/fb0/virtual_size 报的是帧缓冲虚拟尺寸（双缓冲，如 1072,2872），
# 直接当屏幕高度会把图像画到屏幕外，表现为全白，必须先折算。
if [ -z "$KINDLE_SCREEN" ]; then
    FB_MODE=$(head -n 1 /sys/class/graphics/fb0/modes 2>/dev/null)
    KINDLE_SCREEN=
    case "$FB_MODE" in
        U:*x*p*)
            V=${FB_MODE#U:}
            V=${V%%p*}
            case "${V%%x*}" in ''|*[!0-9]*) ;; *) KINDLE_SCREEN=$V ;; esac
            ;;
    esac
    if [ -z "$KINDLE_SCREEN" ]; then
        VS=$(cat /sys/class/graphics/fb0/virtual_size 2>/dev/null)
        W=${VS%%,*}
        H=${VS##*,}
        case "$W$H" in
            ''|*[!0-9]*) ;;
            *)
                if [ "$H" -gt $((W * 3 / 2)) ]; then H=$((H / 2)); fi
                if [ "$W" -ge 600 ] && [ "$W" -le 2500 ] && [ "$H" -ge 700 ] && [ "$H" -le 3000 ]; then
                    KINDLE_SCREEN="${W}x${H}"
                fi
                ;;
        esac
    fi
    [ -n "$KINDLE_SCREEN" ] || KINDLE_SCREEN=1072x1436
    export KINDLE_SCREEN
    printf 'SCREEN_DETECT fb_mode=%s virtual_size=%s -> %s\n' "$FB_MODE" "$VS" "$KINDLE_SCREEN" >> "$BASE/data/app.log"
fi
unset PYTHONPATH
cd "$BASE" || exit 5
rm -f "$BASE/data/restart-required"
LAUNCHED=1
"$PYTHON" -B -u "$BASE/updater.py" >> "$BASE/data/app.log" 2>&1 &
CHILD=$!
wait "$CHILD"
RESULT=$?
exit "$RESULT"
