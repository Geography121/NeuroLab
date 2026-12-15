"""校验本地 MNI 152 2009a 对称模板的切片状态。"""

import re
from urllib.parse import urlencode

from django.urls import reverse


PLACES = {"free": "自由浏览", "callosum": "胼胝体", "pons": "脑桥", "cerebellum": "小脑"}
# 与 atlas.js 中体数据的尺寸和原点一致，单位为毫米。
BOUNDS = {"x": (-98, 98), "y": (-134, 98), "z": (-72, 116)}


def snapshot(query):
    place = query.get("place")
    cross = query.get("cross", "1")
    if place not in PLACES or cross not in ("0", "1"):
        raise ValueError
    state = dict(kind="atlas", place=place, title=PLACES[place], cross=int(cross))
    for axis, (low, high) in BOUNDS.items():
        value = query.get(axis, "")
        if not re.fullmatch(r"-?[0-9]{1,3}", value) or not low <= int(value) <= high:
            raise ValueError
        state[axis] = int(value)
    return state


def link(source):
    coords = urlencode({key: source[key] for key in ("x", "y", "z", "cross")})
    return f"{reverse('atlas')}#{source['place']}?{coords}"
