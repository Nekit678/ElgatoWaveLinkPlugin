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

Если выбранный канал, микс или выход исчезает из Wave Link, в списке
появляется пометка **unavailable**. Плагин сохраняет выбор и автоматически
возобновляет управление после восстановления связи. Можно сразу выбрать
другой вариант, даже если он единственный в списке.

## Архитектура

Плагин использует [`mirabox-stream-dock-sdk` 0.5.0](https://github.com/Nekit678/MiraboxStreamDockSDK/tree/v0.5.0).
SDK управляет WebSocket-соединением, регистрацией в Stream Dock и доставкой
событий действиям. Формат сообщений описан в разделах
[Received Events](https://sdk.key123.vip/en/guide/events-received.html) и
[Events Sent](https://sdk.key123.vip/en/guide/events-sent.html) MiraBox Space Plugin SDK.

При запуске `run_plugin_cli()` проверяет аргументы Stream Dock и вызывает
`build_application()` из `bootstrap.py`. Фабрика создаёт один `WaveLinkService`
и передаёт его вместе с реестром действий в `create_stream_dock_application()`.
Полученное приложение `StreamDockApplication` запускает сервис до подключения
и останавливает его после завершения обработчиков. При выходе CLI вызывает
`stop()` и проверяет результат остановки.

- `contracts.py` определяет интерфейс сервиса Wave Link и модели каналов,
  миксов и физических выходов. Каждое действие получает через `ActionDependencies`
  общий сервис и отправителя команд из `ApplicationContext.stream_dock`.
- `actions/` содержит реализации действий. При импорте пакета декораторы
  `@register_action(..., settings_codec=...)` связывают UUID из манифеста
  с классами и кодеками настроек в `ACTION_REGISTRY`.
- `wave_link.py` изолирует `wavelink-adapter`, фоновый цикл событий и состояние
  каналов, миксов и физических выходов.

В тестах создавайте действия через `ACTION_REGISTRY.create()`, чтобы применялся
кодек зарегистрированного UUID. Для проверки команд используется
`mirabox_sdk.testing.FakeStreamDockSender`, а для воспроизведения событий
без устройства — `StreamDockHarness`.

`parse_stream_dock_event()` возвращает конкретный класс известного события и
сообщает точный JSON-путь ошибочного поля через `InvalidFieldError`. Settings
можно преобразовать вызовом `event.decode_settings(codec)`, а исходящую команду
создать через `SetSettingsCommand.from_settings(context, settings, codec)`.
Корректное событие будущей версии SDK представляется как
`UnknownStreamDockEvent`; при необходимости его можно запретить аргументом
`allow_unknown=False`.

Property Inspector загружает общий клиент `property-inspector/mirabox-sdk.js`
из SDK, затем `connection.js`, `target-select.js` и сценарий действия.
Поля настроек доступны после события `connected` и блокируются при разрыве связи. Через объект
`MiraBoxPropertyInspector` сценарий отправляет запросы действию методом
`sendToPlugin()` и сохраняет настройки методом `setSettings()`.
На каждый запрос `getChannels`, `getMixes` или `getOutputs` открытый Property
Inspector получает текущий список и выбранные значения. При фоновых обновлениях
плагин отправляет эти данные только при изменениях.

Упаковщик сверяет клиент с установленным SDK. При обновлении зависимости
скопируйте новую версию клиента командой

```powershell
mirabox-sdk copy-property-inspector --force com.nekit678.wave-link.sdPlugin/property-inspector
```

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

Тест списков Property Inspector запускает Chrome или Chromium без графического
интерфейса. Если тест не находит браузер ни в `PATH`, ни в стандартном
каталоге Chrome в Windows, он пропускается.

## Сборка

PyInstaller не поддерживает кросс-компиляцию, поэтому Windows-версию плагина
нужно собирать на Windows:

```powershell
python -m PyInstaller build.spec
Copy-Item dist\WaveLinkPlugin.exe com.nekit678.wave-link.sdPlugin\
mirabox-sdk validate-plugin com.nekit678.wave-link.sdPlugin --registry wave_link_plugin.bootstrap:ACTION_REGISTRY
```

После сборки каталог `com.nekit678.wave-link.sdPlugin` можно скопировать в:

```text
%APPDATA%\HotSpot\StreamDock\plugins\
```

После первого добавления плагина перезапустите Stream Dock. Страница отладки
доступна по адресу `http://localhost:23519/`.

## Просмотр обмена в реальном времени

В `logs/plugin.log` записываются диагностические сообщения плагина и SDK.
Журнал ограничен по размеру и ротируется автоматически. По умолчанию SDK
использует уровень INFO и не записывает содержимое сообщений протокола.
При запуске из исходников следить за обменом можно в PowerShell:

```powershell
Get-Content .\logs\plugin.log -Wait -Tail 50
```

Для установленного плагина:

```powershell
Get-Content "$env:APPDATA\HotSpot\StreamDock\plugins\com.nekit678.wave-link.sdPlugin\logs\plugin.log" -Wait -Tail 50
```

На уровне DEBUG SDK помечает входящие сообщения как `direction=inbound`,
а исходящие — как `direction=outbound`. Содержимое сообщений может включать
токены, настройки и другие чувствительные данные.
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
