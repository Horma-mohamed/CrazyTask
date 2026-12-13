"""CrazySim Software-in-the-Loop adapter using Bitcraze cflib."""

from __future__ import annotations

import base64
import json
import math
import os
import threading
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from crazytask.core.models import ActionName, Observation, ProposedAction


class CrazySimAdapter:
    """Control a CrazySim SITL Crazyflie and read its estimator and camera relay.

    CrazySim itself speaks the Crazyflie cflib protocol. The optional camera
    relay URL must return one JPEG frame per HTTP GET (or a data URI is not
    accepted); it can be hosted next to the simulator or on the local machine.
    """

    def __init__(
        self,
        uri: str | None = None,
        *,
        home_position: tuple[float, float, float] | None = None,
        target_positions: dict[str, tuple[float, float, float]] | None = None,
        camera_url: str | None = None,
        camera_timeout: float = 3.0,
        command_timeout: float = 25.0,
        takeoff_height: float = 0.5,
        move_speed: float = 0.2,
        front_range: bool = False,
        t350_braking: bool = False,
        t350_stable: bool = False,
        record_trace: bool = False,
        startup_status=None,
    ) -> None:
        self.uri = uri or os.getenv("CRAZYSIM_URI", "udp://127.0.0.1:19850")
        if not self.uri.startswith("udp://"):
            raise ValueError("This adapter supports CrazySim UDP endpoints only")
        self.home_position = home_position or self._env_position("CRAZYSIM_HOME", (0.0, 0.0, 0.0))
        self.target_positions = target_positions or self._env_targets()
        self.camera_url = camera_url or os.getenv("CRAZYSIM_CAMERA_URL", "")
        self.camera_timeout = camera_timeout
        self.command_timeout = command_timeout
        self.takeoff_height = takeoff_height
        self.move_speed = move_speed
        self._position = (0.0, 0.0, 0.0)
        self.telemetry = {}
        self.approach_trace = [] if front_range else None
        self.flight_trace = [] if record_trace else None
        self.controller_trace = [] if record_trace else None
        self._position_lock = threading.Lock()
        self._position_ready = threading.Event()
        self._position_received_at = 0.0
        self._measured_speed = None
        self._active_action = "idle"
        self._yaw_deg = None
        self._front_range_m = None
        self._last_action_ok: bool | None = None
        self._last_action_message = "Connected to CrazySim; waiting for telemetry."
        self._target_confirmed = False
        self._closed = False

        try:
            # Load cflib only when the simulation backend is opened so local mocks can run without it.
            import cflib.crtp
            from cflib.crazyflie import Crazyflie
            from cflib.crazyflie.log import LogConfig
        except ImportError as exc:
            raise RuntimeError(
                "CrazySim needs Bitcraze cflib from its current source repository. "
                "Install the simulator extra with: pip install -e '.[simulator]'"
            ) from exc

        cflib.crtp.init_drivers(enable_debug_driver=False)
        self._cf = Crazyflie(rw_cache=".cache/crazyflie")
        try:
            self._open_simulator_link(startup_status)
            # Parameter writes are asynchronous. Wait for the firmware's reply
            # before allowing the first flight command to use this channel.
            enabled = threading.Event()

            def on_enabled(name, value):
                if str(value) == "1":
                    enabled.set()

            self._cf.param.add_update_callback(group="commander", name="enHighLevel", cb=on_enabled)
            try:
                self._cf.param.set_value("commander.enHighLevel", "1")
                if not enabled.wait(10):
                    raise TimeoutError("Firmware did not confirm high-level commander enablement")
            finally:
                self._cf.param.remove_update_callback(group="commander", name="enHighLevel", cb=on_enabled)
            # Optional simulator calibration, recorded by the diagnostic runner.
            # A mass setting is relevant when selecting the Mellinger controller.
            settings = {}
            if t350_braking or t350_stable:
                # Local CrazySim T350 profile. Reduce attitude corrections for
                # the simulated rotor lag and match hover thrust to the model.
                settings.update({"stabilizer.controller": 2, "ctrlMel.mass": 0.0379,
                                 "ctrlMel.massThrust": 91021, "ctrlMel.kR_xy": 1400,
                                 "ctrlMel.kw_xy": 650, "ctrlMel.kd_omega_rp": 0,
                                 "ctrlMel.kp_xy": 0.075, "ctrlMel.kd_xy": 0.09,
                                 "ctrlMel.ki_xy": 0.002})
                if t350_stable:
                    # Opposite motor pairs saturated in alternating directions
                    # on square/circle trials: the stock yaw gains are much
                    # larger than this T350 model's softened roll/pitch gains.
                    # Also soften Z feedback so rotor lag is not amplified.
                    settings.update({"ctrlMel.kp_z": 0.6, "ctrlMel.kd_z": 0.15,
                                     "ctrlMel.ki_z": 0.01, "ctrlMel.kR_z": 1200,
                                     "ctrlMel.kw_z": 1200, "ctrlMel.ki_m_z": 0})
            else:
                for variable, environment in (("stabilizer.controller", "CRAZYSIM_CONTROLLER"),
                                              ("ctrlMel.mass", "CRAZYSIM_MASS_KG")):
                    if value := os.getenv(environment):
                        settings[variable] = value
            for variable, value in settings.items():
                self._cf.param.set_value(variable, str(value))
                deadline = time.monotonic() + 5
                while not math.isclose(float(self._cf.param.get_value(variable)), float(value), rel_tol=1e-5):
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Firmware did not confirm {variable}={value}")
                    time.sleep(0.05)
            self._commander = self._cf.high_level_commander
            self._log_config = LogConfig(name="CrazyTaskPose", period_in_ms=100)
            for variable in ("stateEstimate.x", "stateEstimate.y", "stateEstimate.z"):
                self._log_config.add_variable(variable, "float")
            # A trace records both horizontal setpoints, so a lost go_to
            # command can be distinguished from a controller that ignores it.
            if record_trace:
                self._log_config.add_variable("ctrltarget.x", "float")
                self._log_config.add_variable("ctrltarget.y", "float")
            else:
                self._log_config.add_variable("ctrltarget.z", "float")
            self._log_config.add_variable("motor.m1", "uint32_t")
            self._log_config.add_variable("supervisor.info", "uint16_t")
            if front_range and not record_trace:
                self._log_config.add_variable("range.front", "uint16_t")
                self._log_config.add_variable("stabilizer.pitch", "FP16")
            elif not record_trace:
                self._log_config.add_variable("stateEstimate.yaw", "float")
            self._cf.log.add_config(self._log_config)
            self._log_config.data_received_cb.add_callback(self._on_position)
            self._log_config.start()
            if record_trace:
                self._controller_log_config = LogConfig(name="CrazyTaskMotors", period_in_ms=200)
                for variable in ("ctrlMel.cmd_thrust", "motor.m1", "motor.m2", "motor.m3", "motor.m4",
                                 "stateEstimate.yaw"):
                    self._controller_log_config.add_variable(variable)
                if front_range:
                    self._controller_log_config.add_variable("range.front", "uint16_t")
                self._cf.log.add_config(self._controller_log_config)
                self._controller_log_config.data_received_cb.add_callback(self._on_controller_data)
                self._controller_log_config.start()
        except (Exception, KeyboardInterrupt):
            self._cf.close_link()
            raise
        if not self._position_ready.wait(timeout=8.0):
            self.close()
            raise RuntimeError(
                f"Connected to {self.uri}, but Crazyflie position telemetry did not arrive. "
                "Check that CrazySim is running with its SITL pose estimator enabled."
            )

    def _open_simulator_link(self, startup_status=None):
        ready = threading.Event()
        first_reply = threading.Event()
        errors = []

        def on_link_established(_uri):
            # Keep UDP's native no-resend setting. cflib retries every
            # unanswered parameter request after 0.2 s when this is True;
            # CrazySim's firmware queue can overflow during TOC loading.
            first_reply.set()

        def connected(_uri):
            ready.set()

        def failed(_uri, message):
            errors.append(message)
            first_reply.set()
            ready.set()

        callbacks = ((self._cf.link_established, on_link_established),
                     # The parameter TOC is available at `connected`. Waiting for
                     # every unrelated firmware parameter to refresh can stall
                     # this UDP SITL link before a flight command is even sent.
                     (self._cf.connected, connected),
                     (self._cf.connection_failed, failed),
                     (self._cf.connection_lost, failed))
        for event, callback in callbacks:
            event.add_callback(callback)
        try:
            if startup_status:
                startup_status(f"Connecting to CrazySim at {self.uri} ...")
            self._cf.open_link(self.uri)
            # cflib sends its initial protocol probe once, without an expected
            # reply pattern. Retry that read-only probe while UDP is silent.
            for attempt in range(5):
                if first_reply.wait(3):
                    break
                if attempt < 4:
                    self._cf.platform._request_protocol_version()
            if not first_reply.is_set():
                raise TimeoutError(f"No firmware reply on {self.uri}. Check the simulator terminal and restart CrazySim if stalled.")
            if startup_status and not errors:
                startup_status("Firmware replied. Loading its parameter table (up to 3 minutes) ...")
            if not ready.wait(180):
                raise TimeoutError(f"Firmware setup timed out on {self.uri} before flight commands were enabled")
            if errors:
                raise ConnectionError(errors[0])
        finally:
            for event, callback in callbacks:
                event.remove_callback(callback)

    @staticmethod
    def _env_position(key: str, default: tuple[float, float, float]) -> tuple[float, float, float]:
        raw = os.getenv(key)
        if not raw:
            return default
        try:
            values = tuple(float(v.strip()) for v in raw.split(","))
        except ValueError as exc:
            raise ValueError(f"{key} must be three comma-separated numbers") from exc
        if len(values) != 3:
            raise ValueError(f"{key} must be three comma-separated numbers")
        return values

    @staticmethod
    def _env_targets() -> dict[str, tuple[float, float, float]]:
        raw = os.getenv("CRAZYSIM_TARGETS_JSON", "{}")
        try:
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise TypeError
            parsed = {str(name): tuple(float(v) for v in coords) for name, coords in value.items()}
            if any(len(coords) != 3 for coords in parsed.values()):
                raise ValueError
            return parsed
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ValueError("CRAZYSIM_TARGETS_JSON must map landmark names to [x,y,z] coordinates") from exc

    def _on_position(self, _timestamp: int, data: dict, _log_config: object) -> None:
        with self._position_lock:
            position = tuple(float(data[f"stateEstimate.{axis}"]) for axis in "xyz")
            received_at = time.monotonic()
            interval = received_at - self._position_received_at
            self._measured_speed = (math.dist(position, self._position) / interval
                                    if self._position_received_at and 0.04 <= interval <= 0.5 else None)
            self._position = position
            self.telemetry = dict(data)
            if "stateEstimate.yaw" in data:
                self._yaw_deg = float(data["stateEstimate.yaw"])
            if "range.front" in data:
                self._front_range_m = float(data["range.front"]) / 1000
            self._position_received_at = received_at
            if self.approach_trace is not None:
                self.approach_trace.append({"firmware_ms": _timestamp, **data})
            if self.flight_trace is not None:
                self.flight_trace.append({"firmware_ms": _timestamp, "action": self._active_action,
                                          "measured_speed_mps": self._measured_speed, **data})
        # Signal that the adapter can now expose an estimator reading to the harness.
        self._position_ready.set()

    def _current_position(self) -> tuple[float, float, float]:
        with self._position_lock:
            if time.monotonic() - self._position_received_at > 2.0:
                raise RuntimeError("Simulator position telemetry is stale")
            return self._position

    def _on_controller_data(self, timestamp: int, data: dict, _log_config: object) -> None:
        with self._position_lock:
            self._yaw_deg = float(data["stateEstimate.yaw"])
            if "range.front" in data:
                self._front_range_m = float(data["range.front"]) / 1000
        if self.controller_trace is not None:
            self.controller_trace.append({"firmware_ms": timestamp, "action": self._active_action, **data})

    def heading_and_range(self) -> tuple[float, float | None]:
        """Latest estimated yaw in radians and forward range in metres."""
        with self._position_lock:
            if self._yaw_deg is None:
                raise RuntimeError("Simulator yaw telemetry is not ready")
            return math.radians(self._yaw_deg), self._front_range_m

    def approach_sample(self):
        """One coherent pose and forward range reading from the simulator."""
        with self._position_lock:
            timestamp = self._position_received_at
            if time.monotonic() - timestamp > 0.5:
                raise RuntimeError("Approach telemetry is stale")
            if self.telemetry["supervisor.info"] & (32 | 64):
                raise RuntimeError("Simulator reports a tumble or lock")
            distance = self.telemetry["range.front"] / 1000
            if not 0 < distance < 4:
                raise RuntimeError("No surface within the forward range sensor's field of view")
            return timestamp, self._position, distance

    def observe(self, target_name: str, *, include_image: bool = True) -> Observation:
        if include_image and not self.camera_url:
            raise RuntimeError(
                "CRAZYSIM_CAMERA_URL is required for live visual perception. Configure an HTTP camera relay "
                "that returns a JPEG frame; see docs/CRAZYSIM_SETUP.md."
            )
        # Encode the relay response as a data URI for the vision provider. Telemetry-only reads skip the relay.
        image_uri = None
        if include_image:
            try:
                deadline = time.monotonic() + 5.0
                while True:
                    try:
                        with urlopen(self.camera_url, timeout=self.camera_timeout) as response:
                            image_bytes = response.read()
                            content_type = response.headers.get_content_type()
                        break
                    except HTTPError as exc:
                        # The 1 fps relay can temporarily have no new frame.
                        if exc.code != 503 or time.monotonic() >= deadline:
                            raise
                        time.sleep(0.4)
                if not image_bytes or not content_type.startswith("image/"):
                    raise ValueError("camera endpoint did not return an image")
                image_uri = f"data:{content_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
            except Exception as exc:
                raise RuntimeError(f"Could not fetch the CrazySim camera frame from {self.camera_url}: {exc}") from exc

        position = self._current_position()
        return Observation(
            position=position,
            home_position=self.home_position,
            airborne=position[2] > 0.12,
            target_name=target_name,
            target_position=self.target_positions.get(target_name),
            target_confirmed=self._target_confirmed,
            last_action_ok=self._last_action_ok,
            last_action_message=self._last_action_message,
            image_data_uri=image_uri,
        )

    def set_target_confirmed(self, confirmed: bool) -> None:
        self._target_confirmed = confirmed

    def execute(self, action: ProposedAction, target_name: str) -> tuple[bool, str]:
        del target_name
        self._active_action = action.name.value
        try:
            before = (0.0, 0.0, 0.0) if action.name == ActionName.LAND else self._current_position()
            if action.name == ActionName.TAKEOFF:
                height = float(action.arguments.get("height", self.takeoff_height))
                self._commander.takeoff(height, 2.0)
                self._wait_for_position(lambda p: abs(p[2] - height) <= 0.08,
                                        minimum_duration=2.0, maximum_speed=0.08)
                message = f"CrazySim takeoff reached {self._current_position()[2]:.2f} m."
            elif action.name == ActionName.MOVE_TO_WAYPOINT:
                x, y, z = (float(action.arguments[key]) for key in ("x", "y", "z"))
                yaw = float(action.arguments.get("yaw_rad", 0.0))
                distance = sum((a - b) ** 2 for a, b in zip(before, (x, y, z))) ** 0.5
                rotate = "yaw_rad" in action.arguments
                current_yaw = self.heading_and_range()[0] if rotate else yaw
                yaw_change = abs((yaw - current_yaw + math.pi) % (2 * math.pi) - math.pi)
                duration = max(2.0, distance / self.move_speed, yaw_change / math.radians(40))
                self._commander.go_to(x, y, z, yaw, duration, relative=False)
                def at_waypoint(p):
                    if math.dist(p, (x, y, z)) > 0.10:
                        return False
                    if not rotate:
                        return True
                    actual_yaw, _ = self.heading_and_range()
                    yaw_error = abs((yaw - actual_yaw + math.pi) % (2 * math.pi) - math.pi)
                    return yaw_error <= math.radians(8)
                self._wait_for_position(at_waypoint,
                                        timeout=max(self.command_timeout, duration + 12),
                                        minimum_duration=duration, maximum_speed=0.08,
                                        minimum_altitude=0.18)
                message = f"CrazySim reached waypoint ({x:.2f}, {y:.2f}, {z:.2f})."
            elif action.name == ActionName.INSPECT_LOCATION:
                message = "Inspection is visual: a fresh camera frame will be sent to the Perception Agent."
            elif action.name == ActionName.RETURN_HOME:
                x, y, _ = self.home_position
                z = max(self.takeoff_height, before[2])
                duration = max(2.0, (((x - before[0]) ** 2 + (y - before[1]) ** 2) ** 0.5) / self.move_speed)
                self._commander.go_to(x, y, z, 0.0, duration, relative=False)
                self._wait_for_position(lambda p: math.dist(p, (x, y, z)) <= 0.10,
                                        timeout=max(self.command_timeout, duration + 12),
                                        minimum_duration=duration, maximum_speed=0.08,
                                        minimum_altitude=0.18)
                message = "CrazySim returned to the configured home coordinates."
            elif action.name == ActionName.LAND:
                # Descend to just above the simulated floor before disarming.
                # The previous 2 s descent stopped the motors at 0.12 m,
                # leaving a visible free-fall at the end of every mission.
                self._commander.land(0.025, 5.0, yaw=None)
                self._wait_for_position(lambda p: p[2] <= 0.045,
                                        timeout=max(self.command_timeout, 12.0),
                                        minimum_duration=5.0)
                self._commander.stop()
                message = "CrazySim landing completed."
            elif action.name == ActionName.COMPLETE:
                message = "Mission completion recorded by the run harness."
            else:
                raise ValueError(f"Unsupported action: {action.name}")
            self._last_action_ok, self._last_action_message = True, message
            return True, message
        except Exception as exc:
            self._last_action_ok = False
            self._last_action_message = f"CrazySim action failed: {exc}"
            return False, self._last_action_message
        finally:
            self._active_action = "idle"

    def _wait_for_position(self, predicate, timeout: float | None = None,
                           minimum_duration: float = 0.0, maximum_speed: float | None = None,
                           minimum_altitude: float | None = None) -> None:
        # Require a full second inside the arrival region so crossing the boundary
        # at speed cannot immediately trigger a reversal or a landing command.
        started = time.monotonic()
        deadline = started + (timeout or self.command_timeout)
        settled_since = None
        while time.monotonic() < deadline:
            # The firmware reports a tumble/lock independently of the language
            # models. Stop waiting for arrival when it has already inhibited flight.
            if self.telemetry.get("supervisor.info", 0) & (32 | 64):
                raise RuntimeError("Simulator reports a tumbled or locked drone; reset the simulator before retrying")
            position = self._current_position()
            if minimum_altitude is not None and position[2] < minimum_altitude:
                raise RuntimeError(f"Altitude dropped below {minimum_altitude:.2f} m during flight: {position}")
            with self._position_lock:
                speed = self._measured_speed
            settled = (time.monotonic() - started >= minimum_duration and predicate(position)
                       and (maximum_speed is None or speed is not None and speed <= maximum_speed))
            if settled:
                if settled_since is None:
                    settled_since = time.monotonic()
                if time.monotonic() - settled_since >= 1.0:
                    return
            else:
                settled_since = None
            time.sleep(0.1)
        raise TimeoutError(f"Position did not reach the commanded state; latest pose={self._current_position()}")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if hasattr(self, "_controller_log_config"):
                self._controller_log_config.stop()
            if hasattr(self, "_log_config"):
                self._log_config.stop()
        finally:
            if hasattr(self, "_cf"):
                self._cf.close_link()
