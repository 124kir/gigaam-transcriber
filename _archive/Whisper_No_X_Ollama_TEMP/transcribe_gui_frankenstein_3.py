import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import subprocess
import threading
import os
import datetime

# ------------------------
# Настройки
# ------------------------

WHISPER_CMD_TEMPLATE = (
    'python -m whisper "{audio}" --model {model} --language ru'
)

LOG_FILE = "whisper_simple_log.txt"

# ------------------------
# GUI
# ------------------------

class WhisperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Whisper GUI (без X)")
        self.root.geometry("800x600")

        self.files = []

        # Верхняя панель
        top = ttk.Frame(root, padding=10)
        top.pack(fill="x")

        ttk.Button(top, text="Выбрать аудио (multi)", command=self.select_files).pack(side="left")
        self.file_label = ttk.Label(top, text="Файлы не выбраны")
        self.file_label.pack(side="left", padx=10)

        ttk.Label(top, text="Whisper модель:").pack(side="left", padx=5)
        self.model_var = tk.StringVar(value="small")
        ttk.Combobox(top, textvariable=self.model_var, state="readonly",
                     values=["tiny", "base", "small", "medium", "large-v2"]).pack(side="left")

        # Прогресс
        self.progress = ttk.Progressbar(root, maximum=100)
        self.progress.pack(fill="x", padx=10, pady=5)
        self.progress_label = ttk.Label(root, text="Ожидание…")
        self.progress_label.pack(anchor="w", padx=10)

        # Логи
        self.text_output = tk.Text(root, wrap="word")
        self.text_output.pack(fill="both", expand=True, padx=10, pady=10)

        # Кнопки управления
        bottom = ttk.Frame(root, padding=10)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="Старт", command=self.start_thread).pack(side="left")

    def log(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        self.text_output.insert(tk.END, line)
        self.text_output.see("end")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)

    def select_files(self):
        files = filedialog.askopenfilenames(filetypes=[("Audio", "*.mp3 *.wav *.m4a")])
        if files:
            self.files = list(files)
            self.file_label.config(text=f"Выбрано: {len(self.files)} файлов")
            self.log(f"Выбрано файлов: {self.files}")

    def start_thread(self):
        if not self.files:
            messagebox.showerror("Ошибка", "Сначала выбери файлы")
            return
        threading.Thread(target=self.process_files, daemon=True).start()

    def process_files(self):
        total = len(self.files)
        for idx, fpath in enumerate(self.files, 1):
            self.progress_label.config(text=f"Файл {idx}/{total}: {os.path.basename(fpath)}")
            self.progress["value"] = (idx - 1) * 100 / total
            self.root.update_idletasks()

            try:
                self.log(f"Старт: {fpath}")
                cmd = WHISPER_CMD_TEMPLATE.format(audio=fpath, model=self.model_var.get())
                result = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8")
                if result.returncode != 0:
                    raise RuntimeError(result.stderr)

                # Сохраняем результат
                out_txt = fpath + ".txt"
                with open(out_txt, "w", encoding="utf-8") as out:
                    out.write(result.stdout)
                self.log(f"Готово → {out_txt}")

            except Exception as e:
                self.log(f"❌ Ошибка: {e}")

        self.progress["value"] = 100
        self.progress_label.config(text="Завершено")
        self.log("Все файлы обработаны.")

# ------------------------
# Запуск
# ------------------------
if __name__ == "__main__":
    root = tk.Tk()
    app = WhisperApp(root)
    root.mainloop()
