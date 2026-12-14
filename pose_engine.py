from dataclasses import dataclass
from itertools import combinations
import os
from pathlib import Path
import sys
from threading import Condition, Thread
import time

import cv2
import numpy as np


CONFIDENCE = 0.40
DEFAULT_GOAL = 75
PLAYER_MARGIN = 10
HOLD_SECONDS = 1.0
MAX_FRAME_GAP = 1.35
LINKS = ((0, 1), (0, 2), (2, 4), (1, 3), (3, 5), (0, 6), (1, 7),
         (6, 7), (6, 8), (8, 10), (7, 9), (9, 11))
TRIPLETS = np.array(((0, 2, 4), (1, 3, 5), (2, 0, 6), (3, 1, 7),
                     (0, 6, 8), (1, 7, 9), (6, 8, 10), (7, 9, 11)))
GROUPS = ("Локти", "Плечи", "Таз", "Колени")


@dataclass(frozen=True)
class Pose:
    points: np.ndarray
    valid: np.ndarray
    position: float
    quality: float


@dataclass(frozen=True)
class Assessment:
    score: float | None
    coverage: int
    groups: tuple = (None,) * 4


MISSING_POSE = Assessment(None, 0)


@dataclass(frozen=True)
class Frame:
    timestamp: float
    image: np.ndarray
    poses: tuple
    inference_ms: int


def angles(points):
    first, center, last = points[TRIPLETS].transpose(1, 0, 2)
    a, b = first - center, last - center
    length = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
    cosine = np.divide(np.sum(a * b, axis=1), length,
                       out=np.full(length.shape, np.nan), where=length > 1e-6)
    return np.degrees(np.arccos(np.clip(cosine, -1, 1)))


def assess(pose, target_angles):
    if pose is None:
        return MISSING_POSE
    delta = angles(pose.points) - target_angles
    visible = pose.valid[TRIPLETS].all(axis=1) & np.isfinite(delta)
    coverage = int(visible.sum())
    if coverage < 6:
        return Assessment(None, coverage)

    errors = np.where(visible, np.abs(delta), np.nan)
    scores = np.clip(100 - np.maximum(0, errors - 9) * (100 / 71), 0, 100)
    groups = tuple(round(float(np.nanmean(pair))) if not np.isnan(pair).all() else None
                   for pair in scores.reshape(4, 2))
    return Assessment(float(np.nanmean(scores)), coverage, groups)


class Lineup:
    def __init__(self, count):
        self.count = count
        self.places = tuple((index + 0.5) / count for index in range(count))

    def match(self, poses):
        strongest = sorted(poses, key=lambda pose: pose.quality, reverse=True)[:self.count]
        ordered = tuple(sorted(strongest, key=lambda pose: pose.position))
        if len(ordered) == self.count:
            self.places = tuple(pose.position for pose in ordered)
            return ordered

        places = min(
            combinations(range(self.count), len(ordered)),
            key=lambda choice: sum((pose.position - self.places[index]) ** 2
                                   for index, pose in zip(choice, ordered)),
        )
        current = [None] * self.count
        for index, pose in zip(places, ordered):
            current[index] = pose
        return tuple(current)


def decode(result, shape):
    keypoints, boxes = result.keypoints, result.boxes
    if keypoints is None or keypoints.conf is None or boxes is None:
        return ()
    points = keypoints.xy.cpu().numpy()[:, 5:17]
    confidence = keypoints.conf.cpu().numpy()[:, 5:17]
    height, width = shape[:2]
    in_frame = ((points >= 0) & (points < (width, height))).all(axis=2)
    valid = (confidence >= CONFIDENCE) & in_frame
    poses = []
    torso = [0, 1, 6, 7]
    for joints, mask, box, detection in zip(points, valid, boxes.xyxy.cpu().numpy(), boxes.conf.cpu().numpy()):
        x1, y1, x2, y2 = box
        box_width, box_height = (x2 - x1) / width, (y2 - y1) / height
        visible_torso = mask[torso].sum()
        if box_height < 0.20 or box_width < 0.045 or visible_torso < 2:
            continue
        center = joints[torso, 0].mean() if visible_torso == 4 else (x1 + x2) / 2
        quality = float(0.5 * mask.mean() + 0.30 * min(1, box_height / 0.72) + 0.20 * detection)
        poses.append(Pose(joints, mask, float(center / width), quality))
    return tuple(poses)


def resolve_weights(root, preferred=None):
    configured = preferred or os.environ.get("SHADOW_POSE_WEIGHTS")
    if configured:
        path = Path(configured).expanduser().resolve()
        return path if path.is_file() else None
    candidates = (directory / "yolo11n-pose.pt" for directory in (root, *root.parents))
    return next((path for path in candidates if path.is_file()), None)


class PoseCamera:
    def __init__(self, weights, index, image_size):
        self.weights = weights
        self.index = index
        self.image_size = image_size
        self.error = ""
        self.preview = self.result = None
        self.stopping = False
        self._ready = Condition()
        self._threads = (Thread(target=self._capture, name="camera", daemon=True),
                         Thread(target=self._infer, name="pose", daemon=True))
        for thread in self._threads:
            thread.start()

    @property
    def closed(self):
        return self.stopping and not any(thread.is_alive() for thread in self._threads)

    def close(self, error=""):
        with self._ready:
            if not self.stopping:
                self.error = error
                self.stopping = True
                self._ready.notify_all()

    def _capture(self):
        camera = cv2.VideoCapture()
        try:
            backends = (cv2.CAP_DSHOW, cv2.CAP_MSMF) if sys.platform == "win32" else (cv2.CAP_ANY,)
            for backend in backends:
                if self.stopping:
                    return
                if not camera.open(self.index, backend):
                    continue
                camera.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
                camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
                camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                ok, image = camera.read()
                if ok:
                    break
                camera.release()
            else:
                self.close("Камера недоступна.")
                return

            failures = 0
            while not self.stopping:
                if ok:
                    failures = 0
                    preview = (time.monotonic(), cv2.flip(image, 1))
                    with self._ready:
                        self.preview = preview
                        self._ready.notify()
                else:
                    failures += 1
                    if failures >= 8:
                        self.close("Сигнал камеры потерян.")
                        break
                    time.sleep(0.05)
                ok, image = camera.read()
        except cv2.error as exc:
            print(exc, file=sys.stderr)
            self.close("Не удалось прочитать видео с камеры.")
        finally:
            camera.release()

    def _infer(self):
        try:
            from ultralytics import YOLO

            model = YOLO(str(self.weights))
            last = None
            while not self.stopping:
                with self._ready:
                    self._ready.wait_for(lambda: self.stopping or self.preview is not last)
                    if self.stopping:
                        return
                    last = self.preview
                timestamp, image = last
                started = time.monotonic()
                result = model.predict(image, imgsz=self.image_size, conf=0.28, iou=0.60,
                                       max_det=12, verbose=False, save=False)[0]
                poses = decode(result, image.shape)
                self.result = Frame(timestamp, image, poses,
                                    round((time.monotonic() - started) * 1000))
        except Exception as exc:
            print(f"YOLO: {exc}", file=sys.stderr)
            self.close("Не удалось загрузить модель YOLO Pose.")
