# Разработка Wave Link for Stream Dock

[Установка готовой сборки](../README_RU.md#установка) · [English user guide](../README.md)

## Подготовка окружения

Для сборки под Windows используйте Python 3.11 x64 и PowerShell. Откройте корень проекта и установите зависимости.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[build,dev]"
```

Для одновременной разработки плагина и локальной копии SDK сначала установите
SDK, затем плагин.

```powershell
python -m pip install -e "..\MiraboxStreamDockSDK"
python -m pip install -e ".[build,dev]"
```

## Проверки

```powershell
python -m unittest discover -s tests -v
python -m compileall -q src tests scripts
ruff check src tests scripts
ruff format --check src tests scripts
```

Тест списков Property Inspector запускает Chrome или Chromium без графического
интерфейса. Если тест не находит браузер ни в `PATH`, ни в стандартном
каталоге Chrome в Windows, он пропускается.

## Сборка для Windows x64

PyInstaller собирает приложение для текущей системы. Выполните команды на Windows
из корня проекта в активированном окружении.

```powershell
python -m PyInstaller --clean --noconfirm build.spec
python scripts/package_release.py --executable dist/WaveLinkPlugin.exe --output-directory release
Expand-Archive release\WaveLink-0.2.0-windows-x64.zip -DestinationPath build\check -Force
mirabox-sdk validate-plugin build/check/com.nekit678.wave-link.sdPlugin --registry wave_link_plugin.bootstrap:ACTION_REGISTRY
```

Перед созданием ZIP упаковщик запускает просмотрщик архивов PyInstaller
и проверяет наличие модулей всех пяти слоёв в EXE. Это отдельная проверка,
поскольку `validate-plugin` загружает реестр действий из окружения Python.
При переименовании модулей обновите `REQUIRED_PLUGIN_MODULES` в
[`scripts/package_release.py`](../scripts/package_release.py).

В каталоге `release` появятся ZIP и его контрольная сумма SHA-256. Упаковщик
сверяет версии, проверяет JavaScript-клиент SDK и берёт лицензии из окружения
сборки. В архив входят манифест, ресурсы SVG, HTML и JavaScript панели
настроек, указанный исполняемый файл и лицензионные документы.
При добавлении файлов нового типа обновите `BUNDLE_FILES` и тесты упаковки.

Для локальной проверки установите плагин из ZIP по [инструкции](../README_RU.md#установка).
Страница отладки Stream Dock доступна по адресу `http://localhost:23519/`.

## Архитектура

CLI и Windows-сборка запускают один пакет `wave_link_plugin`.
[Архитектура плагина](ARCHITECTURE.md) описывает границы слоёв,
обработку команд и правила синхронизации.

Плагин использует [`mirabox-stream-dock-sdk` 0.5.0](https://github.com/Nekit678/MiraboxStreamDockSDK/tree/v0.5.0).
SDK управляет WebSocket-соединением, регистрацией в Stream Dock и доставкой
событий действиям. В [справочнике протокола SDK](https://github.com/Nekit678/MiraboxStreamDockSDK/blob/v0.5.0/docs/PROTOCOL.md)
перечислены поддерживаемые события и команды.

При запуске `run_plugin_cli()` проверяет аргументы Stream Dock и вызывает
`build_application()` из `bootstrap.py`. Фабрика создаёт один `WaveLinkService`
и передаёт его вместе с реестром действий в `create_stream_dock_application()`.
Полученное приложение `StreamDockApplication` запускает сервис до подключения
и останавливает его после завершения обработчиков. При выходе CLI вызывает
`stop()` и проверяет результат остановки.

- `contracts.py` определяет `ActionDependencies` и сохраняет старые пути
  импорта моделей из `domain.models` и интерфейса из `application.ports`.
  Действия получают общий сервис и отправителя из `ApplicationContext.stream_dock`.
- `actions/` содержит реализации действий. При импорте пакета декораторы
  `@register_action(..., settings_codec=...)` связывают UUID из манифеста
  с классами и кодеками настроек в `ACTION_REGISTRY`.
- `infrastructure/wave_link/` работает с [`wavelink-adapter` 0.2.0](https://github.com/Nekit678/WaveLinkAdapter/tree/v0.2.0)
  в фоновом цикле событий. Для каждой попытки подключения `WaveLinkService`
  создаёт `WaveLinkAdapter(auto_reconnect=False)`. После `start()` сервис ждёт
  `api.wait_until_ready()`, запрашивает каналы, миксы и физические выходы через
  `WaveLinkAPI` и подписывается на нужные индикаторы. При разрыве связи сервис
  останавливает адаптер и повторяет эти шаги с новым экземпляром. Импорт
  `WaveLinkService` из `wave_link.py` сохранён для совместимости.

В тестах создавайте действия через `ACTION_REGISTRY.create()`, чтобы применялся
кодек зарегистрированного UUID. Для проверки команд используется
`mirabox_sdk.testing.FakeStreamDockSender`, а для воспроизведения событий
без устройства — `StreamDockHarness`.

`parse_stream_dock_event()` возвращает конкретный класс известного события и
сообщает точный JSON-путь ошибочного поля через `InvalidFieldError`. Settings
можно преобразовать вызовом `event.decode_settings(codec)`, а исходящую команду
создать через `SetSettingsCommand.from_settings(context, settings, codec)`.
Корректное событие будущей версии SDK представляется как
`UnknownStreamDockEvent`. При необходимости его можно запретить аргументом
`allow_unknown=False`.

Property Inspector загружает общий клиент `property-inspector/mirabox-sdk.js`
из SDK, затем `connection.js`, `target-select.js` и сценарий действия.
Поля настроек доступны после события `connected` и блокируются при разрыве связи. Через объект
`MiraBoxPropertyInspector` сценарий отправляет запросы действию методом
`sendToPlugin()` и сохраняет настройки методом `setSettings()`.
На каждый запрос `getChannels`, `getMixes`, `getOutputs` или `getSoundboard` открытый Property
Inspector получает текущий список и выбранные значения. При фоновых обновлениях
плагин отправляет эти данные только при изменениях.

Упаковщик сверяет клиент с установленным SDK. При обновлении зависимости
скопируйте новую версию клиента.

```powershell
mirabox-sdk copy-property-inspector --force com.nekit678.wave-link.sdPlugin/property-inspector
```

## Диагностика

В `logs/plugin.log` записываются диагностические сообщения плагина и SDK.
Журнал ограничен по размеру и ротируется автоматически. По умолчанию SDK
использует уровень INFO и не записывает содержимое сообщений протокола.
При запуске из исходников следить за обменом можно в PowerShell.

```powershell
Get-Content .\logs\plugin.log -Wait -Tail 50
```

Если плагин уже установлен, используйте путь к его каталогу.

```powershell
Get-Content "$env:APPDATA\HotSpot\StreamDock\plugins\com.nekit678.wave-link.sdPlugin\logs\plugin.log" -Wait -Tail 50
```

На уровне DEBUG SDK помечает входящие сообщения как `direction=inbound`,
а исходящие — как `direction=outbound`. Содержимое сообщений может включать
токены, настройки и другие чувствительные данные.
Чтобы временно включить полное диагностическое логирование, задайте `1` перед
запуском плагина или Stream Dock из того же окна PowerShell.

```powershell
$env:WAVE_LINK_LOG_PROTOCOL_PAYLOAD = "1"
# Запустите плагин или Stream Dock из этого окна и воспроизведите проблему.
Remove-Item Env:WAVE_LINK_LOG_PROTOCOL_PAYLOAD
```

Используйте полное логирование только в доверенной среде и удаляйте журналы после
завершения диагностики.

## Публикация

CI проверяет код и собирает Windows-плагин при каждом push в `main` и для каждого
pull request. Артефакты GitHub Actions хранятся 14 дней.

1. Установите одинаковую версию в `pyproject.toml`, `manifest.json` и
   `src/wave_link_plugin/__init__.py`. Обновите примеры с номером версии.
2. Добавьте двуязычное описание в `docs/releases/v<версия>.md`.
   Проверьте собранный плагин и дождитесь успешного CI на нужном коммите в `main`.
3. Создайте и отправьте тег для этой версии. В примере ниже используется `v0.2.0`.

```powershell
git tag -a v0.2.0 -m "Wave Link for Stream Dock v0.2.0"
git push origin v0.2.0
```

Workflow Release сверяет тег с версией проекта, собирает и проверяет плагин,
затем создаёт GitHub Release с описанием, ZIP и файлом `.zip.sha256`.
Проверьте оба вложения и контрольную сумму скачанного архива.

## Структура

```text
com.nekit678.wave-link.sdPlugin/  manifest и ресурсы плагина
src/wave_link_plugin/             Python-пакет
src/wave_link_plugin/actions/     реализации действий
src/wave_link_plugin/application/ сценарии управления и интерфейс сервиса
src/wave_link_plugin/domain/      модели и правила изменения громкости
src/wave_link_plugin/infrastructure/ сессии Wave Link, снимки и подписки
src/wave_link_plugin/presentation/ изображения и списки Property Inspector
tests/                            автоматические проверки
scripts/                          упаковка релиза и служебные сценарии
.github/workflows/                CI и публикация GitHub Releases
build.spec                        конфигурация PyInstaller
```

### Модели

[Модели Domain](../src/wave_link_plugin/domain/models.py) зависят только
от стандартной библиотеки. Каждый снимок регулятора хранит громкость от 0 до 1 включительно
и независимый флаг `is_muted`. Для изменения снимка используйте `dataclasses.replace`.

- `ChannelState` хранит общий уровень канала и упорядоченный кортеж `mixes`.
  Кортеж может быть пустым.
- `ChannelMixState.id` указывает на микс. Уровень и флаг отключения звука
  относятся к этому каналу в миксе. Мастер-уровень самого микса хранит `MixState`.
- `OutputState` определяет физический выход по паре `device_id` и `output_id`.
- `SoundboardState` содержит статус загрузки, звуки, их обложки, состояние воспроизведения
  и категории. При статусе `ready` библиотека может быть пустой.

### Расчёт громкости

[Модуль levels.py](../src/wave_link_plugin/domain/levels.py) использует одну
шкалу для всех четырёх целей. `validate_level` принимает громкость от 0 до 1,
`validate_fade_seconds` — время от 0 до 5 секунд, `validate_adjustment` — поправку
от −1 до 1. `adjust_level` прибавляет поправку и ограничивает результат диапазоном громкости.

`fade_steps` возвращает кортеж пар `(задержка перед записью в секундах, громкость)`.
При нулевой длительности или совпадении уровней нужна одна запись без задержки.
В остальных случаях переход делится на равные интервалы до 0,1 с. Последний шаг
всегда содержит точное целевое значение. Ожидание и запись выполняет вызывающий код.

```python
from wave_link_plugin.domain.levels import adjust_level, fade_steps

assert adjust_level(0.98, 0.05) == 1.0
assert fade_steps(0.8, 0.6, 0.2) == ((0.1, 0.7), (0.1, 0.6))
```

### Прикладной слой

[WaveLinkPort](../src/wave_link_plugin/application/ports.py) описывает общий
сервис для действий. Свойства `channels`, `mixes`, `outputs` и `soundboard` возвращают последние
снимки. Запросы обновления и команды управления возвращают `concurrent.futures.Future`.
У снимков и показаний индикаторов отдельные подписчики.

[Функции выбора](../src/wave_link_plugin/application/selection.py) принимают
снимок и сохранённые идентификаторы. Результат содержит выбранные объекты,
идентификаторы и признак `available`. Действие сохраняет дополненные идентификаторы
и отправляет команду только для доступной цели. Если полностью заданная цель
исчезла, её идентификаторы сохраняются до возвращения. Для выхода с одним
заданным идентификатором выбирается первое совпадение, а при его отсутствии —
первый доступный выход.

Для каждого цикла событий сервиса создайте один экземпляр
[`LevelControls`](../src/wave_link_plugin/application/controls.py).
Команды `toggle_mute`, `set_level` и `adjust_level` принимают ключ цели и две
асинхронные функции. `read()` запрашивает актуальное состояние после захвата
блокировки. `write(value)` записывает значение, после подтверждения публикует
и возвращает обновлённое состояние. Ошибки и отмена передаются вызывающему коду.

| Цель | Ключ блокировки |
| --- | --- |
| Канал целиком (`all`) | `("channel", channel_id)` |
| Канал в миксе | `("channel_mix", channel_id, mix_id)` |
| Мастер-микс | `("mix", mix_id)` |
| Физический выход | `("output", device_id, output_id)` |

Новая корректная команда отменяет плавный переход для того же ключа до ожидания
блокировки. Команды для разных ключей выполняются независимо.

### Инфраструктура

[`WaveLinkService`](../src/wave_link_plugin/infrastructure/wave_link/service.py)
реализует `WaveLinkPort`. Один сервис обслуживает все действия. Метод `start()`
запускает фоновый поток с циклом `asyncio` и общим `LevelControls`. Метод `stop()`
отменяет незавершённые операции и ожидание готовности, закрывает адаптер
и завершает цикл.

[`WaveLinkConnection`](../src/wave_link_plugin/infrastructure/wave_link/connection.py)
создаёт для каждой сессии `WaveLinkAdapter(auto_reconnect=False)`. После
`wait_until_ready()` сервис загружает миксы, каналы и физические выходы.
Каналами и миксами можно управлять уже во время первого запроса выходов.
При ошибке сервис повторяет этот запрос отдельно.
После разрыва связи новая сессия восстанавливает снимки и подписки.
Команда остаётся привязана к сессии, в которой прочитана её цель.

[`mapping.py`](../src/wave_link_plugin/infrastructure/wave_link/mapping.py)
преобразует данные адаптера в модели Domain. После успешной записи сервис
использует значение из ответа Wave Link. Если ответ содержит только подтверждение
без значения, сервис применяет отправленное значение.
[`WaveLinkState`](../src/wave_link_plugin/infrastructure/wave_link/state.py)
обновляет связанные снимки миксов и каналов под общей блокировкой и вызывает
слушателей после её освобождения. Обработчик одного слушателя может завершиться
с ошибкой без прерывания доставки остальным. Сервис учитывает порядок начала
запросов, событий и подтверждений. Запоздалый ответ сохраняет более свежие
изменения для каждого затронутого объекта. При частичном обновлении устройства
сервис сравнивает его с предыдущим снимком адаптера, чтобы изменения одного
выхода не затёрли подтверждённые значения другого.

[`MeterSubscriptionManager`](../src/wave_link_plugin/infrastructure/wave_link/meter_subscriptions.py)
отслеживает подтверждённые подписки в пределах одной сессии. Первый слушатель
включает все доступные индикаторы своего вида, удаление последнего отключает их.
Для каждого вида индикаторов есть отдельная фоновая задача. Она повторяет
неподтверждённые подписки и отписки после задержки. Команды управления звуком
выполняются независимо от этих задач.

### Отображение

Пакет `wave_link_plugin.presentation` использует только Domain и стандартную
библиотеку. Действие передаёт объекты, выбранные в Application, в функции
[`channel_target`, `mix_target` или `output_target`](../src/wave_link_plugin/presentation/feedback.py).
Результат содержит состояние кнопки `state`, ключ индикатора `meter_key` и данные
для изображения. Для канала целиком передайте `all_mixes=True`. Если выбранный
микс исчез, ключ индикатора равен `None`, поэтому показания всего канала
не попадут на экран недоступного микса. На кнопке появляется надпись
`Unavailable`. При смене устройства действие сбрасывает шкалу даже при одинаковом
`outputId`. Дальнейшие показания Wave Link адресует только по `outputId`.
Для команд громкости и отключения звука всегда используется пара идентификаторов.

`key_feedback` формирует подпись кнопки. `display_feedback` выбирает шкалу
энкодера или Touch Bar. В совмещённом режиме `volume_preview=True` временно
переключает энкодер на громкость, а Touch Bar показывает сигнал и громкость
одновременно. Действие управляет таймером и хранит последний `cache_key` отдельно
для каждого контекста. Если ключ изменился, [рендерер](../src/wave_link_plugin/presentation/rendering.py)
создаёт SVG в виде строки `data:image/svg+xml;base64,...`.

```python
from wave_link_plugin.domain.models import MixState
from wave_link_plugin.presentation.feedback import display_feedback, mix_target
from wave_link_plugin.presentation.rendering import render_display_image

target = mix_target(MixState("stream", "Stream", 0.75, False))
feedback = display_feedback(target, level_meter=0.4, touchbar=True)
image = render_display_image(feedback)
assert feedback.touchbar_mode == "combined"
assert image.startswith("data:image/svg+xml;base64,")
```

[`inspector.py`](../src/wave_link_plugin/presentation/inspector.py) формирует
списки каналов, миксов и выходов для Property Inspector. В сообщении сохраняются
выбранные идентификаторы, даже если цель пропала. Изменения громкости и сигнала
не меняют список. Кодирование ответа, проверка видимости панели и отправка
через SDK остаются в Actions.

### Действия и сборка приложения

[`wave_link_plugin.bootstrap.build_application()`](../src/wave_link_plugin/bootstrap.py)
создаёт приложение SDK с собственным реестром и одним общим `WaveLinkService`.
При импорте `bootstrap` пакет [`actions`](../src/wave_link_plugin/actions/)
регистрирует Channel Level, Mix Level, Output Level и Soundboard с UUID из манифеста.
Каждый экземпляр действия получает через `ActionDependencies` отправителя SDK
и сервис с интерфейсом `WaveLinkPort`.
[`WaveLinkAction`](../src/wave_link_plugin/actions/wave_link_action.py) синхронизирует
обработчики SDK с фоновыми обновлениями и отправляет ответы открытой панели настроек.
[`SoundboardAction`](../src/wave_link_plugin/actions/soundboard.py) запускает звук
или случайный выбор в Wave Link и отображает прогресс по событиям адаптера.

[`LevelControlAction`](../src/wave_link_plugin/actions/level_control.py)
хранит подписки, таймер показа громкости, последний SVG и состояние панели
настроек отдельно для каждого `context`. При `willAppear` действие применяет
текущий снимок и запрашивает обновление. При `willDisappear` оно снимает
подписки и отменяет таймер. Явный запрос открытой панели всегда получает
ответ. Фоновые обновления отправляются только при изменении списка или выбора.

Кодеки в `*_models.py` проверяют настройки и сообщения SDK. Действия передают
снимки и сохранённые идентификаторы в Application, а выбранные объекты в
Presentation. Если цель недоступна, действие сохраняет её идентификаторы,
показывает предупреждение при попытке управления и запрашивает свежий снимок.

Проверить действия без подключения к устройству можно из корня проекта.

```powershell
python -m unittest tests.test_action_codecs tests.test_action_controls tests.test_action_inspector tests.test_action_integration
```

[Интеграционные тесты](../tests/test_action_integration.py) используют
`StreamDockHarness` и настоящий сервис с тестовым адаптером. Один из сценариев
проверяет, как вторая кнопка прерывает переход первой и обе получают
подтверждённое состояние микса.
