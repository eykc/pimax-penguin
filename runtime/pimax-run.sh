#!@bash@
set -eu

usage='Usage: pimax-run [--seconds N] [--audio bt] COMMAND [ARG ...]'
limit=(--until-exit)
audio=()
while [[ ${1:-} == -* ]]; do
    case $1 in
        -h|--help)
            echo "$usage"
            echo 'Run until quit. Use --seconds 45 for unattended tests.'
            echo 'Sound plays in the headset. --audio bt uses connected Bluetooth headphones.'
            exit 0 ;;
        --seconds|--audio)
            if [[ $# -lt 3 ]]; then echo "$usage" >&2; exit 2; fi
            if [[ $1 == --seconds ]]; then limit=(--seconds "$2"); else audio=(--output "$2"); fi
            shift 2 ;;
        *) break ;;
    esac
done
if [[ ${1:-} == -- ]]; then shift; fi
if [[ $# == 0 ]]; then echo "$usage" >&2; exit 2; fi

export OXR_DISABLE_QUAD_VIEWS=${OXR_DISABLE_QUAD_VIEWS:-1}
export XRT_COMPOSITOR_COMPUTE=${XRT_COMPOSITOR_COMPUTE:-0}

# Unreal reads this through project launchers as well as direct Editor commands.
# Keep Monado's devices across Play/Stop; each preview gets a new XR session.
unreal_args=$(printenv UE-CmdLineArgs || true)
unreal_args="${unreal_args:+$unreal_args }-openxrpiekeepinstance"

display=()
if [[ ${XDG_SESSION_TYPE:-} == x11 ]]; then
    display=(@tools@/bin/pimax-x11-run)
    # Idle MSBuild nodes can retain the X11 display lease after the Editor exits.
    export MSBUILDDISABLENODEREUSE=1
fi
case "$1" in
    */*.sh)
        name=${1##*/}
        if [[ -d ${1%/*}/${name%.sh}/Binaries/Linux ]]; then
            if [[ ! -f $1 || ! -x $1 ]]; then
                echo "pimax-run: expected an executable at $1" >&2
                exit 2
            fi
            if ! command -v steam-run >/dev/null; then
                echo 'pimax-run: host steam-run is missing from PATH' >&2
                exit 127
            fi
            game=$(realpath -- "$1")
            shift
            set -- steam-run "$game" -vr -vulkan "$@"
        fi
        ;;
esac
openxr=$(dirname "$(readlink -f "$0")")/pimax-openxr
exec env "UE-CmdLineArgs=$unreal_args" @tools@/bin/pimax-session "${limit[@]}" -- \
    "${display[@]}" "$openxr" --service -- @tools@/bin/pimax-audio "${audio[@]}" "$@"
