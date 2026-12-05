# Niri Android Connect

Кастомная связка между Android-смартфоном и ПК под управлением **Arch Linux + Niri**, созданная в формате vibe coding без сторонних облаков и тяжёлых фреймворков.

> **Важно о совместимости:**  
> Проект собран и протестирован **исключительно под конфигурацию автора**:
> - **ПК:** Arch Linux + Niri + Noctalia Shell (`noctalia msg`) + `/dev/uinput` + `grim`
> - **Смартфон:** Realme RMX3630 (Android 14)
> - В коде присутствуют локальные настройки автора (например, IP-адреса в Android-клиенте и вызовы `noctalia`).  
> Если вы хотите запустить проект на другом устройстве или окружении — используйте готовый промпт для AI-агента ниже.

---

## Скриншоты

| На ПК (Niri + `scrcpy` + GTK4-виджет) | Виджет на ПК |
|---|---|
| ![Niri Desktop](docs/screenshots/scrcpy-desktop.jpg) | ![Desktop Widget](docs/screenshots/desktop-widget.jpg) |

| Телефон (верх) | Телефон (низ) | Экран ПК в телефоне |
|---|---|---|
| ![Mobile Top](docs/screenshots/mobile-top.jpg) | ![Mobile Bottom](docs/screenshots/mobile-bottom.jpg) | ![PC Screen Stream](docs/screenshots/mobile-screen-stream.jpg) |

---

## Возможности

### На телефоне (веб-пульт / PWA + нативный Android APK)
- **Экран ПК в реальном времени:** стриминг экрана через `grim` (с курсором `-c`) в формате MJPEG, полноэкранный режим, управление курсором и кликами прямо по экрану.
- **Тачпад и клавиатура:** сенсорный тачпад (ЛКМ, ПКМ, скролл), ввод текста на любом языке (через `wl-copy` + `Ctrl+V`), клавиши презентаций (`←`, `→`, `F5`, `Esc`).
- **Медиа и громкость:** управление плеером (`playerctl`) и громкостью (`wpctl`), а в APK — системный медиа-плеер в шторке уведомлений (`MediaSession`) и регулировка громкости ПК физическими кнопками телефона (`VolumeProvider`).
- **Команды Niri и Noctalia:** обзор (`toggle-overview`), переключение воркспейсов, скриншот, режим «Не беспокоить» (`DND`), блокировка, сон, выключение.
- **Буфер обмена и файлы:** двусторонняя синхронизация текста и обмен файлами (`~/Downloads/niri-connect`) с автообновлением списка на телефоне.
- **Фоновый сервис APK (`ConnectService`):**
  - передача заряда батареи на ПК;
  - «Найти телефон» (рингтон на громкости будильника + вибрация);
  - авто-пауза медиа и приглушение звука на ПК при входящем звонке.

### На ПК (Niri)
- **GTK4-виджет (`desktop_ui.py`):** статус телефона, заряд батареи, кнопка «Найти телефон», быстрая отправка файлов и запуск **`scrcpy`** (автовыбор USB или Wireless ADB через `adb mdns`).
- **CLI для панели (`niri-connect-ctl`):** вывод JSON-статуса для Waybar/Quickshell (`status`) и вызов звонка на телефон (`ring` / `stop-ring`).

---

## Структура проекта

- `server.py` — HTTP-сервер на стандартной библиотеке Python (`0.0.0.0:8765`)
- `input_uinput.py` — виртуальная мышь и клавиатура через `python-evdev` (`/dev/uinput`)
- `screen_stream.py` — захват экрана ПК через `grim` → MJPEG
- `desktop_ui.py` — GTK4-окно управления телефоном на ПК
- `niri-connect-ctl` — CLI-утилита для статус-баров и хоткеев
- `start.sh` — запуск сервера с автопробросом порта через `adb reverse`
- `static/` — веб-интерфейс и PWA (`index.html`, `manifest.json`, `sw.js`, иконки)
- `android/` — исходники Android APK (`MainActivity.java`, `ConnectService.java`, `AndroidManifest.xml`, `build_apk.sh`)

---

## Промпт для адаптации под своё устройство (для AI-агента)

Если хотите адаптировать этот репозиторий под свой ПК и смартфон, откройте проект в Cursor, Claude Code, OpenCode или Antigravity и отправьте агенту этот промпт:

```markdown
Изучи этот репозиторий и файл AGENTS.md. Проект сейчас настроен под конкретную связку автора (Arch Linux + Niri + Noctalia + Realme Android 14). Адаптируй его под мою систему:
1. Замени захардкоженные IP-адреса в `android/src/dev/niri/connect/MainActivity.java` и `ConnectService.java` на ввод и сохранение адреса сервера в `SharedPreferences` (или подставь мой локальный IP).
2. Добавь простую авторизацию по токену/PIN для `/api/*` в `server.py`, чтобы никто в локальной сети не мог управлять моим ПК без доступа.
3. Проверь команды в `server.py` (`NIRI_ACTIONS`): если у меня нет `noctalia`, замени блокировку/сон/DND на мои инструменты (например `swaylock`, `makoctl`/`swaync-client`, `systemctl`).
4. Проверь зависимости Linux (`python-evdev` + права на `/dev/uinput`, `python-pillow`, `python-gobject`, `wl-clipboard`, `playerctl`, `wireplumber`, `grim`, `scrcpy`, `android-tools`) и помоги собрать APK через `android/build_apk.sh`.
5. Оставь всё, что уже работает, без лишнего переписывания архитектуры.
```
