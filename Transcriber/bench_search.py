"""Fixed Russian retrieval fixture, each question targets the matching row."""
import sys
import time
from statistics import median
import catalog

PAIRS = [
    ("Где будем работать после переезда?", "Новый офис разместится рядом с вокзалом на Садовой."),
    ("Кто оплатит поездку?", "Командировочные расходы берёт на себя заказчик."),
    ("Когда можно уйти в отпуск?", "Летний отдых сотрудников разрешён начиная с июля."),
    ("Почему покупатель недоволен?", "Клиент пожаловался на грубость курьера."),
    ("Что с зарплатой?", "Оклад инженеров повысим на десять процентов."),
    ("Как попасть в здание?", "У охраны на входе предъявите пропуск."),
    ("Как решат нехватку людей?", "Планируем нанять ещё троих разработчиков."),
    ("Что делать при потере пароля?", "Для восстановления доступа обратитесь в службу поддержки."),
    ("Когда привезут товар?", "Доставка партии ожидается к пятнице."),
    ("Чем вызвана задержка релиза?", "Запуск отложили из-за ошибок в тестах."),
    ("Где сохранять копии документов?", "Архив файлов разместим на резервном сервере."),
    ("Кто согласует бюджет?", "Финансовый план утверждает директор."),
    ("Где пообедать?", "Столовая находится на первом этаже."),
    ("Почему сломалась машина?", "У автомобиля отказал двигатель из-за перегрева."),
    ("Как сократить затраты?", "Для экономии откажемся от дорогой аренды."),
    ("Как связаться с коллегами из дома?", "Удалённые сотрудники общаются в корпоративном чате."),
    ("Кому поручили отчёт?", "Отчёт подготовит Ольга."),
    ("Когда состоится совещание?", "Совещание переносится на понедельник."),
    ("Где ключи?", "Ключи оставили у секретаря."),
    ("Как оплатить счёт?", "Счёт нужно оплатить банковским переводом."),
]


def bench(model):
    import semantic
    db = catalog.connect(":memory:")
    with db:
        db.execute("insert into files(id,title) values(1,'Демо')")
        catalog.save(db,1,[(i,i+1,"",s) for i,(_,s) in enumerate(PAIRS)],"fixture",0)
    start = time.perf_counter()
    semantic.build(db,model)
    print(model,"index",round(time.perf_counter()-start,3),flush=True)
    scores = [[],[],[]]
    times = []
    for i,(query,_) in enumerate(PAIRS,1):
        hits = catalog.search(db,query,morph=True,any_word=True)
        start = time.perf_counter()
        vectors = semantic.hybrid(db,query,[],model,5)
        times.append((time.perf_counter()-start)*1000)
        hybrid = semantic.hybrid(db,query,hits,model,5)
        for group,rows in zip(scores,(hits,vectors,hybrid)):
            group.append(next((k for k,r in enumerate(rows,1) if r["id"]==i),999))
    print("median ms",round(median(times),2),"max",round(max(times),2))
    for label,group in zip(["FTS","vectors","hybrid"],scores):
        print(label,"top1",group.count(1),"top3",sum(n<=3 for n in group),"misses",[i+1 for i,n in enumerate(group) if n>3])
    db.close()


if __name__=="__main__":
    bench(sys.argv[1])
