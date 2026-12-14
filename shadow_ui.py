import time
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageOps, ImageTk

from shadow_poses import COLORS, PLAYER_COUNTS, poses_for
from pose_engine import (
    GROUPS, HOLD_SECONDS, LINKS, MAX_FRAME_GAP, MISSING_POSE, PLAYER_MARGIN,
    Lineup, PoseCamera, assess,
)


BG, PANEL, WELL = "#F2F2F2", "#FFFFFF", "#1D1D1D"
TEXT, MUTED = "#202020", "#555555"
ADVANCE_DELAY_MS = 1400


def label(parent, text="", size=11, color=TEXT, bold=False):
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                    font=("Segoe UI", size, "bold" if bold else "normal"))


def percent(value):
    return "—" if value is None else f"{value:.0f}%"


def show_image(canvas, image, resampling):
    width, height = canvas.winfo_width(), canvas.winfo_height()
    thumb = ImageOps.contain(image, (width - 10, height - 10), resampling)
    canvas.photo = ImageTk.PhotoImage(thumb)
    x, y = (width - thumb.width) // 2, (height - thumb.height) // 2
    canvas.create_image(x, y, image=canvas.photo, anchor="nw")
    return x, y, thumb.width / image.width, thumb.height / image.height


class Shadow:
    def __init__(self, window, players, pose_index, weights, camera_index, image_size, auto_camera, goal):
        self.window = window
        self.camera_options = (weights, camera_index, image_size)
        self.camera = self.preview = None
        self.camera_requested = False
        self.camera_error = ""
        self.completed_poses = set()
        self.players, self.goal = players, goal
        self.reference_poses = poses_for(players)
        self.advance_timer = None
        self.build_screen()
        self.select_pose(pose_index)

        window.bind("<Left>", lambda event: self.move_pose(event, -1))
        window.bind("<Right>", lambda event: self.move_pose(event, 1))
        window.bind("<Escape>", lambda _: self.escape())
        window.bind("<F11>", lambda _: window.attributes("-fullscreen", not window.attributes("-fullscreen")))
        window.bind("<KeyPress>", self.key)
        window.protocol("WM_DELETE_WINDOW", self.close)
        if auto_camera:
            window.after(100, self.toggle_camera)
        window.after(25, self.tick)

    def build_screen(self):
        screen = tk.Frame(self.window, bg=BG, padx=12, pady=10)
        screen.pack(fill="both", expand=True)

        header = tk.Frame(screen, bg=BG)
        header.pack(fill="x", pady=(0, 8))
        label(header, "shadow", 16, bold=True).pack(side="left", padx=(0, 18))
        label(header, "Игроки", color=MUTED).pack(side="left", padx=(0, 5))
        self.player_choice = ttk.Combobox(header, values=PLAYER_COUNTS, width=3, state="readonly")
        self.player_choice.pack(side="left")
        self.player_choice.bind("<<ComboboxSelected>>", lambda _: self.select_players(int(self.player_choice.get())))
        tabs = tk.Frame(header, bg=BG)
        tabs.pack(side="right")
        label(tabs, "Позы", color=MUTED).pack(side="left", padx=5)
        self.pose_buttons = []
        for index in range(len(self.reference_poses)):
            item = ttk.Button(tabs, width=5, command=lambda i=index: self.select_pose(i))
            item.pack(side="left", padx=2)
            self.pose_buttons.append(item)

        views = tk.Frame(screen, bg=BG)
        views.pack(fill="both", expand=True)
        views.rowconfigure(0, weight=1)
        for column in range(2):
            views.columnconfigure(column, weight=1, uniform="views")
            card = tk.Frame(views, bg=PANEL, padx=6, pady=5)
            card.grid(row=0, column=column, sticky="nsew", padx=3)
            title_row = tk.Frame(card, bg=PANEL)
            title_row.pack(fill="x", pady=(0, 3))
            canvas = tk.Canvas(card, width=1, height=1, bg=WELL if column else PANEL, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            if column == 0:
                self.title = label(title_row, bold=True)
                self.title.pack(side="left")
                self.reference = canvas
                canvas.bind("<Configure>", lambda _: self.draw_reference())
            else:
                label(title_row, "Камера", bold=True).pack(side="left")
                self.camera_enabled = tk.BooleanVar(self.window)
                ttk.Checkbutton(title_row, text="Вкл.", variable=self.camera_enabled,
                                command=self.toggle_camera).pack(side="right")
                self.video = canvas
                canvas.bind("<Configure>", lambda _: self.draw_video())
                self.camera_info = label(title_row, size=9, color=MUTED)
                self.camera_info.pack(side="right", padx=8)

        team = tk.Frame(screen, bg=BG)
        team.pack(fill="x", pady=6)
        self.team_score = label(team, bold=True)
        self.team_score.pack(side="left")
        label(team, f"Порог {percent(self.goal)}", color=MUTED).pack(side="right")

        self.cards = tk.Frame(screen, bg=BG)
        self.cards.pack(fill="x")
        self.player_labels = []
        for index, color in enumerate(COLORS):
            card = tk.Frame(self.cards, bg=PANEL, padx=6, pady=4)
            card.grid(row=0, column=index, padx=3, sticky="ew")
            self.cards.columnconfigure(index, weight=1, uniform="players")
            tk.Frame(card, bg=color, height=3).pack(fill="x")
            score = label(card, bold=True)
            groups = label(card, size=9, color=MUTED)
            groups.configure(justify="left")
            for item in (score, groups):
                item.pack(anchor="w")
            self.player_labels.append((card, score, groups))

    def key(self, event):
        key = event.keysym.lower()
        if key.isdecimal() and event.widget is not self.player_choice:
            self.select_players(int(key))
        elif key == "c" or event.keycode == 67:
            self.toggle_camera()

    def escape(self):
        if self.window.attributes("-fullscreen"):
            self.window.attributes("-fullscreen", False)
        elif self.camera_requested:
            self.toggle_camera()
        else:
            self.close()

    def close(self):
        if self.camera:
            self.camera.close()
        self.window.destroy()

    def select_players(self, count):
        if count in PLAYER_COUNTS and count != self.players:
            self.players, self.reference_poses = count, poses_for(count)
            self.select_pose(0)

    def move_pose(self, event, offset):
        if event.widget is not self.player_choice:
            self.select_pose(self.pose_index + offset)

    @property
    def pose_key(self):
        return self.players, self.pose_index

    def select_pose(self, index):
        if not 0 <= index < len(self.reference_poses):
            return
        if self.advance_timer is not None:
            self.window.after_cancel(self.advance_timer)
            self.advance_timer = None
        self.pose_index, self.won = index, False
        self.lineup = Lineup(self.players)
        self.last_result = self.camera.result if self.camera else None
        self.clear_pose()
        self.draw_reference()
        self.refresh()

    def clear_pose(self):
        self.frame = None
        self.slots = (None,) * self.players
        if not self.won:
            self.assessments = (MISSING_POSE,) * self.players
            self.score = None
            self.hold_start = None

    def advance(self):
        self.advance_timer = None
        self.select_pose(self.pose_index + 1)

    def toggle_camera(self):
        self.camera_requested = not self.camera_requested
        if not self.camera_requested and self.camera:
            self.camera.close()
            self.select_pose(self.pose_index)
        self.refresh()

    def process(self, frame):
        previous = self.last_result
        self.frame = self.last_result = frame
        self.slots = self.lineup.match(frame.poses)
        if self.won:
            return
        targets = self.reference_poses[self.pose_index].angles
        self.assessments = tuple(assess(pose, target) for pose, target in zip(self.slots, targets))
        scores = [item.score for item in self.assessments if item.score is not None]
        self.score = sum(scores) / len(scores) if len(scores) == self.players else None
        ready = (self.score is not None and self.score >= self.goal
                 and min(scores) >= max(1, self.goal - PLAYER_MARGIN)
                 and all(item.coverage >= 7 for item in self.assessments))
        if not ready:
            self.hold_start = None
            return
        if previous is None or frame.timestamp - previous.timestamp > MAX_FRAME_GAP:
            self.hold_start = None
        if self.hold_start is None:
            self.hold_start = frame.timestamp
        if frame.timestamp - self.hold_start >= HOLD_SECONDS:
            self.completed_poses.add(self.pose_key)
            self.won = True
            if self.pose_index + 1 < len(self.reference_poses):
                self.advance_timer = self.window.after(ADVANCE_DELAY_MS, self.advance)

    def tick(self):
        camera = self.camera
        if camera and camera.error and not self.camera_error:
            self.camera_error = camera.error
            self.camera_requested = False
            self.select_pose(self.pose_index)
        if camera and camera.closed:
            self.camera = camera = None
        if self.camera_requested and camera is None:
            if self.camera_options[0] is None:
                self.camera_error = "Не найден файл весов YOLO Pose."
                self.camera_requested = False
            else:
                self.preview, self.camera_error = None, ""
                self.camera = camera = PoseCamera(*self.camera_options)
            self.refresh()

        if self.camera_requested and camera and not camera.stopping:
            result = camera.result
            fresh = result is not None and time.monotonic() - result.timestamp <= (
                result.inference_ms / 1000 + MAX_FRAME_GAP + 0.1
            )
            if fresh and result is not self.last_result:
                self.process(result)
                self.refresh()
            elif not fresh and self.frame is not None:
                self.clear_pose()
                self.refresh()
            elif self.frame is None and camera.preview is not self.preview:
                self.preview = camera.preview
                self.draw_video()
        self.window.after(66, self.tick)

    def draw_reference(self):
        canvas = self.reference
        if not hasattr(self, "pose_index") or min(canvas.winfo_width(), canvas.winfo_height()) < 20:
            return
        canvas.delete("all")
        try:
            with Image.open(self.reference_poses[self.pose_index].path) as source:
                show_image(canvas, source.convert("RGB"), Image.Resampling.LANCZOS)
        except OSError:
            canvas.create_text(canvas.winfo_width() / 2, canvas.winfo_height() / 2,
                               text="Изображение позы недоступно")

    def draw_video(self):
        canvas, frame = self.video, self.frame
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if min(width, height) < 20:
            return
        canvas.delete("all")
        if frame is None:
            if self.camera_requested and self.preview is not None:
                image = self.preview[1]
            else:
                message = ("Подключаем камеру…" if self.camera_requested else
                           self.camera_error or "Камера выключена")
                canvas.create_text(width / 2, height / 2, text=message, width=width - 24, fill="#E0E0E0",
                                   justify="center", font=("Segoe UI", 12))
                return
        else:
            image = frame.image

        x0, y0, sx, sy = show_image(canvas, Image.fromarray(image[:, :, ::-1]), Image.Resampling.BILINEAR)
        if frame is not None:
            for pose, color in zip(self.slots, COLORS):
                if pose is None:
                    continue
                points = [(x0 + x * sx, y0 + y * sy) for x, y in pose.points]
                for a, b in LINKS:
                    if pose.valid[a] and pose.valid[b]:
                        canvas.create_line(*points[a], *points[b], width=3, fill=color)
                for visible, (x, y) in zip(pose.valid, points):
                    if visible:
                        canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill=color, outline=WELL)

    def refresh(self):
        self.title.configure(text=self.reference_poses[self.pose_index].title)
        self.player_choice.set(str(self.players))
        for index, item in enumerate(self.pose_buttons):
            selected = index == self.pose_index
            done = (self.players, index) in self.completed_poses
            item.configure(text=f"{index + 1} ✓" if done else str(index + 1))
            item.state(["disabled"] if selected else ["!disabled"])

        self.camera_enabled.set(self.camera_requested)
        visible = sum(pose is not None for pose in self.slots)
        self.camera_info.configure(text=f"В кадре {visible}/{self.players}" if self.frame else "")

        title = "Поза пройдена" if self.won else "Совпадение"
        self.team_score.configure(text=f"{title}  {percent(self.score)}")
        for index, (card, score, groups) in enumerate(self.player_labels):
            active = index < self.players
            self.cards.columnconfigure(index, weight=int(active))
            if not active:
                card.grid_remove()
                continue
            card.grid()
            item = self.assessments[index]
            score.configure(text=percent(item.score))
            details = [f"{name} {percent(value)}" for name, value in zip(GROUPS, item.groups)]
            groups.configure(text="  ".join(details[:2]) + "\n" + "  ".join(details[2:]))
        self.draw_video()
