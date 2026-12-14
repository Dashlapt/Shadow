# shadow

Сможете с друзьями превратиться в одного монстра? Запускайте SHADOW, повторите силуэт перед веб-камерой и попробуйте замереть на секунду!

![«Большой монстр» — поза для четырёх игроков](shadow_4_3.png)

## Как сыграть

Скачайте проект через **Code → Download ZIP** и распакуйте архив. Откройте терминал в папке с `shadow.py`. Для игры нужны Python с Tkinter и веб-камера.

Если рядом с `shadow.py` ещё нет файла `yolo11n-pose.pt`, [скачайте модель Ultralytics](https://huggingface.co/Ultralytics/YOLO11/resolve/main/yolo11n-pose.pt) и положите её в эту папку.

```powershell
python -m pip install -r requirements.txt
python shadow.py --players 4 --start-camera
```

Для игры вдвоём или втроём укажите `--players 2` или `--players 3`. Позу можно выбрать в окне, стрелками **←** и **→** или при запуске через `--pose 1`, `--pose 2` или `--pose 3`.

Порог совпадения по умолчанию — 75%. Чтобы изменить его, добавьте, например, `--goal 70`.
