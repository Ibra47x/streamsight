"""FFmpeg input arguments for each kind of source. Only options every FFmpeg build accepts."""
from config import DEFAULTS
from ingest import input_args


def src(**kw):
    s = dict(DEFAULTS["source"])
    s.update(kw)
    return s


def test_rtmp_listen():
    a = input_args(src(mode="listen", protocol="rtmp", port=1935, app="live", key="stream"))
    assert a[-4:] == ["-listen", "1", "-i", "rtmp://0.0.0.0:1935/live/stream"]


def test_srt_listen():
    assert input_args(src(mode="listen", protocol="srt", port=9000))[-1].startswith("srt://0.0.0.0:9000?mode=listener")


def test_rtsp_pull_uses_tcp():
    a = input_args(src(mode="pull", url="rtsp://10.0.0.5:557/stream_tcp.sdp"))
    assert a[a.index("-rtsp_transport") + 1] == "tcp"
    assert a[-1] == "rtsp://10.0.0.5:557/stream_tcp.sdp"


def test_hls_pull_is_paced():
    a = input_args(src(mode="pull", url="http://10.0.0.5/streams/4/hls/stream.m3u8"))
    assert "-re" in a and "-live_start_index" in a


def test_no_protocol_specific_timeouts():
    # rw_timeout / stimeout / timeout differ per protocol and FFmpeg build; an unknown one aborts the input
    for url in ("rtsp://h/x", "http://h/x.ts", "http://h/x.flv", "srt://h:9000", "rtmp://h/live/k"):
        a = input_args(src(mode="pull", url=url))
        assert not {"-rw_timeout", "-stimeout", "-timeout"} & set(a), url
