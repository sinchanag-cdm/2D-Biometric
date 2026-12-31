"""face/camera.py - webcam capture for FaceLock (Member 3)."""
import time
import cv2

CAMERA_INDEX = 0  # 0 = default webcam


def open_camera(index=CAMERA_INDEX):
    """Open the webcam and return the camera object."""
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)  # Windows DirectShow backend
    if not cap.isOpened():
        cap.release()
        cap = cv2.VideoCapture(index)  # fall back to OpenCV's default backend
    if not cap.isOpened():
        raise RuntimeError("Could not open the webcam. Is another app using it?")
    # The first few frames are often dark while the camera adjusts.
    for _ in range(5):
        cap.read()
    return cap


def read_frame(cap):
    """Read one frame from an open camera and return it."""
    ok, frame = cap.read()
    if not ok or frame is None:
        raise RuntimeError("Could not read a frame from the webcam.")
    return frame


def capture_frames(count=10, delay=0.2, index=CAMERA_INDEX):
    """Capture `count` frames, `delay` seconds apart. Used for enrolment."""
    cap = open_camera(index)
    frames = []
    try:
        for _ in range(count):
            frames.append(read_frame(cap))
            time.sleep(delay)
    finally:
        cap.release()  # always give the camera back, even if an error happens
    return frames


def preview():
    """Show live video in a window. Press q to quit. For testing only."""
    cap = open_camera()
    try:
        while True:
            frame = read_frame(cap)
            cv2.imshow("FaceLock camera preview (press q to quit)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    preview()