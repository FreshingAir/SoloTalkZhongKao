# -*- coding: utf-8 -*-
"""运行环境自检/解压、题目包与历史记录读写。"""
import datetime
import json
import os
import shutil
import zipfile

from .util import log

VOSK_DIR = "vosk-model-small-en-us-0.15"
BGE_DIR = "bge-small-en-v1.5"


def _safe_extract(zf, dest):
    dest_abs = os.path.abspath(dest)
    for info in zf.infolist():
        name = info.filename
        target = os.path.abspath(os.path.join(dest_abs, name))
        if not target.startswith(dest_abs + os.sep) and target != dest_abs:
            continue
        if name.endswith("/"):
            os.makedirs(target, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)


def _extract_zip(zip_path, dest, marker=".extracted"):
    mk = os.path.join(dest, marker)
    if os.path.exists(mk) and os.listdir(dest):
        return False
    if os.path.isdir(dest):
        shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest, exist_ok=True)
    log("[STORE] 解压 %s -> %s" % (zip_path, dest))
    with zipfile.ZipFile(zip_path) as zf:
        _safe_extract(zf, dest)
    with open(mk, "w") as f:
        f.write("ok")
    return True


def extract_solo(solo_path, pkg_dir):
    mk = os.path.join(pkg_dir, ".extracted")
    if os.path.exists(mk):
        return False
    if os.path.isdir(pkg_dir):
        shutil.rmtree(pkg_dir, ignore_errors=True)
    os.makedirs(pkg_dir, exist_ok=True)
    with zipfile.ZipFile(solo_path) as zf:
        _safe_extract(zf, pkg_dir)
    with open(mk, "w") as f:
        f.write("ok")
    return True


def ensure_runtime(root, progress=None):
    """创建运行目录、首次解压模型/示例题库。progress(str) 用于界面提示。"""
    res = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources")
    models = os.path.join(root, "models")
    pkgs = os.path.join(root, "packages")
    os.makedirs(models, exist_ok=True)
    os.makedirs(pkgs, exist_ok=True)
    os.makedirs(os.path.join(root, "history"), exist_ok=True)
    os.makedirs(os.path.join(root, "recordings"), exist_ok=True)

    def step(msg):
        log("[BOOT] " + msg)
        if progress:
            try:
                progress(msg)
            except Exception:
                pass

    # 1) Vosk 模型
    vosk_dst = os.path.join(models, VOSK_DIR)
    if not os.path.exists(os.path.join(vosk_dst, ".extracted")):
        step("首次启动：解压语音识别模型…")
        _extract_zip(os.path.join(res, "vosk-model.zip"), vosk_dst)
    # 2) BGE 语义模型
    bge_dst = os.path.join(models, BGE_DIR)
    if not os.path.exists(os.path.join(bge_dst, ".extracted")):
        step("首次启动：解压语义评分模型…")
        _extract_zip(os.path.join(res, "bge.zip"), bge_dst)
    # 3) 示例题目包
    src_pkgs = os.path.join(res, "packages")
    if os.path.isdir(src_pkgs):
        for fn in sorted(os.listdir(src_pkgs)):
            if not fn.lower().endswith(".solo"):
                continue
            stem = os.path.splitext(fn)[0]
            dst = os.path.join(pkgs, stem)
            if not os.path.exists(os.path.join(dst, ".extracted")):
                step("首次启动：解压示例题目…")
                extract_solo(os.path.join(src_pkgs, fn), dst)
    # 4) 用户自行放入 <root>/packages/*.solo 的题目包
    for fn in sorted(os.listdir(pkgs)):
        p = os.path.join(pkgs, fn)
        if os.path.isfile(p) and fn.lower().endswith(".solo"):
            stem = os.path.splitext(fn)[0]
            dst = os.path.join(pkgs, stem)
            try:
                extract_solo(p, dst)
            except Exception as e:
                log("[STORE] 解压题目包失败 %s: %r" % (fn, e))
    step("准备完成")


def list_packages(root):
    pkgs_dir = os.path.join(root, "packages")
    out = []
    if not os.path.isdir(pkgs_dir):
        return out
    for name in sorted(os.listdir(pkgs_dir)):
        d = os.path.join(pkgs_dir, name)
        dj = os.path.join(d, "data.json")
        if os.path.isfile(dj):
            title = name
            try:
                with open(dj, "r", encoding="utf-8") as f:
                    data = json.load(f)
                title = (data.get("meta") or {}).get("name") or name
            except Exception:
                pass
            out.append({"dir": d, "data_json": dj, "name": title, "folder": name})
    return out


def load_package(pkg_dir):
    from solotalk.models import SoloPackage
    dj = os.path.join(pkg_dir, "data.json")
    with open(dj, "r", encoding="utf-8") as f:
        data = json.load(f)
    pkg = SoloPackage()
    pkg.from_dict(data, base_dir=pkg_dir)
    return pkg


def save_history(root, history):
    hdir = os.path.join(root, "history")
    os.makedirs(hdir, exist_ok=True)
    fname = "history_%s.json" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(hdir, fname)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=1, ensure_ascii=False, default=str)
    return path


def list_history(root):
    hdir = os.path.join(root, "history")
    out = []
    if not os.path.isdir(hdir):
        return out
    for fn in sorted(os.listdir(hdir), reverse=True):
        if not fn.startswith("history_") or not fn.endswith(".json"):
            continue
        p = os.path.join(hdir, fn)
        try:
            with open(p, "r", encoding="utf-8") as f:
                rec = json.load(f)
            out.append({"path": p, "record": rec, "file": fn})
        except Exception as e:
            log("[STORE] 读取历史失败 %s: %r" % (fn, e))
    out.sort(key=lambda x: x["record"].get("timestamp", ""), reverse=True)
    return out


def delete_history(path):
    try:
        os.remove(path)
        return True
    except Exception:
        return False
