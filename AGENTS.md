# AGENTS.md — технический гайд для AI-агентов

## Назначение
Локальная система связи между Android-смартфоном и ПК на **Arch Linux + Niri**: веб-пульт/PWA, нативный Android APK-клиент, GTK4-окно на ПК и CLI для статус-бара.

## Ключевые файлы и ответственность
- `server.py` — многопоточный HTTP-сервер (`ThreadingHTTPServer`, порт `8765`, `NIRI_CONNECT_PORT`). Эндпоинты:
  - `GET /api/status`, `/api/phone`, `/api/clipboard`, `/api/files`, `/api/files/<name>`, `/api/screen.mjpeg`
  - `POST /api/input`, `/api/media`, `/api/niri`, `/api/clipboard`, `/api/files`, `/api/phone`, `/api/ring`, `/api/screen/start`, `/api/screen/stop`
- `input_uinput.py` — два раздельных устройства `evdev.UInput` (`niri-connect-mouse` и `niri-connect-keyboard`). Текст вводится через `wl-copy` + `Ctrl+V` (не зависит от текущей раскладки XKB).
- `screen_stream.py` — захват экрана через `grim -c -t jpeg -q 72 -s 0.5 -` в MJPEG-поток.
- `desktop_ui.py` — GTK4-клиент (`dev.niri.connect.desktop`) для ПК: статус телефона, кнопка «Найти телефон», выбор файла и запуск `scrcpy` (с автопоиском Wireless ADB через `adb mdns services`).
- `niri-connect-ctl` — CLI (`status`, `ring`, `stop-ring`), отдаёт JSON для Waybar/Quickshell.
- `static/index.html` — весь фронтенд (Tailwind CDN + vanilla JS, сенсорное управление и на тачпаде, и поверх `#pc-screen` / `#pc-screen-fs`).
- `android/src/dev/niri/connect/MainActivity.java` — WebView-обёртка с загрузкой файлов и запуском `ConnectService`.
- `android/src/dev/niri/connect/ConnectService.java` — `ForegroundService` (опрос ПК, батарея, `TelephonyManager` для авто-паузы при звонке, `MediaSession` + `VolumeProvider` в шторке Android, рингтон поиска телефона).
- `android/build_apk.sh` — сборка APK напрямую через `aapt2`, `javac --release 8`, `cmdline-tools/latest/bin/d8`, `zipalign`, `apksigner` (без Gradle).

## Команды
- Запуск сервера на ПК: `./start.sh`
- Запуск GTK4-виджета: `./desktop_ui.py`
- Сборка APK: `./android/build_apk.sh` (результат: `static/niri-connect.apk`)
- Проверка синтаксиса Python: `python3 -m py_compile server.py input_uinput.py screen_stream.py desktop_ui.py`

## Важные технические ограничения (не ломать)
1. В `input_uinput.py` мышь и клавиатура должны оставаться **двумя отдельными** `UInput`-устройствами, иначе `libinput` может некорректно классифицировать их.
2. В `server.py` `get_clipboard_text()` должен читать только `text/plain` — без этого копирование скриншота/PNG на ПК вызывает `UnicodeDecodeError`.
3. В `android/build_apk.sh` используется `d8` из `cmdline-tools/latest/bin/d8`, так как `d8` из `build-tools/34.0.0` падает с `NullPointerException` на свежих версиях OpenJDK (27+).
4. Не использовать `niri msg action screenshot-screen` в цикле для стрима экрана — Niri на каждый снимок шлёт системное уведомление и перезаписывает буфер обмена; для стрима используется `grim`.
5. В `android/` сейчас захардкожены локальные IP автора (`192.168.1.61`, `100.121.36.124`) — при адаптации под другого пользователя их нужно вынести в настройки (`SharedPreferences`).
