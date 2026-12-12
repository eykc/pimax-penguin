#!@bash@
set -eu
# Head-locked markers only need the tracked head and gaze.
export PIMAX_ROOMMAP=0 OXR_DISABLE_QUAD_VIEWS=1 XRT_COMPOSITOR_COMPUTE=0
PIMAX_EYE_OPENXR=$(dirname "$(readlink -f "$0")")/pimax-openxr
export PIMAX_EYE_OPENXR
case "${1:-}" in
    --help|-h) exec @python@ @eyes@/libexec/gaze.py "$@" ;;
esac
display=()
if [[ ${XDG_SESSION_TYPE:-} == x11 ]]; then
    display=(@tools@/bin/pimax-x11-run)
fi
limit=45
if [[ ${1:-} == --calibrate ]]; then limit=80; fi
exec @tools@/bin/pimax-session --seconds "$limit" \
    "${display[@]}" @python@ @eyes@/libexec/gaze.py "$@"
