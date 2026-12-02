# HSV + Depth Block Detector / HSV 与深度积木检测器

This folder contains the object detection algorithm and its ROS 2 entry point for the team robot project. It uses colour thresholds, aligned depth and physical size checks; it does not load a trained model.

本目录包含团队机器人项目的物体检测算法及 ROS 2 入口。它使用颜色阈值、对齐深度和真实尺寸判断，不加载训练模型。

## Pipeline / 处理流程

1. `hsv_segment.py` segments red, orange, yellow, green and blue regions in an RGB camera frame and finds connected components.
   `hsv_segment.py` 对彩色图像中的红、橙、黄、绿、蓝区域分割，提取连通区域。
2. `depth_measure.py` back-projects valid, aligned depth pixels using the colour-camera intrinsics and measures height and silhouette width relative to gravity.
   `depth_measure.py` 使用彩色相机内参将有效的对齐深度像素反投影到三维空间，并按重力方向测量高度与轮廓宽度。
3. `size_check.py` compares these measurements with the classes in `object_sizes.json`; `detector_core.py` combines the stages and filters cropped, tiny and sparse regions.
   `size_check.py` 将测量结果与 `object_sizes.json` 中的类别比较；`detector_core.py` 串联处理步骤并过滤被裁切、过小及稀疏的区域。
4. `ros_detector.py` synchronises camera messages, calls the core algorithm and publishes the results.
   `ros_detector.py` 匹配相机消息、调用核心算法并发布结果。

## Files / 文件

| File | English | 中文 |
| --- | --- | --- |
| `hsv_segment.py` | HSV thresholds and candidate masks | HSV 阈值与候选掩码 |
| `depth_measure.py` | 3D measurement from aligned depth | 对齐深度的三维测量 |
| `size_check.py` | Same-colour physical-size matching | 同颜色类别的真实尺寸匹配 |
| `detector_core.py` | ROS-independent detection pipeline | 不依赖 ROS 的检测流程 |
| `ros_image_utils.py` | ROS image decoding and timestamp matching | ROS 图像解码与时间戳匹配 |
| `object_sizes.json` | Seven class dimensions, in millimetres | 七类物体的尺寸，单位毫米 |
| `ros_detector.py` | ROS 2 subscriptions and output topics | ROS 2 订阅与输出话题 |
| `run_detector.sh` | Convenience launcher | 启动脚本 |

## Requirements / 运行条件

- Ubuntu with ROS 2 Jazzy, `rclpy`, `sensor_msgs`, `std_msgs`, Python 3, NumPy and OpenCV (`cv2`). The launcher sources `/opt/ros/jazzy/setup.bash`.
  Ubuntu、ROS 2 Jazzy、`rclpy`、`sensor_msgs`、`std_msgs`、Python 3、NumPy 和 OpenCV（`cv2`）。启动脚本会加载 `/opt/ros/jazzy/setup.bash`。
- A RealSense D435i or equivalent RGB-D source publishing a colour image, **depth aligned to colour**, matching colour `CameraInfo`, and stationary accelerometer data. Verify the actual topic names on the deployment computer.
  RealSense D435i 或等效 RGB-D 数据源，需要发布彩色图、**对齐到彩色图的深度图**、匹配的彩色相机内参，以及静止状态下的加速度计数据。请在部署电脑上核实话题名称。
- Default input topics: `/camera/camera/color/image_raw`, `/camera/camera/aligned_depth_to_color/image_raw`, `/camera/camera/color/camera_info`, `/camera/camera/accel/sample`.
  默认输入话题见上一行；可通过命令行参数修改。

## Run / 运行

Start the camera driver in one terminal. Enable colour, depth, alignment and the D435i accelerometer; the detector will report if the accelerometer topic is missing. An example for a compatible `realsense2_camera` launch is:

先在一个终端启动相机驱动，启用彩色、深度、深度对齐和 D435i 加速度计。若加速度计话题缺失，检测器会报告。兼容的 `realsense2_camera` 示例命令如下：

```bash
source /opt/ros/jazzy/setup.bash
ros2 launch realsense2_camera rs_launch.py \
  camera_namespace:=camera camera_name:=camera \
  enable_color:=true enable_depth:=true \
  align_depth.enable:=true enable_sync:=true enable_accel:=true
```

Start the detector from the repository root in another terminal:

在另一个终端从仓库根目录启动检测器：

```bash
bash hsv_depth/run_detector.sh
```

`run_detector.sh` uses `python3` by default. Set `DETECTION_PYTHON` to an interpreter that can import both ROS packages and NumPy/OpenCV if needed:

`run_detector.sh` 默认使用 `python3`。如需指定能同时导入 ROS 包及 NumPy/OpenCV 的解释器，可设置 `DETECTION_PYTHON`：

```bash
DETECTION_PYTHON=/path/to/python bash hsv_depth/run_detector.sh \
  --targets red_cuboid blue_cuboid yellow_cube
```

These three targets are the current defaults. To detect all seven classes, pass all their keys from `object_sizes.json` to `--targets`. Tune `--min-area`, `--tol-mm`, `--tol-pct`, `--roi`, `--min-fill` and `--min-area-mm2` on the robot's actual camera placement and lighting.

上述三个目标是当前默认值。要检测全部七类，请将 `object_sizes.json` 中的类别名全部传给 `--targets`。应针对机器人实际相机位置和照明调整面积、尺寸容差、ROI 和填充比例等参数。

If accelerometer data is unavailable, `--assume-level --pitch-deg 0` explicitly assumes a level, stationary camera. Set the measured downward pitch if the camera is tilted. This assumption changes the geometric measurement, so validate it before use.

如果没有加速度计数据，可以使用 `--assume-level --pitch-deg 0`，明确假设相机静止且水平。若相机向下倾斜，应填入测量得到的俯角；此假设会影响几何测量，使用前需验证。

## Outputs and integration / 输出与系统集成

| Topic | ROS type | Content / 内容 |
| --- | --- | --- |
| `/blocks/detections` | `std_msgs/String` | JSON with candidates, measurements and verdicts / 包含候选、尺寸与判断结果的 JSON |
| `/blocks/positions` | `std_msgs/String` | JSON positions for accepted or ambiguous candidates / 已接受或存在歧义候选的位置 JSON |
| `/blocks/annotated_xyz` | `sensor_msgs/Image` | Annotated BGR camera image / 绘有检测结果的 BGR 图像 |

`camera_xyz_m` is the median visible-surface point in the **colour optical frame** (`x` right, `y` down, `z` forward), in metres. It is not a base-frame grasp pose. The integration node must transform it using the camera extrinsics/TF before navigation or manipulation.

`camera_xyz_m` 是**彩色相机光学坐标系**中可见表面点的中位位置，单位为米（`x` 向右、`y` 向下、`z` 向前）。它不是机器人底盘坐标系中的抓取位姿。导航或操作模块使用前，需要借助相机外参／TF 进行坐标变换。

Possible verdicts include `accepted`, `ambiguous`, `rejected`, `cropped` and `no_measurement`. Only `accepted` has an unambiguous class `label`; an `ambiguous` result lists candidates in `possible`.

可能的判断结果包括 `accepted`、`ambiguous`、`rejected`、`cropped` 和 `no_measurement`。只有 `accepted` 的 `label` 表示唯一类别；`ambiguous` 的候选类别列在 `possible` 中。

## Scope and limitations / 范围与局限

The HSV thresholds were based on labelled D435i images and may change under different lighting. Depth must be aligned to the colour image. Dimensions describe the visible surface and can be affected by occlusion, camera motion, invalid depth and perspective. This repository folder contains the algorithm and ROS entry point; camera recordings, annotations, evaluation logs and Python environments are deliberately excluded.

HSV 阈值依据已标注的 D435i 图像制定，光照变化后可能需要重新调整。深度必须与彩色图对齐。尺寸来自可见表面，可能受遮挡、相机运动、无效深度和视角影响。本目录仅包含算法与 ROS 入口，不包含相机录像、标注、评估日志或 Python 环境。
