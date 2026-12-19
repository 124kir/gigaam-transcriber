"""Manual playback test. Plays a short official speech sample at low player volume."""
import ctypes as c
from pathlib import Path
import tempfile
import time
import subprocess
from player import Player, P

# VLC 3 libvlc_media_stats_t, all members are 32-bit ints/floats.
class Stats(c.Structure):
    _fields_ = [(name,c.c_int) for name in (
        "read_bytes input_bitrate demux_read_bytes demux_bitrate demux_corrupted demux_discontinuity "
        "decoded_video decoded_audio displayed_pictures lost_pictures played_abuffers lost_abuffers "
        "sent_packets sent_bytes send_bitrate").split()]


def check(path):
    player = Player()
    try:
        player.volume = 12
        player.open(str(path.resolve()),1)
        player.settings()
        player.play()
        get = player.dll.libvlc_media_player_get_media
        get.argtypes,get.restype = [P],P
        stats = player.dll.libvlc_media_get_stats
        stats.argtypes,stats.restype = [P,c.POINTER(Stats)],c.c_int
        info = Stats()
        for i in range(70):
            time.sleep(.05)
            player.tick()
            media = get(player.handle)
            if media:
                stats(media,c.byref(info))
                player.media_release(media)
            if player.position>1.8 and info.played_abuffers:
                break
        print(path.suffix,player.duration,round(player.position,2),info.decoded_audio,info.played_abuffers,info.lost_abuffers,flush=True)
        return player.position>1 and info.played_abuffers>0
    finally:
        player.close()


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=".archive") as tmp:
        ok = []
        for ext in ("wav","mp3","m4a","flac","ogg","opus","aac","mp4"):
            path = Path(tmp)/("Пример."+ext)
            subprocess.run(["ffmpeg","-v","error","-nostdin","-i",".archive/example.wav","-t","6",str(path)],check=True)
            ok.append(check(path))
        assert all(ok)
