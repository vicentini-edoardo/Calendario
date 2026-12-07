#!/bin/sh
# Kindle dashboard (deep-sleep mode with RTC alarm).
# The Kindle sleeps (suspend-to-RAM, WiFi off) and is woken by the pmic RTC alarm (rtc1) when a new
# 6-hour slot (06/12/18/24 Europe/Madrid, +OFFSET) starts: one WiFi connection per slot. GitHub renders the
# images in advance, so <url>.<slot id> is already there; the Kindle downloads it, draws it and suspends again.
# If you wake it with the power button it keeps WiFi on for AWAKE s (SSH possible).
# The OS screensaver is disabled (preventScreenSaver) because this script controls suspend itself.
# Debug: touch /mnt/us/kdash/stay to keep the Kindle awake with WiFi on; /mnt/us/kdash/maxwait (seconds) caps the alarm.
trap '' HUP
D=/mnt/us/kdash
SS=/mnt/us/linkss/screensavers/weather.png
PID=/tmp/kdash.pid
TZSPEC="CET-1CEST,M3.5.0,M10.5.0/3"
OFFSET=300
AWAKE=60
RTC=/sys/class/rtc/rtc1/wakealarm
[ -f $PID ] && kill -0 "$(cat $PID)" 2>/dev/null && exit 0
echo $$ > $PID
log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> $D/log; }
[ "$(wc -c < $D/log 2>/dev/null || echo 0)" -gt 50000 ] && : > $D/log

# seconds elapsed in the current 6h slot (Madrid time)
into_slot() {
  set -- $(TZ=$TZSPEC date '+%H %M %S')
  h=${1#0}; m=${2#0}; s=${3#0}
  h=${h:-0}; m=${m:-0}; s=${s:-0}
  echo $(( (h % 6)*3600 + m*60 + s ))
}

# prints the id of the current slot, or nothing if we're inside the first OFFSET seconds of a slot
slot_id() {
  set -- $(TZ=$TZSPEC date '+%Y%m%d %H')
  h=${2#0}; h=${h:-0}
  [ "$(into_slot)" -lt $OFFSET ] && return
  echo "$1-$(( h / 6 ))"
}

wifi() { lipc-set-prop com.lab126.wifid enable $1 2>/dev/null; }

wifi_wait() {
  n=0
  while [ $n -lt 30 ]; do
    [ "$(lipc-get-prop com.lab126.wifid cmState 2>/dev/null)" = "CONNECTED" ] && return 0
    n=$((n+1)); sleep 2
  done
  return 1
}

# download the image rendered for slot $1 (-f: a missing file is an error, not a "404" page saved as PNG)
do_update() {
  wifi 1
  wifi_wait || { log "wifi not connected"; return 1; }
  rm -f /tmp/kdash.png.new
  $D/curl -sS -f -m 40 --cacert $D/cacert.pem -o /tmp/kdash.png.new "$(cat $D/url).$1" 2>/dev/null && [ -s /tmp/kdash.png.new ] || return 1
  mv /tmp/kdash.png.new /tmp/kdash.png
  cp /tmp/kdash.png $SS.new && mv $SS.new $SS
}

FAILS=0; FAILID=; NEW=0
check() {
  NEW=0
  id=$(slot_id)
  [ -z "$id" ] && return
  [ "$id" = "$FAILID" ] || FAILS=0
  [ "$id" = "$(cat $D/last_id 2>/dev/null)" ] && { FAILS=0; return; }
  if do_update $id; then
    FAILS=0; NEW=1
    echo "$id" > $D/last_id
    log "updated slot=$id batt=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)"
  else
    FAILS=$((FAILS+1)); FAILID=$id
    log "fetch failed slot=$id (try $FAILS)"
  fi
}

# seconds to sleep: until next slot boundary + OFFSET + margin; after a failed fetch retry once after 15 min
# and once more an hour later, then give up until the next slot
next_wait() {
  i=$(into_slot)
  if [ $i -lt $OFFSET ]; then w=$(( OFFSET - i + 30 )); else w=$(( 21600 - i + OFFSET + 30 )); fi
  r=$w
  [ $FAILS -eq 1 ] && r=900
  [ $FAILS -eq 2 ] && r=3600
  [ $r -lt $w ] && w=$r
  echo $w
}

sleep ${KDASH_BOOT_WAIT:-45}
MANUAL=1   # boot and power-button wake-ups; 0 when woken by our own alarm
while true; do
  lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null
  # stop the Kindle UI: its status bar would otherwise be repainted over the top of the image
  /etc/init.d/framework stop >/dev/null 2>&1
  [ $MANUAL -eq 1 ] && wifi 1
  check
  # redraw only when needed: new image, or a manual wake (the screen may have been repainted)
  [ $((NEW + MANUAL)) -gt 0 ] && [ -f $SS ] && /usr/sbin/eips -f -g $SS
  if [ $MANUAL -eq 1 ]; then
    sleep $AWAKE
    # after a hard reboot the clock can be days off until WiFi syncs it: check again with the corrected time
    FAILS=0; check
    [ $NEW -eq 1 ] && /usr/sbin/eips -f -g $SS
  fi
  [ -f $D/stay ] && wifi 1
  while [ -f $D/stay ]; do sleep 20; done
  sleep 5   # let the e-ink finish before suspending
  wifi 0
  sleep 3
  W=$(next_wait)
  [ -f $D/maxwait ] && M=$(cat $D/maxwait) && [ "$W" -gt "$M" ] && W=$M
  echo 0 > $RTC
  echo "+$W" > $RTC
  log "suspend for ${W}s"
  ALARM=$(( $(date +%s) + W ))
  sync
  echo mem > /sys/power/state
  MANUAL=0
  [ "$(date +%s)" -lt $((ALARM - 30)) ] && MANUAL=1
  log "resumed (manual=$MANUAL)"
  sleep 3
done
