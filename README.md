<div align="center">
  <h1>🎬 AutoCutter v2.0</h1>
  <p><strong>Autonomous AI Audio Processing & Silence Removal Architecture</strong></p>
</div>

<br/>

## 🚀 The System

**AutoCutter** is not a basic video editor script. It is an autonomous audio processing system designed to analyze multi-track environments, isolate human speech using machine learning, and programmatically generate an Edit Decision List (EDL) for immediate jump-cut execution in NLEs like DaVinci Resolve.

I build systems that save time at scale. If you're manually cutting silence out of podcasts or multi-mic setups, you're doing it wrong. Let the AI do the cognitive work.

> *Stop cutting dead air by hand. Build pipelines that do it for you.*

---

## ⚙️ Core Architecture & Features

### 🧠 Multi-Track Cognitive Engine
Unlike standard VAD scripts, AutoCutter allows for dynamic **N-track analysis**. It simultaneously extracts and processes multiple microphone tracks, merging timestamps using an intelligent OR-logic buffer.

### 🤖 AI Engine (Silero VAD)
Powered by PyTorch and the industry-standard Silero VAD (Voice Activity Detection) model, the system detects human speech at a sub-millisecond level, filtering out background noise, keyboard clicks, and breathing.

### 🎧 In-App Audio Orchestration
Built-in async `ffplay` preview threads allow you to listen to track clusters dynamically within the GUI without freezing the main event loop.

### 🛠️ Configurable Heuristics
- **Threshold Buffer:** Fine-tune the AI's confidence levels (0.0 - 1.0) to filter out whispers or aggressive noise.
- **Margin Protection:** Protects natural pacing by adding dynamic padding around speech blocks, preventing robotic jump-cuts.
- **EDL Pipeline:** Zero re-encoding. The output is a highly precise EDL file that imports directly into DaVinci Resolve, structuring the timeline instantly.

---

## 🛠️ Installation & Deployment

Built for zero-friction deployment. Ensure you have [Python 3.8+](https://www.python.org/) installed.

### 1. Clone the Ecosystem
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

## 💻 Execution

Run the autonomous GUI:

```bash
python main.py
```

1. **Input:** Load your master MKV container.
2. **Channel Mapping:** Add as many tracks as your architecture demands. Use the preview module to verify microphone inputs.
3. **Thresholding:** Adjust the FPS, Margin, and VAD Threshold based on your specific audio environment.
4. **Compile:** Execute the analysis. The system processes the nodes and compiles your EDL.
5. **NLE Import:** In DaVinci Resolve: `File > Import > Timeline > EDL`.

---

## 🤝 System Integration & Contribution
If you want to optimize the AST merging algorithms, upgrade the UI to React/Electron, or swap Silero for another neural engine, contributions are welcome.

1. Fork the architecture.
2. Create a feature branch: `git checkout -b feature/Optimization`
3. Commit the logic: `git commit -m 'Optimized timestamp merging'`
4. Push to the grid: `git push origin feature/Optimization`
5. Open a Pull Request.

---

<div align="center">
  <br/>
  <b>Engineered with precision by <a href="https://github.com/oguzemirtopuz">Oğuz Emir Topuz</a></b>
</div>
