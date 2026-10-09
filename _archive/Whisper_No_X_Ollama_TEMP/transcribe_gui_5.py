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

# Путь к whisperx (замени на свой, если надо)
WHISPER_CMD_TEMPLATE = (
    'python -m whisperx "{audio}" --model {model} --language ru '
    '--diarize --hf_token {hf_token} --device cuda --compute_type float32'
)

HF_TOKEN = "hf_ТВОЙ_ТОКЕН"  # сюда свой токен Hugging Face
LOG_FILE = "transcribe_log.txt"

PROMPT_TEMPLATE = """Ты — редактор и аналитик текста. 
1. Исправь орфографические и пунктуационные ошибки. 
2. Сделай текст более читаемым, но сохрани стиль и смысл. 
3. Удали повторяющиеся слова и явные оговорки. 
4. Составь краткое структурированное резюме основных мыслей. 
5. Сохрани диалоговую структуру (если есть). 
Текст для обработки:
{{TRANSCRIPT}}"""

# ------------------------
# Класс GUI
# ------------------------

class TranscriberApp:
    def __init__(self, root):
        self.root = root
        self.root.title("WhisperX + Ollama GUI")

        # Файл
        tk.Button(root, text="Выбрать аудио", command=self.select_file).pack()
        self.file_label = tk.Label(root, text="Файл не выбран")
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

        self.audio_file = None

    def log_error(self, message):
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now()}] {message}\n")

    def update_progress(self, percent, stage):
        self.progress_var.set(percent)
        self.progress_bar.config(text=f"Прогресс: {percent:.0f}% ({stage})")
        self.root.update_idletasks()

    def select_file(self):
        file = filedialog.askopenfilename(filetypes=[("Audio Files", "*.mp3 *.wav")])
        if file:
            self.audio_file = file
            self.file_label.config(text=file)

    def run_whisper(self):
        try:
            cmd = WHISPER_CMD_TEMPLATE.format(
                audio=self.audio_file,
                model=self.whisper_model_var.get(),
                hf_token=HF_TOKEN
            )
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8")
            if result.returncode != 0:
                raise RuntimeError(result.stderr)
            return result.stdout
        except Exception as e:
            self.log_error(f"WhisperX error: {e}")
            raise

    def run_ollama(self, transcript):
        try:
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
                        output_text += data["response"]
                        self.text_output.insert(tk.END, data["response"])
                        self.text_output.see(tk.END)
                        self.root.update_idletasks()
            return output_text
        except Exception as e:
            self.log_error(f"Ollama error: {e}")
            raise

    def start_process(self):
        if not self.audio_file:
            messagebox.showerror("Ошибка", "Выбери аудиофайл")
            return

        threading.Thread(target=self.process_pipeline, daemon=True).start()

    def process_pipeline(self):
        try:
            # Шаг 1: Whisper
            self.update_progress(10, "Запуск WhisperX")
            transcript = self.run_whisper()

            # Шаг 2: Ollama
            self.update_progress(60, "Отправка в Ollama")
            result = self.run_ollama(transcript)

            # Завершение
            self.update_progress(100, "Готово")
            self.text_output.insert(tk.END, "\n\n=== Готово ===\n")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
            self.log_error(f"Pipeline failed: {e}")
            self.update_progress(0, "Ошибка")


# ------------------------
# Запуск приложения
# ------------------------
if __name__ == "__main__":
    root = tk.Tk()
    app = TranscriberApp(root)
    root.mainloop()
