# Wave Link for Stream Dock

Неофициальный плагин для управления Elgato Wave Link 3.x с устройств,
работающих через приложение MiraBox Stream Dock.

Плагин умеет выбирать канал и доступный для него микс Wave Link. Для кнопки
доступны три режима: **Mute** переключает mute пары, **Set** устанавливает
заданный уровень с опциональным плавным переходом до 5 секунд, а **Adjust**
изменяет уровень на заданный шаг от −10% до +10%. У энкодера поворот регулирует
громкость с шагом от 1% до 5%, а нажатие на энкодер или его экран переключает
mute. На экране энкодера используется одна шкала: зелёная показывает level meter,
а при вращении энкодера на две секунды становится белой и показывает текущую
громкость. В настройках также можно оставить только level meter или только
громкость. Для Touch Bar доступна отдельная широкая карточка: она одновременно
показывает живой level meter, установленную громкость, канал, mix и состояние
mute; касание переключает mute. На кнопке
отображаются значки канала и микса, бейдж текущего режима, уровень либо настроенное
значение и рамка: серая, когда звук включён, или красная, когда канал в выбранном
миксе заглушён. Оформление синхронизируется с изменениями из самого Wave Link.

После добавления действия **Channel Level** откройте его настройки и выберите
канал, микс и режим кнопки. Если канал и микс ещё не выбраны, плагин использует
первую доступную пару. Вариант **All** в списке миксов применяет выбранный режим
к глобальному уровню и mute самого канала, а не к его уровню внутри одного микса.

Действие **Mix Level** управляет master-уровнем выбранного микса без привязки к
каналу. Для кнопки доступны те же режимы **Mute**, **Set** с плавным переходом и
**Adjust** со статическим или динамическим отображением. Энкодер регулирует
master-уровень поворотом и переключает mute нажатием; его экран и Touch Bar
поддерживают совмещённый level meter/volume slider и варианты только с одной
шкалой.

Действие **Output Level** управляет громкостью физического звукового выхода,
который Wave Link показывает в списке output devices. В Property Inspector
выход выбирается единым списком **Device**; устройства с несколькими
регулируемыми выходами разворачиваются в отдельные пункты. Для кнопки доступны
режимы **Mute**, **Set** с плавным переходом и **Adjust** со статическим или
динамическим значением. Энкодер и Touch Bar используют те же варианты level
meter/volume slider, что и Channel Level с Mix Level.

## Архитектура

Плагин собран как модульный монолит с явными границами:

- [`mirabox-stream-dock-sdk`](https://github.com/Nekit678/MiraboxStreamDockSDK)
  предоставляет объектные модели событий и команд, публичные протоколы,
  WebSocket-транспорт с опциональным экспериментальным runtime-адаптером из
  `mirabox_sdk.experimental`, базовый `Action`, реестр actions, полный runtime
  плагина и общий CLI-runner согласно разделам
  [Received Events](https://sdk.key123.vip/en/guide/events-received.html) и
  [Events Sent](https://sdk.key123.vip/en/guide/events-sent.html) MiraBox Space Plugin SDK;
- `contracts.py` содержит контракты сервиса Wave Link и общие модели каналов,
  миксов и физических выходов;
- `plugin.py` только связывает универсальный runtime с сервисом Wave Link;
- `actions/` содержит сценарии конкретных действий;
- `wave_link.py` изолирует `wavelink-adapter`, фоновый event loop и состояние каналов,
  миксов и физических выходов.

Конкретные адаптеры создаются только в `bootstrap.py`. Actions получают узкие
зависимости через `ActionDependencies` и не зависят от класса `Plugin`.
Подключение к Stream Dock создаётся через
`create_experimental_stream_dock_connection()`, поэтому плагин явно использует
экспериментальную транспортную границу SDK.
Реализации явно наследуют соответствующие протоколы с абстрактными методами,
поэтому незавершённую реализацию нельзя создать.

`ActionRegistry` принадлежит конкретному приложению, поэтому регистрации разных
плагинов не протекают друг в друга. `StreamDockPlugin` выполняет регистрацию в
Stream Dock, создаёт и удаляет actions, декодирует settings, маршрутизирует все
action- и global-события и управляет подключёнными lifecycle-сервисами. Сервисы
запускаются в порядке объявления и останавливаются в обратном порядке; при
частичной ошибке запуска останавливаются только уже запущенные сервисы.
Ошибка одного action при обработке broadcast-события логируется вместе с его
UUID и context и не мешает доставить событие остальным actions.

`parse_plugin_cli_arguments()` и `run_plugin_cli()` закрывают стандартный запуск
исполняемого файла: разбирают и проверяют аргументы Stream Dock, создают
приложение через переданную фабрику и гарантируют его остановку. Поэтому для
нового плагина достаточно определить контейнер зависимостей, зарегистрировать
наследников `Action`, передать реестр и доменные сервисы в `StreamDockPlugin`, а
затем вызвать `run_plugin_cli()` со своей bootstrap-фабрикой. Wire-протокол,
dispatch и lifecycle повторно реализовывать не требуется.

Во внешнем пакете `mirabox_sdk` код разделён по назначению: `events.py` содержит входящие
объектные модели, `commands.py` — исходящие команды, `parser.py` — строгую
проверку JSON, `errors.py` — диагностические исключения, `connection.py` —
WebSocket-транспорт, `action.py` и `action_registry.py` — модель и реестр
actions, `plugin.py` — runtime и dispatch, а `cli.py` — стандартный запуск.
`registration.py` преобразует параметры запуска и `-info` в
`PluginLaunchArguments` с вложенными объектными моделями. `codecs.py` задаёт
универсальный `JsonCodec[T]`, с помощью которого plugin-specific settings и
сообщения Property Inspector преобразуются из wire-JSON в полноценные объекты.

`parse_stream_dock_event()` возвращает конкретный класс известного события и
сообщает точный JSON-путь ошибочного поля через `InvalidFieldError`. Settings
можно преобразовать вызовом `event.decode_settings(codec)`, а исходящую команду
создать через `SetSettingsCommand.from_settings(context, settings, codec)`.
Корректное событие будущей версии SDK представляется как
`UnknownStreamDockEvent`; при необходимости его можно запретить аргументом
`allow_unknown=False`.

Property Inspector подключает сгенерированный `property-inspector/mirabox-sdk.js`
перед своим сценарием. Версия файла проверяется по установленному SDK при
упаковке релиза; обновить её можно командой
`mirabox-sdk copy-property-inspector --force
com.nekit678.wave-link.sdPlugin/property-inspector`. Общий клиент устанавливает
`connectElgatoStreamDeckSocket`, выполняет WebSocket-регистрацию, хранит
актуальные settings и изолированно доставляет входящие события подписчикам.
Конкретный inspector использует глобальный объект `MiraBoxPropertyInspector`:
подписывается через `on()`, отправляет сообщения action через `sendToPlugin()` и
сохраняет settings через `setSettings()` или `updateSettings()`.

## Требования

- Windows 11 x64;
- Python 3.11 или новее;
- Stream Dock 2.10.179.426 или новее;
- запущенный Elgato Wave Link 3.x.

## Подготовка окружения

В PowerShell:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[build,dev]"
```

Для одновременной разработки плагина и локальной копии SDK сначала установите
SDK, затем плагин:

```powershell
python -m pip install -e "..\MiraboxStreamDockSDK"
python -m pip install -e ".[build,dev]"
```

## Проверки

```powershell
python -m unittest discover -s tests -v
python -m compileall -q src
ruff check src tests
ruff format --check src tests
```

## Сборка

PyInstaller не поддерживает кросс-компиляцию, поэтому Windows-версию плагина
нужно собирать на Windows:

```powershell
python -m PyInstaller build.spec
Copy-Item dist\WaveLinkPlugin.exe com.nekit678.wave-link.sdPlugin\
```

После сборки каталог `com.nekit678.wave-link.sdPlugin` можно скопировать в:

```text
%APPDATA%\HotSpot\StreamDock\plugins\
```

После первого добавления плагина перезапустите Stream Dock. Страница отладки
доступна по адресу `http://localhost:23519/`.

## Просмотр обмена в реальном времени

Для входящих и исходящих сообщений между Stream Dock и плагином в
`logs/plugin.log` записываются диагностические сообщения и метаданные протокола.
Журнал ограничен по размеру и ротируется автоматически. Полное содержимое
payload по умолчанию не записывается.
При запуске из исходников следить за обменом можно в PowerShell:

```powershell
Get-Content .\logs\plugin.log -Wait -Tail 50
```

Для установленного плагина:

```powershell
Get-Content "$env:APPDATA\HotSpot\StreamDock\plugins\com.nekit678.wave-link.sdPlugin\logs\plugin.log" -Wait -Tail 50
```

В журнале направление сообщения обозначается как `Stream Dock -> Plugin` или
`Plugin -> Stream Dock`.

Payload может содержать токены, настройки и другие чувствительные данные.
Чтобы временно включить полное диагностическое логирование, задайте `1` перед
запуском плагина или Stream Dock из того же окна PowerShell:

```powershell
$env:WAVE_LINK_LOG_PROTOCOL_PAYLOAD = "1"
# Запустите плагин или Stream Dock из этого окна и воспроизведите проблему.
Remove-Item Env:WAVE_LINK_LOG_PROTOCOL_PAYLOAD
```

Используйте полное логирование только в доверенной среде и удаляйте журналы после
завершения диагностики.

## Автоматические сборки и релизы

GitHub Actions проверяет и собирает Windows-плагин при каждом push в `main` и
для каждого pull request. ZIP-архив можно скачать из раздела Artifacts
соответствующего workflow run; срок хранения CI-артефакта — 14 дней.

Для постоянной публикации создайте тег, совпадающий с версией в
`pyproject.toml`, `manifest.json` и `wave_link_plugin.__version__`:

```powershell
git tag v0.1.0
git push origin v0.1.0
```

Workflow соберёт Windows `.exe`, добавит его в `.sdPlugin`, создаст архив
`WaveLink-0.1.0-windows-x64.zip`, рассчитает SHA-256 и приложит оба файла к
GitHub Release. Если версия тега не совпадает с конфигурацией проекта, сборка
завершится ошибкой до публикации.

## Структура

```text
com.nekit678.wave-link.sdPlugin/  manifest и ресурсы плагина
src/wave_link_plugin/             Python-пакет
src/wave_link_plugin/actions/     реализации actions
tests/                            автоматические проверки
scripts/                          упаковка релиза и служебные сценарии
.github/workflows/                CI и публикация GitHub Releases
build.spec                        конфигурация PyInstaller
```
