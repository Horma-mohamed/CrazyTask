import time
import numpy as np

class Timer:
    def __enter__(self):
        self.start_time = time.perf_counter()
        return self

    def __exit__(self, *args):
        self.end_time = time.perf_counter()
        self.elapsed_time = self.end_time - self.start_time
        print(f"Execution time: {self.elapsed_time:.6f} seconds")


class SimulationTime:
    """Wait on the clock published by this container's Gazebo plugin."""

    def __init__(self, node, filename):
        import mmap
        self.node = node
        with open(filename, 'rb') as page:
            self.clock = mmap.mmap(page.fileno(), 4096, access=mmap.ACCESS_READ)

    def time(self):
        import struct
        return struct.unpack_from("=Q", self.clock)[0] * 1e-6

    def sleep(self, duration):
        import rclpy
        previous = self.time()
        end = previous + duration
        last_progress = time.monotonic()
        while previous < end:
            rclpy.spin_once(self.node, timeout_sec=0.025)
            current = self.time()
            if current > previous:
                last_progress = time.monotonic()
            if current < previous or time.monotonic() - last_progress > 10:
                raise RuntimeError("Gazebo clock reset or stalled")
            previous = current


class TrajTimer:
    def __init__(self, cf):
        self.cf = cf

    def sleep_while_moving(self, remaining=None):
        if isinstance(self.cf.timeHelper, SimulationTime) and remaining is not None:
            # Slow rendering can make a moving aircraft look stationary over
            # a wall-clock second. Use the uploaded polynomial's duration.
            end = self.cf.timeHelper.time() + max(0, remaining)
            while self.cf.started_traj and self.cf.timeHelper.time() < end:
                self.cf.timeHelper.sleep(0.1)
            return

        prev = np.array(self.cf.get_position())
        time.sleep(1.0)
        curr = np.array(self.cf.get_position())
        if np.linalg.norm(prev - curr) > 0.1:
            self.sleep_while_moving()
        else:
            return
