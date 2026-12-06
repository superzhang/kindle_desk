#!/bin/sh
# 静默自动连接 Wi-Fi（设置界面被 demo 策略锁住，只能走 wpa_cli）
# 读 /mnt/us/wifi.conf：SSID=...（可多行，优先用 /mnt/us/wifi.active 里上次成功的）
#                PSK=...
IF=wlan0
CONF=/mnt/us/wifi.conf
[ -f "$CONF" ] || exit 0
wpa_cli -i $IF ping >/dev/null 2>&1 || exit 0
wpa_cli -i $IF status 2>/dev/null | grep -q 'wpa_state=COMPLETED' && exit 0
PSK=$(sed -n 's/^PSK=//p' "$CONF" | head -1)
[ -n "$PSK" ] || exit 0
SSID=$(cat /mnt/us/wifi.active 2>/dev/null)
[ -n "$SSID" ] || SSID=$(sed -n 's/^SSID=//p' "$CONF" | head -1)
[ -n "$SSID" ] || exit 0
NID=$(wpa_cli -i $IF add_network 2>/dev/null | tail -1)
case "$NID" in
    ''|*[!0-9]*) exit 0 ;;
esac
wpa_cli -i $IF set_network "$NID" ssid "\"$SSID\"" >/dev/null 2>&1
wpa_cli -i $IF set_network "$NID" psk "\"$PSK\"" >/dev/null 2>&1
wpa_cli -i $IF enable_network "$NID" >/dev/null 2>&1
wpa_cli -i $IF select_network "$NID" >/dev/null 2>&1
i=0
while [ "$i" -lt 14 ]; do
    wpa_cli -i $IF status 2>/dev/null | grep -q 'wpa_state=COMPLETED' && {
        echo "autowifi: connected $SSID"
        exit 0
    }
    sleep 1
    i=$((i+1))
done
echo "autowifi: fail $SSID"
exit 0
