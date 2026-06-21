"""
AutoCutter v2.0
--------------------------------
MKV dosyasından track'leri otomatik ayırır,
Silero VAD ile konuşma anlarını tespit eder,
DaVinci Resolve için EDL üretir.

Kurulum (bir kez):
    pip install torch torchaudio==2.8.0
    ffmpeg PATH'te olmalı
"""

import tkinter as tk
from tkinter import filedialog, scrolledtext, ttk, messagebox
import threading
import os
import sys
import subprocess
import json
import tempfile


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
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
    except Exception:
        missing.append("ffmpeg (PATH'e ekli değil)")
    return missing


def get_audio_tracks(mkv_path):
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        "-select_streams", "a",
        mkv_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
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


def write_edl(intervals, video_filename, output_path, fps=60):
    clip_name = os.path.basename(video_filename)
    record_tc = 0.0
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("TITLE: AutoCutter\n")
        f.write("FCM: NON-DROP FRAME\n\n")
        for i, (start, end) in enumerate(intervals, 1):
            duration = end - start
            if duration <= 0:
                continue
            src_in  = format_tc(start, fps)
            src_out = format_tc(end,   fps)
            rec_in  = format_tc(record_tc, fps)
            rec_out = format_tc(record_tc + duration, fps)
            f.write(f"{i:03d}  AX       V     C        "
                    f"{src_in} {src_out} {rec_in} {rec_out}\n")
            f.write(f"* FROM CLIP NAME: {clip_name}\n\n")
            record_tc += duration


class VadApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AutoCutter v2.0")
        self.root.geometry("800x700")
        self.root.configure(bg="#1a1a2e")
        self.root.resizable(False, False)

        self.mkv_path   = tk.StringVar(value="")
        self.fps_var    = tk.StringVar(value="60")
        self.margin_var = tk.StringVar(value="0.5")
        self.thresh_var = tk.StringVar(value="0.4")
        self.tracks     = []
        
        # Track rows: list of dicts {"frame": tk.Frame, "name_var": tk.StringVar, "track_var": tk.StringVar}
        self.track_rows = []

        self._build_ui()

    def _build_ui(self):
        # Header area
        header_frame = tk.Frame(self.root, bg="#1a1a2e")
        header_frame.pack(fill="x", pady=(18, 2), padx=20)
        
        tk.Label(header_frame, text="🎬 AutoCutter v2.0",
                 font=("Segoe UI", 16, "bold"),
                 bg="#1a1a2e", fg="#e94560").pack(side="left")
                 
        info_btn = tk.Button(header_frame, text="ℹ️ Bilgi",
                             font=("Segoe UI", 9, "bold"),
                             bg="#4ecca3", fg="black", relief="flat",
                             padx=10, cursor="hand2", command=self._show_info)
        info_btn.pack(side="right")

        tk.Label(self.root,
                 text="MKV seç → Kanalları belirle → EDL al → DaVinci'ye at",
                 font=("Segoe UI", 9), bg="#1a1a2e", fg="#888").pack(pady=(0, 12))

        # MKV seçimi
        mkv_frame = tk.Frame(self.root, bg="#16213e", pady=10, padx=14)
        mkv_frame.pack(fill="x", padx=20)
        tk.Label(mkv_frame, text="📁 MKV Dosyası:",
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
                  
        # Frame holding the dynamic tracks
        self.tracks_frame = tk.Frame(channels_container, bg="#16213e")
        self.tracks_frame.pack(fill="x", pady=(10, 0))
        
        # Add initial track row
        self._add_track_row()

        # Parametreler
        param_frame = tk.Frame(self.root, bg="#16213e", pady=10, padx=18)
        param_frame.pack(fill="x", padx=20, pady=(8, 0))
        self._param(param_frame, "Video FPS:",     self.fps_var,    "60")
        self._param(param_frame, "Margin (sn):",   self.margin_var, "0.5")
        self._param(param_frame, "VAD Threshold:", self.thresh_var, "0.4")

        # Başlat
        self.btn = tk.Button(self.root,
                             text="▶  Analiz Et & EDL Üret",
                             font=("Segoe UI", 11, "bold"),
                             bg="#0f3460", fg="white", relief="flat",
                             padx=20, pady=8, cursor="hand2",
                             command=self._start)
        self.btn.pack(pady=14)

        self.progress = ttk.Progressbar(self.root, mode="indeterminate", length=760)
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

    def _show_info(self):
        info_text = (
            "📌 Parametre Bilgileri:\n\n"
            "1. Video FPS (Saniyedeki Kare Sayısı):\n"
            "Videolarınızın kare hızıdır (örn: 30, 60). EDL dosyasının videoyu doğru karede "
            "kesebilmesi için videonun orijinal FPS değeri ile eşleşmelidir.\n\n"
            "2. Margin (Pay/Boşluk):\n"
            "Bulunan konuşmanın başına ve sonuna eklenecek 'nefes/güvenlik' payıdır. "
            "Örneğin 0.5 girilirse, sesin başladığı yerin yarım saniye öncesinden kesmeye başlar, "
            "böylece konuşmalarınız robotik şekilde aniden kesilmez.\n\n"
            "3. VAD Threshold (Eşik Değeri):\n"
            "Yapay zekanın hassasiyet sınırıdır (0.0 ile 1.0 arası).\n"
            "- 0.4 varsayılan ideal değerdir.\n"
            "- Düşürürseniz (örn: 0.2): Nefes, klavye sesi gibi hafif sesleri de konuşma sanabilir.\n"
            "- Yükseltirseniz (örn: 0.7): Sadece çok gür sesleri alır, fısıltıları atlayabilir."
        )
        messagebox.showinfo("Parametreler Hakkında", info_text)

    def _add_track_row(self):
        row_frame = tk.Frame(self.tracks_frame, bg="#1a1a2e", pady=4, padx=8)
        row_frame.pack(fill="x", pady=2)
        
        name_var = tk.StringVar(value=f"Kanal {len(self.track_rows) + 1}")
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
        
        # Populate combobox if tracks already loaded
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
            
            def _ffplay_thread():
                tmp_wav = os.path.join(tempfile.gettempdir(), f"preview_{si}.wav")
                try:
                    subprocess.run([
                        "ffmpeg", "-y", "-v", "quiet",
                        "-i", mkv, "-map", f"0:a:{si}",
                        "-t", "10", "-ac", "1", "-f", "wav", tmp_wav
                    ])
                    subprocess.run([
                        "ffplay", "-v", "quiet", "-autoexit",
                        "-window_title", "Önizleme (Kapatmak için ESC)",
                        "-x", "300", "-y", "100", tmp_wav
                    ])
                    os.remove(tmp_wav)
                except Exception:
                    pass
            threading.Thread(target=_ffplay_thread, daemon=True).start()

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
            "frame": row_frame,
            "name_var": name_var,
            "track_var": track_var,
            "combo": track_combo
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
            labels = [t["label"] for t in self.tracks]
            
            # Update all existing comboboxes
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
            t_name = r["name_var"].get()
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

        output = filedialog.asksaveasfilename(
            title="EDL dosyasını kaydet",
            defaultextension=".edl",
            filetypes=[("EDL Dosyaları", "*.edl")])
        if not output:
            return

        self.btn.config(state="disabled")
        self.log.delete("1.0", "end")
        self.progress.start(10)

        thread = threading.Thread(
            target=self._run,
            args=(mkv, selected_channels, output, fps, margin, thresh),
            daemon=True)
        thread.start()

    def _run(self, mkv, selected_channels, output, fps, margin, thresh):
        tmp_dir = tempfile.mkdtemp()
        
        def upd(msg, color="#f5a623"):
            self.root.after(0, lambda: self._set_status(msg, color))
            self.root.after(0, lambda: self._log(msg))

        try:
            import torch

            upd("Silero VAD modeli yükleniyor...")
            
            # Local cache directory check
            cache_dir = os.path.join(os.path.expanduser('~'), '.cache', 'torch', 'hub', 'snakers4_silero-vad_master')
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
                    # trust_repo is not supported in older torch versions
                    model, utils = torch.hub.load(
                        repo_or_dir='snakers4/silero-vad',
                        model='silero_vad',
                        force_reload=False
                    )

            (get_speech_timestamps, _, read_audio, _, _) = utils

            all_ts = []
            files_to_delete = []

            for ch in selected_channels:
                ch_name = ch["name"]
                si = ch["stream_index"]
                wav_path = os.path.join(tmp_dir, f"{ch_name}_temp.wav")
                files_to_delete.append(wav_path)
                
                upd(f"'{ch_name}' track ayıklanıyor (ffmpeg)...")
                extract_track(mkv, si, wav_path)
                
                upd(f"'{ch_name}' track analiz ediliyor...")
                audio = read_audio(wav_path)
                ts = get_speech_timestamps(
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

            upd("EDL yazılıyor...")
            write_edl(merged, mkv, output, fps=fps)

            for f in files_to_delete:
                try:
                    os.remove(f)
                except Exception:
                    pass

            self.root.after(0, self._done)

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self.root.after(0, lambda: self._error(str(e), tb))

    def _done(self):
        self.progress.stop()
        self.btn.config(state="normal")
        self._set_status("✅ EDL hazır! DaVinci: File > Import > Timeline > EDL", "#4ecca3")
        self._log("\n✅ Tamamlandı! DaVinci'de File > Import > Timeline > EDL ile aç.")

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
        msg_text = "Uygulamanın çalışabilmesi için bazı eksik bileşenler bulundu:\n\n"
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
            root.withdraw()  # Ana pencereyi gizle
            messagebox.showerror(msg_title, msg_text)
            root.destroy()
        except Exception:
            pass
            
        input("\nKapatmak için Enter tuşuna basın... (Press Enter to close...)")
        sys.exit(1)

    root = tk.Tk()
    VadApp(root)
    root.mainloop()
