"""Run one CrazySim firmware, physics process, and camera relay together in WSL."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home() / "projects/CrazySim")
    parser.add_argument("--viewer", action="store_true")
    parser.add_argument("--no-camera", action="store_true", help="Isolate flight control from camera rendering load")
    args = parser.parse_args()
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
    commands = [
        ([str(build / "cf2"), "19950"], work),
        ([sys.executable, "-u", "-m", "crazytask.camera_relay"], Path.cwd()),
        ([str(python), "-u", str(simulation), "--model-type", "cf2x_T350",
          "--port", "19950", "--cam-port", "5200", "--cam-fps", "5"]
         + ([] if args.no_camera else ["--camera"])
         + (["--vis"] if args.viewer else []) + ["--", "0,0"], simulation.parent),
    ]
    processes = []
    logs = []
    try:
        Path("results").mkdir(exist_ok=True)
        for index, (command, cwd) in enumerate(commands):
            log = open(f"results/simulator-process-{index}.log", "w")
            logs.append(log)
            processes.append(subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT))
        print("Started CrazySim and camera relay. Keep this terminal open. Ctrl+C stops these three processes.", flush=True)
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
