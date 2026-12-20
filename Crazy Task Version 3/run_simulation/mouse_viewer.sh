#!/usr/bin/env bash
# Run from WSL. The source checkout stays on Windows, build products in Docker.
set -eo pipefail
cd "$(dirname "$0")/.."
container=uav-mouse-ros
trial="${1:-mission}"
if [[ "$trial" == --help || "$trial" == -h ]]; then
    echo 'Usage: bash run_simulation/mouse_viewer.sh [mission ["search instruction"] | hover | rotate | trajectory]'
    exit 0
fi
case "$trial" in
    mission|hover|rotate|trajectory) ;;
    *) echo "Unknown trial: $trial. Use --help." >&2; exit 2 ;;
esac
if (( $# > 1 )); then
    if [[ "$trial" != mission || $# != 2 || -z "${2//[[:space:]]/}" ]]; then
        echo 'Provide one nonempty quoted search instruction after mission.' >&2
        exit 2
    fi
    export UAV_TARGET="$2"
fi
if [[ "$trial" == mission ]]; then
    export UAV_DETECTOR="${UAV_DETECTOR:-cloud}"
else
    export UAV_DETECTOR="${UAV_DETECTOR:-local}"
fi
if [[ "$UAV_DETECTOR" == cloud ]]; then
    key_file="$HOME/.config/uav-semantic-reasoning/ultralytics.key"
    if [[ -z "${ULTRALYTICS_API_KEY:-}" && -r "$key_file" ]]; then
        IFS= read -r ULTRALYTICS_API_KEY < "$key_file" || true
        ULTRALYTICS_API_KEY="${ULTRALYTICS_API_KEY%$'\r'}"
    fi
    : "${ULTRALYTICS_API_KEY:?Export your deployment key or save it in ~/.config/uav-semantic-reasoning/ultralytics.key}"
    export ULTRALYTICS_API_KEY
    : "${UAV_YOLO_ENDPOINT:?Set the base URL of your YOLO deployment}"
    export UAV_YOLO_ENDPOINT
    export UAV_CAMERA_SIZE="${UAV_CAMERA_SIZE:-640}" UAV_IMAGE_SIZE="${UAV_IMAGE_SIZE:-640}"
fi
if [[ "$(docker inspect -f '{{.State.Running}}' "$container")" == true ]]; then
    echo "The dedicated UAV container is already running. Check the existing session first."
    exit 1
fi
docker start "$container" >/dev/null
trap 'docker stop -t 3 "$container" >/dev/null' EXIT
docker exec -it -e UAV_RUN -e UAV_RECORD_DATA -e UAV_SCENE -e UAV_MEDKIT_POSE -e UAV_DETECTOR -e UAV_YOLO_ENDPOINT -e ULTRALYTICS_API_KEY -e UAV_TRIAL="$trial" -e UAV_TARGET -e UAV_SYNC="${UAV_SYNC:-1}" -e UAV_CAMERA_HZ="${UAV_CAMERA_HZ:-2}" -e UAV_CAMERA_SIZE="${UAV_CAMERA_SIZE:-324}" -e UAV_IMAGE_SIZE="${UAV_IMAGE_SIZE:-320}" -e UAV_FIRMWARE=/work/firmware -e UAV_ROS_WS=/work/ws  -e UAV_WINDOWS_OLLAMA=0 -e PYTHONUNBUFFERED=1 "$container" bash "${UAV_CONTAINER_PROJECT:-/uav}/run_simulation/local_mouse.sh"
