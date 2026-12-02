#!/usr/bin/env bash
set -e
source /opt/ros/jazzy/setup.bash
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
detector_python="${DETECTION_PYTHON:-python3}"
exec "$detector_python" "$script_dir/ros_detector.py" "$@"
