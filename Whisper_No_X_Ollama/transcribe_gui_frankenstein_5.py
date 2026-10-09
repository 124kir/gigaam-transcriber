import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
import os, threading, subprocess
from datetime import datetime

# ----- НАСТРОЙКИ -----
DEFAULT_WHISPER = "medium"   # модель Whisper по умолчанию
MAKE_SRT = True              # делать .srt вместе с .txt

# ----- УТИЛИТЫ -----
def create_no_window_flags():
    if os.name == "nt":
        return subprocess.CREATE_NO_WINDOW
    return 0

def sanitize_name(name):
    for ch in '\\/:*?"<>|':
        name = name.replace(ch, "_")
    return name.strip()

def unique_dir(base_dir):
    if not os.path.exists(base_dir):
        return base_dir
    i = 1
    while True:
        cand = f"{base_dir} ({i})"
        if not os.path.exists(cand):
            return cand
        i += 1

def srt_ts(t):
    h = int(t//3600); m = int((t%3600)//60); s = int(t - h*3600 - m*60); ms = int(round((t - int(t))*1000))
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def append_log(msg):
    txt_log.config(state="normal")
    txt_log.insert(tk.END, msg + "\n")
    txt_log.see(tk.END)
    txt_log.config(state="disabled")

def set_status(item_id, status):
    tree.set(item_id, "status", status)
    root.update_idletasks()

# ----- WHISPER -----
def transcribe_with_whisper_py(audio_path, whisper_model, out_dir):
    import torch, whisper
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = whisper.load_model(whisper_model, device=device)
    result = model.transcribe(audio_path, language="ru", task="transcribe", fp16=(device=="cuda"), verbose=False)

    base = os.path.splitext(os.path.basename(audio_path))[0]
    base = sanitize_name(base)
    txt_path = os.path.join(out_dir, f"{base}.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(result.get("text", "").strip())

    srt_path = None
    if MAKE_SRT:
        srt_path = os.path.join(out_dir, f"{base}.srt")
        with open(srt_path, "w", encoding="utf-8") as f:
            for i, seg in enumerate(result.get("segments", []), 1):
                f.write(f"{i}\n{srt_ts(seg['start'])} --> {srt_ts(seg['end'])}\n{seg['text'].strip()}\n\n")

    return txt_path, srt_path

# ----- OLLAMA -----
def detect_ollama_models():
    try:
        import requests
        r = requests.get("http://127.0.0.1:11434/api/tags", timeout=2)
        if r.ok:
            data = r.json()
            return sorted({m.get("name") for m in data.get("models", []) if m.get("name")})
    except Exception:
        pass

    try:
        p = subprocess.run(
            ["ollama", "list"],
            capture_output=True, text=True, encoding="utf-8",
            creationflags=create_no_window_flags()
        )
        if p.returncode == 0 and p.stdout:
            lines = p.stdout.strip().splitlines()[1:]
            return sorted({ln.split()[0] for ln in lines if ln.strip()})
    except Exception:
        pass
    return []

def summarize_with_ollama(txt_path, model_name):
    with open(txt_path, "r", encoding="utf-8") as f:
        text = f.read()

    prompt = (
        "Ты — редактор русскоязычных транскриптов.\n"
        "1) Исправь повторы/ошибки распознавания, пунктуацию, сделай абзацы.\n"
        "2) Затем сделай краткое саммари: ключевые тезисы, даты/сроки и договорённости.\n"
        "ВАЖНО: весь ответ пиши ТОЛЬКО на русском языке.\n\n"
        f"{text}"
    )

    cmd = ["ollama", "run", model_name, prompt]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                         creationflags=create_no_window_flags())
    out = res.stdout or "⚠️ Ollama не вернула текст"
    base = os.path.splitext(os.path.basename(txt_path))[0]
    out_path = os.path.join(os.path.dirname(txt_path), f"{base}_summary.txt")
    i = 1
    p = out_path
    while os.path.exists(p):
        p = os.path.join(os.path.dirname(out_path), f"{base}_summary({i}).txt")
        i += 1
    with open(p, "w", encoding="utf-8") as f:
        f.write(out)
    return p

# ----- ЛОГИКА -----
def process_one(item_id, audio_path, whisper_model, output_root, ollama_model):
    try:
        base = sanitize_name(os.path.splitext(os.path.basename(audio_path))[0])
        out_dir = unique_dir(os.path.join(output_root, base))
        os.makedirs(out_dir, exist_ok=True)

        set_status(item_id, "Транскрибирую…")
        append_log(f"▶ [{base}] Whisper ({whisper_model})")
        txt_path, srt_path = transcribe_with_whisper_py(audio_path, whisper_model, out_dir)
        append_log(f"✔ [{base}] TXT: {txt_path}")
        if srt_path:
            append_log(f"✔ [{base}] SRT: {srt_path}")

        set_status(item_id, "Саммари…")
        append_log(f"▶ [{base}] Ollama ({ollama_model})")
        summary_path = summarize_with_ollama(txt_path, ollama_model)
        append_log(f"✔ [{base}] SUMMARY: {summary_path}")

        set_status(item_id, "Готово")
        tree.set(item_id, "folder", out_dir)
    except Exception as e:
        set_status(item_id, "Ошибка")
        append_log(f"❌ [{os.path.basename(audio_path)}] {e}")

def worker_queue(files, whisper_model, output_root, ollama_model):
    try:
        progress.configure(mode="indeterminate")
        progress.start(10)
        for item_id, path in files:
            process_one(item_id, path, whisper_model, output_root, ollama_model)
        messagebox.showinfo("Готово", "Все файлы обработаны.")
    finally:
        progress.stop()
        btn_start.config(state=tk.NORMAL)

# ----- CALLBACKS -----
def add_files():
    paths = filedialog.askopenfilenames(
        title="Выберите аудио",
        filetypes=[("Audio files", "*.mp3 *.wav *.m4a *.ogg *.flac"), ("All files", "*.*")]
    )
    for p in paths:
        if p and os.path.exists(p):
            iid = tree.insert("", "end", values=(p, "Ожидает", "—"))
            selected_files.append((iid, p))

def choose_output_dir():
    p = filedialog.askdirectory(title="Папка для результатов")
    if p:
        out_dir_var.set(p)

def start_processing():
    if not selected_files:
        messagebox.showerror("Ошибка", "Сначала добавьте файлы.")
        return
    out_root = out_dir_var.get().strip()
    if not out_root:
        messagebox.showerror("Ошибка", "Выберите папку для результатов.")
        return
    if not os.path.exists(out_root):
        os.makedirs(out_root, exist_ok=True)

    wm = combo_model.get()
    om = combo_ollama.get().strip()
    if not om:
        messagebox.showerror("Ошибка", "Не выбрана модель Ollama.")
        return

    btn_start.config(state=tk.DISABLED)
    file_batch = list(selected_files)
    threading.Thread(target=worker_queue, args=(file_batch, wm, out_root, om), daemon=True).start()

def open_selected_folder():
    sel = tree.selection()
    if not sel:
        messagebox.showinfo("Открыть папку", "Выбери строку в таблице.")
        return
    folder = tree.set(sel[0], "folder")
    if folder and os.path.exists(folder):
        os.startfile(folder)
    else:
        messagebox.showinfo("Открыть папку", "Папка ещё неизвестна.")

def refresh_ollama_models():
    models = detect_ollama_models()
    if not models:
        append_log("⚠️ Модели Ollama не найдены (проверь, запущен ли ollama)")
        combo_ollama["values"] = []
    else:
        combo_ollama["values"] = models
        combo_ollama.set(models[0])
        append_log(f"📦 Ollama модели: {', '.join(models)}")

# ----- UI -----
root = tk.Tk()
root.title("🎙 Whisper + Ollama — Batch Transcriber")
root.configure(bg="#1e1e1e")

main = tk.Frame(root, bg="#1e1e1e", padx=10, pady=10); main.pack(fill="both", expand=True)

top = tk.Frame(main, bg="#1e1e1e"); top.pack(fill="x")

btn_add = tk.Button(top, text="➕ Добавить файлы", command=add_files, bg="#2d2d2d", fg="white")
btn_add.pack(side="left", padx=(0,8))

tk.Label(top, text="Whisper:", bg="#1e1e1e", fg="white").pack(side="left")
combo_model = ttk.Combobox(top, values=["tiny","base","small","medium","large"], state="readonly", width=8)
combo_model.set(DEFAULT_WHISPER)
combo_model.pack(side="left", padx=(6,12))

tk.Label(top, text="Ollama:", bg="#1e1e1e", fg="white").pack(side="left")
combo_ollama = ttk.Combobox(top, values=[], state="readonly", width=18)
combo_ollama.pack(side="left", padx=(6,6))
btn_refresh_ollama = tk.Button(top, text="🔄", command=refresh_ollama_models, bg="#2d2d2d", fg="white")
btn_refresh_ollama.pack(side="left", padx=(0,12))

tk.Label(top, text="Папка вывода:", bg="#1e1e1e", fg="white").pack(side="left")
out_dir_var = tk.StringVar()
entry_out = tk.Entry(top, textvariable=out_dir_var, width=45, bg="#2d2d2d", fg="white", insertbackground="white")
entry_out.pack(side="left", padx=6)
tk.Button(top, text="📁", command=choose_output_dir, bg="#2d2d2d", fg="white", width=3).pack(side="left")

btn_start = tk.Button(top, text="🚀 Старт", command=start_processing, bg="#0078d7", fg="white")
btn_start.pack(side="right")

cols = ("path", "status", "folder")
tree = ttk.Treeview(main, columns=cols, show="headings", height=8)
tree.heading("path", text="Файл")
tree.heading("status", text="Статус")
tree.heading("folder", text="Папка результата")
tree.column("path", width=420)
tree.column("status", width=120, anchor="center")
tree.column("folder", width=240)
tree.pack(fill="x", pady=8)

progress = ttk.Progressbar(main, mode="indeterminate")
progress.pack(fill="x", pady=(0,8))

open_bar = tk.Frame(main, bg="#1e1e1e"); open_bar.pack(fill="x")
tk.Button(open_bar, text="📂 Открыть папку выбранного", command=open_selected_folder,
          bg="#2d2d2d", fg="white").pack(side="left")

txt_log = scrolledtext.ScrolledText(main, height=12, width=100, state="disabled", bg="#252526", fg="white")
txt_log.pack(fill="both", expand=True, pady=(8,0))

selected_files = []

try:
    out_dir_var.set(os.path.join(os.path.expanduser("~"), "Desktop", "Transcripts"))
except Exception:
    out_dir_var.set(os.getcwd())

refresh_ollama_models()
root.mainloop()
