# -*- coding: utf-8 -*-
import os
import sys
import json
import time
import queue
import ctypes
import torch
import shutil
import logging
import threading
import datetime
import subprocess
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# =========================
# Константы/настройки
# =========================

# Шаги прогресса «по этапам»
STAGES = [
    ("Подготовка", 5),
    ("Загрузка моделей (GPU)", 15),
    ("VAD / WhisperX: распознавание", 45),
    ("Диа-ризация / выравнивание", 20),
    ("Пост-обработка", 5),
    ("Саммари (Ollama)", 10),
]

# Модель выравнивания для RU (устойчивая к удалённым чекпоинтам)
ALIGN_MODEL = "facebook/wav2vec2-large-xlsr-53"

# Базовый промпт (исправление + саммари)
PROMPT_TEMPLATE = (
    "Ты редактор-резюмировщик. Сначала аккуратно вычисти русскоязычную транскрипцию: "
    "исправь орфографию и пунктуацию, убери междометия/повторы (“э-э”, “ну”), но не меняй смысл и не дополняй фактами.\n"
    "Сохраняй метки говорящих и таймкоды, если они есть (формат вида [00:12.345–00:20.100], SPEAKER_1/2/…); если их нет — не выдумывай.\n"
    "Имена, суммы, даты, номера/артикулы и прочие точные данные оставляй без изменений; числа не округляй. "
    "Неразборчивое помечай как [неразборчиво], паралингвистику — [пауза], [смех].\n"
    "Затем сделай краткое саммари на русском в 5–8 буллетах, только по сути, без воды.\n"
    "Отдельно выдели списки: «Решения/договорённости», «Задачи (кто что делает и к какому сроку)», «Открытые вопросы/риски»; если пунктов нет — напиши «нет».\n"
    "Ответ верни в Markdown с разделами: ### Отредактированная транскрипция, ### Саммари, ### Действия и вопросы.\n"
    "Текст для обработки:\n{{TRANSCRIPT}}"
)

# Для подавления чёрного окна консоли у subprocess на Windows
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# =========================
# Утилиты
# =========================

def ts_now():
    return datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

def ensure_dir(p):
    os.makedirs(p, exist_ok=True)
    return p

def parent_dir(path):
    return os.path.dirname(os.path.abspath(path))

def make_result_folder(audio_path):
    base = os.path.splitext(os.path.basename(audio_path))[0]
    stamp = ts_now()
    # Папка рядом с исходником, как просил
    root = parent_dir(audio_path)
    out_dir = os.path.join(root, f"{base}_{stamp}")
    ensure_dir(out_dir)
    return out_dir

def detect_ollama_models():
    """
    1) Пытаемся через REST API: http://localhost:11434/api/tags
    2) Фолбек: парсим `ollama list --json` или `ollama list`
    """
    models = []
    # REST API
    try:
        import requests
        r = requests.get("http://127.0.0.1:11434/api/tags", timeout=1.5)
        if r.ok:
            data = r.json()
            for item in data.get("models", []):
                name = item.get("name")
                if name:
                    models.append(name)
            if models:
                return sorted(set(models))
    except Exception:
        pass

    # CLI JSON
    try:
        p = subprocess.run(
            ["ollama", "list", "--json"],
            capture_output=True, text=True, creationflags=CREATE_NO_WINDOW
        )
        if p.returncode == 0 and p.stdout.strip():
            for line in p.stdout.splitlines():
                try:
                    obj = json.loads(line)
                    n = obj.get("name")
                    if n:
                        models.append(n)
                except Exception:
                    continue
            if models:
                return sorted(set(models))
    except Exception:
        pass

    # CLI table
    try:
        p = subprocess.run(
            ["ollama", "list"],
            capture_output=True, text=True, creationflags=CREATE_NO_WINDOW
        )
        if p.returncode == 0 and p.stdout:
            for line in p.stdout.splitlines()[1:]:
                cols = [c for c in line.split(" ") if c]
                if cols:
                    models.append(cols[0])
            if models:
                return sorted(set(models))
    except Exception:
        pass

    return models  # может быть пусто — обработаем в GUI

def gpu_info_text():
    try:
        lines = []
        lines.append(f"torch.__version__ = {torch.__version__}")
        lines.append(f"CUDA доступна: {torch.cuda.is_available()}")
        if torch.cuda.is_available():
            lines.append(f"CUDA Device: {torch.cuda.get_device_name(0)}")
            lines.append(f"CUDA Version (runtime):  {torch.version.cuda}")
            try:
                cudnn_v = torch.backends.cudnn.version()
                lines.append(f"cuDNN Version: {cudnn_v}")
            except Exception:
                lines.append("cuDNN Version: <не удалось определить>")
            try:
                torch.cuda.empty_cache()
                _ = torch.randn(512, 512, device="cuda")  # легкое касание
                mem_alloc = torch.cuda.memory_allocated(0) / (1024**2)
                mem_res = torch.cuda.memory_reserved(0) / (1024**2)
                lines.append(f"GPU mem allocated: {mem_alloc:.1f} MiB; reserved: {mem_res:.1f} MiB")
            except Exception as e:
                lines.append(f"GPU memory check error: {e}")
        return "\n".join(lines)
    except Exception as e:
        return f"<GPU info error: {e}>"

def parse_transcript_from_stdout(stdout_text):
    """
    WhisperX часто печатает строки вида:
    'Transcript: [0.453 --> 25.377]  текст...'
    Сохраним «сырые» строки и соберём читаемую стенограмму.
    """
    raw_lines = []
    pretty_lines = []
    for line in stdout_text.splitlines():
        raw_lines.append(line)
        s = line.strip()
        if s.startswith("Transcript:"):
            pretty_lines.append(s[len("Transcript:"):].strip())
    # Если вдруг не нашли ни одной «Transcript:», вернём хотя бы stdout
    if not pretty_lines:
        pretty_lines = [stdout_text.strip()]
    return "\n".join(raw_lines), "\n".join(pretty_lines)

def run_whisperx(audio_path, whisper_model, hf_token, log_fp):
    """
    Запуск whisperx как подпроцесс.
    Включаем:
      --language ru
      --device cuda
      --compute_type float32
      --diarize
      --align_model (facebook/wav2vec2-large-xlsr-53)
    """
    cmd = [
        sys.executable, "-m", "whisperx", audio_path,
        "--model", whisper_model,
        "--language", "ru",
        "--device", "cuda",
        "--compute_type", "float32",
        "--diarize",
        "--align_model", ALIGN_MODEL
    ]
    if hf_token:
        cmd += ["--hf_token", hf_token]

    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        creationflags=CREATE_NO_WINDOW
    ) as proc, open(log_fp, "a", encoding="utf-8") as flog:
        out_chunks = []
        for line in proc.stdout:
            out_chunks.append(line)
            flog.write(line)
        proc.wait()
        stdout_all = "".join(out_chunks)
        if proc.returncode != 0:
            raise RuntimeError("WhisperX вернул ненулевой код. Подробности в log.txt.")
        return stdout_all

def run_ollama_summary(model_name, prompt_text, log_fp):
    """
    Суммаризация через Ollama REST: /api/generate (stream)
    """
    try:
        import requests
    except Exception:
        raise RuntimeError("Модуль 'requests' не установлен. Установи: pip install requests")

    url = "http://127.0.0.1:11434/api/generate"
    payload = {"model": model_name, "prompt": prompt_text, "stream": True}

    with open(log_fp, "a", encoding="utf-8") as flog:
        flog.write(f"\n--- OLLAMA REQUEST ({model_name}) ---\n")
        flog.write(f"Prompt length: {len(prompt_text)}\n")

    resp = requests.post(url, json=payload, stream=True, timeout=600)
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama HTTP {resp.status_code}: {resp.text[:500]}")

    final_text = []
    for raw in resp.iter_lines():
        if not raw:
            continue
        try:
            obj = json.loads(raw.decode("utf-8", errors="ignore"))
            piece = obj.get("response", "")
            if piece:
                final_text.append(piece)
        except Exception:
            # игнорируем кривые куски
            continue
    return "".join(final_text)

# =========================
# GUI
# =========================

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("WhisperX + Ollama (GPU) — транскрибатор")
        self.geometry("820x620")

        self.files = []
        self.ollama_models = []
        self.stop_flag = False

        # ==== Верхняя панель ====
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        btn_pick = ttk.Button(top, text="Выбрать аудио (multi)", command=self.pick_files)
        btn_pick.pack(side="left")

        ttk.Label(top, text="Whisper модель:").pack(side="left", padx=(12, 4))
        self.var_whisper = tk.StringVar(value="large-v2")
        whisper_menu = ttk.Combobox(top, textvariable=self.var_whisper, state="readonly",
                                    values=["tiny", "base", "small", "medium", "large-v2"])
        whisper_menu.pack(side="left", padx=(0, 10), width=12)

        ttk.Label(top, text="HF Token:").pack(side="left")
        self.var_hf = tk.StringVar(value="")
        hf_entry = ttk.Entry(top, textvariable=self.var_hf, width=32, show="*")
        hf_entry.pack(side="left", padx=(4, 10))

        # ==== Модели Ollama ====
        mid = ttk.Frame(self, padding=(10, 0))
        mid.pack(fill="x")
        ttk.Label(mid, text="Модель Ollama:").pack(side="left")
        self.var_ollama = tk.StringVar(value="")
        self.cmb_ollama = ttk.Combobox(mid, textvariable=self.var_ollama, state="readonly", values=[])
        self.cmb_ollama.pack(side="left", padx=(6, 6), width=32)
        ttk.Button(mid, text="Обновить модели", command=self.refresh_ollama_models).pack(side="left")

        # ==== Прогресс ====
        pr = ttk.Frame(self, padding=10)
        pr.pack(fill="x")
        self.var_progress = tk.IntVar(value=0)
        self.progress = ttk.Progressbar(pr, maximum=100, variable=self.var_progress)
        self.progress.pack(fill="x")
        self.var_stage = tk.StringVar(value="Ожидание…")
        ttk.Label(pr, textvariable=self.var_stage).pack(anchor="w")

        # ==== Логи/вывод ====
        out = ttk.Frame(self, padding=10)
        out.pack(fill="both", expand=True)
        self.txt = tk.Text(out, wrap="word", height=20)
        self.txt.pack(fill="both", expand=True)
        self.txt.insert("end", "Готово к работе. Выбери аудио и модель Ollama, затем нажми Старт.\n")

        # ==== Кнопки низа ====
        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="x")
        self.btn_start = ttk.Button(bottom, text="Старт", command=self.start_thread)
        self.btn_start.pack(side="left")
        ttk.Button(bottom, text="Стоп", command=self.set_stop).pack(side="left", padx=(6, 0))

        # авто-подтяжка списка моделей
        self.after(200, self.refresh_ollama_models)

    # ---------- GUI helpers ----------

    def log_gui(self, text):
        self.txt.insert("end", text + "\n")
        self.txt.see("end")
        self.update_idletasks()

    def set_stage(self, title, add_percent):
        # инкремент по «этапам»
        curr = self.var_progress.get()
        newv = min(100, curr + add_percent)
        self.var_progress.set(newv)
        self.var_stage.set(f"{title}… {newv}%")
        self.update_idletasks()

    def pick_files(self):
        files = filedialog.askopenfilenames(
            title="Выбери аудио",
            filetypes=[("Audio", "*.mp3 *.wav *.m4a *.flac *.ogg *.aac"), ("All", "*.*")]
        )
        if files:
            self.files = list(files)
            self.log_gui(f"Выбрано файлов: {len(self.files)}")
        else:
            self.files = []

    def refresh_ollama_models(self):
        self.cmb_ollama.configure(state="disabled")
        self.cmb_ollama.set("")
        self.cmb_ollama["values"] = []
        self.log_gui("Ищу модели Ollama…")
        models = detect_ollama_models()
        if not models:
            self.log_gui("❗ Модели не найдены. Проверь, запущен ли ollama и есть ли модели (ollama pull …)")
            self.cmb_ollama.configure(state="disabled")
        else:
            self.ollama_models = models
            self.cmb_ollama["values"] = models
            self.cmb_ollama.configure(state="readonly")
            self.log_gui(f"Модели Ollama: {', '.join(models)}")

    def set_stop(self):
        self.stop_flag = True
        self.log_gui("⏹️ Запрошена остановка. Дождись завершения текущего шага…")

    def start_thread(self):
        if not self.files:
            messagebox.showwarning("Нет файлов", "Сначала выбери аудио.")
            return
        if not self.var_ollama.get():
            messagebox.showwarning("Нет модели Ollama", "Выбери модель из списка.")
            return
        self.stop_flag = False
        self.btn_start.configure(state="disabled")
        threading.Thread(target=self.run_pipeline, daemon=True).start()

    # ---------- Основной пайплайн ----------

    def run_pipeline(self):
        try:
            self.txt.delete("1.0", "end")
            self.var_progress.set(0)
            self.var_stage.set("Старт")
            self.log_gui("▶️ Запуск. Проверяю GPU…")
            gpu_txt = gpu_info_text()
            self.log_gui(gpu_txt)

            # по каждому файлу
            for idx, ap in enumerate(self.files, 1):
                if self.stop_flag:
                    break

                self.log_gui(f"\n=== Файл {idx}/{len(self.files)}: {ap}")
                out_dir = make_result_folder(ap)
                log_fp   = os.path.join(out_dir, "log.txt")
                raw_fp   = os.path.join(out_dir, "transcript_raw.txt")
                clean_fp = os.path.join(out_dir, "transcript.txt")
                sum_fp   = os.path.join(out_dir, "summary.txt")

                # на старте логируем железо
                with open(log_fp, "a", encoding="utf-8") as lf:
                    lf.write(f"=== {datetime.datetime.now()}  START ===\n")
                    lf.write(gpu_txt + "\n")

                # Этапы
                self.set_stage(STAGES[0][0], STAGES[0][1])  # Подготовка

                # Старт распознавания
                self.set_stage(STAGES[1][0], STAGES[1][1])  # Загрузка моделей (GPU)
                self.set_stage(STAGES[2][0], 0)              # заголовок

                try:
                    stdout_text = run_whisperx(
                        audio_path=ap,
                        whisper_model=self.var_whisper.get(),
                        hf_token=self.var_hf.get().strip(),
                        log_fp=log_fp
                    )
                except Exception as e:
                    self.log_gui(f"❌ WhisperX ошибка: {e}")
                    with open(log_fp, "a", encoding="utf-8") as lf:
                        lf.write(f"\n[ERROR] {e}\n")
                    # переходим к следующему файлу
                    self.set_stage("Ошибка распознавания", 10)
                    continue

                # Пишем сырые логи и собираем «красивый» транскрипт
                raw_out, pretty = parse_transcript_from_stdout(stdout_text)
                with open(raw_fp, "w", encoding="utf-8") as f:
                    f.write(raw_out)
                with open(clean_fp, "w", encoding="utf-8") as f:
                    f.write(pretty)

                self.set_stage(STAGES[2][0], STAGES[2][1])  # закрываем «распознавание»
                self.set_stage(STAGES[3][0], STAGES[3][1])  # диаризация/align (логически учтена)
                self.set_stage(STAGES[4][0], STAGES[4][1])  # пост-обработка

                if self.stop_flag:
                    break

                # Саммари через Ollama
                self.set_stage(STAGES[5][0], 0)  # заголовок
                prompt = PROMPT_TEMPLATE.replace("{{TRANSCRIPT}}", pretty)
                try:
                    summary = run_ollama_summary(self.var_ollama.get(), prompt, log_fp)
                    with open(sum_fp, "w", encoding="utf-8") as f:
                        f.write(summary)
                except Exception as e:
                    self.log_gui(f"❌ Ollama ошибка: {e}")
                    with open(log_fp, "a", encoding="utf-8") as lf:
                        lf.write(f"\n[ERROR] OLLAMA: {e}\n")
                    # продолжаем, summary может отсутствовать

                self.set_stage(STAGES[5][0], STAGES[5][1])  # закрываем «Саммари»

                self.log_gui(f"✅ Готово: {out_dir}")
                self.log_gui(f" - transcript_raw.txt\n - transcript.txt\n - summary.txt\n - log.txt")

            self.var_stage.set("Завершено")
            self.var_progress.set(100 if not self.stop_flag else self.var_progress.get())
            self.log_gui("\n🎉 Работа завершена.")

        finally:
            self.btn_start.configure(state="normal")


if __name__ == "__main__":
    # Улучшим рендер шрифтов на Windows
    try:
        if os.name == "nt":
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = App()
    app.mainloop()
