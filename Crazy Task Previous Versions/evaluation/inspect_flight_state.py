"""Record controller feedback during a simulated takeoff for fault diagnosis."""

import time
from cflib.crazyflie.log import LogConfig
from crazytask.simulators.crazysim_adapter import CrazySimAdapter


def main():
    adapter = CrazySimAdapter()
    log = LogConfig("ControlDebug", 500)
    for name, kind in [("stateEstimate.z", "float"), ("ctrltarget.z", "float"), ("controller.cmd_thrust", "float"),
                       ("motor.m1", "uint32_t"), ("supervisor.info", "uint16_t")]:
        log.add_variable(name, kind)
    log.data_received_cb.add_callback(lambda timestamp, data, config: print(data, flush=True))
    adapter._scf.cf.log.add_config(log)
    try:
        log.start()
        adapter._commander.takeoff(0.5, 2)
        time.sleep(8)
    finally:
        adapter._commander.land(0, 2)
        time.sleep(3)
        adapter._commander.stop()
        log.stop()
        adapter.close()


if __name__ == "__main__":
    main()
