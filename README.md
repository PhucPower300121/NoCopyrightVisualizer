# NoCopyrightVisualizer (NCV)

**Version 1.0.1 - Cửu Long**

[![Version](https://img.shields.io/badge/version-1.0-blue)](https://github.com/PhucPower300121/NCV/releases)
[![License](https://img.shields.io/badge/license-AGPL--3.0-green)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-orange)
![Language](https://img.shields.io/badge/language-Python-3776AB)

NoCopyrightVisualizer is an open-source, cross-platform audio visualizer inspired by the visual style of NoCopyrightSounds (NCS). It combines a real-time, audio-reactive particle sphere with customizable layouts, lyric display, playlist support, and video export.

NCV is developed by the Mắt Thần team. Its rendering engine is built in Python with OpenGL, without requiring external rendering software.

## Features

- **Audio-reactive visualization:** A real-time particle sphere that responds to music.
- **Visual customization:** Configure colors, backgrounds, layouts, and logos.
- **Lyrics:** Display synchronized lyrics as subtitles or scrolling text. Supports `.lrc`, `.srt`, `.vtt`, and embedded lyrics.
- **Playlists:** Load `.m3u8`, `.m3u`, and `.wpl` playlists.
- **Audio equalizer:** Adjust audio playback with an equalizer.
- **Video export:** Render visualizations to video.
- **Multilingual interface:** English, Vietnamese, and Japanese.
- **Cross-platform support:** Windows and Linux.

## Screenshots
<img width="1366" height="768" alt="Screenshot_20261229_092931" src="https://github.com/user-attachments/assets/e6fc8e8b-a9d4-4dfb-b666-4f4414def2fc" />

## Download

Prebuilt Windows and Linux packages are available on the [Releases page](https://github.com/PhucPower300121/NoCopyrightVisualizer/releases).

Extract the archive and run `NCV.exe` on Windows or `NCV` on Linux. Keep the extracted application directory together, as it contains the runtime dependencies and resources.

## Requirements

- Python 3 and Tkinter (for running from source).
- A GPU and graphics driver supporting OpenGL 4.3.
- Python dependencies listed in [`requirements.txt`](requirements.txt).

## Run from source

Clone the repository and install the dependencies:

```bash
git clone https://github.com/PhucPower300121/NCV.git
cd NCV
python -m pip install -r requirements.txt
python ncs_visualizer.py
```

On Linux, install Tkinter through your distribution's package manager if it is not already available.

## Build and release

The [GitHub Actions workflow](.github/workflows/build.yml) builds Windows and Linux packages using PyInstaller. Builds are available as workflow artifacts, and pushing a version tag beginning with `v` triggers a release build.

## License

NCV is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**. See [LICENSE](LICENSE) for the full license text.

## Credits and acknowledgments

- **Phúc Power** ([GitHub](https://github.com/PhucPower300121)): creator, original concept, and lead developer.
- **Mắt Thần team:** project development.
- **[NCS Spectrum GLava](https://github.com/Roonil/NCS_Spectrum_GLava)** by Roonil: the basis for NCV's sphere model.
- **NoCopyrightSounds (NCS):** inspiration for the visual style.
- **PyOpenGL, GLFW, pygame-ce, NumPy, and imageio-ffmpeg:** core dependencies.

NCV is an independent project and is not affiliated with or endorsed by NoCopyrightSounds.
