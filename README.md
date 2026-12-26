<p align="center">
  <strong>English</strong> · <a href="README_RU.md">Русский</a>
</p>

![Wave Link for Stream Dock — Channel Level, Mix Level, Output Level and Soundboard keys and displays](docs/assets/preview.png)

<p align="center">
  <a href="https://github.com/Nekit678/ElgatoWaveLinkPlugin/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/Nekit678/ElgatoWaveLinkPlugin?label=download&color=087dea"></a>
  <a href="https://github.com/Nekit678/ElgatoWaveLinkPlugin/actions/workflows/ci.yml"><img alt="Windows build" src="https://github.com/Nekit678/ElgatoWaveLinkPlugin/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-25765c"></a>
</p>

Control **Elgato Wave Link** from your **MiraBox Stream Dock**. Lower the music for your
audience while keeping it in your headphones, put speaker volume on a dial or play a sound
with one press. Keys and displays follow changes you make in Wave Link.

**[Download for Windows x64](https://github.com/Nekit678/ElgatoWaveLinkPlugin/releases/latest)** ·
[Installation](#installation) · [Soundboard](#soundboard) · [Level controls](#level-controls) · [Troubleshooting](#troubleshooting)

> **New in [v0.2.0](docs/releases/v0.2.0.md#english)** · Soundboard keys can play a specific
> sound or pick one at random from a category. Soundboard requires **Wave Link 3.5 or later**.

## Installation

You need **Windows 11 x64**, **MiraBox Stream Dock 2.10.179.426 or later** and
**Elgato Wave Link 3.x** on the same PC. The ZIP includes the Python runtime.
This plugin targets the MiraBox Stream Dock application. Elgato Stream Deck compatibility is unverified.

1. Open the [latest release](https://github.com/Nekit678/ElgatoWaveLinkPlugin/releases/latest).
   Under **Assets**, download `WaveLink-<version>-windows-x64.zip`. The **Source code** archives lack the executable.
2. Quit Stream Dock from the system tray and extract the ZIP. **Updating?** Move the old
   `.sdPlugin` folder outside `plugins` before copying the new one.
3. Press **Win + R**, open `%APPDATA%\HotSpot\StreamDock\plugins\` and copy the entire
   `com.nekit678.wave-link.sdPlugin` folder into it. The folder should contain
   `manifest.json` and `WaveLinkPlugin.exe` side by side.
4. Start Wave Link, then reopen Stream Dock. Look for **Wave Link** in the actions list.

<details>
<summary>Verify the ZIP with SHA-256</summary>

Download the matching `.zip.sha256` file. Open PowerShell in the folder containing both
files and run the following commands, adjusting the version for your download.

```powershell
$zip = 'WaveLink-0.2.0-windows-x64.zip'
$expected = ((Get-Content "$zip.sha256" -Raw) -split '\s+')[0]
(Get-FileHash $zip -Algorithm SHA256).Hash -eq $expected
```

Continue only if the result is `True`. The checksum detects file changes. It is not a digital signature.

</details>

## Soundboard

Add sounds in **Wave Link 3.5 or later**, then drag **Soundboard** onto a Stream Dock key.
Choose how the key picks a sound.

- **Play** uses the clip you select under **Sound**. A new key defaults to the first sound in
  your library. In the example, the key plays **Applause** from the **Reactions** category.
- **Shuffle** picks a random clip from the selected **Category**. Choose a category such as
  **Reactions**, **All sounds** for the whole library or **Uncategorized** for ungrouped clips.

<img src="docs/assets/soundboard.png" width="660" alt="Play with Applause selected and a green playback ring on the key. Shuffle with the Reactions category selected.">

The key shows an emoji or your custom artwork. A green ring tracks playback.
In Wave Link, trim the clip, set its volume and output, and choose what happens when you press the key again.

## Level controls

These three actions work with **Wave Link 3.x**.

| Action | What it controls | Example |
| --- | --- | --- |
| **Channel Level** | One channel in one mix. Choose **All** for the channel's global level and mute. | Mute the microphone on stream only. |
| **Mix Level** | Master level and mute of a complete mix. | Turn down everything in Monitor. |
| **Output Level** | A physical output listed under **Device**. Each adjustable output has its own entry. | Change the volume of a pair of speakers. |

### First key

To lower music on stream without changing your monitor mix, drag **Channel Level**
onto a key. Choose **Music** under **Channel** and **Stream** under **Mix**.
Select **Set**, move the slider to **25%** and set **Fading** to **1.5s**.
Press the key to hear the transition in the stream mix. Use the channel and mix names from your setup.

<img src="docs/assets/channel-level.png" width="660" alt="Channel Level settings and key for fading Music to 25% in the Stream mix over 1.5 seconds">

**Channel Level** starts with the first available channel and its first mix. If the channel
has no mixes, the plugin selects **All**. Check the selection before going live.

### Keys, dials and Touch Bar

| Control | How it works |
| --- | --- |
| **Key** | **Mute** toggles sound. **Set** selects a level from 0 to 100% with an optional fade of up to 5 seconds. **Adjust** adds or subtracts up to 10 percentage points per press. |
| **Dial** | Turn to adjust by 1–5 percentage points per step. Press the dial or tap its screen to toggle mute. |
| **Touch Bar** | Tap to toggle mute. The combined view shows the live signal and the volume setting together. |

A red key border means the target is muted. For **Adjust**, **Static** shows the step and
**Dynamic** shows the current volume. In the combined dial view, the green signal meter
switches to a white volume indicator for two seconds after you turn the dial.
You can also select **Level meter** or **Volume slider** alone.

## Troubleshooting

- **No Wave Link category** — check the installation path for an extra folder around the
  `.sdPlugin` directory. Fully quit and reopen Stream Dock.
- **Empty lists** — start Wave Link 3.x and reopen the action settings. The plugin retries the connection automatically.
- **Soundboard missing or empty** — check that you installed plugin v0.2.0 or later.
  Open Wave Link 3.5 or later and add sounds to the library or the selected category.
- **Selection marked unavailable** — the plugin remembers it. Restore the channel, mix, output,
  sound or category in Wave Link, or select a replacement.
- **Removing the plugin** — quit Stream Dock, move the `.sdPlugin` folder outside `plugins` and restart Stream Dock.

[Report a problem](https://github.com/Nekit678/ElgatoWaveLinkPlugin/issues/new/choose)
with the device model, software versions and steps to reproduce it. Remove personal data from screenshots
and log excerpts. [Data and logs](PRIVACY.md) · [Build from source](docs/DEVELOPMENT.md)

## Credits and license

Built with [MiraBox Stream Dock SDK](https://github.com/Nekit678/MiraboxStreamDockSDK)
and [WaveLinkAdapter](https://github.com/Nekit678/WaveLinkAdapter).
This is an unofficial project, independent of Elgato and MiraBox.

[MIT license](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
