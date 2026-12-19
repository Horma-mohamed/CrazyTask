"""Display live CrazySim physics in WSLg independently of firmware timing."""

from contextlib import contextmanager
from pathlib import Path
import runpy
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import mujoco
import numpy as np


@contextmanager
def display(model):
    # Both processes use the exact same compiled scene, including the drone
    # that CrazySim inserts at startup. Only physics advances the simulation.
    with tempfile.TemporaryDirectory() as directory:
        scene = str(Path(directory) / "scene.mjb")
        mujoco.mj_saveModel(model, scene)
        sender, receiver = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with sender, receiver:
            sender.setblocking(False)
            command = [sys.executable, __file__, "--display", scene, str(receiver.fileno())]
            if cpu := os.getenv("CRAZYTASK_VIEWER_CPU"):
                command = [shutil.which("taskset") or "taskset", "-c", cpu, *command]
            proc = subprocess.Popen(
                command,
                pass_fds=(receiver.fileno(),),
            )
            receiver.close()
            try:
                yield sender
            finally:
                sender.close()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait()


def simulate(script):
    upstream = runpy.run_path(script)
    simulator = upstream["CrazySimMuJoCo"]
    run = simulator.run

    def run_with_display(sim):
        sim.visualize = False
        with display(sim.model) as sender:
            agent = sim.agents[0]
            send_sensors = agent.send_sensor_data
            next_frame = 0.0

            def send_frame():
                nonlocal next_frame
                send_sensors()
                now = time.monotonic()
                if now >= next_frame:
                    # Five frames per second are enough to inspect these slow
                    # routes while minimizing WSLg and socket work.
                    next_frame = now + 1 / 5
                    try:
                        sender.send(sim.data.qpos.tobytes())
                    except BlockingIOError:
                        pass  # The window can skip a frame without delaying flight.
                    except (BrokenPipeError, ConnectionResetError):
                        sim._running = False

            agent.send_sensor_data = send_frame
            run(sim)

    simulator.run = run_with_display
    upstream["main"]()


def draw(scene, fd):
    import glfw

    model = mujoco.MjModel.from_binary_path(scene)
    data = mujoco.MjData(model)
    camera = mujoco.MjvCamera()
    # Frame the short control-test routes so the small drone remains visible.
    camera.lookat[:] = (0.35, 0, 0.45)
    camera.distance, camera.azimuth, camera.elevation = 1.2, 90, -18
    if not glfw.init():
        raise RuntimeError("WSLg could not initialize the simulator window")
    try:
        window = glfw.create_window(640, 400, "CrazyTask live flight", None, None)
        if not window:
            raise RuntimeError("WSLg could not open the simulator window")
        glfw.make_context_current(window)
        context = mujoco.MjrContext(model, mujoco.mjtFontScale.mjFONTSCALE_100)
        view = mujoco.MjvScene(model, maxgeom=2000)
        view.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = 0
        view.flags[mujoco.mjtRndFlag.mjRND_REFLECTION] = 0
        options = mujoco.MjvOption()
        capture_dir = os.getenv("CRAZYTASK_VIEWER_CAPTURES")
        remaining = {"ground", "hover"} if capture_dir else set()
        with socket.socket(fileno=fd) as source:
            while not glfw.window_should_close(window):
                packet = source.recv(data.qpos.nbytes)
                if not packet:
                    break
                # A slow draw can leave old frames waiting. Show the newest.
                while True:
                    try:
                        newer = source.recv(data.qpos.nbytes, socket.MSG_DONTWAIT)
                    except BlockingIOError:
                        break
                    if not newer:
                        return
                    packet = newer
                data.qpos[:] = np.frombuffer(packet, dtype=data.qpos.dtype)
                mujoco.mj_forward(model, data)
                mujoco.mjv_updateScene(model, data, options, None, camera,
                                       mujoco.mjtCatBit.mjCAT_ALL, view)
                viewport = mujoco.MjrRect(0, 0, *glfw.get_framebuffer_size(window))
                mujoco.mjr_render(viewport, view, context)
                mujoco.mjr_overlay(mujoco.mjtFont.mjFONT_NORMAL, mujoco.mjtGridPos.mjGRID_TOPLEFT,
                                   viewport,
                                   f"Drone x={data.qpos[0]:+.2f}  y={data.qpos[1]:+.2f}  z={data.qpos[2]:.2f} m",
                                   "", context)
                if remaining:
                    stage = "hover" if data.qpos[2] >= 0.45 else "ground" if data.qpos[2] < 0.04 else None
                    if stage in remaining and viewport.width and viewport.height:
                        destination = Path(capture_dir) / f"{stage}.ppm"
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        pixels = np.empty((viewport.height, viewport.width, 3), dtype=np.uint8)
                        mujoco.mjr_readPixels(pixels, None, viewport, context)
                        header = f"P6\n{viewport.width} {viewport.height}\n255\n".encode()
                        destination.write_bytes(header + pixels[::-1].tobytes())
                        remaining.remove(stage)
                glfw.swap_buffers(window)
                glfw.poll_events()
    finally:
        glfw.terminate()


if __name__ == "__main__":
    if sys.argv[1] == "--display":
        draw(sys.argv[2], int(sys.argv[3]))
    else:
        sys.argv.pop(0)
        simulate(sys.argv[0])
