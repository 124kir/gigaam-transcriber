"""Small binding to the installed Windows VLC 3 runtime."""
import ctypes as c
from pathlib import Path
import os

P,I,L,F,S = c.c_void_p,c.c_int,c.c_longlong,c.c_float,c.c_char_p


class Player:
    def __init__(self):
        root = Path(os.environ["ProgramFiles"])/"VideoLAN"/"VLC"
        self.directory = os.add_dll_directory(str(root))
        dll = self.dll = c.CDLL(str(root/"libvlc.dll"))
        for key,ret,args in (
            ("new",P,[I,P]),("release",None,[P]),("media_new_path",P,[P,S]),
            ("media_release",None,[P]),("media_player_new",P,[P]),
            ("media_player_release",None,[P]),("media_player_set_media",None,[P,P]),
            ("media_player_play",I,[P]),("media_player_set_pause",None,[P,I]),
            ("media_player_stop",None,[P]),("media_player_get_time",L,[P]),
            ("media_player_get_length",L,[P]),("media_player_set_time",None,[P,L]),
            ("media_player_set_rate",I,[P,F]),("audio_set_volume",I,[P,I]),
            ("media_player_get_state",I,[P])):
            fn = getattr(dll,"libvlc_"+key)
            fn.argtypes,fn.restype = args,ret
            setattr(self,key,fn)
        args = (S*3)(b"--no-video",b"--no-metadata-network-access",b"--no-media-library")
        self.ctx = self.new(len(args),args)
        if not self.ctx:
            raise RuntimeError("Не удалось запустить VLC")
        self.handle = self.media_player_new(self.ctx)
        if not self.handle:
            self.release(self.ctx)
            raise RuntimeError("Недоступен плеер VLC")
        self.pending = None
        self.position = self.duration = 0
        self.rate = 1.
        self.volume = 75

    def open(self,path,position):
        self.media_player_stop(self.handle)
        media = self.media_new_path(self.ctx,path.encode("utf8"))
        if not media:
            raise ValueError("Ошибка чтения файла")
        self.media_player_set_media(self.handle,media)
        self.media_release(media)
        self.position = self.pending = position
        self.duration = 0

    def play(self):
        if self.media_player_play(self.handle)<0:
            raise RuntimeError("Не удалось начать воспроизведение")

    def seek(self,seconds):
        self.position = max(0,min(self.duration or seconds,seconds))
        self.pending = self.position

    def tick(self):
        state = self.media_player_get_state(self.handle)
        if state==7:
            raise RuntimeError("VLC не смог открыть запись")
        if state in (3,4):
            self.duration = max(0,self.media_player_get_length(self.handle)/1000)
            if self.pending is not None and self.duration:
                self.media_player_set_time(self.handle,int(self.pending*1000))
                self.pending = None
                self.settings()
            elif self.pending is None:
                self.position = max(0,self.media_player_get_time(self.handle)/1000)
        elif state==6:
            self.stop()

    def settings(self):
        self.audio_set_volume(self.handle,self.volume)
        if self.media_player_set_rate(self.handle,self.rate)<0:
            raise ValueError("Скорость недоступна")

    def pause(self):
        self.media_player_set_pause(self.handle,1)

    def stop(self):
        self.media_player_stop(self.handle)
        self.seek(0)

    def close(self):
        self.media_player_stop(self.handle)
        self.media_player_release(self.handle)
        self.release(self.ctx)
        self.directory.close()


def active(items,pos):
    return next((i for i,(a,b,_,_) in enumerate(items) if a is not None and a<=pos<b),None)
