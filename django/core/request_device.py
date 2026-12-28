"""Which kind of device made the current request: iPhone/iPad, Android or computer.

Only the category is kept. The raw user agent is never stored.
"""
from contextvars import ContextVar

IOS = "ios"
ANDROID = "android"
DESKTOP = "desktop"

_current_device = ContextVar("applanner_request_device", default="")


def device_from_user_agent(user_agent):
    ua = (user_agent or "").lower()
    if not ua:
        return ""
    if any(word in ua for word in ("iphone", "ipad", "ipod")):
        return IOS
    if "android" in ua:
        return ANDROID
    if "mobile" in ua or "bot" in ua or "crawler" in ua or "spider" in ua:
        return ""
    if any(word in ua for word in ("windows nt", "macintosh", "mac os x", "x11", "linux", "cros")):
        return DESKTOP
    return ""


def current_device():
    return _current_device.get()


def bind(request):
    return _current_device.set(device_from_user_agent(request.META.get("HTTP_USER_AGENT", "")))


def reset(token):
    _current_device.reset(token)
