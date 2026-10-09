import tkinter as tk
from tkinter import filedialog, messagebox
import subprocess
import requests
import json
import os
import threading
import datetime

# ------------------------
# Настройки
# ------------------------

WHISPER_CMD_TEMPLATE = (
    'python -m whisper "{audio}" --model {model} --language ru --device cuda'
)

LOG_FILE = "transcribe_log.txt"

PROMPT_TEMPLATE = """Ты — редактор и аналитик текста. 
1. Исправь орфографические и пунктуационные ошибки. 
2. Сделай текст более читаемым, но сохрани стиль и смысл. 
3. Удали повторяющиеся слова и оговорки. 
4. Составь краткое структурированное резюме основных мыслей. 
5. Сохрани диалоговую структуру (если есть).
Текст для обработки:
{{TRANSCRIPT}}"""

# ------------------------
# GUI
# ------------------------

class TranscriberApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Whisper + Ollama Frankenstein")

        # Кнопка выбора файлов
        tk.Button(root, text="Выбрать аудио (multi)", command=self.select_files).pack()
        self.file_label = tk.Label(root, text="Файлы не выбраны")
        self.file_label.pack()

        # Whisper модель
        tk.Label(root, text="Whisper модель:").pack()
        self.whisper_model_var = tk.StringVar(value="small")
        tk.OptionMenu(root, self.whisper_model_var,
                      "tiny", "base", "small", "medium", "large-v2").pack()

        # Ollama модель
        tk.Label(root, text="Ollama модель:").pack()
        self.ollama_model_var = tk.StringVar(value="mistral:7b")
        tk.OptionMenu(root, self.ollama_model_var,
                      "mistral:7b", "llama2", "qwen2", "gemma").pack()

        # Прогресс
        self.progress_var = tk.DoubleVar(value=0)
        self.progress_bar = tk.Label(root, text="Прогресс: 0%")
        self.progress_bar.pack()

        # Кнопка запуска
        tk.Button(root, text="Старт", command=self.start_process).pack()

        # Вывод результата
        self.text_output = tk.Text(root, height=20, wrap="word")
        self.text_output.pack(fill="both", expand=True)

        self.audio_files = []

    def log_error(self, message):
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now()}] {message}\n")

    def update_progress(self, percent, stage):
        self.progress_var.set(percent)
        self.progress_bar.config(text=f"Прогресс: {percent:.0f}% ({stage})")
        self.root.update_idletasks()

    def select_files(self):
        files = filedialog.askopenfilenames(filetypes=[("Audio Files", "*.mp3 *.wav")])
        if files:
            self.audio_files = list(files)
            self.file_label.config(text=f"Выбрано файлов: {len(files)}")

    def run_whisper(self, audio_file):
        cmd = WHISPER_CMD_TEMPLATE.format(
            audio=audio_file,
            model=self.whisper_model_var.get()
        )
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError(result.stderr)
        return result.stdout

    def run_ollama(self, transcript):
        payload = {
            "model": self.ollama_model_var.get(),
            "prompt": PROMPT_TEMPLATE.replace("{{TRANSCRIPT}}", transcript)
        }
        response = requests.post("http://localhost:11434/api/generate", json=payload, stream=True)
        response.raise_for_status()

        output_text = ""
        for line in response.iter_lines():
            if line:
                data = json.loads(line.decode("utf-8"))
                if "response" in data:
                    piece = data["response"]
                    output_text += piece
                    self.text_output.insert(tk.END, piece)
                    self.text_output.see(tk.END)
                    self.root.update_idletasks()
        return output_text

    def start_process(self):
        if not self.audio_files:
            messagebox.showerror("Ошибка", "Выбери хотя бы один аудиофайл")
            return
        threading.Thread(target=self.process_pipeline, daemon=True).start()

    def process_pipeline(self):
        try:
            for idx, audio in enumerate(self.audio_files, start=1):
                self.text_output.insert(tk.END, f"\n=== Файл {idx}/{len(self.audio_files)}: {audio} ===\n")
                self.update_progress(10, "Whisper")

                # Whisper
                transcript = self.run_whisper(audio)
                txt_path = os.path.splitext(audio)[0] + ".txt"
                with open(txt_path, "w", encoding="utf-8") as f:
                    f.write(transcript)

                # Ollama
                self.update_progress(60, "Ollama")
                summary = self.run_ollama(transcript)
                sum_path = os.path.splitext(audio)[0] + "_summary.txt"
                with open(sum_path, "w", encoding="utf-8") as f:
                    f.write(summary)

                self.text_output.insert(tk.END, f"\n✅ Готово: {txt_path}, {sum_path}\n")
                self.update_progress((idx / len(self.audio_files)) * 100, "Прогресс")

            self.update_progress(100, "Все файлы обработаны")
            self.text_output.insert(tk.END, "\n🎉 Все файлы завершены.\n")

        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
            self.log_error(f"Pipeline failed: {e}")
            self.update_progress(0, "Ошибка")


# ------------------------
# Запуск
# ------------------------
if __name__ == "__main__":
    root = tk.Tk()
    app = TranscriberApp(root)
    root.mainloop()
