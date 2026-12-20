"""Frozen retrieval test. Never tune ranking on these rows."""
import ctypes
from statistics import median, mean
from time import perf_counter
import catalog
import semantic
from local_vectors import DEFAULT

CASES = """резервная линия|Резервная линия подключена в цехе.
щит управления|Щит управления опечатали.
северный причал|Закрываем северный причал на ремонт.
акт сверки|Акт сверки поступил вчера.
пожарная лестница|Пожарная лестница заржавела.
план эвакуации|Обновили план эвакуации.
склад топлива|Склад топлива перенесли.
Кто чинит лифты?|Подъёмники обслуживает подрядчик Вертикаль.
Как добраться до завода?|До проходной ходит автобус от метро.
Зачем утеплять стены?|Теплоизоляция снизит расходы на отопление.
Где оставить велосипед?|Стойка для двухколёсного транспорта у ворот.
Куда деть мусор?|Отходы вывозим на полигон.
Как защитить слух?|В цехе носите шумозащитные наушники.
Кто следит за чистотой?|Уборку поручили клининговой компании.
Что делать при возгорании?|В случае пожара покиньте помещение.
Кто обучает новичков?|Наставники проводят вводный инструктаж стажёров.
Куда сообщать об аварии?|При поломке звоните диспетчеру.
Смирнова|Смирнова примет материалы.
Быков|Чертежи проверяет Быков.
У Ковалёва|У Ковалёва есть печать.
Черных|Черных подписал смету.
Гусейнов|В командировку едет Гусейнов.
Зотова|Зотова ведёт журнал.
Шевченко|Шевченко отвечает за кран.
кавитация|При пуске насоса возникла кавитация.
дефектоскопия|Швам нужна дефектоскопия.
КИПиА|Отдел КИПиА ждёт датчики.
ПНР|Завтра начинаем ПНР.
рекуператор|Меняем рекуператор вентиляции.
дебиторская задолженность|Выросла дебиторская задолженность.
лизинг|Тягач купили в лизинг.
45000|На кабель дали 45000 рублей.
18 тонн|Грузоподъёмность 18 тонн.
договор 312|Договор 312 продлён.
7 процентов|Скидка составила 7 процентов.
какой объект 909|Объект 909 это мост.
24 вольта|Блок питания на 24 вольта.
12 мая|Инспекция назначена на 12 мая.
14 июня|Поставка ожидается 14 июня.
1 сентября|Смена графика с 1 сентября.
30 декабря|Инвентаризацию закончим 30 декабря.
2028 год|План на 2028 год согласован.
3 февраля|Собрание пройдёт 3 февраля.
Какие проблемы у насоса?|Насос течёт.|Насос сильно вибрирует.
Какие работы на крыше?|На крыше меняют шифер.|На крыше ставят антенну.
Кто отвечает за охрану?|Охрану днём ведёт Ильин.|За охрану ночью отвечает Громов.
Что нужно лаборатории?|Лаборатории нужны колбы.|Лаборатории нужен микроскоп.
Какие нужны перчатки?|Для сварки нужны кожаные перчатки.|Для мойки нужны резиновые перчатки.
Курс юаня
Цена билета в театр
Кто выиграл чемпионат
Глубина Байкала
Рецепт ухи
Дата запуска спутника""".splitlines()


def peak():
    buf = (ctypes.c_size_t*12)()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),buf,ctypes.sizeof(buf)):
        raise OSError()
    return round(buf[1]/2**20,1)


def run():
    db = catalog.connect(":memory:")
    cases = []
    docs = []
    with db:
        for i,line in enumerate(CASES):
            q,*texts = line.split("|")
            targets = set()
            for body in texts:
                docs.append(body)
                n = len(docs)
                db.execute("insert into files(id,title) values(?,?)",(n,str(n)))
                catalog.save(db,n,[(0,1,"",body)],"fixture",0)
                targets.add(n)
            if q=="Какие проблемы у насоса?":
                targets.add(docs.index("При пуске насоса возникла кавитация.")+1)
            cases.append((('"'+q+'"') if i<7 else q,targets))
    for mode in ("fts","e5","hybrid"):
        if mode=="e5":
            semantic.build(db,DEFAULT)
        scores, times, negatives = [],[],[]
        for q,targets in cases:
            start = perf_counter()
            hits = [] if mode=="e5" else catalog.search(db,q,morph=True,any_word=True)
            if mode!="fts":
                hits = semantic.hybrid(db,q,hits,DEFAULT,10)
            times.append(1000*(perf_counter()-start))
            ids = [r["file"] for r in hits[:10]]
            if targets:
                ranks = [i for i,n in enumerate(ids,1) if n in targets]
                scores.append([sum(i<=k for i in ranks)/len(targets) for k in (1,3,10)]+[1/min(ranks) if ranks else 0])
            else:
                negatives.append(bool(ids))
        print(mode,len(scores),[round(mean(col),4) for col in zip(*scores)],sum(negatives),median(times),peak(),flush=True)
    for count in (10000,100000,150000):
        start = perf_counter()
        with db:
            db.execute("insert into files(id,title) values(?,?)",(count,"load"))
            size = count-db.execute("select count(*) from segments").fetchone()[0]
            catalog.save(db,count,[(i,i+1,"",docs[i%len(docs)]) for i in range(size)],"load",0)
            db.execute("""insert into vectors select s.id,v.model,v.data from segments s
                join vectors v on v.segment=1+(s.id-1)%? where s.file=?""",(len(docs),count))
        elapsed = perf_counter()-start
        times = []
        for q,_ in cases[:15]:
            start = perf_counter()
            assert len(semantic.hybrid(db,q,[],DEFAULT,10))==10
            times.append(1000*(perf_counter()-start))
        print(count,elapsed,median(times),max(times),peak(),flush=True)


if __name__=="__main__":
    run()
