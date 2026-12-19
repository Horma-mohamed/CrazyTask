#!/usr/bin/env bash
# Inside the dedicated ROS Humble container, after the Gazebo packages install.
set -eo pipefail
source /opt/ros/humble/setup.bash
export DEBIAN_FRONTEND=noninteractive MAKEFLAGS=-j2
apt-get install -y --no-install-recommends ros-humble-motion-capture-tracking-interfaces libusb-1.0-0-dev python3-transforms3d
cd /work/firmware/sitl_make
cmake -S . -B build
cmake --build build --target cf2 -j2
cmake -S ../tools/crazyflie-simulation/simulator_files/gazebo/plugins/CrazySim -B build/build_crazysim_gz
cmake --build build/build_crazysim_gz -j2
python3 /uav/run_simulation/build_clock.py
cd /work/ws
source install/setup.bash
colcon build --base-paths /sim/crazyswarm2_ws/src/crazyswarm2 --packages-select crazyflie --cmake-args -DBUILD_TESTING=OFF
