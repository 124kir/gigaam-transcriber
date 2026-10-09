# -*- coding: utf-8 -*-
import os
import sys
import json
import ctypes
import torch
import threading
import datetime
import subprocess
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# =========================
# Константы/настройки
# =========================

STAGES = [
    ("Подготовка", 5),
    ("Загрузка моделей (GPU)", 15),
    ("VAD / WhisperX: распознавание", 45),
    ("Диа-ризация / выравнивание", 20),
    ("Пост-обработка", 5),
    ("Саммари (Ollama)", 10),
]

PROMPT_TEMPLATE = (
    "Ты редактор-резюмировщик. Сначала аккуратно вычисти русскоязычную транскрипцию: "
    "исправь орфографию и пунктуацию, убери междометия/повторы (“э-э”, “ну”), но не меняй смысл и не дополняй фактами.\n"
    "Сохраняй метки говорящих и таймкоды, если они есть (формат вида [00:12.345–00:20.100], SPEAKER_1/2/…); если их нет — не выдумывай.\n"
    "Имена, суммы, даты, номера/артикулы и прочие точные данные оставляй без изменений; числа не округляй.\n"
    "Неразборчивое помечай как [неразборчиво], паралингвистику — [пауза], [смех].\n"
    "Игнорируй сегменты, которые состоят только из точек/запятых/пустых символов.\n"
    "Затем сделай краткое саммари на русском в 5–8 буллетах, только по сути, без воды.\n"
    "Отдельно выдели списки: «Решения/договорённости», «Задачи (кто что делает и к какому сроку)», «Открытые вопросы/риски»; если пунктов нет — напиши «нет».\n"
    "Ответ верни в Markdown с разделами: ### Отредактированная транскрипция, ### Саммари, ### Действия и вопросы.\n"
    "Текст для обработки:\n{{TRANSCRIPT}}"
)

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
    root = parent_dir(audio_path)
    out_dir = os.path.join(root, f"{base}_{stamp}")
    ensure_dir(out_dir)
    return out_dir

def detect_ollama_models():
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
            lines = p.stdout.splitlines()
            for line in lines[1:]:
                cols = [c for c in line.split(" ") if c]
                if cols:
                    models.append(cols[0])
            if models:
                return sorted(set(models))
    except Exception:
        pass

    return models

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
                _ = torch.randn(256, 256, device="cuda")
                mem_alloc = torch.cuda.memory_allocated(0) / (1024**2)
                mem_res = torch.cuda.memory_reserved(0) / (1024**2)
                lines.append(f"GPU mem allocated: {mem_alloc:.1f} MiB; reserved: {mem_res:.1f} MiB")
            except Exception as e:
                lines.append(f"GPU memory check error: {e}")
        return "\n".join(lines)
    except Exception as e:
        return f"<GPU info error: {e}>"

def parse_transcript_from_stdout(stdout_text):
    raw_lines = []
    pretty_lines = []
    prefixes = ("Transcript:", "Transcription:", "Result:")
    for line in stdout_text.splitlines():
        raw_lines.append(line)
        s = line.strip()
        for pref in prefixes:
            if s.startswith(pref):
                pretty_lines.append(s[len(pref):].strip())
                break

    if not pretty_lines:
        pretty_lines = [stdout_text.strip()]

    # 🟢 Фильтруем явный мусор: строки из одних знаков пунктуации/пробелов
    def _is_noise(seg: str) -> bool:
        s = seg.strip()
        if not s:
            return True
        # если после выбрасывания этих символов ничего не осталось — мусор
        return all(ch in " .,!?:;—-…·•|/\\()[]{}«»\"'`" for ch in s)

    pretty_lines = [seg for seg in pretty_lines if not _is_noise(seg)]

    return "\n".join(raw_lines), "\n".join(pretty_lines)

def pick_device_for_whisperx():
    return "cuda" if torch.cuda.is_available() else "cpu"

def run_whisperx(audio_path, whisper_model, hf_token, diarize_flag, log_fp):
    device = pick_device_for_whisperx()
    cmd = [
        sys.executable, "-m", "whisperx", audio_path,
        "--model", whisper_model,
        "--language", "ru",
        "--device", device,
        "--compute_type", "float32",
    ]

    diarize_allowed = diarize_flag and bool(hf_token.strip())
    if diarize_allowed:
        cmd.append("--diarize")
        cmd += ["--hf_token", hf_token.strip()]


    with open(log_fp, "a", encoding="utf-8") as flog:
        flog.write(f"\n--- WHISPERX CMD ---\n{' '.join(cmd)}\n")

    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=CREATE_NO_WINDOW
    ) as proc, open(log_fp, "a", encoding="utf-8") as flog:
        out_chunks = []
        for line in proc.stdout:
            out_chunks.append(line)
            flog.write(line)
        proc.wait()
        stdout_all = "".join(out_chunks)
        if proc.returncode != 0:
            if diarize_allowed:
                raise RuntimeError("WhisperX вернул ненулевой код. Подробности в log.txt.")
            # Fallback: без диаризации
            with open(log_fp, "a", encoding="utf-8") as lf:
                lf.write("\n[WARN] Перезапуск без диаризации...\n")
            cmd_no_diar = [c for c in cmd if c != "--diarize"]
            with subprocess.Popen(
                cmd_no_diar,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
                creationflags=CREATE_NO_WINDOW
            ) as proc2:
                out2 = proc2.communicate()[0]
                if proc2.returncode != 0:
                    raise RuntimeError("WhisperX не стартовал даже без диаризации. См. log.txt.")
                stdout_all = out2
        return stdout_all

def run_ollama_summary(model_name, prompt_text, log_fp):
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
            continue
    return "".join(final_text)

# =========================
# GUI (потокобезопасно)
# =========================

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("WhisperX + Ollama (GPU) — транскрибатор")
        self.geometry("820x620")

        self.files = []
        self.ollama_models = []
        self.stop_flag = False

        self._progress_value = 0  # внутренний счётчик прогресса (НЕ Tk-переменная)

        # Очередь сообщений UI: (kind, payload_dict)
        self._uiq = queue.Queue()

        # ==== Верхняя панель ====
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        btn_pick = ttk.Button(top, text="Выбрать аудио (multi)", command=self.pick_files)
        btn_pick.pack(side="left")

        ttk.Label(top, text="Whisper модель:").pack(side="left", padx=(12, 4))
        self.var_whisper = tk.StringVar(value="large-v2")
        whisper_menu = ttk.Combobox(
            top, textvariable=self.var_whisper, state="readonly",
            values=["tiny", "base", "small", "medium", "large-v2", "large-v3"],
            width=12
        )
        whisper_menu.pack(side="left", padx=(0, 10))

        ttk.Label(top, text="HF Token:").pack(side="left")
        self.var_hf = tk.StringVar(value="")
        hf_entry = ttk.Entry(top, textvariable=self.var_hf, width=32, show="*")
        hf_entry.pack(side="left", padx=(4, 10))
        # ==== Диаризация ====
        self.var_diarize = tk.BooleanVar(value=True)  # по умолчанию включено
        ttk.Checkbutton(top, text="Диаризация", variable=self.var_diarize).pack(side="left", padx=(6, 0))

        # Кнопка «Вставить» из буфера для токена
        def paste_from_clipboard():
            try:
                text = self.clipboard_get()
                hf_entry.delete(0, "end")
                hf_entry.insert(0, text)
            except tk.TclError:
                self.log_gui("⚠️ Буфер обмена пуст или недоступен")

        ttk.Button(top, text="Вставить", command=paste_from_clipboard).pack(side="left", padx=(2, 10))

        # ==== Модели Ollama ====
        mid = ttk.Frame(self, padding=(10, 0))
        mid.pack(fill="x")
        ttk.Label(mid, text="Модель Ollama:").pack(side="left")
        self.var_ollama = tk.StringVar(value="")
        self.cmb_ollama = ttk.Combobox(
            mid, textvariable=self.var_ollama, state="readonly", values=[], width=32
        )
        self.cmb_ollama.pack(side="left", padx=(6, 6))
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

        # авто-подтяжка списка моделей (НЕ блокирует UI)
        self.after(200, self.refresh_ollama_models)

        # обработчик очереди UI (главный поток)
        self.after(33, self._process_ui_queue)

    # ---------- Потокобезопасные посты в UI ----------

    def ui_post(self, kind, **payload):
        """Кидать любые UI-сообщения из фоновых потоков."""
        self._uiq.put((kind, payload))

    def _process_ui_queue(self):
        """Вызывается в главном потоке: применяет накопленные UI-сообщения."""
        try:
            while True:
                kind, data = self._uiq.get_nowait()
                if kind == "log":
                    self.txt.insert("end", data.get("text", "") + "\n")
                    self.txt.see("end")
                elif kind == "progress":
                    self.var_progress.set(int(data.get("value", 0)))
                    self.var_stage.set(data.get("label", ""))
                elif kind == "stage_text":
                    self.var_stage.set(data.get("label", ""))
                elif kind == "start_btn_state":
                    self.btn_start.configure(state=data.get("state", "normal"))
                elif kind == "toast":
                    self.txt.insert("end", "ℹ️ " + data.get("text", "") + "\n")
                    self.txt.see("end")
                elif kind == "set_ollama_values":
                    vals = data.get("values", [])
                    self.cmb_ollama["values"] = vals
                    self.cmb_ollama.configure(state="readonly" if vals else "disabled")
        except queue.Empty:
            pass
        finally:
            self.after(33, self._process_ui_queue)

    # ---------- GUI helpers ----------

    def log_gui(self, text):
        self.ui_post("log", text=text)

    def set_stage(self, title, add_percent):
        self._progress_value = min(100, getattr(self, "_progress_value", 0) + add_percent)
        self.ui_post("progress", value=self._progress_value, label=f"{title}… {self._progress_value}%")

    # ---------- User actions ----------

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
        # не блокируем UI — уходим в поток
        self.cmb_ollama.configure(state="disabled")
        self.cmb_ollama.set("")
        self.cmb_ollama["values"] = []
        self.log_gui("Ищу модели Ollama…")
        threading.Thread(target=self._refresh_ollama_models_worker, daemon=True).start()

    def _refresh_ollama_models_worker(self):
        try:
            models = detect_ollama_models()
        except Exception:
            models = []
        if not models:
            self.ui_post("log", text="❗ Модели не найдены. Проверь, запущен ли ollama и есть ли модели (ollama pull …)")
            self.ui_post("set_ollama_values", values=[])
        else:
            self.ollama_models = models
            self.ui_post("set_ollama_values", values=models)
            self.ui_post("log", text=f"Модели Ollama: {', '.join(models)}")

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

        files = self.files[:]  # копия списка
        whisper_model = self.var_whisper.get()
        hf_token = self.var_hf.get().strip()
        ollama_model = self.var_ollama.get()

        threading.Thread(
            target=self.run_pipeline,
            args=(files, whisper_model, hf_token, ollama_model),
            daemon=True
        ).start()

    # ---------- Основной пайплайн (бэкграунд-поток, UI только через очередь) ----------

    def run_pipeline(self, files, whisper_model, hf_token, ollama_model):
        try:
            # сброс прогресса
            self._progress_value = 0
            self.ui_post("progress", value=0, label="Старт")

            self.log_gui("▶️ Запуск. Проверяю GPU…")
            gpu_txt = gpu_info_text()
            self.log_gui(gpu_txt)

            for idx, ap in enumerate(files, 1):
                if self.stop_flag:
                    break

                self.log_gui(f"\n=== Файл {idx}/{len(files)}: {ap}")
                out_dir = make_result_folder(ap)
                log_fp   = os.path.join(out_dir, "log.txt")
                raw_fp   = os.path.join(out_dir, "transcript_raw.txt")
                clean_fp = os.path.join(out_dir, "transcript.txt")
                sum_fp   = os.path.join(out_dir, "summary.txt")

                with open(log_fp, "a", encoding="utf-8") as lf:
                    lf.write(f"=== {datetime.datetime.now()}  START ===\n")
                    lf.write(gpu_txt + "\n")

                # Этапы
                self.set_stage(STAGES[0][0], STAGES[0][1])  # Подготовка
                self.set_stage(STAGES[1][0], STAGES[1][1])  # Загрузка моделей (GPU)

                # Надпись для STAGE 2
                self.ui_post("stage_text",
                             label=f"{STAGES[2][0]}… {getattr(self, '_progress_value', 0)}%")

                try:
                    stdout_text = run_whisperx(
                        audio_path=ap,
                        whisper_model=whisper_model,
                        hf_token=hf_token,
                        diarize_flag=self.var_diarize.get(),   # ← добавили сюда
                        log_fp=log_fp
                    )

                except Exception as e:
                    self.log_gui(f"❌ WhisperX ошибка: {e}")
                    with open(log_fp, "a", encoding="utf-8") as lf:
                        lf.write(f"\n[ERROR] {e}\n")
                    self.set_stage("Ошибка распознавания", 10)
                    continue

                raw_out, pretty = parse_transcript_from_stdout(stdout_text)
                with open(raw_fp, "w", encoding="utf-8") as f:
                    f.write(raw_out)
                with open(clean_fp, "w", encoding="utf-8") as f:
                    f.write(pretty)

                self.set_stage(STAGES[2][0], STAGES[2][1])  # закрываем «распознавание»
                self.set_stage(STAGES[3][0], STAGES[3][1])  # диаризация/align
                self.set_stage(STAGES[4][0], STAGES[4][1])  # пост-обработка

                if self.stop_flag:
                    break

                # Надпись для STAGE 5
                self.ui_post("stage_text",
                             label=f"{STAGES[5][0]}… {getattr(self, '_progress_value', 0)}%")

                prompt = PROMPT_TEMPLATE.replace("{{TRANSCRIPT}}", pretty)
                try:
                    summary = run_ollama_summary(ollama_model, prompt, log_fp)
                    with open(sum_fp, "w", encoding="utf-8") as f:
                        f.write(summary)
                except Exception as e:
                    self.log_gui(f"❌ Ollama ошибка: {e}")
                    with open(log_fp, "a", encoding="utf-8") as lf:
                        lf.write(f"\n[ERROR] OLLAMA: {e}\n")

                self.set_stage(STAGES[5][0], STAGES[5][1])  # закрываем «Саммари»

                self.log_gui(f"✅ Готово: {out_dir}")
                self.log_gui(f" - transcript_raw.txt\n - transcript.txt\n - summary.txt\n - log.txt")

            # Завершение
            if not self.stop_flag:
                self.ui_post("progress", value=100, label="Завершено")
            else:
                self.ui_post("stage_text", label="Остановлено пользователем")

            self.log_gui("\n🎉 Работа завершена.")

        finally:
            self.ui_post("start_btn_state", state="normal")


if __name__ == "__main__":
    # Улучшим рендер шрифтов на Windows
    try:
        if os.name == "nt":
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = App()
    app.mainloop()
