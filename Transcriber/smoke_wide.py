"""Local two-source review smoke. No archive or remote inference."""
import os
import subprocess
import sys
import time
import assistant
import catalog


def run(model):
    assistant.PORT = 21437
    env = dict(os.environ,OLLAMA_HOST=f"127.0.0.1:{assistant.PORT}",OLLAMA_NO_CLOUD="1")
    with subprocess.Popen(["ollama","serve"],env=env,stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as process:
        try:
            time.sleep(4)
            assert process.poll() is None
            db = catalog.connect(":memory:")
            with db:
                for i,text in enumerate(["Срок поставки по договору 45 утвердили на 10 мая.",
                                         "Срок поставки по договору 45 перенесли на 20 мая."],1):
                    db.execute("insert into files(id,title) values(?,?)",(i,f"Встреча {i}"))
                    db.execute("insert into prefs values(?,?)",(f"recorded:{i}",f"2026-04-0{i}"))
                    rows = [(0,2,"Анна",text)]
                    if i==1:
                        rows += [(k,k+1,"Иван","Проверим звук.") for k in range(3,32)]
                    catalog.save(db,i,rows,"fixture",0)
            report = []
            start = time.perf_counter()
            hits = assistant.analyze(db,model,"Найди все сроки поставки по договору 45 и изменения сроков.",
                                     scope={"start":"2026-04-01","end":"2026-04-30"},report=report,progress=print)
            print(report,hits,time.perf_counter()-start,flush=True)
            assert all(any(h[0]==i and date in h[4] for h in hits)
                       for i,date in [(1,"10 мая"),(2,"20 мая")])
        finally:
            process.terminate()


if __name__=="__main__":
    run(sys.argv[1] if len(sys.argv)>1 else 'qwen2.5:14b')
