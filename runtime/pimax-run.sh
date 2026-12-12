#!@bash@
set -eu

usage='Usage: pimax-run [--seconds N] COMMAND [ARG ...]'
limit=(--until-exit)
case ${1:-} in
    -h|--help)
        echo "$usage"
        echo 'Run until quit. Use --seconds 45 for unattended tests.'
        exit 0 ;;
    --seconds)
        if [[ $# -lt 3 ]]; then echo "$usage" >&2; exit 2; fi
        limit=(--seconds "$2")
        shift 2 ;;
esac
if [[ ${1:-} == -- ]]; then shift; fi
if [[ $# == 0 ]]; then echo "$usage" >&2; exit 2; fi

export OXR_DISABLE_QUAD_VIEWS=${OXR_DISABLE_QUAD_VIEWS:-1}
export XRT_COMPOSITOR_COMPUTE=${XRT_COMPOSITOR_COMPUTE:-0}
export XRT_COMPOSITOR_SCALE_PERCENTAGE=${XRT_COMPOSITOR_SCALE_PERCENTAGE:-40}

display=()
if [[ ${XDG_SESSION_TYPE:-} == x11 ]]; then
    display=(@tools@/bin/pimax-x11-run)
fi
case "$1" in
    ue|*/ue|UnrealEditor|*/UnrealEditor)
        # Keep Monado's devices across Play/Stop. Each VR Preview gets a new XR session.
        if [[ ${1##*/} != ue || $# -gt 1 ]]; then
            set -- "$@" -openxrpiekeepinstance
        fi
        # Idle MSBuild nodes can inherit the X11 display lease and keep it past Editor exit.
        if [[ ${XDG_SESSION_TYPE:-} == x11 ]]; then
            export MSBUILDDISABLENODEREUSE=1
        fi
        ;;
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
            set -- @tools@/bin/pimax-audio steam-run "$game" -vr -vulkan "$@"
        fi
        ;;
esac
openxr=$(dirname "$(readlink -f "$0")")/pimax-openxr
exec @tools@/bin/pimax-session "${limit[@]}" -- \
    "${display[@]}" "$openxr" -- "$@"
