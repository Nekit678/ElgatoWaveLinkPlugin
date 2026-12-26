<p align="center">
  <a href="README.md">English</a> · <strong>Русский</strong>
</p>

![Wave Link for Stream Dock — примеры кнопок и экранов для канала, микса и выхода](docs/assets/preview.png)

<p align="center">
  <a href="https://github.com/Nekit678/ElgatoWaveLinkPlugin/releases/latest"><img alt="Последний релиз" src="https://img.shields.io/github/v/release/Nekit678/ElgatoWaveLinkPlugin?label=download&color=087dea"></a>
  <a href="https://github.com/Nekit678/ElgatoWaveLinkPlugin/actions/workflows/ci.yml"><img alt="Сборка Windows" src="https://github.com/Nekit678/ElgatoWaveLinkPlugin/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="Лицензия MIT" src="https://img.shields.io/badge/license-MIT-25765c"></a>
</p>

**Wave Link for Stream Dock** позволяет управлять Elgato Wave Link с панели MiraBox Stream Dock.
Можно приглушить музыку для зрителей, сохранив громкость в наушниках, заглушить весь микс
или назначить громкость колонок на энкодер. Кнопки и экраны отражают изменения в Wave Link.

**[Скачать для Windows](https://github.com/Nekit678/ElgatoWaveLinkPlugin/releases/latest)** ·
[Установка](#установка) · [Первая кнопка](#первая-кнопка) · [Решение проблем](#решение-проблем)

## Установка

Понадобятся **Windows 11 x64**, **MiraBox Stream Dock 2.10.179.426 или новее** и
**Elgato Wave Link 3.x** на одном компьютере. Python уже входит в сборку.
Плагин предназначен для приложения MiraBox Stream Dock. Совместимость с Elgato Stream Deck не проверена.

1. Откройте [последний релиз](https://github.com/Nekit678/ElgatoWaveLinkPlugin/releases/latest).
   В разделе **Assets** скачайте `WaveLink-<версия>-windows-x64.zip`.
   В архивах **Source code** нет исполняемого файла.
2. Закройте Stream Dock через значок в системном трее и распакуйте ZIP.
3. Нажмите **Win + R**, откройте `%APPDATA%\HotSpot\StreamDock\plugins\` и скопируйте туда
   папку `com.nekit678.wave-link.sdPlugin` целиком. Внутри неё должны лежать рядом
   `manifest.json` и `WaveLinkPlugin.exe`.
4. Запустите Wave Link, затем откройте Stream Dock. В списке действий появится раздел **Wave Link**.

<details>
<summary>Проверить контрольную сумму SHA-256</summary>

Скачайте файл `.zip.sha256` из того же релиза. Откройте PowerShell в папке с обоими файлами
и выполните команды. Подставьте версию скачанного архива.

```powershell
$zip = 'WaveLink-0.1.2-windows-x64.zip'
$expected = ((Get-Content "$zip.sha256" -Raw) -split '\s+')[0]
(Get-FileHash $zip -Algorithm SHA256).Hash -eq $expected
```

Продолжайте установку только при результате `True`. Контрольная сумма позволяет обнаружить
изменение файла. Цифровую подпись она не заменяет.

</details>

## Первая кнопка

Чтобы сделать музыку тише только для зрителей, перетащите **Channel Level** на кнопку.
В поле **Channel** выберите **Music**, в **Mix** — **Stream**. Включите режим **Set**,
задайте **25%** и установите **Fading** на **1,5 секунды**. При нажатии громкость музыки
в миксе трансляции плавно снизится до 25%. Названия канала и микса зависят от ваших настроек Wave Link.

<img src="docs/assets/channel-level.png" width="420" alt="Настройка Channel Level для плавного изменения громкости Music до 25% в миксе Stream за 1,5 секунды">

## Действия

| Действие | Чем управляет | Пример |
| --- | --- | --- |
| **Channel Level** | Каналом в выбранном миксе. **All** управляет общей громкостью и отключением звука самого канала. | Выключить микрофон только в трансляции. |
| **Mix Level** | Громкостью и отключением звука всего микса. | Сделать тише всё, что слышно в Monitor. |
| **Output Level** | Физическим выходом из списка **Device**. Каждый регулируемый выход доступен отдельно. | Изменить громкость колонок. |

По умолчанию **Channel Level** выбирает первый доступный канал и его первый микс.
Если у канала нет миксов, плагин выбирает **All**. Проверьте выбор до начала трансляции.

| Элемент управления | Как пользоваться |
| --- | --- |
| **Кнопка** | **Mute** выключает и включает звук. **Set** задаёт уровень от 0 до 100% с плавным переходом до 5 секунд. **Adjust** меняет громкость на заданный шаг от −10 до +10 процентных пунктов. |
| **Энкодер** | Поворот меняет громкость на 1–5 процентных пунктов за шаг. Нажатие на энкодер или касание его экрана выключает и включает звук. |
| **Touch Bar** | Коснитесь экрана, чтобы выключить или включить звук. В совмещённом режиме одновременно видны уровень сигнала и заданная громкость. |

Красная рамка кнопки означает, что звук выключен. Для **Adjust** стиль **Static** показывает шаг,
а **Dynamic** — текущую громкость. В совмещённом режиме на экране энкодера видна зелёная шкала
сигнала. При повороте на две секунды появляется белая шкала громкости.
Можно оставить только **Level meter** или **Volume slider**.

## Решение проблем

- **Нет раздела Wave Link** — проверьте, не появилась ли лишняя папка при распаковке.
  Полностью закройте и снова запустите Stream Dock.
- **Списки пусты** — запустите Wave Link 3.x и заново откройте настройки действия.
  Плагин автоматически повторяет попытки подключения.
- **Появилась пометка unavailable** — плагин сохранил выбор. Верните канал, микс или выход
  в Wave Link либо выберите другой вариант.
- **Обновление или удаление** — закройте Stream Dock и перенесите старую папку `.sdPlugin`
  за пределы `plugins`. Для обновления скопируйте новую папку. Перезапустите Stream Dock.

[Сообщить о проблеме](https://github.com/Nekit678/ElgatoWaveLinkPlugin/issues/new/choose).
Укажите модель устройства, версии программ и шаги для воспроизведения.
Удалите личные данные со снимков экрана и из фрагментов журнала.
[Данные и журналы](PRIVACY.md#данные-и-журналы) · [Сборка из исходников](docs/DEVELOPMENT.md)

## Благодарности и лицензия

В основе плагина — [MiraBox Stream Dock SDK](https://github.com/Nekit678/MiraboxStreamDockSDK)
и [WaveLinkAdapter](https://github.com/Nekit678/WaveLinkAdapter).
Это независимый неофициальный проект. Elgato и MiraBox не участвуют в его разработке.

[Лицензия MIT](LICENSE) · [Сторонние компоненты](THIRD-PARTY-NOTICES.md)
