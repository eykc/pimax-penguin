#!@bash@
set -eu
worker=$(dirname "$(readlink -f "$0")")/room-setup.py
case "${1:-}" in
    --help|-h) exec @python@ -I "$worker" "$@" ;;
esac
display=()
if [[ ${XDG_SESSION_TYPE:-} == x11 ]]; then
    display=(@tools@/bin/pimax-x11-run)
fi
exec @tools@/bin/pimax-session --seconds 240 \
    "${display[@]}" @python@ -I "$worker" "$@"
