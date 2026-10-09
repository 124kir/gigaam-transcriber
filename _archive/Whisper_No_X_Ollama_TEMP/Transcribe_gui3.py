import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
import subprocess, os, sys, threading

OLLAMA_MODEL = "mistral:7b"  # модель Ollama

def append_log(msg):
    txt_log.config(state="normal")
    txt_log.insert(tk.END, msg + "\n")
    txt_log.see(tk.END)
    txt_log.config(state="disabled")

def get_unique_filename(path):
    """Если файл существует — добавляет (1), (2), ... к имени."""
    base, ext = os.path.splitext(path)
    counter = 1
    new_path = path
    while os.path.exists(new_path):
        new_path = f"{base}({counter}){ext}"
        counter += 1
    return new_path

def run_whisper(file_path, whisper_model):
    out_dir = os.path.dirname(file_path)
    out_txt = get_unique_filename(os.path.splitext(file_path)[0] + ".txt")
    cmd = [
        sys.executable, "-m", "whisper",
        file_path,
        "--language", "ru",
        "--task", "transcribe",
        "--model", whisper_model,
        "--output_format", "txt",
        "--output_dir", out_dir
    ]
    append_log(f"▶ Запуск Whisper ({whisper_model})...")
    subprocess.run(cmd, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return out_txt

def run_ollama(txt_path):
    append_log(f"▶ Запуск Ollama ({OLLAMA_MODEL})...")
    text = open(txt_path, encoding="utf-8").read()
    prompt = (
        "Ты — редактор. "
        "Исправь повторы, обрывы и пунктуацию в тексте транскрибации. "
        "Раздели на абзацы. Затем сделай краткое саммари с ключевыми тезисами. "
        "ВАЖНО: весь ответ пиши только на русском языке.\n\n"
        f"{text}"
    )
    cmd = ["ollama", "run", OLLAMA_MODEL, prompt]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW
    )
    result = res.stdout if res.stdout else "⚠️ Ollama не вернула текст"
    out_summary = get_unique_filename(txt_path.replace(".txt", "_summary.txt"))
    with open(out_summary, "w", encoding="utf-8") as f:
        f.write(result)
    return out_summary

def worker(file_path, whisper_model):
    try:
        txt_file = run_whisper(file_path, whisper_model)
        append_log("✔ Транскрипция готова: " + txt_file)

        summary_file = run_ollama(txt_file)
        append_log("✔ Саммари готово: " + summary_file)

        btn_open_txt.config(state=tk.NORMAL, command=lambda: os.startfile(txt_file))
        btn_open_summary.config(state=tk.NORMAL, command=lambda: os.startfile(summary_file))

        messagebox.showinfo("Успех", f"Файлы готовы:\n{txt_file}\n{summary_file}")
    except Exception as e:
        append_log("❌ Ошибка: " + str(e))
        messagebox.showerror("Ошибка", str(e))
    finally:
        btn_run.config(state=tk.NORMAL)

def select_file():
    p = filedialog.askopenfilename(
        title="Выберите аудио",
        filetypes=[("Audio files", "*.mp3 *.wav *.m4a *.ogg *.flac"), ("All files", "*.*")]
    )
    if p:
        entry_file.delete(0, tk.END)
        entry_file.insert(0, p)

def transcribe():
    file_path = entry_file.get().strip()
    if not file_path or not os.path.exists(file_path):
        messagebox.showerror("Ошибка", "Сначала выбери файл")
        return
    whisper_model = combo_model.get()
    txt_log.config(state="normal"); txt_log.delete("1.0", tk.END); txt_log.config(state="disabled")
    btn_run.config(state=tk.DISABLED)
    btn_open_txt.config(state=tk.DISABLED)
    btn_open_summary.config(state=tk.DISABLED)
    threading.Thread(target=worker, args=(file_path, whisper_model), daemon=True).start()

# ==== UI ====
root = tk.Tk()
root.title("🎙 Whisper + Ollama Transcriber")
root.configure(bg="#1e1e1e")

frm = tk.Frame(root, padx=10, pady=10, bg="#1e1e1e"); frm.pack(fill="both", expand=True)

tk.Button(frm, text="📂 Выбрать файл", command=select_file, bg="#2d2d2d", fg="white").pack(pady=4)
entry_file = tk.Entry(frm, width=70, bg="#2d2d2d", fg="white", insertbackground="white")
entry_file.pack(pady=4)

tk.Label(frm, text="Модель Whisper:", bg="#1e1e1e", fg="white").pack()
combo_model = ttk.Combobox(frm, values=["small", "medium", "large"], state="readonly")
combo_model.set("medium")
combo_model.pack(pady=4)

btn_run = tk.Button(frm, text="🚀 Запустить", command=transcribe, bg="#0078d7", fg="white")
btn_run.pack(pady=8)

btn_open_txt = tk.Button(frm, text="📖 Открыть текст", state=tk.DISABLED, bg="#2d2d2d", fg="white")
btn_open_txt.pack(pady=3)

btn_open_summary = tk.Button(frm, text="📖 Открыть саммари", state=tk.DISABLED, bg="#2d2d2d", fg="white")
btn_open_summary.pack(pady=3)

txt_log = scrolledtext.ScrolledText(frm, height=20, width=80, state="disabled", bg="#252526", fg="white")
txt_log.pack(pady=6)

root.mainloop()
