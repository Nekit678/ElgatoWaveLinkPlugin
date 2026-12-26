# Data and logs

[Русский](#данные-и-журналы) · [Installation](README.md#installation)

Wave Link for Stream Dock communicates with Stream Dock and Wave Link on your PC
over local WebSocket connections. The plugin reads channel, mix and output names,
identifiers, icons, volume levels, mute states and signal meter values to draw the controls.
Soundboard reads sound and category names and IDs, artwork and playback status, including
progress. Wave Link plays the audio. Stream Dock saves the selected IDs and playback mode.
The plugin does not record audio, send analytics or upload logs.

Stream Dock saves the selected identifiers, control mode, level, step, fade time and display
style with each action. Remove the action from your profile to remove its configuration.

The plugin writes diagnostic messages to the following file.

```text
%APPDATA%\HotSpot\StreamDock\plugins\com.nekit678.wave-link.sdPlugin\logs\plugin.log
```

Logs rotate at 5 MiB with up to three backups. Quit Stream Dock before deleting the
`logs` folder. The plugin recreates it when it starts.

Full Stream Dock protocol logging is off by default. Enabling `WAVE_LINK_LOG_PROTOCOL_PAYLOAD=1`
can expose tokens and settings in logs. Share only the lines needed to explain a problem.
Remove tokens, identifiers, private paths and personal names before posting to a public issue.

## Данные и журналы

[Установка](README_RU.md#установка) · [Диагностика](docs/DEVELOPMENT.md#диагностика)

Плагин подключается к Stream Dock и Wave Link на вашем компьютере через локальные
соединения WebSocket. Для отображения кнопок и шкал он получает названия, идентификаторы
и значки каналов, миксов и выходов, а также громкость, состояние звука и уровень сигнала.
Soundboard получает названия и идентификаторы звуков и категорий, обложки, состояние и ход
воспроизведения. Звук воспроизводит Wave Link. Stream Dock сохраняет выбранные идентификаторы и режим.
Плагин не записывает аудио, не отправляет аналитику и не загружает журналы на сервер.

Stream Dock сохраняет выбранные идентификаторы, режим, громкость, шаг, время перехода и стиль
в настройках действия. Чтобы убрать его настройки, удалите действие из профиля.

Журнал находится в папке плагина.

```text
%APPDATA%\HotSpot\StreamDock\plugins\com.nekit678.wave-link.sdPlugin\logs\plugin.log
```

При достижении 5 МиБ плагин начинает новый файл и хранит до трёх резервных копий.
Для очистки закройте Stream Dock и удалите папку `logs`. При следующем запуске она появится снова.

По умолчанию запись полных сообщений Stream Dock отключена. При `WAVE_LINK_LOG_PROTOCOL_PAYLOAD=1`
в журнал могут попасть токены и настройки. Для сообщения об ошибке достаточно нескольких
строк вокруг сбоя. Перед публикацией удалите токены, идентификаторы, личные пути и имена.
