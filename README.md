# Transcribes_ALL

| Папка | Назначение | Статус |
|---|---|---|
| `Gigachat_transcribe/` | GigaAM-v3 + pyannote (диаризация) + Ollama (саммари), экспорт SRT/VTT/JSON/DOCX | **Основной.** Запуск: `start.bat` |
| `Whisper_No_X_Ollama/` | Обычный Whisper + Ollama, без диаризации | Запасной, простой |
| `Whisper/` | WhisperX + диаризация | Заброшен (конфликты torch/pyannote); `start.bat` указывает на старый путь `O:\AI\Whisper` |
| `_archive/` | Старые промежуточные версии скриптов | Только для истории |

Заметки: в `Gigachat_transcribe/gigaam_config.json` хранятся токен HuggingFace и пути к записям — не публиковать.
