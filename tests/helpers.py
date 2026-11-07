"""Shared builders for real audio files."""
import os
import time


def make_wav(path, lead_s, tone_s, trail_s, sr=22050):
    import numpy as np
    import soundfile as sf
    t = np.arange(int(tone_s * sr)) / sr
    x = np.concatenate([np.zeros(int(lead_s * sr)), 0.5 * np.sin(2 * np.pi * 440 * t),
                        np.zeros(int(trail_s * sr))])
    sf.write(str(path), x, sr)
    old = time.time() - 30
    os.utime(path, (old, old))


def tag_files(tmp_path):
    """Real MP3 + OGG files (soundfile encodes, mutagen writes the tags)."""
    import soundfile as sf
    from mutagen.id3 import ID3, TDRC, TIT2
    from mutagen.oggvorbis import OggVorbis
    src = tmp_path / "src.wav"
    make_wav(src, 0.2, 1.0, 0.2)
    data, sr = sf.read(str(src))
    out = {}
    mp3 = tmp_path / "t.mp3"
    sf.write(str(mp3), data, sr, format="MP3")
    tags = ID3()
    tags.add(TIT2(encoding=3, text="Poema"))
    tags.add(TDRC(encoding=3, text="1938-05-02"))
    tags.save(str(mp3))
    out["mp3"] = mp3
    ogg = tmp_path / "t.ogg"
    sf.write(str(ogg), data, sr, format="OGG", subtype="VORBIS")
    o = OggVorbis(str(ogg))
    o["title"], o["date"] = "Poema", "1938-05-02"
    o.save()
    out["ogg"] = ogg
    return out
