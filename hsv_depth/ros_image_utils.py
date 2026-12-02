"""Small ROS Image decoders; no cv_bridge or ROS imports needed here."""
import numpy as np


def _image_view(msg, dtype, channels=1):
    height, width, step = int(msg.height), int(msg.width), int(msg.step)
    dtype = np.dtype(dtype)
    if height <= 0 or width <= 0 or step < width*channels*dtype.itemsize:
        raise ValueError("Invalid Image dimensions or row step")
    data=memoryview(msg.data)
    if data.nbytes < height*step:
        raise ValueError("Image data shorter than height * step")
    shape=(height,width) if channels==1 else (height,width,channels)
    strides=(step,dtype.itemsize) if channels==1 else (step,channels*dtype.itemsize,dtype.itemsize)
    return np.ndarray(shape,dtype=dtype,buffer=data,strides=strides)


def color_bgr(msg):
    """RealSense ROS default rgb8 -> OpenCV BGR uint8."""
    if msg.encoding.lower() not in ("rgb8","bgr8"):
        raise ValueError(f"Expected rgb8/bgr8 colour image, got {msg.encoding}")
    image=_image_view(msg,np.uint8,3)
    if msg.encoding.lower()=="rgb8":
        image=image[:,:,::-1]
    return np.ascontiguousarray(image)


def depth_meters(msg):
    """RealSense ROS 16UC1 is mm; REP-118 32FC1 is metres.

    Only use this on an ALIGNED depth topic, not unaligned depth/image_rect_raw.
    """
    byte_order=">" if msg.is_bigendian else "<"
    if msg.encoding.upper()=="16UC1":
        return _image_view(msg,byte_order+"u2").astype(np.float32)*0.001
    if msg.encoding.upper()=="32FC1":
        return _image_view(msg,byte_order+"f4").astype(np.float32)
    raise ValueError(f"Unsupported depth encoding: {msg.encoding}")


def stamp_seconds(msg):
    return int(msg.header.stamp.sec)+int(msg.header.stamp.nanosec)*1e-9


def matched_depth(color, candidates, tolerance, now, max_age):
    """Match by sensor timestamp AND optical frame, reject old arrivals.

    candidates contains (ROS Image, monotonic arrival time) pairs.
    Returns (message, signed depth-minus-colour time difference) or (None,None).
    Equal dimensions alone do not prove image alignment.
    """
    stamp=stamp_seconds(color)
    if stamp <= 0 or not color.header.frame_id:
        return None,None
    compatible=[]
    for depth,arrival in candidates:
        if now-arrival > max_age:
            continue
        if depth.header.frame_id!=color.header.frame_id:
            continue
        if (depth.width,depth.height)!=(color.width,color.height):
            continue
        delta=stamp_seconds(depth)-stamp
        if abs(delta)<=tolerance:
            compatible.append((abs(delta),depth,delta))
    if not compatible:
        return None,None
    _,depth,delta=min(compatible,key=lambda value:value[0])
    return depth,delta
