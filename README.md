<div align="center">
  <h1>🎬 AutoCutter v3.0</h1>
  <p><strong>Autonomous AI Audio Analysis & Intelligent Clip Classification for DaVinci Resolve</strong></p>
</div>

<div align="center">
  <img src="preview.gif" alt="Project Preview" width="100%" />
</div>

<br/>

## 🚀 The System

**AutoCutter** is an autonomous audio processing system that analyzes multi-track video recordings, isolates human speech using Silero VAD (Voice Activity Detection), classifies clips by energy level, and generates precision EDL (Edit Decision List) files for instant timeline assembly in DaVinci Resolve.

It doesn't just cut silence — it **thinks about your footage**, marking low-energy segments for review or automatically removing them, so you spend minutes instead of hours preparing your edit.

> *42 minutes of raw footage → 22 minutes of pure action. Every time.*

---

## ⚙️ Core Architecture & Features

### 🧠 Multi-Track Cognitive Engine
Unlike standard VAD scripts, AutoCutter supports dynamic **N-track analysis**. It simultaneously extracts and processes multiple microphone tracks, merging timestamps using an intelligent OR-logic buffer. Whether you have 2 mics or 6, every voice gets heard.

### 🤖 AI Engine (Silero VAD)
Powered by PyTorch and the industry-standard Silero VAD model, the system detects human speech at a sub-millisecond level, filtering out background noise, keyboard clicks, and breathing.

### 🎯 Dual-Mode Clip Classification

AutoCutter doesn't just remove silence — it classifies every remaining clip by audio energy and gives you two powerful workflow modes:

| Mode | What It Does | Best For |
|------|-------------|----------|
| **🔘 Mark (Marker Mode)** | Tags low-energy clips with Blue Markers in DaVinci. Nothing is deleted. You review and decide. | Full creative control — review every flagged clip |
| **🗑️ Auto-Delete Mode** | Removes low-energy clips entirely from the EDL. Only high-energy clips reach your timeline. | Maximum speed — instant clean timeline |

### 🎧 In-App Audio Preview
Built-in async `ffplay` preview threads let you listen to track clusters dynamically within the GUI without freezing the main event loop.

### 📁 Separated Marker EDL System
When using Marker Mode, AutoCutter generates **two separate EDL files**:
- `output.edl` — Contains all clips (clean, no markers embedded)
- `output_MARKERS.edl` — Contains only the marker data

This dual-file architecture prevents DaVinci Resolve from misinterpreting clip metadata as markers, ensuring precise marker placement on exactly the right clips.

### 🔊 Full Multi-Channel Audio Preservation
EDL output uses the `B` (Both) track type instead of `V` (Video-only), ensuring all audio channels — including processed tracks from external tools like Audacity — are correctly linked when importing into DaVinci Resolve.

### 🛠️ Configurable Heuristics
- **Energy Threshold Slider (1-100):** Controls how aggressively clips are classified as "low energy." Lower values = only dead silence is flagged. Higher values = more clips are flagged.
- **VAD Threshold:** Fine-tune the AI's speech detection confidence (0.0 - 1.0).
- **Margin Protection:** Adds dynamic padding around speech blocks, preventing robotic jump-cuts.
- **FPS Matching:** Ensures frame-accurate timecodes aligned to your project's frame rate.

---

## 📊 Real-World Performance

Tested across different game genres with optimized threshold recommendations:

| Game | Recommended Threshold | Typical Result |
|------|----------------------|----------------|
| Rocket League (fast-paced) | 14 | 396 clips → 113 markers, ~95% accuracy |
| Minecraft (ambient) | 8 | 50 min → 41 min VAD, 24 markers |

> In a real production test: **42-minute raw recording → 22 minutes of pure content.** 20 minutes of dead weight removed in under 5 minutes of total work.

---

## 🛠️ Installation & Deployment

Built for zero-friction deployment. Ensure you have [Python 3.8+](https://www.python.org/) installed.

### 1. Clone the Repository
```bash
git clone https://github.com/oguzemirtopuz/AutoCutter.git
cd AutoCutter
```

### 2. Install FFmpeg (Required)
The system requires `ffmpeg`, `ffprobe`, and `ffplay` to extract tracks, analyze waveforms, and stream previews.

#### Option A: Windows (Automatic - Recommended)
Open **Command Prompt (CMD)** or **PowerShell** and run:
```bash
winget install Gyan.FFmpeg
```
*Note: Restart your terminal/editor after the installation finishes to apply the system PATH changes.*

#### Option B: Windows (Manual - No System Settings Modified)
1. Download the essentials archive from [Gyan.dev](https://www.gyan.dev/ffmpeg/builds/ffmpeg-git-essentials.7z).
2. Extract the files, go to the `bin/` folder, and copy `ffmpeg.exe`, `ffprobe.exe`, and `ffplay.exe`.
3. Paste these three `.exe` files directly into the root directory of this project (next to `main.py`).

#### Option C: macOS / Linux
Install via your system's package manager:
```bash
# macOS (Homebrew)
brew install ffmpeg

# Ubuntu / Debian
sudo apt update && sudo apt install ffmpeg
```

### 3. Install Python Dependencies
```bash
pip install -r requirements.txt
```

---

## 💻 Usage

Run the GUI:

```bash
python main.py
```

### Workflow

1. **Input:** Load your MKV/MP4 video file.
2. **Channel Mapping:** Add audio tracks and use the preview module to verify microphone inputs.
3. **Tuning:** Adjust FPS, Margin, and VAD Threshold for your audio environment.
4. **Classification Mode:** Choose between **Mark** (review manually) or **Auto-Delete** (remove automatically). Set the energy threshold slider.
5. **Compile:** Execute the analysis. The system generates your EDL file(s).
6. **DaVinci Import:**
   - **For clips:** `File > Import > Timeline > EDL` → select the main `.edl` file.
   - **For markers (Mark mode only):** Right-click timeline → `Timelines > Import > Timeline Markers from EDL` → select the `_MARKERS.edl` file.

---

## 🤝 Contributing

Contributions are welcome — whether it's optimizing the merging algorithms, upgrading the UI, or swapping Silero for another neural engine.

1. Fork the repository.
2. Create a feature branch: `git checkout -b feature/Optimization`
3. Commit your changes: `git commit -m 'Optimized timestamp merging'`
4. Push to remote: `git push origin feature/Optimization`
5. Open a Pull Request.

---

<div align="center">
  <br/>
  <b>Engineered with precision by <a href="https://github.com/oguzemirtopuz">Oğuz Emir Topuz</a></b>
</div>
