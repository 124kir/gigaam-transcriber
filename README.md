# Transcribes_ALL

Локальный аудиоархив GigaAM для Windows. Из корня проекта в PowerShell
запустите `.\Transcriber\library.bat`. Для прежнего режима с диаризацией
остаётся `.\Transcriber\start.bat`. В нём есть пункт открытия аудиоархива.

![Аудиоархив](Transcriber/docs/archive.png)

- [Работа с библиотекой](USER_GUIDE.md) и [импорт](MIGRATION_GUIDE.md)
- [Установка базового окружения](Transcriber/README.md) и [проверки](DEVELOPMENT.md)
- [Архитектура](ARCHITECTURE.md), [отчёт и ограничения](MODERNIZATION_REPORT.md),
  [оставшиеся этапы](IMPLEMENTATION_PLAN.md)

Для плеера установите VLC 3 x64. Для обновления движка используйте «Обновить GigaAM»
или `.\Transcriber\update_gigaam.ps1`. При первом распознавании выбранной моделью
может потребоваться интернет. Веса, базы и конфигурация не входят в Git.
Прежние реализации Whisper перенесены пользователем в архив.

Описание прежней версии приложения, сохранённой в корне репозитория: [LEGACY_REMOTE_README.md](LEGACY_REMOTE_README.md).
