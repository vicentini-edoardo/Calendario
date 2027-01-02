#!/bin/sh
# Kindle dashboard (deep-sleep mode with RTC alarm).
# The Kindle sleeps (suspend-to-RAM, WiFi off) and is woken by the pmic RTC alarm (rtc1) when a new
# 6-hour slot (06/12/18/24 Europe/Madrid, +OFFSET) starts. GitHub renders the images in advance as <url>.<slot id>:
# each WiFi connection downloads the current slot and the next AHEAD ones into cache/, then WiFi goes off at once.
# Once a day (the 06 slot, or a manual wake) it is the next WEEK ones: the cache is the fallback when the network is
# down, and images rendered more than a day before their slot carry a "DATI FERMI" banner (see render.py).
# The midnight slot is drawn from the cache without WiFi. Under LOWBATT % a notice is written at the bottom.
# The power button (or a boot) always downloads the newest images and keeps WiFi on for AWAKE s (SSH possible).
# The OS screensaver is disabled (preventScreenSaver) because this script controls suspend itself.
# Debug: touch /mnt/us/kdash/stay to keep the Kindle awake with WiFi on; /mnt/us/kdash/maxwait (seconds) caps the alarm.
# New WiFi network: touch /mnt/us/kdash/setup and reboot.
trap '' HUP
D=/mnt/us/kdash
C=$D/cache
SS=/mnt/us/linkss/screensavers/weather.png
PID=/tmp/kdash.pid
TZSPEC="CET-1CEST,M3.5.0,M10.5.0/3"
OFFSET=300
AWAKE=60
AHEAD=4
WEEK=28
LOWBATT=15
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

# id of the slot after $1: 20261231-3 -> 20270101-0 (this BusyBox date cannot do date arithmetic)
next_id() {
  d=${1%-*}; q=${1#*-}
  [ $q -lt 3 ] && { echo "$d-$((q+1))"; return; }
  y=${d%????}; d=${d#????}; m=${d%??}; d=${d#??}; m=${m#0}; d=${d#0}
  case $m in
    4|6|9|11) last=30 ;;
    2) last=28; [ $((y % 4)) -eq 0 ] && last=29 ;;
    *) last=31 ;;
  esac
  d=$((d+1))
  [ $d -gt $last ] && { d=1; m=$((m+1)); }
  [ $m -gt 12 ] && { m=1; y=$((y+1)); }
  [ $d -lt 10 ] && d=0$d
  [ $m -lt 10 ] && m=0$m
  echo "$y$m$d-0"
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

# make the cached image of slot $1 the screensaver; NEW=1 if it differs from the one already there
show() {
  [ -s $C/$1.png ] || return 1
  [ "$(md5sum < $C/$1.png)" = "$(md5sum < $SS 2>/dev/null)" ] && return 0
  cp $C/$1.png $SS.new && mv $SS.new $SS && NEW=1
}

# get <url>.<id> for every id given, in order over a single connection, stopping at the first error
# (-f: a missing file is an error, not a "404" page saved as PNG)
fetch() {
  mkdir -p $C/new; rm -f $C/new/*.png
  first=$1; u=$(cat $D/url); set -- "$@" --
  while [ "$1" != -- ]; do i=$1; shift; set -- "$@" -o $C/new/$i.png "$u.$i"; done
  shift
  if ! $D/curl -sS -f --fail-early -m 40 --cacert $D/cacert.pem "$@" 2>/dev/null; then
    # the last file may be incomplete, the ones before it are fine (the names sort by date)
    part=; for f in $C/new/*.png; do part=$f; done
    rm -f "$part"
  fi
  [ -s $C/new/$first.png ] && mv $C/new/*.png $C/
}

# download slot $1 and the next ones (only $1 if that fails)
do_update() {
  ahead=$AHEAD
  case $1 in *-1) ahead=$WEEK ;; esac
  [ $MANUAL -eq 1 ] && ahead=$WEEK
  ids=$1; i=$1; k=0
  while [ $k -lt $ahead ]; do i=$(next_id $i); ids="$ids $i"; k=$((k+1)); done
  wifi 1
  if wifi_wait; then fetch $ids || fetch $1; ok=$?; else log "wifi not connected"; ok=1; fi
  [ $MANUAL -eq 1 ] || wifi 0
  [ $ok -eq 0 ] || return 1
  for f in $C/*.png; do
    i=${f##*/}; i=${i%.png}
    [ "${i%-*}${i#*-}" -lt "${1%-*}${1#*-}" ] && rm -f "$f"   # past slots
  done
  show $1
}

FAILS=0; FAILID=; NEW=0
# bring the screensaver image up to date; "check force" downloads even if this slot was already downloaded
check() {
  NEW=0
  id=$(slot_id)
  [ -z "$id" ] && return
  [ "$id" = "$FAILID" ] || FAILS=0
  if [ "$1" != force ]; then
    [ "$id" = "$(cat $D/last_id 2>/dev/null)" ] && { FAILS=0; return; }
    case $id in *-0)
      if show $id; then
        FAILS=0
        echo "$id" > $D/last_id
        log "cached slot=$id"
        return
      fi ;;
    esac
  fi
  if do_update $id; then
    FAILS=0
    echo "$id" > $D/last_id
    log "updated slot=$id batt=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)"
  else
    FAILS=$((FAILS+1)); FAILID=$id
    log "fetch failed slot=$id (try $FAILS)"
    show $id && log "using cached slot=$id"
  fi
}
draw() {
  [ -f $SS ] || return
  /usr/sbin/eips -f -g $SS
  b=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null)
  # text row 39 is the last one (20 px), which render.py leaves free
  [ "${b:-100}" -le $LOWBATT ] && /usr/sbin/eips 5 39 "*** BATTERIA $b% - METTIMI IN CARICA ***"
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

mkdir -p $C
sleep ${KDASH_BOOT_WAIT:-45}
# new WiFi network: with this file present the next boot leaves the normal Kindle UI running until it is connected
# (15 min at most), so the network can be chosen in Settings
if [ -f $D/setup ]; then
  rm -f $D/setup
  log "setup: waiting for wifi"
  wifi 1; k=0
  while [ $k -lt 15 ] && ! wifi_wait; do k=$((k+1)); done
  log "setup: done"
  sleep 15
fi
MANUAL=1   # boot and power-button wake-ups; 0 when woken by our own alarm
while true; do
  lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null
  # stop the Kindle UI: its status bar would otherwise be repainted over the top of the image
  /etc/init.d/framework stop >/dev/null 2>&1
  if [ $MANUAL -eq 1 ]; then
    wifi 1
    # the screen may have been repainted: draw what we have now, then look for something newer
    id=$(slot_id); [ -n "$id" ] && show $id
    draw
    check force
    [ $NEW -eq 1 ] && draw
    sleep $AWAKE
    # after a hard reboot the clock can be days off until WiFi syncs it: check again with the corrected time
    FAILS=0
  fi
  check
  [ $NEW -eq 1 ] && draw
  [ -f $D/stay ] && wifi 1
  while [ -f $D/stay ]; do sleep 20; done
  wifi 0
  sleep 5   # let the e-ink finish before suspending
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
