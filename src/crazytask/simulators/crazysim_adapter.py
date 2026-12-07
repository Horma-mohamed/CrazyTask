"""CrazySim Software-in-the-Loop adapter using Bitcraze cflib."""

from __future__ import annotations

import base64
import json
import os
import threading
import time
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
        self._position_lock = threading.Lock()
        self._position_ready = threading.Event()
        self._position_received_at = 0.0
        self._last_action_ok: bool | None = None
        self._last_action_message = "Connected to CrazySim; waiting for telemetry."
        self._target_confirmed = False
        self._closed = False

        try:
            # Load cflib only when the simulation backend is opened so local mocks can run without it.
            import cflib.crtp
            from cflib.crazyflie import Crazyflie
            from cflib.crazyflie.log import LogConfig
            from cflib.crazyflie.syncCrazyflie import SyncCrazyflie
        except ImportError as exc:
            raise RuntimeError(
                "CrazySim needs Bitcraze cflib from its current source repository. "
                "Install the simulator extra with: pip install -e '.[simulator]'"
            ) from exc

        cflib.crtp.init_drivers(enable_debug_driver=False)
        self._scf = SyncCrazyflie(self.uri, cf=Crazyflie(rw_cache=".cache/crazyflie"))
        try:
            self._scf.open_link()
            # Parameter writes are asynchronous. Wait for the firmware's reply
            # before allowing the first flight command to use this channel.
            enabled = threading.Event()

            def on_enabled(name, value):
                if str(value) == "1":
                    enabled.set()

            self._scf.cf.param.add_update_callback(group="commander", name="enHighLevel", cb=on_enabled)
            try:
                self._scf.cf.param.set_value("commander.enHighLevel", "1")
                if not enabled.wait(10):
                    raise TimeoutError("Firmware did not confirm high-level commander enablement")
            finally:
                self._scf.cf.param.remove_update_callback(group="commander", name="enHighLevel", cb=on_enabled)
            # Optional simulator calibration, recorded by the diagnostic runner.
            # A mass setting is relevant when selecting the Mellinger controller.
            for variable, environment in (("stabilizer.controller", "CRAZYSIM_CONTROLLER"),
                                          ("ctrlMel.mass", "CRAZYSIM_MASS_KG")):
                value = os.getenv(environment)
                if value:
                    self._scf.cf.param.set_value(variable, value)
            self._commander = self._scf.cf.high_level_commander
            self._log_config = LogConfig(name="CrazyTaskPose", period_in_ms=100)
            for variable in ("stateEstimate.x", "stateEstimate.y", "stateEstimate.z"):
                self._log_config.add_variable(variable, "float")
            # Controller evidence distinguishes command rejection from a physics
            # or motor problem when an expected movement times out.
            self._log_config.add_variable("ctrltarget.z", "float")
            self._log_config.add_variable("motor.m1", "uint32_t")
            self._log_config.add_variable("supervisor.info", "uint16_t")
            self._scf.cf.log.add_config(self._log_config)
            self._log_config.data_received_cb.add_callback(self._on_position)
            self._log_config.start()
        except Exception:
            self._scf.close_link()
            raise
        if not self._position_ready.wait(timeout=8.0):
            self.close()
            raise RuntimeError(
                f"Connected to {self.uri}, but Crazyflie position telemetry did not arrive. "
                "Check that CrazySim is running with its SITL pose estimator enabled."
            )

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
            self._position = tuple(float(data[f"stateEstimate.{axis}"]) for axis in "xyz")
            self.telemetry = dict(data)
            self._position_received_at = time.monotonic()
        # Signal that the adapter can now expose an estimator reading to the harness.
        self._position_ready.set()

    def _current_position(self) -> tuple[float, float, float]:
        with self._position_lock:
            if time.monotonic() - self._position_received_at > 2.0:
                raise RuntimeError("Simulator position telemetry is stale")
            return self._position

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
                with urlopen(self.camera_url, timeout=self.camera_timeout) as response:
                    image_bytes = response.read()
                    content_type = response.headers.get_content_type()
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
        try:
            before = (0.0, 0.0, 0.0) if action.name == ActionName.LAND else self._current_position()
            if action.name == ActionName.TAKEOFF:
                height = float(action.arguments.get("height", self.takeoff_height))
                self._commander.takeoff(height, 2.0)
                self._wait_for_position(lambda p: abs(p[2] - height) <= 0.08)
                message = f"CrazySim takeoff reached {self._current_position()[2]:.2f} m."
            elif action.name == ActionName.MOVE_TO_WAYPOINT:
                x, y, z = (float(action.arguments[key]) for key in ("x", "y", "z"))
                distance = sum((a - b) ** 2 for a, b in zip(before, (x, y, z))) ** 0.5
                duration = max(2.0, distance / self.move_speed)
                self._commander.go_to(x, y, z, 0.0, duration, relative=False)
                self._wait_for_position(lambda p: sum((a - b) ** 2 for a, b in zip(p, (x, y, z))) ** 0.5 <= 0.10)
                message = f"CrazySim reached waypoint ({x:.2f}, {y:.2f}, {z:.2f})."
            elif action.name == ActionName.INSPECT_LOCATION:
                message = "Inspection is visual: a fresh camera frame will be sent to the Perception Agent."
            elif action.name == ActionName.RETURN_HOME:
                x, y, _ = self.home_position
                z = max(self.takeoff_height, before[2])
                duration = max(2.0, (((x - before[0]) ** 2 + (y - before[1]) ** 2) ** 0.5) / self.move_speed)
                self._commander.go_to(x, y, z, 0.0, duration, relative=False)
                self._wait_for_position(lambda p: sum((a - b) ** 2 for a, b in zip(p, (x, y, z))) ** 0.5 <= 0.10)
                message = "CrazySim returned to the configured home coordinates."
            elif action.name == ActionName.LAND:
                self._commander.land(0.0, 2.0)
                self._wait_for_position(lambda p: p[2] <= 0.12)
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

    def _wait_for_position(self, predicate, timeout: float | None = None) -> None:
        # Require a full second inside the arrival region so crossing the boundary
        # at speed cannot immediately trigger a reversal or a landing command.
        deadline = time.monotonic() + (timeout or self.command_timeout)
        settled_since = None
        while time.monotonic() < deadline:
            # The firmware reports a tumble/lock independently of the language
            # models. Stop waiting for arrival when it has already inhibited flight.
            if self.telemetry.get("supervisor.info", 0) & (32 | 64):
                raise RuntimeError("Simulator reports a tumbled or locked drone; reset the simulator before retrying")
            if predicate(self._current_position()):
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
            if hasattr(self, "_log_config"):
                self._log_config.stop()
        finally:
            if hasattr(self, "_scf"):
                self._scf.close_link()
