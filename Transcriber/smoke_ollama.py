"""Manual real-model test on synthetic text, isolated loopback port."""
import subprocess
import time
import os
import assistant as ai
import catalog as cat

ai.PORT = 21437
env = dict(os.environ,OLLAMA_HOST=f"127.0.0.1:{ai.PORT}",OLLAMA_NO_CLOUD="1")
with subprocess.Popen(["ollama","serve"],env=env,stderr=subprocess.DEVNULL) as process:
    try:
        time.sleep(4)
        assert process.poll() is None
        db = cat.connect(":memory:")
        with db:
            db.execute("insert into files(path,title) values('demo','Демо')")
            cat.save(db,1,[(1,4,"Иван","Анна подготовит отчёт в пятницу."),(6,9,"Иван","Бюджет утверждён.")],"demo",0)
        for task,fid in [("Совещание. Найди поручения и решения",1),("Кто подготовит отчёт?",None)]:
            t = time.perf_counter()
            result = ai.analyze(db,"qwen2.5:14b",task,fid,embedding="multilingual-e5-small")
            print(result,time.perf_counter()-t,flush=True)
            if fid:
                assert any("Бюджет" in h[4] for h in result)
            assert result and any("Анна" in h[4] for h in result)
    finally:
        process.terminate()
