"""Opt-in desktop smoke, synthetic data only."""
import tempfile
import wave
from pathlib import Path
from library import Library, cat

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    with wave.open(str(root/"Планёрка.wav"),"wb") as w:
        w.setparams((1,2,16000,0,"NONE",""))
        w.writeframes(bytes(32000*30))
    folder = root/"gigaam_Планёрка_2026-01-02_10-10-10"
    folder.mkdir()
    (folder/"Планёрка_transcript.txt").write_text(
        "SPEAKER_01 [0.2-5s] Обсудим сроки проекта.\nSPEAKER_02 [7-10s] Отчёт подготовлю в пятницу.",encoding="utf8")
    app = Library(root/"demo.db")
    cat.scan(app.db,root)
    app.refresh()
    app.show(1)
    app.update()
    assert len(app.items)==2
    app.close()
