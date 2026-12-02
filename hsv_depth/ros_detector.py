"""D435i ROS 2 detector: HSV colour, gravity-aware depth and size matching."""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import sys
import threading
import time

from detector_core import analyse
from ros_image_utils import color_bgr, depth_meters, matched_depth, stamp_seconds

ROOT = Path(__file__).resolve().parent
VERDICT_BGR = {'accepted': (0, 200, 0), 'ambiguous': (0, 200, 255)}
GREY = (140, 140, 140)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sizes', type=Path, default=ROOT / 'object_sizes.json')
    p.add_argument('--color-topic', default='/camera/camera/color/image_raw')
    p.add_argument('--depth-topic', default='/camera/camera/aligned_depth_to_color/image_raw')
    p.add_argument('--camera-info-topic', default='/camera/camera/color/camera_info')
    p.add_argument('--accel-topic', default='/camera/camera/accel/sample')
    p.add_argument('--detections-output', default='/blocks/detections')
    p.add_argument('--positions-output', default='/blocks/positions')
    p.add_argument('--image-output', default='/blocks/annotated_xyz')
    p.add_argument('--max-rate', type=float, default=5.)
    p.add_argument('--max-age', type=float, default=2.)
    p.add_argument('--sync-tolerance', type=float, default=.05)
    p.add_argument('--min-area', type=int, default=250)
    p.add_argument('--tol-mm', type=float, default=6., help='Absolute size tolerance in mm')
    p.add_argument('--tol-pct', type=float, default=.08, help='Relative size tolerance')
    p.add_argument('--targets', nargs='+', default=['red_cuboid', 'blue_cuboid', 'yellow_cube'],
                   help='Detect only these classes (see object_sizes.json)')
    p.add_argument('--min-fill', type=float, default=.5, help='Minimum silhouette fill ratio')
    p.add_argument('--min-area-mm2', type=float, default=220., help='Minimum physical area in mm^2')
    p.add_argument('--assume-level', action='store_true',
                   help='Assume a stationary level camera instead of using the accelerometer')
    p.add_argument('--pitch-deg', type=float, default=0.,
                   help='With --assume-level: downward camera pitch in degrees')
    p.add_argument('--roi', type=int, nargs=4, metavar=('X1', 'Y1', 'X2', 'Y2'))
    a, ros = p.parse_known_args()
    if a.max_rate <= 0 or a.min_area < 1 or a.tol_mm < 0 or a.tol_pct < 0:
        p.error('invalid numeric argument')
    if a.roi and (a.roi[0] >= a.roi[2] or a.roi[1] >= a.roi[3]):
        p.error('invalid ROI')
    return a, ros


def main():
    a, ros = parse_args()
    import cv2
    import numpy as np
    import rclpy
    from rclpy.executors import ExternalShutdownException
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, Image, Imu
    from std_msgs.msg import String
    sizes = json.loads(a.sizes.read_text(encoding='utf-8'))
    unknown = [t for t in a.targets if t not in sizes]
    if unknown:
        raise SystemExit(f'Unknown target classes: {unknown}; available: {list(sizes)}')
    sizes = {t: sizes[t] for t in a.targets}

    class Detector(Node):
        def __init__(self):
            super().__init__('hsv_depth_detector')
            self.lock = threading.Lock()
            self.color = None; self.arrival = 0.; self.version = 0; self.done = -1
            self.depths = deque(maxlen=24); self.depth_count = 0; self.info = None
            self.accel = deque(maxlen=30); self.accel_count = 0; self.last_accel = None
            self.last_log = 0.; self.warned_dist = False
            sub = self.create_subscription
            sub(Image, a.color_topic, self.on_color, qos_profile_sensor_data)
            sub(Image, a.depth_topic, self.on_depth, qos_profile_sensor_data)
            sub(CameraInfo, a.camera_info_topic, self.on_info, qos_profile_sensor_data)
            sub(Imu, a.accel_topic, self.on_accel, qos_profile_sensor_data)
            self.image_pub = self.create_publisher(Image, a.image_output, 1)
            self.det_pub = self.create_publisher(String, a.detections_output, 10)
            self.pos_pub = self.create_publisher(String, a.positions_output, 10)
            self.create_timer(1 / a.max_rate, self.process)
            self.get_logger().info('HSV colour + gravity-aware depth size check; no model, no YOLO')
            if a.assume_level:
                self.get_logger().info(f'gravity: ASSUMED level camera, pitch {a.pitch_deg} deg (no accelerometer)')
            else:
                self.get_logger().info(f'accel topic: {a.accel_topic}')

        def on_info(self, msg):
            self.info = msg
            if not self.warned_dist and any(abs(x) > 1e-9 for x in msg.d):
                self.get_logger().warning('CameraInfo has non-zero distortion; pinhole back-projection ignores it')
                self.warned_dist = True

        def on_color(self, msg):
            with self.lock:
                self.color = msg; self.arrival = time.monotonic(); self.version += 1

        def on_depth(self, msg):
            with self.lock:
                self.depths.append((msg, time.monotonic())); self.depth_count += 1

        def on_accel(self, msg):
            v = msg.linear_acceleration
            with self.lock:
                self.accel.append((v.x, v.y, v.z)); self.accel_count += 1; self.last_accel = (v.x, v.y, v.z)

        def up_vector(self):
            """Return the accelerometer-based up vector and a stability flag."""
            if a.assume_level:
                p = math.radians(a.pitch_deg)
                return np.array([0., -math.cos(p), -math.sin(p)]), True
            with self.lock:
                samples = np.array(self.accel, float)
            if len(samples) < 5:
                return None, False
            norm = np.linalg.norm(samples, axis=1)
            mean = samples.mean(axis=0)
            if not 9.0 <= float(np.linalg.norm(mean)) <= 10.6:
                return None, False
            steady = float(norm.std()) < .15 and float(samples.std(axis=0).max()) < .3
            return (mean / np.linalg.norm(mean)), steady

        def log_gravity_problem(self):
            if self.accel_count == 0:
                names = [n for n, _ in self.get_topic_names_and_types() if 'accel' in n.lower() or 'imu' in n.lower()]
                self.get_logger().warning(
                    f'No accelerometer messages on {a.accel_topic}. Start the camera with enable_accel:=true. '
                    f'Topics containing accel/imu: {names or "none"}')
            else:
                x, y, z = self.last_accel
                self.get_logger().warning(
                    f'Accelerometer data unusable: last=({x:.2f},{y:.2f},{z:.2f}) |a|={math.sqrt(x*x+y*y+z*z):.2f} '
                    f'(need 9.0-10.6 m/s^2 averaged over the last 5-30 samples)')

        def log_depth_problem(self, color, buffer, info):
            if info is None:
                self.get_logger().warning(f'CameraInfo missing or does not match the colour image (topic {a.camera_info_topic})')
            if not buffer:
                self.get_logger().warning(
                    f'No recent depth frames (received {self.depth_count} in total) on {a.depth_topic}. '
                    f'Check: ros2 topic hz {a.depth_topic}')
                return
            d = buffer[-1][0]
            delta = stamp_seconds(d) - stamp_seconds(color)
            self.get_logger().warning(
                f'Depth present but not matched: depth frame_id={d.header.frame_id!r} colour frame_id={color.header.frame_id!r}; '
                f'size {d.width}x{d.height} vs {color.width}x{color.height}; '
                f'timestamp delta={delta:+.3f}s (tolerance {a.sync_tolerance}s)')

        def publish_json(self, pub, data):
            m = String(); m.data = json.dumps(data, ensure_ascii=False, allow_nan=False); pub.publish(m)

        def process(self):
            now = time.monotonic()
            with self.lock:
                color = self.color; age = now - self.arrival; version = self.version
                buffer = list(self.depths)
            if color is None or age > a.max_age or version == self.done:
                return
            self.done = version
            try:
                frame = color_bgr(color)
                depth, skew = matched_depth(color, buffer, a.sync_tolerance, now, a.max_age)
                info = self.info
                if info is not None and (info.header.frame_id != color.header.frame_id or
                                         (info.width, info.height) != (color.width, color.height)):
                    info = None
                up, steady = self.up_vector()
                detections = []
                if depth is not None and info is not None:
                    detections = analyse(frame, depth_meters(depth), info, up, sizes, cv2,
                                         min_area=a.min_area, tol_mm=a.tol_mm, tol_pct=a.tol_pct, roi=a.roi, min_fill=a.min_fill, min_area_mm2=a.min_area_mm2)
                overlay = frame.copy(); positions = []
                for d in detections:
                    x1, y1, x2, y2 = d['bbox_xyxy']; v = d['verdict']
                    colour = VERDICT_BGR.get(v, GREY)
                    cv2.rectangle(overlay, (x1, y1), (x2, y2), colour, 2 if v in VERDICT_BGR else 1)
                    m = d['measured']
                    name = d['label'] or ('/'.join(p.replace('_', ' ') for p in d['possible']) if v == 'ambiguous'
                                          else f"{d['color']}: {v}")
                    cv2.putText(overlay, name, (x1, max(14, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, .45, colour, 1)
                    if m['status'] == 'ok':
                        cv2.putText(overlay, f"H{m['height_mm']:.0f} W{m['cross_mm']:.0f}mm", (x1, min(470, y2 + 15)),
                                    cv2.FONT_HERSHEY_SIMPLEX, .4, (255, 255, 255), 1)
                    if v in ('accepted', 'ambiguous') and d['camera_xyz_m']:
                        positions.append(dict(color=d['color'], label=d['label'], possible=d['possible'],
                                              camera_xyz_m=d['camera_xyz_m'], bbox_xyxy=d['bbox_xyxy']))
                    if m['status'] not in ('bad_up_vector', 'few_depth_pixels'):
                      self.get_logger().info(
                        f"MEAS {d['color']:6s} {v:14s} {str(d['label']):20s} H={m['height_mm']} W={m['cross_mm']} "
                        f"R={m['range_mm']} d={m['distance_m']} px={m['object_pixels']} fill={m['fill_ratio']} {m['status']}")
                stamp = dict(sec=int(color.header.stamp.sec), nanosec=int(color.header.stamp.nanosec))
                common = dict(stamp=stamp, camera_frame=color.header.frame_id,
                              depth_timestamp_delta_s=skew, gravity_up_camera=None if up is None else [round(float(x), 3) for x in up],
                              imu_steady=bool(steady))
                self.publish_json(self.det_pub, dict(**common, detections=detections_json(detections)))
                self.publish_json(self.pos_pub, dict(**common, positions=positions,
                    note='Visible-surface median in camera RGB optical frame (x right, y down, z forward), metres.'))
                msg = Image(); msg.header = color.header; msg.height, msg.width = overlay.shape[:2]
                msg.encoding = 'bgr8'; msg.is_bigendian = 0; msg.step = msg.width * 3
                msg.data = np.ascontiguousarray(overlay).tobytes(); self.image_pub.publish(msg)
                if now - self.last_log > 3:
                    self.get_logger().info(f'candidates={len(detections)} gravity={"ok" if up is not None else "MISSING"} '
                                           f'steady={steady} depth={depth is not None} info={info is not None} '
                                           f'no_depth_candidates={sum(1 for d in detections if d["measured"]["status"] == "few_depth_pixels")} '
                                           f'(too close <0.3m or not enough depth)')
                    if depth is None:
                        self.log_depth_problem(color, buffer, info)
                    if up is None:
                        self.log_gravity_problem()
                    else:
                        self.get_logger().info(f'up (camera optical frame) = {[round(float(x), 2) for x in up]}')
                    self.last_log = now
            except Exception as exc:
                if now - self.last_log > 3:
                    self.get_logger().error(f'Frame failed: {exc!r}'); self.last_log = now

    def detections_json(items):
        return [{k: v for k, v in d.items()} for d in items]

    rclpy.init(args=ros); node = None
    try:
        node = Detector(); rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('ERROR:', exc, file=sys.stderr); sys.exit(1)
