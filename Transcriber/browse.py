"""Paged catalog presentation. Filter input is never interpolated into SQL."""
from datetime import datetime
import tkinter as tk
from tkinter import ttk
from reading import clock

STATES = {"queued":"В очереди","running":"Обработка","done":"Готово",
          "error":"Ошибка","interrupted":"Прервано","cancelled":"Отменено"}
PAGE = 100
FILTERS = ("Папка","Тег","Спикер","Статус","Дата от","Дата до","Минут от","Минут до")


def page(db, filters, query, sort, number):
    if sort.removesuffix(" desc") not in {"title","state","size","stamp","duration"}:
        raise ValueError("Недопустимый столбец")
    criteria = []
    params = []
    for field,col in zip(FILTERS,("root","tags","speaker","status","stamp","stamp","duration","duration")):
        val = filters.get(field,"").strip()
        if not val:
            continue
        if col in ("stamp","duration"):
            upper = field.endswith("до")
            if col=="stamp":
                from datetime import timedelta
                value = datetime.fromisoformat(val)+timedelta(days=int(upper))
                params.append(int(value.timestamp()*1e9))
                criteria.append("stamp<?" if upper else "stamp>=?")
            else:
                params.append(float(val.replace(",","."))*60)
                criteria.append("duration<=?" if upper else "duration>=?")
        elif col=="speaker":
            criteria.append("exists(select 1 from segments where file=v.id and instr(fold(speaker),?))")
            params.append(val.casefold())
        else:
            criteria.append(f"instr(fold({col}),?)")
            params.append(val.casefold())
    if filters.get("star"):
        criteria.append("star=1")
    if query:
        criteria.append("instr(fold(coalesce(title,'')||' '||coalesce(status,'')||' '||coalesce(tags,'')||' '||coalesce(path,'')),?)")
        params.append(query.casefold())
    db.create_function("fold",1,lambda s:(s or "").casefold().replace("ё","е"))
    db.create_function("label",1,lambda s:STATES.get(s,s))
    params = [x.replace("ё","е") if isinstance(x,str) else x for x in params]
    sql = """with v as (select f.id,f.title,f.tags,f.root,f.path,f.stamp,f.duration,f.size,f.star,
          f.state,f.rev,f.probe_error,count(nullif(f.digest,'')) over(partition by f.digest) copies,
          label(case when f.state in ('Изменён','Недоступен') then f.state
          when j.state in ('running','queued','error','interrupted') then j.state
          when f.probe_error is not null then 'Ошибка аудио' else f.state end) status
          from files f left join jobs j on j.id=(select max(id) from jobs where file=f.id))
          select *,count(*) over() matches from v where """ + (" and ".join(criteria) or "1")
    rows = db.execute(sql+" order by "+sort.replace("state","status")+",id limit ? offset ?",(*params,PAGE,number*PAGE)).fetchall()
    if not rows and number:
        return page(db,filters,query,sort,0)
    return rows,number


def statistics(db):
    n,ready,seconds,done,unknown,size,errors = db.execute("""select count(*),sum(rev>0),sum(duration),
        sum(case when rev>0 then duration end),sum(duration is null),sum(size),
        sum(probe_error is not null or state='Недоступен') from files""").fetchone()
    queue,estimate,missing = db.execute("""with rates as (
        select stage,model,device,sum(elapsed)/sum(f.duration) rate from jobs join files f on file=f.id
        where jobs.state='done' and elapsed>0 and duration>0 group by stage,model,device)
        select count(*),sum(duration*rate),sum(duration is null or rate is null) from jobs
        join files f on file=f.id left join rates using(stage,model,device)
        where jobs.state in ('queued','running')""").fetchone()
    left = (seconds or 0)-(done or 0)
    eta = "нет замера" if missing else clock(estimate or 0)
    storage = f"{(size or 0)/2**20:.1f} МБ" if (size or 0)<2**30 else f"{size/2**30:.2f} ГБ"
    return (f"Всего {n}    С текстом {ready or 0}    Без текста {n-(ready or 0)}    Ошибки файлов {errors or 0}\n"
            f"Аудио {clock(seconds or 0)}    Без текста {clock(left)}    {storage}\n"
            f"Очередь {queue}    Оценка {eta}    Без длительности {unknown or 0}")


def theme(app):
    dark = app.dark.get()
    bg,fg,card,accent,active = (("#182230","#e0e9f4","#243246","#91d5ff","#344d68") if dark else
                              ("#eff3f9","#193854","#ffffff","#186b8d","#d2e9ff"))
    style = ttk.Style(app)
    style.configure(".",background=bg,foreground=fg,fieldbackground=card,
                    bordercolor=active,lightcolor=bg,darkcolor=bg,troughcolor=active)
    for cls in ("TButton","Treeview","TEntry","TCombobox","TSpinbox","Treeview.Heading"):
        style.configure(cls,background=card,fieldbackground=card,foreground=fg,insertcolor=fg)
    for cls in ("TButton","TCheckbutton","Treeview.Heading"):
        style.map(cls,background=[("active",active)])
    style.map("TNotebook.Tab",background=[("selected",card),("active",active)])
    style.map("TCombobox",fieldbackground=[("readonly",card)],foreground=[("readonly",fg)])
    app.configure(bg=bg)
    app.option_add("*Text.background",card)
    app.option_add("*Text.foreground",fg)
    app.option_add("*TCombobox*Listbox.background",card)
    app.option_add("*TCombobox*Listbox.foreground",fg)
    for text in (app.text,app.summary):
        text.configure(background=card,foreground=fg,insertbackground=fg,relief="flat")
    app.text.tag_configure("speaker",foreground=accent)
    app.text.tag_configure("now",background=active,foreground=fg)
