# -*- coding: utf-8 -*-
"""Android 端桥接：麦克风运行时权限（Qt 6.5+ QPermission API）与设备信息。

PySide6 6.12 的 Android 绑定不导出 QJniObject，因此这里不依赖 JNI：
- 权限：QCoreApplication.checkPermission / requestPermission(QMicrophonePermission())
- 语义评分：不再走 onnxruntime Java API，改由 mobile/ort_embedder.py 用 ctypes 直调
  libsolotalk_ort.so（ONNX Runtime C API）。
"""
from .util import log

try:
    from PySide6.QtCore import QCoreApplication, QMicrophonePermission
except Exception as _e:  # 桌面/非 Android 环境
    QCoreApplication = None
    QMicrophonePermission = None
    log("Qt 权限 API 不可用: %r" % (_e,))

_perm = None
try:
    if QMicrophonePermission is not None:
        _perm = QMicrophonePermission()
except Exception as _e:
    log("创建 QMicrophonePermission 失败: %r" % (_e,))


def _granted(st):
    s = str(st)
    return ("Granted" in s) and ("Denied" not in s)


def _app():
    try:
        return QCoreApplication.instance()
    except Exception:
        return None


def has_record_permission():
    """True=已授权，False=未授权/被拒绝，None=当前环境无法判断。"""
    app = _app()
    if app is None or _perm is None:
        return None
    for target in (app, QCoreApplication):
        try:
            return _granted(target.checkPermission(_perm))
        except TypeError:
            continue
        except Exception as e:
            log("checkPermission 异常: %r" % (e,))
            return None
    return None


def request_record_permission(callback=None):
    """弹出系统麦克风授权对话框；结果异步到 callback(granted) 与 has_record_permission()。"""
    app = _app()
    if app is None or _perm is None:
        return False

    def _cb(p):
        ok = _granted(p)
        log("[PERM] 授权结果: %s" % (p,))
        if callback is not None:
            try:
                callback(ok)
            except Exception as e:
                log("[PERM] callback 异常: %r" % (e,))

    for target in (app, QCoreApplication):
        try:
            target.requestPermission(_perm, _cb)
            return True
        except TypeError as e:
            log("requestPermission TypeError: %r" % (e,))
            continue
        except Exception as e:
            log("requestPermission(%r) 异常: %r" % (_perm, e))
            return False
    return False


def native_library_dir():
    return ""


def apk_path():
    return ""


def device_info():
    try:
        from PySide6.QtCore import QSysInfo
        name = QSysInfo.prettyProductName() or ""
        arch = QSysInfo.currentCpuArchitecture() or ""
        s = " ".join(x for x in (name.strip(), arch.strip()) if x)
        return s or "Android"
    except Exception:
        return "Android"
