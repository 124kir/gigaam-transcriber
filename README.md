# Transcribes_ALL

| Папка | Назначение | Статус |
|---|---|---|
| `Gigachat_transcribe/` | GigaAM-v3 + pyannote (диаризация) + Ollama (саммари), экспорт SRT/VTT/JSON/DOCX | **Основной.** Запуск: `start.bat` |
| `Whisper_No_X_Ollama/` | Обычный Whisper + Ollama, без диаризации | Запасной, простой |
| `Whisper/` | WhisperX + диаризация | Заброшен (конфликты torch/pyannote); `start.bat` указывает на старый путь `O:\AI\Whisper` |
| `_archive/` | Старые промежуточные версии скриптов | Только для истории |

Заметки: HF-токен читается из переменной окружения `HF_TOKEN` (не из конфига). `gigaam_config.json` содержит пути к записям и исключён из git.

Структура `Gigachat_transcribe/`: `main.py` (модели, пайплайн, GUI), `app_config.py` (настройки), `exports.py` (SRT/VTT/JSON/DOCX), `ollama_utils.py` (список моделей Ollama).
