# Проверка на Windows

Из папки Transcriber с настроенным venv (см. местный README).

- Обычный офлайн-набор — `.\venv\Scripts\python.exe -m pytest -q`.
- Синтетическая нагрузка — `.\venv\Scripts\python.exe -X utf8 bench.py`.
- Для снимков нужен Pillow с ImageGrab.grab(window=...). Создайте .archive командой
  `New-Item -ItemType Directory -Force .archive`.
- GUI без моделей — `.\venv\Scripts\python.exe -X utf8 smoke_gui.py`.
- Реальная проверка очереди — `.\venv\Scripts\python.exe -X utf8 smoke_real.py`.
  Нужны VLC 3 x64, GigaAM v4_ctc, vad и официальный
  [пример WAV](https://cdn.chatwm.opensmodel.sberdevices.ru/GigaAM/example.wav)
  по пути .archive/example.wav. Тест использует временную базу и нулевую громкость плеера.
- Локальная Ollama — `.\venv\Scripts\python.exe -X utf8 smoke_ollama.py`.
  Тест запускает временный сервер на 127.0.0.1:21437 и ожидает локальную qwen2.5:14b.
  Не запускайте одновременно с тяжёлой обработкой.
- Импорт Excel в окружение архива — `.\venv\Scripts\python.exe -m pip install --target .engines/sheets openpyxl==3.1.5`.
- Словарь — `.\venv\Scripts\python.exe -m pip install --target .engines/morph pymorphy3==2.0.6`.

Для проверки изменений не используйте рабочую базу пользователя. Не включайте
в Git .archive, .engines, параметры пользователя, логи и веса.
