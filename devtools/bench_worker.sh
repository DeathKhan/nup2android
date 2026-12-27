# Appended to the generated functions by bench_profile.py. Runs on Android.
set -eu

finish() {
    rc=$?
    trap - EXIT INT TERM
    # Refuse to touch a replacement reservation, even after manual recovery.
    [ "$(cat "$tmp/worker.pid")" = "$$" ] || exit 1
    set +e
    # Keep the failing pass's GPU evidence even when focus was lost before
    # its end-of-pass snapshot. Bound collection and never block restoration.
    if [ "$rc" != 0 ] && [ -n "${active_pass:-}" ]; then
        echo "GPU diagnostics for $active_pass"
        grep -E '\[hang\]|\[RED\]|FATAL \[vk\]|CRASH sig=' "$files/log.txt" 2>/dev/null | tail -24
        case "${game_pid:-}" in
            ''|*[!0-9]*) ;;
            *) timeout 2 logcat -d --pid="$game_pid" -t 2000 2>/dev/null |
                 grep -Ei 'KGSL submit failed|GPU faulted|GPU reset status|device lost|submit failed:' | tail -12 ;;
        esac
    fi
    (restore_daily)
    restored=$?
    set -e
    if [ "$restored" = 0 ]; then
        if [ "$rc" = 0 ]; then outcome=OK; else outcome=FAILED; fi
        echo "RESTORED_DAILY $outcome" >"$out/status"
    else
        svc power stayon false >/dev/null 2>&1 || :
        echo RESTORE_FAILED >"$out/status"
        exit 1
    fi
    exit "$rc"
}

sample() {
    peak=$(cat $zones 2>/dev/null | sort -nr | head -1)
    level=$(dumpsys thermalservice | sed -n 's/^Thermal Status: //p' | head -1)
    case "$peak" in ''|*[!0-9]*) echo 'missing temperature'; exit 1;; esac
    [ "$peak" -gt 1000 ] || peak=$((peak * 1000))
    if [ "$peak" -ge 105000 ]; then hot=$((hot + 1)); else hot=0; fi
    gpu=$(cat /sys/class/kgsl/kgsl-3d0/gpuclk 2>/dev/null || echo unknown)
    mem=$(grep -E '^(MemAvailable|SwapFree):' /proc/meminfo | tr '\n' ' ')
    echo "$(date +%T) thermal=$level peak=$peak gpu=$gpu $mem"
    case "$level" in 0|1) ;; *) echo 'thermal status unsafe or unavailable'; exit 1;; esac
    [ "$hot" -lt 2 ] || exit 1
    [ "$(cat /sys/class/power_supply/battery/capacity)" -gt 2 ] || exit 1
}

# Use an absolute deadline so reading sensors does not accumulate timing drift.
pause_for() {
    end=$(( $(cut -d. -f1 /proc/uptime) + $1 ))
    while [ "$(cut -d. -f1 /proc/uptime)" -lt "$end" ]; do
        sample
        sleep 1
    done
}

focused() {
    focus=$(dumpsys window | sed -n '/mCurrentFocus=/p' | head -1)
    case "$focus" in *" $pkg/"*) return 0;; *) echo 'game lost focus'; exit 1;; esac
}

run_pass() {
    echo "$1"
    attempts=0
    sample
    while [ "$peak" -gt "$cool" ]; do
        attempts=$((attempts + 1))
        [ "$attempts" -le 90 ] || exit 1
        sleep 1
        sample
    done
    svc power stayon true
    input keyevent 224
    wm dismiss-keyguard
    monkey -p "$pkg" -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1
    active_pass=$1
    game_pid=$(pidof -s "$pkg" 2>/dev/null || :)
    pause_for "$boot"
    i=0
    while [ "$i" -lt "$presses" ]; do
        focused
        input keyevent 96
        i=$((i + 1))
        pause_for "$interval"
    done
    pause_for "$2"
    sample
    focused
    if [ "$1" = measured ]; then
        screencap -p "$out/shot.png"
        test -s "$out/shot.png"
    fi
    am force-stop "$pkg"
    grep -E 'verified custom Turnip|timing up to frame|replay per frame|replay trial mask|\[longframe\]|pipeline wait on replay|float scan|\[RED\]|CRASH' "$files/log.txt" >"$out/$1.log"
    grep -q 'verified custom Turnip' "$out/$1.log"
    grep -q 'timing up to frame' "$out/$1.log"
    if grep -q 'CRASH' "$out/$1.log"; then exit 1; fi
    active_pass=''
}

if ! mkdir -m 700 "$tmp"; then echo BUSY >"$out/status"; exit 1; fi
if [ -e "$files/.bench_daily_stash" ]; then
    rmdir "$tmp"
    echo EXISTING_STASH >"$out/status"
    exit 1
fi
echo "$$" >"$tmp/worker.pid"
trap finish EXIT
trap 'exit 1' INT TERM
for lib in test_libdmhost.so test_libvulkan_freedreno.so; do
    if [ -f "$out/$lib" ]; then mv "$out/$lib" "$tmp/$lib"; fi
done
zones=
hot=0
for z in /sys/class/thermal/thermal_zone*; do
    case "$(cat "$z/type" 2>/dev/null)" in gpuss*|cpu-*) zones="$zones $z/temp";; esac
done
test -n "$zones"
stash_daily
run_pass warm "$warm"
run_pass measured "$measure"
mv "$out/measured.log" "$out/timings.log"
save_cache
