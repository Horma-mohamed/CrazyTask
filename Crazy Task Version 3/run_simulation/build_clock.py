"""Build the Gazebo-clock variant in the UAV-only container. Never edit /sim."""
from pathlib import Path
import subprocess

root = Path('/work/firmware')
assert root.resolve() == root and (Path(__file__).resolve().parents[1] / 'evaluation/stability_trial.py').is_file()
# A shared page avoids ROS, socket and scheduling jitter in the timer signal.
# Only this single-vehicle simulator uses the page. Off by default in binaries.
shared = """
#include <sys/mman.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdint.h>
static uint64_t *uav_page(void) {
    const char *name = getenv("UAV_CLOCK_FILE");
    if (!name) return NULL;
    int fd = open(name, O_RDWR);
    if (fd < 0) abort();
    void *p = mmap(NULL,4096,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    close(fd);
    if (p == MAP_FAILED) abort();
    return (uint64_t *)p;
}
"""
port = root / 'vendor/FreeRTOS/portable/ThirdParty/GCC/Posix/port.c'
plugin = root / 'tools/crazyflie-simulation/simulator_files/gazebo/plugins/CrazySim/crazysim_plugin.cpp'


def original(path):
    backup = path.with_suffix(path.suffix+'.original')
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
    return backup.read_text()


# FreeRTOS still schedules tasks normally. Wall-clock signals can only
# advance its tick count when physics has advanced by a full tick.
s = original(port)
assert s.count('void prvSetupTimerInterrupt( void )\n{') == 1
s = s.replace('void prvSetupTimerInterrupt( void )\n{', shared + """
static uint64_t *uav_clock;
static uint64_t uav_tick;
void prvSetupTimerInterrupt( void )
{
    uav_clock = uav_page();
    if (uav_clock) {
        uav_tick = __atomic_load_n(uav_clock, __ATOMIC_ACQUIRE);
        __atomic_store_n(uav_clock+1,uav_tick+1,__ATOMIC_RELEASE);
    }""")
s = s.replace('itimer.it_interval.tv_usec = portTICK_RATE_MICROSECONDS;',
              'itimer.it_interval.tv_usec = uav_clock ? 500 : portTICK_RATE_MICROSECONDS;')
assert s.count('uint64_t xExpectedTicks;') == 1
s = s.replace('uint64_t xExpectedTicks;', """
    if (uav_clock) {
        uint64_t next = uav_tick + portTICK_RATE_MICROSECONDS;
        if (__atomic_load_n(uav_clock,__ATOMIC_ACQUIRE) < next) return;
        uav_tick = next;
        __atomic_store_n(uav_clock+1,next+1,__ATOMIC_RELEASE);
    }""")
port.write_text(s)
# Limit runaway physics if the OS deschedules the firmware. Do not block
# forever if the firmware process exits. Zero means no client yet.
s = original(plugin)
assert s.count('writeMotors();') == 1
s = s.replace('#include <future>', '#include <future>\n'+shared)
s = s.replace('writeMotors();', """
    static uint64_t *clockPage = uav_page();
    if (clockPage && !_info.paused) {
        const auto now = std::chrono::duration_cast<std::chrono::microseconds>(_info.simTime).count();
        __atomic_store_n(clockPage, (uint64_t)now, __ATOMIC_RELEASE);
        for (int i=0; i<2000; ++i) {
            const auto ack = __atomic_load_n(clockPage+1,__ATOMIC_ACQUIRE);
            if (!ack || ack+2000 >= (uint64_t)now) break;
            usleep(100);
            if (i == 1999) throw std::runtime_error("UAV firmware clock stalled");
        }
    }
    writeMotors();""")
plugin.write_text(s)
build = root / 'sitl_make/build'
for directory,target in [(build,'cf2'),(build/'build_crazysim_gz','gz_crazysim_plugin')]:
    subprocess.run(['cmake','--build',str(directory),'--target',target,'-j2'],check=True)
