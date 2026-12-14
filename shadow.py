import argparse
import tkinter as tk

from shadow_poses import PLAYER_COUNTS, ROOT, poses_for
from pose_engine import DEFAULT_GOAL, resolve_weights
from shadow_ui import BG, Shadow


def main():
    parser = argparse.ArgumentParser(description="shadow: игра с позами и веб-камерой.")
    parser.add_argument("--players", type=int, choices=PLAYER_COUNTS, default=PLAYER_COUNTS[0])
    parser.add_argument("--pose", type=int, default=1, help="номер позы, начиная с 1")
    parser.add_argument("--start-camera", action="store_true", help="включить камеру при запуске")
    parser.add_argument("--camera-index", type=int, default=0)
    parser.add_argument("--imgsz", type=int, choices=(320, 480, 640, 768), default=640)
    parser.add_argument("--weights", help="путь к локальному файлу весов YOLO Pose")
    parser.add_argument("--goal", type=int, default=DEFAULT_GOAL,
                        help="порог совпадения от 1 до 100 (по умолчанию %(default)s)")
    args = parser.parse_args()
    if not 1 <= args.pose <= len(poses_for(args.players)):
        parser.error("эта поза недоступна для выбранного числа игроков")
    if args.camera_index < 0:
        parser.error("номер камеры не может быть отрицательным")
    if not 1 <= args.goal <= 100:
        parser.error("порог совпадения должен быть от 1 до 100")

    window = tk.Tk()
    window.title("shadow")
    window.configure(bg=BG)
    screen_width, screen_height = window.winfo_screenwidth(), window.winfo_screenheight()
    width, height = min(1440, round(screen_width * 0.94)), min(850, round(screen_height * 0.86))
    x, y = (screen_width - width) // 2, (screen_height - height) // 3
    window.geometry(f"{width}x{height}+{x}+{y}")
    window.minsize(min(810, width), min(480, height))
    Shadow(window, args.players, args.pose - 1, resolve_weights(ROOT, args.weights),
           args.camera_index, args.imgsz, args.start_camera, args.goal)
    window.mainloop()


if __name__ == "__main__":
    main()
