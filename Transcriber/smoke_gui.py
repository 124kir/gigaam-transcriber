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
    import time
    try:
        hit = cat.search(app.db,"отчёт")[0]
        app.go(hit["file"],hit["a"])
        for _ in range(25):
            app.update()
            time.sleep(.08)
        print(app.status.get(),app.player.position,app.player.duration,app.focused)
        assert 7<=app.player.position<10 and app.focused==1
        app.control("pause")
        app.speed.set("1.5")
        app.update()
        from PIL import ImageGrab
        x,y = app.winfo_rootx(),app.winfo_rooty()
        ImageGrab.grab((x,y,x+app.winfo_width(),y+app.winfo_height()),all_screens=True).save(".archive/smoke.png")
    finally:
        app.close()
