"""
AutoCutter v3.0
--------------------------------
MKV dosyasından track'leri otomatik ayırır,
Silero VAD ile konuşma anlarını tespit eder,
DaVinci Resolve için FCPXML ve EDL timeline üretir.
Düşük enerjili (sıkıcı) klipler FCPXML/EDL'de mavi marker ile işaretlenir veya silinir.

Kurulum (bir kez):
    pip install torch torchaudio==2.8.0
    ffmpeg, ffprobe ve ffplay PATH'te olmalı
"""

import tkinter as tk
from tkinter import filedialog, scrolledtext, ttk, messagebox, simpledialog
import threading
import os
import sys
import subprocess
import json
import tempfile
import shutil
import math
import wave
import struct
import uuid
from urllib.parse import quote
import xml.etree.ElementTree as ET
from xml.dom import minidom
import warnings

# TorchAudio ve Silero VAD deprecation uyarılarını konsoldan gizle
warnings.filterwarnings("ignore", category=UserWarning)


# Hazır kullanım profilleri
PRESETS = {
    "Rocket League": {
        "fps": "60",
        "margin": "0.4",
        "thresh": "0.4",
        "energy_mode": "fixed",
        "energy_slider": 14,
        "grey": True,
        "action": "marker",
    },
    "Minecraft": {
        "fps": "60",
        "margin": "0.6",
        "thresh": "0.35",
        "energy_mode": "fixed",
        "energy_slider": 8,
        "grey": True,
        "action": "marker",
    },
    "Podcast / Sohbet": {
        "fps": "30",
        "margin": "0.35",
        "thresh": "0.45",
        "energy_mode": "percentile",
        "energy_slider": 15,
        "grey": True,
        "action": "marker",
    },
}


# Kullanıcı profillerinin saklanacağı JSON dosyası
USER_PRESETS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "user_presets.json"
)


def load_user_presets():
    """Kullanıcının kaydettiği özel profilleri JSON dosyasından okur."""
    if not os.path.exists(USER_PRESETS_FILE):
        return {}
    try:
        with open(USER_PRESETS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_user_presets(presets):
    """Kullanıcının özel profillerini JSON dosyasına yazar."""
    with open(USER_PRESETS_FILE, "w", encoding="utf-8") as f:
        json.dump(presets, f, ensure_ascii=False, indent=2)


def check_dependencies():
    missing = []
    try:
        import torch
    except ImportError:
        missing.append("torch")
    try:
        import torchaudio
    except ImportError:
        missing.append("torchaudio")
    for tool in ("ffmpeg", "ffprobe", "ffplay"):
        try:
            subprocess.run([tool, "-version"], capture_output=True, check=True)
        except Exception:
            missing.append(f"{tool} (PATH'e ekli değil)")
    return missing


def get_video_duration(video_path):
    """ffprobe ile video süresini saniye cinsinden döndürür (hata durumunda 0.0)."""
    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        val = (res.stdout or "").strip()
        return float(val) if val else 0.0
    except Exception:
        return 0.0


def get_audio_tracks(mkv_path):
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        "-select_streams", "a",
        mkv_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    data = json.loads(result.stdout)
    tracks = []
    for i, stream in enumerate(data.get("streams", [])):
        idx   = stream.get("index", i)
        title = stream.get("tags", {}).get("title", f"Track {i}")
        lang  = stream.get("tags", {}).get("language", "")
        label = f"[{idx}] {title}" + (f" ({lang})" if lang else "")
        tracks.append({"index": idx, "label": label, "stream_i": i})
    return tracks


def extract_track(mkv_path, stream_index, out_wav):
    cmd = [
        "ffmpeg", "-y",
        "-i", mkv_path,
        "-map", f"0:a:{stream_index}",
        "-ar", "16000",
        "-ac", "1",
        "-f", "wav",
        out_wav
    ]
    subprocess.run(cmd, capture_output=True, check=True)


def format_tc(seconds, fps=60):
    seconds = max(0, seconds)
    hours   = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs    = int(seconds % 60)
    frames  = int(round((seconds % 1) * fps))
    if frames >= fps:
        frames = fps - 1
    return f"{hours:02d}:{minutes:02d}:{secs:02d}:{frames:02d}"


def merge_intervals(ts_list, sample_rate=16000, margin_sec=0.5):
    combined = []
    for ts in ts_list:
        start = ts['start'] / sample_rate
        end   = ts['end']   / sample_rate
        combined.append([max(0, start - margin_sec), end + margin_sec])

    if not combined:
        return []

    combined.sort(key=lambda x: x[0])
    merged = [combined[0]]
    for curr in combined[1:]:
        last = merged[-1]
        if curr[0] <= last[1]:
            last[1] = max(last[1], curr[1])
        else:
            merged.append(curr)
    return merged


def calculate_clip_energy(wav_path, start_sec, end_sec):
    """
    Belirtilen WAV dosyasının [start_sec, end_sec] aralığındaki
    RMS ses enerjisini hesaplar (0.0 - 1.0 arası normalize edilmiş).
    Yüksek RMS = yüksek ses/heyecan, Düşük RMS = sessiz/sıkıcı an.
    """
    try:
        with wave.open(wav_path, 'r') as wf:
            sample_rate = wf.getframerate()
            n_channels  = wf.getnchannels()
            sampwidth   = wf.getsampwidth()

            start_frame = int(start_sec * sample_rate)
            end_frame   = int(end_sec   * sample_rate)
            n_frames    = end_frame - start_frame

            if n_frames <= 0:
                return 0.0

            wf.setpos(start_frame)
            raw = wf.readframes(n_frames)

        # 16-bit PCM varsayımı (extract_track ile 16000Hz mono WAV üretiyoruz)
        if sampwidth == 2:
            fmt = f"<{len(raw) // 2}h"
            samples = struct.unpack(fmt, raw)
            max_val = 32768.0
        elif sampwidth == 1:
            fmt = f"<{len(raw)}B"
            samples = [s - 128 for s in struct.unpack(fmt, raw)]
            max_val = 128.0
        else:
            return 0.0

        if len(samples) == 0:
            return 0.0

        # RMS hesapla ve normalize et
        rms = math.sqrt(sum(s * s for s in samples) / len(samples))
        normalized = min(rms / max_val, 1.0)
        return normalized

    except Exception:
        return 0.0


def compute_energy_threshold(energies, slider_val, mode="fixed"):
    """Enerji eşiğini sabit RMS veya adaptif yüzdelik (percentile) olarak hesaplar."""
    if mode != "percentile":
        return slider_val / 1000.0
    if not energies:
        return 0.0
    p = max(0.0, min(100.0, float(slider_val)))
    sorted_e = sorted(energies)
    if len(sorted_e) == 1:
        return sorted_e[0] if p < 100.0 else sorted_e[0] + 1e-9
    if p >= 100.0:
        return sorted_e[-1] + 1e-9
    idx = (len(sorted_e) - 1) * (p / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return sorted_e[lo]
    frac = idx - lo
    return sorted_e[lo] + (sorted_e[hi] - sorted_e[lo]) * frac


def write_fcpxml(intervals, energies, video_path, output_path, fps=60,
                 energy_threshold=0.02, do_grey=True, delete_low_energy=False):
    """DaVinci Resolve için FCPXML timeline üretir."""
    clip_name = os.path.basename(video_path)
    fps_int = int(fps)
    if fps_int <= 0:
        raise ValueError("FPS sıfırdan büyük olmalı.")

    def sec_to_frames(seconds):
        return max(0, int(round(seconds * fps_int)))

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", video_path],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    metadata = json.loads(probe.stdout)
    video_duration = float(metadata.get("format", {}).get("duration", 0) or 0)
    if video_duration <= 0:
        video_duration = max((e for _, e in intervals), default=0) + 1
    streams = metadata.get("streams", [])
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_channels = max((int(s.get("channels", 2) or 2) for s in audio_streams), default=0)
    video_stream = video_streams[0] if video_streams else {}

    kept = []
    for i, (start, end) in enumerate(intervals):
        energy = energies[i] if i < len(energies) else 1.0
        if end <= start:
            continue
        if do_grey and delete_low_energy and energy < energy_threshold:
            continue
        kept.append((start, end, energy))

    total_frames = sum(sec_to_frames(e - s) for s, e, _ in kept)
    root = ET.Element("fcpxml", version="1.5")
    resources = ET.SubElement(root, "resources")
    fmt_id, asset_id = "r1", "r2"
    ET.SubElement(resources, "format", id=fmt_id,
                  name=f"FFVideoFormat{fps_int}p",
                  frameDuration=f"1/{fps_int}s",
                  width=str(int(video_stream.get("width", 1920) or 1920)),
                  height=str(int(video_stream.get("height", 1080) or 1080)))
    asset = ET.SubElement(
        resources, "asset", id=asset_id, name=clip_name,
        uid=uuid.uuid4().hex.upper(), start="0s",
        duration=f"{sec_to_frames(video_duration)}/{fps_int}s",
        hasVideo="1", hasAudio="1" if audio_streams else "0",
        audioSources=str(len(audio_streams)),
        audioChannels=str(audio_channels), audioRate="48000")
    abs_posix_path = os.path.abspath(video_path).replace("\\", "/")
    media_uri = "file://localhost/" + quote(abs_posix_path, safe="/:")
    ET.SubElement(asset, "media-rep", kind="original-media", src=media_uri)

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name="AutoCutter Export")
    project = ET.SubElement(event, "project", name="AutoCutter")
    sequence = ET.SubElement(
        project, "sequence", duration=f"{total_frames}/{fps_int}s",
        format=fmt_id, tcStart="0s", tcFormat="NDF",
        audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(sequence, "spine")
    record_frames = 0
    markers = []
    for start, end, energy in kept:
        source_start = sec_to_frames(start)
        duration = sec_to_frames(end - start)
        if duration <= 0:
            continue
        clip = ET.SubElement(
            spine, "asset-clip", name=clip_name, ref=asset_id,
            offset=f"{record_frames}/{fps_int}s",
            start=f"{source_start}/{fps_int}s",
            duration=f"{duration}/{fps_int}s")
        if do_grey and not delete_low_energy and energy < energy_threshold:
            ET.SubElement(clip, "marker", start="0s",
                          duration=f"{duration}/{fps_int}s",
                          value="Düşük Enerji (İncele)", note="AutoCutter")
            rec_in_tc = format_tc(record_frames / fps_int, fps_int)
            markers.append(rec_in_tc)
        record_frames += duration

    xml_str = ET.tostring(root, encoding="unicode", xml_declaration=False)
    dom = minidom.parseString(xml_str)
    pretty = dom.toprettyxml(indent="    ", encoding="utf-8")
    lines = pretty.decode("utf-8").split("\n")

    with open(output_path, "w", encoding="utf-8") as output_file:
        output_file.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        output_file.write('<!DOCTYPE fcpxml>\n')
        output_file.write("\n".join(lines[1:]))

    # Eger marker modu seciliyse, her marker icin ayri bir EDL dosyasi olustur (_MARKERS.edl)
    if do_grey and not delete_low_energy and markers:
        if output_path.lower().endswith(".fcpxml"):
            marker_path = output_path[:-7] + "_MARKERS.edl"
        elif output_path.lower().endswith(".edl"):
            marker_path = output_path[:-4] + "_MARKERS.edl"
        else:
            marker_path = output_path + "_MARKERS.edl"

        with open(marker_path, "w", encoding="utf-8") as fm:
            fm.write("TITLE: AutoCutter_Markers\n")
            fm.write("FCM: NON-DROP FRAME\n\n")
            for idx, m_tc in enumerate(markers, 1):
                fm.write(f"{idx:03d}  AX       V     C        {m_tc} {m_tc} {m_tc} {m_tc}\n")
                fm.write(f"* LOC: {m_tc} BLUE Dusuk Enerji\n\n")


def write_edl(intervals, energies, video_filename, output_path, fps=60, energy_threshold=0.02, do_grey=False, delete_low_energy=False):
    clip_name = os.path.basename(video_filename)
    record_tc = 0.0
    markers = []
    event_idx = 0
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("TITLE: AutoCutter\n")
        f.write("FCM: NON-DROP FRAME\n\n")
        for (start, end), energy in zip(intervals, energies):
            if do_grey and delete_low_energy and energy < energy_threshold:
                continue
                
            duration = end - start
            if duration <= 0:
                continue
            event_idx += 1
            src_in  = format_tc(start, fps)
            src_out = format_tc(end,   fps)
            rec_in  = format_tc(record_tc, fps)
            rec_out = format_tc(record_tc + duration, fps)
            f.write(f"{event_idx:03d}  AX       B     C        "
                    f"{src_in} {src_out} {rec_in} {rec_out}\n")
            f.write(f"* FROM CLIP NAME: {clip_name}\n\n")
            
            if do_grey and not delete_low_energy and energy < energy_threshold:
                markers.append(rec_in)
                
            record_tc += duration

    if do_grey and not delete_low_energy and markers:
        if output_path.lower().endswith(".edl"):
            marker_path = output_path[:-4] + "_MARKERS.edl"
        else:
            marker_path = output_path + "_MARKERS.edl"
        with open(marker_path, "w", encoding="utf-8") as fm:
            fm.write("TITLE: AutoCutter_Markers\n")
            fm.write("FCM: NON-DROP FRAME\n\n")
            for idx, m_tc in enumerate(markers, 1):
                fm.write(f"{idx:03d}  AX       V     C        {m_tc} {m_tc} {m_tc} {m_tc}\n")
                fm.write(f"* LOC: {m_tc} BLUE Dusuk Enerji\n\n")


class VadApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AutoCutter v3.0")
        self.root.geometry("840x860")
        self.root.configure(bg="#1a1a2e")
        self.root.resizable(False, False)

        self.mkv_path    = tk.StringVar(value="")
        self.fps_var     = tk.StringVar(value="60")
        self.margin_var  = tk.StringVar(value="0.5")
        self.thresh_var  = tk.StringVar(value="0.4")
        self.grey_var    = tk.BooleanVar(value=True)   # Gri işaretleme aktif mi?
        self.tracks      = []
        self._video_duration = 0.0
        self.preview_mode_var = tk.StringVar(value="middle")
        self.preview_sec_var  = tk.StringVar(value="60")

        # Track rows: list of dicts {frame, name_var, track_var, combo}
        self.track_rows  = []

        # Özel kullanıcı profilleri
        self.user_presets = load_user_presets()
        self.preset_var = tk.StringVar(value=next(iter(PRESETS), ""))

        self._build_ui()

    def _build_ui(self):
        # Header area
        header_frame = tk.Frame(self.root, bg="#1a1a2e")
        header_frame.pack(fill="x", pady=(18, 2), padx=20)

        tk.Label(header_frame, text="🎬 AutoCutter v3.0",
                 font=("Segoe UI", 16, "bold"),
                 bg="#1a1a2e", fg="#e94560").pack(side="left")

        info_btn = tk.Button(header_frame, text="ℹ️ Bilgi",
                             font=("Segoe UI", 9, "bold"),
                             bg="#4ecca3", fg="black", relief="flat",
                             padx=10, cursor="hand2", command=self._show_info)
        info_btn.pack(side="right")

        tk.Label(self.root,
                 text="MKV seç → Kanalları belirle → FCPXML oluştur → DaVinci'ye aktar",
                 font=("Segoe UI", 9), bg="#1a1a2e", fg="#888").pack(pady=(0, 12))

        # MKV seçimi
        mkv_frame = tk.Frame(self.root, bg="#16213e", pady=10, padx=14)
        mkv_frame.pack(fill="x", padx=20)
        tk.Label(mkv_frame, text="📁 Dosya:",
                 font=("Segoe UI", 9), bg="#16213e", fg="#aaa",
                 width=18, anchor="w").pack(side="left")
        tk.Label(mkv_frame, textvariable=self.mkv_path,
                 font=("Segoe UI", 9), bg="#16213e", fg="#4ecca3",
                 anchor="w").pack(side="left", fill="x", expand=True)
        tk.Button(mkv_frame, text="Seç & Tara",
                  font=("Segoe UI", 9, "bold"),
                  bg="#e94560", fg="white", relief="flat",
                  padx=10, cursor="hand2",
                  command=self._pick_mkv).pack(side="right")

        # Kanallar (Dynamic)
        channels_container = tk.Frame(self.root, bg="#16213e", pady=10, padx=14)
        channels_container.pack(fill="x", padx=20, pady=(4, 0))

        ch_header = tk.Frame(channels_container, bg="#16213e")
        ch_header.pack(fill="x")

        tk.Label(ch_header, text="🎙 Ses Kanalları:",
                 font=("Segoe UI", 10, "bold"), bg="#16213e", fg="#fff").pack(side="left")

        tk.Button(ch_header, text="+ Kanal Ekle",
                  font=("Segoe UI", 9, "bold"),
                  bg="#4ecca3", fg="black", relief="flat",
                  padx=10, cursor="hand2",
                  command=self._add_track_row).pack(side="right")

        preview_bar = tk.Frame(channels_container, bg="#16213e")
        preview_bar.pack(fill="x", pady=(6, 0))
        tk.Label(preview_bar, text="🎧 Önizleme Konumu (10 sn):",
                 font=("Segoe UI", 8), bg="#16213e", fg="#aaa").pack(side="left", padx=(0, 8))
        tk.Radiobutton(preview_bar, text="Başlangıç", variable=self.preview_mode_var, value="start",
                       bg="#16213e", fg="#ccc", selectcolor="#0f3460", font=("Segoe UI", 8),
                       activebackground="#16213e", activeforeground="#fff").pack(side="left", padx=(0, 6))
        tk.Radiobutton(preview_bar, text="Orta", variable=self.preview_mode_var, value="middle",
                       bg="#16213e", fg="#4ecca3", selectcolor="#0f3460", font=("Segoe UI", 8),
                       activebackground="#16213e", activeforeground="#4ecca3").pack(side="left", padx=(0, 6))
        tk.Radiobutton(preview_bar, text="Saniye:", variable=self.preview_mode_var, value="custom",
                       bg="#16213e", fg="#ccc", selectcolor="#0f3460", font=("Segoe UI", 8),
                       activebackground="#16213e", activeforeground="#fff").pack(side="left")
        tk.Entry(preview_bar, textvariable=self.preview_sec_var, width=6,
                 font=("Segoe UI", 8), bg="#0f3460", fg="white",
                 insertbackground="white", relief="flat").pack(side="left", padx=(4, 0))

        self.tracks_frame = tk.Frame(channels_container, bg="#16213e")
        self.tracks_frame.pack(fill="x", pady=(10, 0))

        self._add_track_row()

        # Parametreler
        param_frame = tk.Frame(self.root, bg="#16213e", pady=10, padx=18)
        param_frame.pack(fill="x", padx=20, pady=(8, 0))

        preset_row = tk.Frame(param_frame, bg="#16213e")
        preset_row.pack(fill="x", pady=(0, 8))
        tk.Label(preset_row, text="Profil:", font=("Segoe UI", 9, "bold"),
                 bg="#16213e", fg="#4ecca3", width=18, anchor="w").pack(side="left")
        self.preset_combo = ttk.Combobox(
            preset_row, textvariable=self.preset_var,
            state="readonly", width=24, font=("Segoe UI", 9))
        self.preset_combo.pack(side="left", padx=(0, 8))
        self.preset_combo.bind("<<ComboboxSelected>>",
                               lambda _e: self._apply_preset(self.preset_var.get()))
        self._refresh_preset_combo()

        tk.Button(
            preset_row, text="Uygula",
            font=("Segoe UI", 8, "bold"),
            bg="#0f3460", fg="white", relief="flat",
            padx=10, pady=3, cursor="hand2",
            activebackground="#4ecca3", activeforeground="black",
            command=lambda: self._apply_preset(self.preset_var.get())
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            preset_row, text="+ Kaydet / Güncelle",
            font=("Segoe UI", 8, "bold"),
            bg="#4ecca3", fg="black", relief="flat",
            padx=10, pady=3, cursor="hand2",
            command=self._save_current_preset
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            preset_row, text="Sil",
            font=("Segoe UI", 8, "bold"),
            bg="#e94560", fg="white", relief="flat",
            padx=10, pady=3, cursor="hand2",
            command=self._delete_current_preset
        ).pack(side="left")

        self._param(param_frame, "Video FPS:",     self.fps_var,    "60")
        self._param(param_frame, "Margin (sn):",   self.margin_var, "0.5")
        self._param(param_frame, "VAD Threshold:", self.thresh_var, "0.4")

        # Gri İşaretleme Ayarları
        grey_frame = tk.Frame(self.root, bg="#16213e", pady=10, padx=18)
        grey_frame.pack(fill="x", padx=20, pady=(4, 0))

        grey_header = tk.Frame(grey_frame, bg="#16213e")
        grey_header.pack(fill="x")

        tk.Label(grey_header, text="🔘 Durgunluk Tespiti (Mavi Marker İşaretleme):",
                 font=("Segoe UI", 10, "bold"), bg="#16213e", fg="#fff").pack(side="left")

        tk.Checkbutton(grey_header, text="Aktif",
                       variable=self.grey_var,
                       font=("Segoe UI", 9, "bold"),
                       bg="#16213e", fg="#4ecca3",
                       selectcolor="#0f3460",
                       activebackground="#16213e",
                       command=self._toggle_grey_ui).pack(side="right")

        # Açıklama satırı
        self.grey_desc = tk.Label(grey_frame,
                 text="Düşük enerjili kliplere DaVinci'de 🔘 MAVİ MARKER atılır.\nElemeyi kendiniz yaparsınız; hiçbir şey silinmez.",
                 font=("Segoe UI", 8), bg="#16213e", fg="#666",
                 justify="left")
        self.grey_desc.pack(anchor="w", pady=(4, 6))

        # Aksiyon Seçimi (Marker / Sil)
        self.action_var = tk.StringVar(value="marker")
        action_row = tk.Frame(grey_frame, bg="#16213e")
        action_row.pack(fill="x", pady=(0,5))
        
        self.rb_marker = tk.Radiobutton(action_row, text="İşaretle (Mavi Marker At)", variable=self.action_var, value="marker",
                       bg="#16213e", fg="#fff", selectcolor="#0f3460", font=("Segoe UI", 9, "bold"),
                       activebackground="#16213e", activeforeground="#fff", command=self._update_action_desc)
        self.rb_marker.pack(side="left", padx=(0,15))

        self.rb_delete = tk.Radiobutton(action_row, text="Tamamen SİL (Klipleri Yok Et)", variable=self.action_var, value="delete",
                       bg="#16213e", fg="#e94560", selectcolor="#0f3460", font=("Segoe UI", 9, "bold"),
                       activebackground="#16213e", activeforeground="#fff", command=self._update_action_desc)
        self.rb_delete.pack(side="left")

        # Eşik Modu (Sabit RMS / Adaptif Yüzdelik)
        self.energy_mode_var = tk.StringVar(value="fixed")
        mode_row = tk.Frame(grey_frame, bg="#16213e")
        mode_row.pack(fill="x", pady=(0, 4))

        tk.Label(mode_row, text="Eşik Modu:",
                 font=("Segoe UI", 9), bg="#16213e", fg="#aaa",
                 width=18, anchor="w").pack(side="left")

        self.rb_mode_fixed = tk.Radiobutton(
            mode_row, text="Sabit RMS", variable=self.energy_mode_var, value="fixed",
            bg="#16213e", fg="#fff", selectcolor="#0f3460", font=("Segoe UI", 9),
            activebackground="#16213e", activeforeground="#fff",
            command=self._update_energy_mode_ui)
        self.rb_mode_fixed.pack(side="left", padx=(0, 15))

        self.rb_mode_pct = tk.Radiobutton(
            mode_row, text="Adaptif Yüzdelik (en sessiz %X)", variable=self.energy_mode_var, value="percentile",
            bg="#16213e", fg="#4ecca3", selectcolor="#0f3460", font=("Segoe UI", 9),
            activebackground="#16213e", activeforeground="#4ecca3",
            command=self._update_energy_mode_ui)
        self.rb_mode_pct.pack(side="left")

        # Hassasiyet slider
        slider_row = tk.Frame(grey_frame, bg="#16213e")
        slider_row.pack(fill="x")

        tk.Label(slider_row, text="Hassasiyet Eşiği:",
                 font=("Segoe UI", 9), bg="#16213e", fg="#aaa",
                 width=18, anchor="w").pack(side="left")

        self.energy_slider = tk.Scale(
            slider_row,
            from_=1, to=100,
            orient="horizontal",
            length=260,
            bg="#16213e", fg="#4ecca3",
            troughcolor="#0f3460",
            highlightthickness=0,
            font=("Segoe UI", 8),
            command=self._update_slider_label
        )
        self.energy_slider.set(20)   # Varsayılan: 20 (RMS 0.020 veya %20)
        self.energy_slider.pack(side="left", padx=(0, 10))

        self.slider_label = tk.Label(slider_row,
                                     text="20 / 100 (RMS 0.020)",
                                     font=("Segoe UI", 9),
                                     bg="#16213e", fg="#e94560",
                                     width=20, anchor="w")
        self.slider_label.pack(side="left")

        self.slider_hint = tk.Label(slider_row,
                 text="← Daha sessiz | Daha geniş →",
                 font=("Segoe UI", 7), bg="#16213e", fg="#444")
        self.slider_hint.pack(side="left", padx=6)

        # Başlat
        self.btn = tk.Button(self.root,
                             text="▶  Analiz Et & FCPXML Üret",
                             font=("Segoe UI", 11, "bold"),
                             bg="#0f3460", fg="white", relief="flat",
                             padx=20, pady=8, cursor="hand2",
                             command=self._start)
        self.btn.pack(pady=14)

        self.progress = ttk.Progressbar(self.root, mode="indeterminate", length=780)
        self.progress.pack(padx=20)

        self.status = tk.Label(self.root,
                               text="MKV dosyasını seç.",
                               font=("Segoe UI", 9, "italic"),
                               bg="#1a1a2e", fg="#555")
        self.status.pack(pady=(6, 0))

        log_frame = tk.Frame(self.root, bg="#1a1a2e")
        log_frame.pack(fill="both", expand=True, padx=20, pady=(10, 12))
        tk.Label(log_frame, text="Log:", font=("Segoe UI", 9, "bold"),
                 bg="#1a1a2e", fg="#e94560").pack(anchor="w")
        self.log = scrolledtext.ScrolledText(log_frame,
                                             font=("Consolas", 9),
                                             bg="#16213e", fg="#ccc",
                                             relief="flat", height=8)
        self.log.pack(fill="both", expand=True)

    def _get_all_presets(self):
        all_p = dict(PRESETS)
        all_p.update(self.user_presets)
        return all_p

    def _refresh_preset_combo(self, select_name=None):
        names = list(self._get_all_presets().keys())
        self.preset_combo["values"] = names
        if select_name and select_name in names:
            self.preset_var.set(select_name)
        elif self.preset_var.get() not in names and names:
            self.preset_var.set(names[0])

    def _apply_preset(self, preset_name):
        preset = self._get_all_presets().get(preset_name)
        if not preset:
            return
        self.preset_var.set(preset_name)
        self.fps_var.set(str(preset["fps"]))
        self.margin_var.set(str(preset["margin"]))
        self.thresh_var.set(str(preset["thresh"]))
        self.grey_var.set(bool(preset["grey"]))
        self.action_var.set(preset["action"])
        self.energy_mode_var.set(preset["energy_mode"])
        self.energy_slider.set(int(preset["energy_slider"]))
        self._toggle_grey_ui()
        self._update_action_desc()
        self._update_energy_mode_ui()
        self._log(
            f"🎛 Profil uygulandı: {preset_name} "
            f"(FPS={preset['fps']}, Margin={preset['margin']}, "
            f"VAD={preset['thresh']}, Mod={preset['energy_mode']}, "
            f"Eşik={preset['energy_slider']})"
        )
        self._set_status(f"Profil yüklendi: {preset_name}", "#4ecca3")

    def _save_current_preset(self):
        # Mevcut değerlerin geçerli olup olmadığını kontrol et
        try:
            fps = int(self.fps_var.get().strip())
            margin = float(self.margin_var.get().strip().replace(",", "."))
            thresh = float(self.thresh_var.get().strip().replace(",", "."))
        except ValueError:
            messagebox.showerror("Hata", "Profili kaydetmeden önce FPS, Margin ve VAD Threshold sayısal olmalıdır!")
            return

        current = self.preset_var.get()
        initial = current if current in self.user_presets else ""
        name = simpledialog.askstring(
            "Profil Kaydet",
            "Profil adını girin:\n(Aynı isimde özel profil varsa güncellenir)",
            initialvalue=initial,
            parent=self.root
        )
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if name in PRESETS:
            messagebox.showwarning(
                "Uyarı",
                f"'{name}' varsayılan bir profildir ve üzerine yazılamaz.\nLütfen farklı bir isim girin."
            )
            return

        preset_data = {
            "fps": str(fps),
            "margin": str(margin),
            "thresh": str(thresh),
            "energy_mode": self.energy_mode_var.get(),
            "energy_slider": int(self.energy_slider.get()),
            "grey": bool(self.grey_var.get()),
            "action": self.action_var.get(),
        }
        self.user_presets[name] = preset_data
        try:
            save_user_presets(self.user_presets)
        except Exception as e:
            messagebox.showerror("Hata", f"Profil kaydedilemedi:\n{e}")
            return

        self._refresh_preset_combo(select_name=name)
        self._log(f"💾 Özel profil kaydedildi: {name}")
        self._set_status(f"Profil kaydedildi: {name}", "#4ecca3")

    def _delete_current_preset(self):
        name = self.preset_var.get()
        if name in PRESETS:
            messagebox.showwarning("Uyarı", "Varsayılan profiller silinemez.")
            return
        if name not in self.user_presets:
            return
        if not messagebox.askyesno("Profil Sil", f"'{name}' profilini silmek istediğinize emin misiniz?"):
            return
        del self.user_presets[name]
        try:
            save_user_presets(self.user_presets)
        except Exception as e:
            messagebox.showerror("Hata", f"Profil silinemedi:\n{e}")
            return
        self._refresh_preset_combo()
        self._log(f"🗑️ Özel profil silindi: {name}")
        self._set_status(f"Profil silindi: {name}", "#f5a623")

    def _update_slider_label(self, val):
        try:
            v = int(float(val))
        except (ValueError, TypeError):
            v = self.energy_slider.get()
        if hasattr(self, "energy_mode_var") and self.energy_mode_var.get() == "percentile":
            self.slider_label.config(text=f"En sessiz %{v}")
        else:
            self.slider_label.config(text=f"{v} / 100 (RMS {v/1000.0:.3f})")

    def _update_energy_mode_ui(self):
        self._update_slider_label(self.energy_slider.get())
        if self.energy_mode_var.get() == "percentile":
            self.slider_hint.config(text="← Az klip | Çok klip →")
        else:
            self.slider_hint.config(text="← Daha sessiz | Daha geniş →")

    def _update_action_desc(self):
        if self.action_var.get() == "marker":
            self.grey_desc.config(
                text="Düşük enerjili kliplere DaVinci'de 🔘 MAVİ MARKER atılır.\nElemeyi kendiniz yaparsınız; hiçbir şey silinmez.",
                fg="#666")
        else:
            self.grey_desc.config(
                text="Düşük enerjili klipler FCPXML timeline'ına eklenmez.\nTimeline'da sadece diğer klipler kalır.",
                fg="#e94560")

    def _toggle_grey_ui(self):
        state = "normal" if self.grey_var.get() else "disabled"
        self.energy_slider.config(state=state)
        self.rb_marker.config(state=state)
        self.rb_delete.config(state=state)
        self.rb_mode_fixed.config(state=state)
        self.rb_mode_pct.config(state=state)

    def _show_info(self):
        info_text = (
            "📌 Parametre Bilgileri:\n\n"
            "1. Video FPS (Saniyedeki Kare Sayısı):\n"
            "Videolarınızın kare hızıdır (örn: 30, 60). FCPXML dosyasının videoyu doğru "
            "karede kesebilmesi için videonun orijinal FPS değeri ile eşleşmelidir.\n\n"
            "2. Margin (Pay/Boşluk):\n"
            "Bulunan konuşmanın başına ve sonuna eklenecek 'nefes/güvenlik' payıdır. "
            "Örneğin 0.5 girilirse, sesin başladığı yerin yarım saniye öncesinden kesmeye başlar, "
            "böylece konuşmalarınız robotik şekilde aniden kesilmez.\n\n"
            "3. VAD Threshold (Eşik Değeri):\n"
            "Yapay zekanın hassasiyet sınırıdır (0.0 ile 1.0 arası).\n"
            "- 0.4 varsayılan ideal değerdir.\n"
            "- Düşürürseniz (örn: 0.2): Nefes, klavye sesi gibi hafif sesleri de konuşma sanabilir.\n"
            "- Yükseltirseniz (örn: 0.7): Sadece çok gür sesleri alır, fısıltıları atlayabilir.\n\n"
            "4. Durgunluk Hassasiyeti (Mavi Marker İşaretleme):\n"
            "FCPXML dosyasında düşük enerjili klipleri marker ile işaretler.\n"
            "- Düşük değer (ör: 10): Sadece neredeyse tamamen sessiz kliplere marker atar.\n"
            "- Yüksek değer (ör: 60): Daha geniş bir kesime marker atar.\n"
            "  Rocket League için 15-25 arasını öneririz.\n"
            "  HİÇBİR KLİP SİLİNMEZ, sadece 'bak buna' diye mavi işaret konur."
        )
        messagebox.showinfo("Parametreler Hakkında", info_text)

    def _add_track_row(self):
        row_frame = tk.Frame(self.tracks_frame, bg="#1a1a2e", pady=4, padx=8)
        row_frame.pack(fill="x", pady=2)

        name_var  = tk.StringVar(value=f"Kanal {len(self.track_rows) + 1}")
        track_var = tk.StringVar(value="")

        tk.Label(row_frame, text="İsim:", font=("Segoe UI", 9), bg="#1a1a2e", fg="#aaa").pack(side="left")
        name_entry = tk.Entry(row_frame, textvariable=name_var, width=15,
                              font=("Segoe UI", 9), bg="#0f3460", fg="white",
                              insertbackground="white", relief="flat")
        name_entry.pack(side="left", padx=(5, 15))

        tk.Label(row_frame, text="Ses İzi:", font=("Segoe UI", 9), bg="#1a1a2e", fg="#aaa").pack(side="left")

        track_combo = ttk.Combobox(row_frame, textvariable=track_var,
                                   state="readonly", width=40,
                                   font=("Segoe UI", 9))
        track_combo.pack(side="left", padx=(5, 15))

        if self.tracks:
            track_combo["values"] = [t["label"] for t in self.tracks]
            if len(self.tracks) > 0:
                track_combo.current(0)

        def play_preview():
            t_label = track_var.get()
            if not t_label:
                messagebox.showwarning("Uyarı", "Önce bir ses izi seçmelisiniz!")
                return
            mkv = getattr(self, "_mkv_full", "").strip()
            if not mkv:
                messagebox.showwarning("Uyarı", "Önce MKV dosyasını seçmelisiniz!")
                return
            try:
                si = next(i for i, t in enumerate(self.tracks) if t["label"] == t_label)
            except StopIteration:
                messagebox.showerror("Hata", f"Geçersiz ses izi: {t_label}")
                return

            mode = self.preview_mode_var.get()
            duration = self._video_duration or 0.0
            if mode == "middle":
                start_sec = max(0.0, (duration / 2.0) - 5.0) if duration > 10.0 else 0.0
            elif mode == "custom":
                try:
                    start_sec = float(self.preview_sec_var.get().strip().replace(",", "."))
                except ValueError:
                    messagebox.showwarning("Uyarı", "Önizleme başlangıç saniyesi sayısal olmalı!")
                    return
                if start_sec < 0:
                    start_sec = 0.0
                if duration > 1.0 and start_sec > duration - 1.0:
                    start_sec = max(0.0, duration - 10.0)
            else:
                start_sec = 0.0

            self._log(f"🎧 Önizleme: {t_label} ({start_sec:.0f}. sn'den 10 sn)")

            def _ffplay_thread(offset_sec):
                tmp_wav = os.path.join(tempfile.gettempdir(), f"preview_{si}_{uuid.uuid4().hex[:8]}.wav")
                try:
                    subprocess.run([
                        "ffmpeg", "-y", "-v", "quiet",
                        "-ss", f"{offset_sec:.2f}",
                        "-i", mkv, "-map", f"0:a:{si}",
                        "-t", "10", "-ac", "1", "-f", "wav", tmp_wav
                    ], check=True)
                    subprocess.run([
                        "ffplay", "-v", "quiet", "-autoexit",
                        "-window_title", f"Önizleme @{offset_sec:.0f}s (Kapatmak için ESC)",
                        "-x", "300", "-y", "100", tmp_wav
                    ])
                except Exception:
                    pass
                finally:
                    try:
                        if os.path.exists(tmp_wav):
                            os.remove(tmp_wav)
                    except Exception:
                        pass
            threading.Thread(target=_ffplay_thread, args=(start_sec,), daemon=True).start()

        play_btn = tk.Button(row_frame, text="🎧 Dinle",
                             font=("Segoe UI", 8, "bold"),
                             bg="#4ecca3", fg="black", relief="flat",
                             padx=10, cursor="hand2", command=play_preview)
        play_btn.pack(side="left", padx=(5, 10))

        def delete_row():
            row_frame.destroy()
            self.track_rows = [r for r in self.track_rows if r["frame"] != row_frame]

        del_btn = tk.Button(row_frame, text="Sil",
                            font=("Segoe UI", 8),
                            bg="#e94560", fg="white", relief="flat",
                            padx=5, cursor="hand2", command=delete_row)
        del_btn.pack(side="right")

        self.track_rows.append({
            "frame":     row_frame,
            "name_var":  name_var,
            "track_var": track_var,
            "combo":     track_combo
        })

    def _param(self, parent, label, var, hint=""):
        row = tk.Frame(parent, bg="#16213e")
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label, font=("Segoe UI", 9),
                 bg="#16213e", fg="#aaa", width=18, anchor="w").pack(side="left")
        tk.Entry(row, textvariable=var, width=8,
                 font=("Segoe UI", 9), bg="#0f3460", fg="white",
                 insertbackground="white", relief="flat").pack(side="left", padx=(0, 10))
        tk.Label(row, text=hint, font=("Segoe UI", 8),
                 bg="#16213e", fg="#555").pack(side="left")

    def _pick_mkv(self):
        path = filedialog.askopenfilename(
            filetypes=[("Video Dosyaları", "*.mkv *.mp4 *.mov *.avi"),
                       ("Tüm Dosyalar", "*.*")])
        if not path:
            return
        self.mkv_path.set(os.path.basename(path))
        self._mkv_full = path
        self._log(f"Dosya: {os.path.basename(path)}")
        self._log("Track'ler taranıyor...")
        try:
            self.tracks = get_audio_tracks(path)
            self._video_duration = get_video_duration(path)
            labels = [t["label"] for t in self.tracks]

            for i, row in enumerate(self.track_rows):
                row["combo"]["values"] = labels
                if len(labels) > i:
                    row["track_var"].set(labels[i])
                elif len(labels) > 0:
                    row["track_var"].set(labels[0])

            self._log(f"{len(labels)} ses track'i bulundu:")
            for t in self.tracks:
                self._log(f"  {t['label']}")
            self._set_status(f"{len(labels)} track bulundu. Kanallarınızı seçin.", "#4ecca3")
        except Exception as e:
            self._log(f"❌ Track tarama hatası: {e}")
            messagebox.showerror("Hata", f"Track taranamadı:\n{e}")

    def _log(self, msg):
        self.log.insert("end", msg + "\n")
        self.log.see("end")

    def _set_status(self, msg, color="#f5a623"):
        self.status.config(text=msg, fg=color)

    def _start(self):
        mkv = getattr(self, "_mkv_full", "").strip()
        if not mkv:
            messagebox.showwarning("Uyarı", "Önce MKV dosyasını seçmelisin!")
            return

        if len(self.track_rows) == 0:
            messagebox.showwarning("Uyarı", "En az 1 ses kanalı eklemelisin!")
            return

        selected_channels = []
        for r in self.track_rows:
            t_label = r["track_var"].get()
            t_name  = r["name_var"].get()
            if not t_label:
                messagebox.showwarning("Uyarı", f"Lütfen '{t_name}' için bir ses izi seçin!")
                return
            try:
                si = next(i for i, t in enumerate(self.tracks) if t["label"] == t_label)
                selected_channels.append({"name": t_name, "stream_index": si})
            except StopIteration:
                messagebox.showerror("Hata", f"Geçersiz ses izi: {t_label}")
                return

        try:
            fps    = int(self.fps_var.get())
            margin = float(self.margin_var.get())
            thresh = float(self.thresh_var.get())
        except ValueError:
            messagebox.showerror("Hata", "FPS, Margin ve Threshold sayısal olmalı!")
            return

        do_grey = self.grey_var.get()
        delete_low = (self.action_var.get() == "delete")
        energy_mode = self.energy_mode_var.get()
        slider_val  = self.energy_slider.get()

        output = filedialog.asksaveasfilename(
            title="FCPXML dosyasını kaydet",
            defaultextension=".fcpxml",
            filetypes=[("Final Cut Pro XML Dosyaları", "*.fcpxml")])
        if not output:
            return

        self.btn.config(state="disabled")
        self.log.delete("1.0", "end")
        self.progress.start(10)

        thread = threading.Thread(
            target=self._run,
            args=(mkv, selected_channels, output, fps, margin, thresh,
                  do_grey, slider_val, energy_mode, delete_low),
            daemon=True)
        thread.start()

    def _run(self, mkv, selected_channels, output, fps, margin, thresh,
             do_grey, slider_val, energy_mode, delete_low):
        tmp_dir = tempfile.mkdtemp()

        def upd(msg, color="#f5a623"):
            self.root.after(0, lambda: self._set_status(msg, color))
            self.root.after(0, lambda: self._log(msg))

        try:
            import torch

            upd("Silero VAD modeli yükleniyor...")

            # Yerel önbellek kontrolü
            cache_dir = os.path.join(os.path.expanduser('~'), '.cache', 'torch',
                                     'hub', 'snakers4_silero-vad_master')
            loaded_locally = False
            if os.path.exists(cache_dir):
                try:
                    model, utils = torch.hub.load(
                        repo_or_dir=cache_dir,
                        model='silero_vad',
                        source='local',
                        trust_repo=True
                    )
                    loaded_locally = True
                    upd("Model yerel önbellekten (cache) başarıyla yüklendi.")
                except Exception as local_err:
                    upd(f"Yerel önbellek yüklenemedi: {local_err}. İnternetten yükleniyor...")

            if not loaded_locally:
                try:
                    model, utils = torch.hub.load(
                        repo_or_dir='snakers4/silero-vad',
                        model='silero_vad',
                        force_reload=False,
                        trust_repo=True
                    )
                except TypeError:
                    model, utils = torch.hub.load(
                        repo_or_dir='snakers4/silero-vad',
                        model='silero_vad',
                        force_reload=False
                    )

            (get_speech_timestamps, _, read_audio, _, _) = utils

            all_ts         = []
            # VAD analizi için kullanılan WAV dosyalarını sakla (enerji hesabı için)
            channel_wavs   = []

            for i, ch in enumerate(selected_channels):
                ch_name  = ch["name"]
                si       = ch["stream_index"]
                wav_path = os.path.join(tmp_dir, f"ch_{i}_stream_{si}.wav")
                channel_wavs.append(wav_path)

                upd(f"'{ch_name}' track ayıklanıyor (ffmpeg)...")
                extract_track(mkv, si, wav_path)

                upd(f"'{ch_name}' track analiz ediliyor...")
                audio = read_audio(wav_path)
                ts    = get_speech_timestamps(
                    audio, model, sampling_rate=16000,
                    threshold=thresh,
                    min_speech_duration_ms=150,
                    min_silence_duration_ms=300)

                upd(f"  → '{ch_name}' kanalında {len(ts)} konuşma segmenti bulundu")
                all_ts.extend(ts)

            upd("Segmentler birleştiriliyor (OR mantığı)...")
            merged = merge_intervals(all_ts, sample_rate=16000, margin_sec=margin)

            if len(merged) == 0:
                upd("Uyarı: Konuşma bulunamadı!", "#e94560")

            else:
                total_dk = sum(e - s for s, e in merged) / 60
                upd(f"  → {len(merged)} segment, toplam {total_dk:.1f} dakika korunuyor")

            # ── Enerji Analizi ──────────────────────────────────────────────
            energies = []
            grey_count = 0
            energy_thresh = compute_energy_threshold([], slider_val, "fixed")

            if do_grey and channel_wavs and len(merged) > 0:
                upd("🔎 Klip enerjileri analiz ediliyor (marker işaretleme)...")

                for (start, end) in merged:
                    # Birden fazla kanal varsa en yüksek enerjiyi al
                    # (herhangi bir kanalda heyecan varsa klibi koru)
                    max_energy = 0.0
                    for wav_path in channel_wavs:
                        if os.path.exists(wav_path):
                            e = calculate_clip_energy(wav_path, start, end)
                            if e > max_energy:
                                max_energy = e
                    energies.append(max_energy)

                energy_thresh = compute_energy_threshold(energies, slider_val, energy_mode)
                grey_count = sum(1 for e in energies if e < energy_thresh)

                if energy_mode == "percentile":
                    upd(f"  → Adaptif eşik (en sessiz %{slider_val}): RMS {energy_thresh:.4f}")
                else:
                    upd(f"  → Sabit eşik: RMS {energy_thresh:.4f}")
                upd(f"  → {grey_count} klip 'düşük enerji' olarak işaretlendi (Mavi Marker)")
                upd(f"  → {len(merged) - grey_count} klip normal (işaretsiz) kalacak")
            else:
                # İşaretleme kapalıysa tüm enerjileri yüksek ver
                energies = [1.0] * len(merged)

            # ── Çıktı Dosyaları ──────────────────────────────────────────────
            upd("Timeline dosyaları oluşturuluyor (FCPXML + EDL)...")
            write_fcpxml(merged, energies, mkv, output, fps=fps,
                         energy_threshold=energy_thresh, do_grey=do_grey,
                         delete_low_energy=delete_low)

            # Yanında her zaman klasik EDL dosyasını da oluştur
            edl_output = output[:-7] + ".edl" if output.lower().endswith(".fcpxml") else output + ".edl"
            write_edl(merged, energies, mkv, edl_output, fps=fps,
                      energy_threshold=energy_thresh, do_grey=do_grey,
                      delete_low_energy=delete_low)

            self.root.after(0, lambda: self._done(output, grey_count, len(merged), do_grey and delete_low))

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            err_msg = str(e)
            print(f"Hata detayı:\n{tb}")
            self.root.after(0, lambda m=err_msg, t=tb: self._error(m, t))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _done(self, output, grey_count, total_count, is_delete=False):
        self.progress.stop()
        self.btn.config(state="normal")
        shown_count = total_count - grey_count if is_delete else total_count

        if is_delete:
            msg = (f"✅ FCPXML hazır! {grey_count} klip otomatik SİLİNDİ.\n"
                   f"Timeline'da sadece {shown_count} adet yüksek enerjili klip var.")
            self._set_status(msg, "#4ecca3")
            self._log("\n✅ Tamamlandı!")
            self._log(f"   İlk Toplam klip: {total_count}")
            self._log(f"   🗑️ Çöpe atılan: {grey_count}")
            self._log(f"   ✅ Kalan Sağlam Klip: {shown_count}")
            self._log("\n👉 DaVinci Resolve'da: File > Import > Timeline > Import AAF, EDL, XML ile .fcpxml dosyasını açın.")
        else:
            msg = (f"✅ FCPXML ve MARKERS dosyaları hazır! {grey_count} marker.\n"
                   f"1. Klipler İçin: File > Import > Timeline > Import AAF, EDL, XML ile .fcpxml dosyasını seçin.\n"
                   f"2. Marker'lar İçin: Timeline'a sağ tıkla > Timelines > Import > Timeline Markers from EDL > Sonu _MARKERS.edl olanı seç!")
            self._set_status(msg, "#4ecca3")
            self._log("\n✅ Tamamlandı!")
            self._log(f"   Toplam klip: {total_count}")
            self._log(f"   🔘 Markerlı (kontrol edilecek): {grey_count}")
            self._log(f"   ✅ Normal (güvenli): {total_count - grey_count}")
            self._log("\n👉 DaVinci'ye Alırken Seçeceğiniz Yol:")
            self._log("   • 1. Seçenek (FCPXML): File > Import > Timeline > Import AAF, EDL, XML diyerek .fcpxml seçin.")
            self._log("   • 2. Seçenek (Klasik EDL): File > Import > Timeline > EDL diyerek yanında oluşan .edl seçin.")
            self._log("   • Marker'lar İçin: Timeline'a SAĞ TIKLAYIP Timelines > Import > Timeline Markers from EDL deyin ve")
            self._log("     yanında otomatik oluşan _MARKERS.edl dosyasını seçin!")

    def _error(self, msg, tb=""):
        self.progress.stop()
        self.btn.config(state="normal")
        self._set_status(f"❌ Hata: {msg}", "#e94560")
        self._log(f"\n❌ Hata: {msg}")
        if tb:
            self._log(tb)
        messagebox.showerror("Hata", f"{msg}\n\nDetaylar log penceresindedir.")


if __name__ == "__main__":
    missing = check_dependencies()
    if missing:
        msg_title = "Eksik Bileşen Hatası / Missing Dependencies"
        msg_text  = "Uygulamanın çalışabilmesi için bazı eksik bileşenler bulundu:\n\n"
        for item in missing:
            msg_text += f"❌ {item}\n"

        msg_text += "\n💡 Çözüm Adımları:\n"
        if "torch" in missing or "torchaudio" in missing:
            msg_text += "1. Terminali / Komut İstemi'ni (CMD) açın.\n"
            msg_text += "2. Şu komutu yazarak gerekli kütüphaneleri kurun:\n"
            msg_text += "   pip install -r requirements.txt\n"
            msg_text += "   (veya: pip install torch torchaudio)\n\n"

        if any("ffmpeg" in item for item in missing):
            msg_text += "3. FFmpeg programının bilgisayarınızda yüklü ve PATH ortam değişkenine ekli olduğundan emin olun.\n"

        print("\n" + "="*50)
        print(msg_text)
        print("="*50)

        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(msg_title, msg_text)
            root.destroy()
        except Exception:
            pass

        input("\nKapatmak için Enter tuşuna basın... (Press Enter to close...)")
        sys.exit(1)

    root = tk.Tk()
    VadApp(root)
    root.mainloop()
