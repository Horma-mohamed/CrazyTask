"""Run one CrazySim firmware, physics process, and camera relay together in WSL."""

import argparse
import os
import shutil
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home() / "projects/CrazySim")
    parser.add_argument("--viewer", action="store_true")
    parser.add_argument("--scene", type=Path, help="MuJoCo scene XML")
    parser.add_argument("--camera-fps", type=int, default=5)
    parser.add_argument("--physics-dt", type=float, default=0.001,
                        help="Physics step in seconds (default: firmware-matched 0.001)")
    parser.add_argument("--pin-cores", action="store_true",
                        help="Place firmware, simulator, and relay on separate WSL CPU cores")
    parser.add_argument("--no-camera", action="store_true", help="Isolate flight control from camera rendering load")
    args = parser.parse_args()
    if args.camera_fps < 1:
        parser.error("--camera-fps must be positive")
    if not 0.001 <= args.physics_dt <= 0.002:
        parser.error("--physics-dt must be between 0.001 and 0.002 seconds")
    firmware = args.root / "crazyflie-firmware"
    build = firmware / "sitl_make/build"
    simulation = firmware / "tools/crazyflie-simulation/simulator_files/mujoco/crazysim.py"
    python = args.root / ".venv/bin/python"
    for required in (build / "cf2", simulation, python):
        if not required.exists():
            raise SystemExit(f"Missing simulator dependency: {required}")
    work = build / "0"
    work.mkdir(exist_ok=True)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    simulator_command = [str(python), "-u"]
    if args.viewer and os.environ.get("WSL_DISTRO_NAME"):
        env.setdefault("LP_NUM_THREADS", "1")
        # WSLg can block inside the native viewer. Draw physics snapshots in
        # another process so a slow window cannot stall the firmware link.
        simulator_command.append(str(Path(__file__).with_name("wsl_viewer.py").resolve()))
    # Firmware stdout normally buffers several kilobytes when sent to a log.
    # Flush each line so startup stalls can be diagnosed while it is running.
    stdbuf = shutil.which("stdbuf")
    commands = [
        (([stdbuf, "-oL"] if stdbuf else []) + [str(build / "cf2"), "19950"], work),
        ([sys.executable, "-u", "-m", "crazytask.camera_relay"], Path.cwd()),
        (simulator_command + [str(simulation), "--model-type", "cf2x_T350",
          "--dt", str(args.physics_dt),
          "--port", "19950", "--cam-port", "5200", "--cam-fps", str(args.camera_fps)]
         + ([] if args.no_camera else ["--camera"])
         + (["--scene", str(args.scene.resolve())] if args.scene else [])
         + (["--vis"] if args.viewer else []) + ["--", "0,0"], simulation.parent),
    ]
    if args.pin_cores:
        available = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else []
        taskset = shutil.which("taskset")
        needed = 4 if args.viewer else 3
        if not taskset or len(available) < needed:
            parser.error(f"--pin-cores requires Linux taskset and at least {needed} available CPU cores")
        # Reserve separate scheduling slots for firmware control and physics.
        # The camera relay is low priority but still gets its own slot.
        assigned = (available[0], available[2], available[1])
        commands = [([taskset, "-c", str(assigned[index]), *command], cwd)
                    for index, (command, cwd) in enumerate(commands)]
        print(f"CPU cores: firmware={assigned[0]}, relay={assigned[1]}, physics={assigned[2]}", flush=True)
        if args.viewer:
            # wsl_viewer spawns its own drawing process; do not let it inherit
            # the physics core affinity and reintroduce control-loop jitter.
            env["CRAZYTASK_VIEWER_CPU"] = str(available[3])
            print(f"Viewer drawing core={available[3]}", flush=True)
    processes = []
    logs = []
    try:
        Path("results").mkdir(exist_ok=True)
        for index, (command, cwd) in enumerate(commands):
            log = open(f"results/simulator-process-{index}.log", "w")
            logs.append(log)
            processes.append(subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT))
        visible = " A live drone window should open." if args.viewer else " Add --viewer to see the drone."
        print("Started CrazySim and camera relay." + visible +
              " Keep this terminal open; Ctrl+C stops the simulator.", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(0.5)
        raise SystemExit("A simulator component exited. Inspect results/simulator-process-*.log")
    except KeyboardInterrupt:
        pass
    finally:
        # Track only the children started here, leaving other simulations alone.
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()


if __name__ == "__main__":
    main()
