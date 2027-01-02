# -*- coding: utf-8 -*-
"""Android BGE 语义向量：纯 Python WordPiece 分词 + libsolotalk_ort.so（ONNX Runtime C API，ctypes 直调）。

PySide6 的 Android 绑定没有 QJniObject，无法走 onnxruntime-android 的 Java API；
改为用 NDK 编译一个十几 KB 的薄封装 native/ortshim.c → libsolotalk_ort.so，
链接 AAR 里解出的 libonnxruntime.so，ctypes 直接调用，进程内常驻 session。
"""
import ctypes
import math
import os

from .tokenizer import BertTokenizer
from .util import log

MAX_DIM = 2048


def _load_shim():
    errs = []
    try:
        # 先确保依赖库已加载（同目录 libonnxruntime.so，按 soname 查找）
        ctypes.CDLL("libonnxruntime.so", mode=ctypes.RTLD_GLOBAL)
    except Exception as e:
        errs.append("libonnxruntime: %r" % (e,))
    for name in ("libsolotalk_ort.so",):
        try:
            lib = ctypes.CDLL(name)
            lib.st_ort_init.argtypes = [ctypes.c_char_p]
            lib.st_ort_init.restype = ctypes.c_int
            lib.st_ort_embed.argtypes = [ctypes.POINTER(ctypes.c_int64), ctypes.c_int,
                                         ctypes.POINTER(ctypes.c_float), ctypes.c_int]
            lib.st_ort_embed.restype = ctypes.c_int
            lib.st_ort_last_error.restype = ctypes.c_char_p
            lib.st_ort_version.restype = ctypes.c_char_p
            return lib
        except OSError as e:
            errs.append("%s: %s" % (name, e))
    raise RuntimeError("libsolotalk_ort.so 加载失败: " + " | ".join(errs))


class AndroidBgeEmbedder(object):
    def __init__(self, model_dir):
        self.model_dir = model_dir
        self.model_path = os.path.join(model_dir, "model_optimized.onnx")
        if not os.path.isfile(self.model_path):
            raise FileNotFoundError("缺少 model_optimized.onnx: " + self.model_path)
        vocab = os.path.join(model_dir, "vocab.txt")
        if not os.path.isfile(vocab):
            raise FileNotFoundError("缺少 vocab.txt: " + vocab)
        self._lib = _load_shim()
        rc = self._lib.st_ort_init(self.model_path.encode("utf-8"))
        if rc != 0:
            raise RuntimeError("ORT 初始化失败: " + self._last_error())
        self.tok = BertTokenizer(vocab)
        self._cache = {}
        try:
            ver = self._lib.st_ort_version()
            ver = ver.decode("utf-8", "ignore") if ver else "?"
        except Exception:
            ver = "?"
        log("[ORT] AndroidBgeEmbedder 就绪 (ORTruntime %s): %s" % (ver, self.model_path))

    def _last_error(self):
        try:
            e = self._lib.st_ort_last_error()
            return e.decode("utf-8", "replace") if e else ""
        except Exception:
            return ""

    def _embed_one(self, text):
        ids = self.tok.encode(text)
        n = len(ids)
        if n <= 0:
            raise RuntimeError("分词结果为空")
        arr = (ctypes.c_int64 * n)(*ids)
        out = (ctypes.c_float * MAX_DIM)()
        dim = self._lib.st_ort_embed(arr, n, out, MAX_DIM)
        if dim <= 0:
            msg = "ORT embed 失败: " + self._last_error()
            log("[ORT] " + msg)
            raise RuntimeError(msg)
        vec = [float(out[i]) for i in range(dim)]
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed(self, documents, batch_size=16, **kwargs):
        if isinstance(documents, str):
            documents = [documents]
        for doc in documents:
            key = doc or ""
            vec = self._cache.get(key)
            if vec is None:
                vec = self._embed_one(key)
                if len(self._cache) < 600:
                    self._cache[key] = vec
            yield vec
