#!/usr/bin/env bash
# The original Gazebo room, UDP SITL, Crazyswarm2, camera bridge and search.
set -eo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
assets="$root/.local/simulation_files"
sim="${CRAZYSIM_ROOT:-$HOME/projects/CrazySim}"
fw="${UAV_FIRMWARE:-$sim/crazyflie-firmware}"
build="$fw/sitl_make/build"
ws="${UAV_ROS_WS:-$sim/crazyswarm2_ws}"
if [[ -f /opt/ros/humble/setup.bash ]]; then source /opt/ros/humble/setup.bash; fi
if [[ -f "$ws/install/setup.bash" ]]; then source "$ws/install/setup.bash"; fi
if [[ -f "$root/.local/install/setup.bash" ]]; then source "$root/.local/install/setup.bash"; fi
export UAV_WINDOWS_OLLAMA="${UAV_WINDOWS_OLLAMA:-1}"
export UAV_TRIAL="${UAV_TRIAL:-mission}"
export UAV_SYNC="${UAV_SYNC:-1}"
case "$UAV_TRIAL" in
    mission|hover|rotate|trajectory) ;;
    *) echo "Unknown UAV trial"; exit 2 ;;
esac
export UAV_DETECTOR="${UAV_DETECTOR:-local}"
case "$UAV_DETECTOR" in
    local) ;;
    cloud) : "${ULTRALYTICS_API_KEY:?Set ULTRALYTICS_API_KEY for the cloud detector}"
           : "${UAV_YOLO_ENDPOINT:?Set UAV_YOLO_ENDPOINT to the deployment base URL}" ;;
    *) echo "UAV_DETECTOR must be local or cloud."; exit 2 ;;
esac
export UAV_RUN="${UAV_RUN:-${UAV_TRIAL}_$(date +%Y%m%d_%H%M%S)}"
[[ "$UAV_RUN" =~ ^[a-zA-Z0-9_-]+$ ]] || exit 2
mkdir -p .local
exec > >(tee -a ".local/$UAV_RUN.log") 2>&1
export UAV_WEIGHTS="${UAV_WEIGHTS:-$root/.local/yolo11n.pt}"
export YOLO_CONFIG_DIR="$root/.local"
export ROS_DOMAIN_ID="${UAV_ROS_DOMAIN_ID:-67}"
export ROS_LOCALHOST_ONLY=1
if [[ -d /work/radio/cflib ]]; then export PYTHONPATH="/work/radio:${PYTHONPATH:-}"; fi
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 LP_NUM_THREADS=1
export UAV_CAMERA_HZ="${UAV_CAMERA_HZ:-2}" UAV_IMAGE_SIZE="${UAV_IMAGE_SIZE:-320}"
export UAV_CAMERA_SIZE="${UAV_CAMERA_SIZE:-324}"
if [[ ! "$UAV_CAMERA_SIZE" =~ ^[1-9][0-9]{0,3}$ ]]; then
    echo "UAV_CAMERA_SIZE must be a positive integer up to 9999."
    exit 2
fi
export ROS_LOG_DIR="$root/.local/ros-logs"
export GZ_PARTITION="uav_mouse_$$"
export GZ_SIM_SYSTEM_PLUGIN_PATH="$build/build_crazysim_gz:${GZ_SIM_SYSTEM_PLUGIN_PATH:-}"
export GZ_SIM_RESOURCE_PATH="$assets/models:${GZ_SIM_RESOURCE_PATH:-}"
export LD_LIBRARY_PATH="$build/build_crazysim_gz:${LD_LIBRARY_PATH:-}"
missing=0
for tool in gz ros2 python3; do
    command -v "$tool" >/dev/null || { echo "Missing command: $tool"; missing=1; }
done
for file in "$build/cf2" "$build/build_crazysim_gz/libgz_crazysim_plugin.so" "$assets/crazysim_default.sdf" "$assets/models/crazyflie/model.sdf.jinja" data/crazysim_octomap.bt; do
    [[ -s "$file" ]] || { echo "Missing file: $file"; missing=1; }
done
if [[ "$UAV_DETECTOR" == local && ! -s "$UAV_WEIGHTS" ]]; then
    echo "Missing file: $UAV_WEIGHTS"
    missing=1
fi
python3 - <<'PY' || missing=1
import importlib.util as util
import os
modules = 'numpy rclpy octomap crazyflie_py cv_bridge tf_transformations sklearn matplotlib cv2 jinja2 yaml'.split()
if os.environ["UAV_DETECTOR"] == "local":
    modules.extend(["ultralytics", "torch"])
missing = [name for name in modules if util.find_spec(name) is None]
try:
    from yolo_ros_msgs.msg import BoundingBoxes
except ImportError:
    missing.append("compiled yolo_ros_msgs")
if missing:
    print('Missing Python modules:', ', '.join(missing))
    raise SystemExit(1)
PY
[[ -n "$DISPLAY" ]] || { echo "Missing GUI display"; missing=1; }
if (( missing )); then echo "Preflight failed. No vehicle started."; exit 1; fi
ros2 pkg prefix ros_gz_bridge >/dev/null
python3 - <<'PY'
import cflib.crtp.udpdriver
from crazyflie_py.uav_trajectory import Trajectory
from yolo_ros_msgs.msg import BoundingBox
PY
base="$(ros2 pkg prefix --share crazyflie)/config/crazyflies.yaml"
python3 - "$base" <<'PY'
import sys, yaml
from pathlib import Path
cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
cfg["robots"] = {"cf_1": {"enabled": True, "type":"cf21", "initial_position":[2.0,8.0,0.0],
                          "uri":"udp://127.0.0.1:19850"}}
Path(".local/udp.yaml").write_text(yaml.safe_dump(cfg))
PY
python3 "$fw/tools/crazyflie-simulation/simulator_files/gazebo/launch/jinja_gen.py"  "$assets/models/crazyflie/model.sdf.jinja" "$assets" --cffirm_udp_port 19950 --cflib_udp_port 19850  --cf_id 0 --cf_name cf --output-file "$root/.local/cf_template.sdf"
# The downloaded SDF assumes the meshes live four folders above its models.
python3 - "$fw" <<'PY'
from pathlib import Path
import sys
meshes = (Path(sys.argv[1]) / "tools/crazyflie-simulation/meshes").resolve()
import os
import xml.etree.ElementTree as ET
model = ET.parse(".local/cf_template.sdf")
camera = model.find(".//sensor[@type='camera']")
camera.find("update_rate").text = str(float(os.environ['UAV_CAMERA_HZ']))
camera.find("visualize").text = "false"
for dimension in ("width", "height"):
    camera.find(f"camera/image/{dimension}").text = os.environ["UAV_CAMERA_SIZE"]
if os.environ["UAV_TRIAL"] == "hover":
    next(link for link in model.iter("link") if camera in link).remove(camera)
text = ET.tostring(model.getroot(), encoding="unicode")
Path(".local/cf_0.sdf").write_text(text.replace("model://crazyflie/../../../../meshes", meshes.as_uri()))
PY
export UAV_SCENE="${UAV_SCENE:-baseline}"
world="$assets/crazysim_default.sdf"
scene_args=(--scene "$UAV_SCENE")
if [[ "${UAV_SYNC:-0}" == 1 ]]; then
    export UAV_CLOCK_FILE="/dev/shm/$GZ_PARTITION"
    python3 -c 'import os; from pathlib import Path; Path(os.environ["UAV_CLOCK_FILE"]).write_bytes(bytes(4096))'
    scene_args+=(--sync)
fi
if [[ -n "${UAV_MEDKIT_POSE:-}" ]]; then
    scene_args+=(--medkit-pose "$UAV_MEDKIT_POSE")
fi
python3 -m run_simulation.prepare_scene "$world" "$root/.local/synced_world.sdf" "${scene_args[@]}"
world="$root/.local/synced_world.sdf"

pids=()
start() { setsid "$@" & pids+=("$!"); }
cleanup() { for pid in "${pids[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || true; done; }
trap cleanup EXIT
trap 'exit 130' INT TERM
echo "Starting Gazebo server and viewer..."
start gz sim -s -r "$world"
start nice -n 10 gz sim -g
for i in {1..60}; do
    if gz service -l | grep -q '/world/crazysim_default/create'; then break; fi
    sleep 1
done
gz service -s /world/crazysim_default/create --reqtype gz.msgs.EntityFactory --reptype gz.msgs.Boolean --timeout 5000  --req "sdf_filename: \"$root/.local/cf_0.sdf\", pose: {position: {x: 2, y: 8, z: 0.5}}, name: \"cf_0\"" | grep -q 'data: true'
export CF2_SIM_MODEL=gz_crazyflie
pushd .local >/dev/null
start "$build/cf2" 19950
popd >/dev/null
sleep 3
if [[ $UAV_SYNC == 1 ]]; then
    python3 - <<'PY'
import os, struct, time
with open(os.environ["UAV_CLOCK_FILE"], "rb", buffering=0) as page:
    first = None
    for i in range(1500):
        page.seek(0)
        sim, ack = struct.unpack("=QQ", page.read(16))
        if sim and ack and abs(sim - (ack-1)) <= 3000:
            # The UDP handshake must wait for firmware boot, even under slow rendering.
            if first is None:
                first = sim
            if sim - first < 3000000:
                time.sleep(.1)
                continue
            print("Firmware clock connected. Three simulated seconds elapsed before ROS startup.")
            break
        time.sleep(.1)
    else:
        raise SystemExit("Missing synchronized firmware. Check run_simulation/build_clock.py")
PY
fi
start ros2 launch crazyflie launch.py backend:=cflib gui:=false teleop:=false mocap:=false rviz:=false crazyflies_yaml_file:="$root/.local/udp.yaml"
start ros2 run ros_gz_bridge parameter_bridge --ros-args -p config_file:="$root/config/gz_bridge.yaml"
streams=(/cf_1/pose:geometry_msgs/msg/PoseStamped /truth:nav_msgs/msg/Odometry)
start ros2 run ros_gz_bridge parameter_bridge '/cf_0/odom@nav_msgs/msg/Odometry[gz.msgs.Odometry' --ros-args -r /cf_0/odom:=/truth
if [[ $UAV_TRIAL != hover ]]; then
    streams+=(/cf_1/image:sensor_msgs/msg/Image)
fi
if [[ $UAV_TRIAL == trajectory || $UAV_TRIAL == mission ]]; then
    start nice -n 8 python3 -m crazytask.perception.yolo_detection
    streams+=(/yolo/detections:yolo_ros_msgs/msg/BoundingBoxes)
fi
for stream in "${streams[@]}"; do
    topic=${stream%:*}
    msg=${stream#*:}
    echo "Waiting for $topic ..."
    timeout 180 ros2 topic echo "$topic" "$msg" --once --no-arr || { echo "Unavailable: $topic"; exit 1; }
done
if [[ $UAV_TRIAL == mission ]]; then
    python3 scripts/main.py
else
    python3 -m evaluation.stability_trial
    python3 -m evaluation.check_stability ".local/$UAV_RUN.csv"
fi
