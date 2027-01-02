# -*- coding: utf-8 -*-
"""BGE 语义相似度（可选增强）。

除 Part A 模仿朗读外，Part B 听选信息 / 回答问题、Part C 信息转述 / 询问信息
均按开放题批改，优先用 bge-small-en-v1.5 计算语义相似度，比词面 Jaccard 更能容忍
同义表达；模型或依赖缺失时静默回退，分制口径不变。

模型放置（exe 同级 / 源码同级 / PyInstaller 的 _internal 下均可）::

    bge-small-en-v1.5/
        model_optimized.onnx      ← 必需（可由 onnx/model.onnx 自动复制）
        tokenizer.json / config.json / ...

未随包分发时不影响使用，只是回退到 Jaccard / 关键词覆盖。
"""

import json
import math
import os
import shutil
import sys

from .paths import resolve_model_dir

MODEL_DIR_NAME = "bge-small-en-v1.5"
# 要点命中阈值：语义相似度（归一化到 0~1）达到该值算命中
KEY_POINT_THRESHOLD = 0.80

_embedder = None
_initialized = False


def _prepare_model_files(model_dir):
    """补齐 fastembed 不同版本约定的 ONNX 文件名，返回是否至少有可用的 onnx。"""
    onnx_src = os.path.join(model_dir, "onnx", "model.onnx")
    plan = [
        ("model_optimized.onnx", onnx_src),
        ("model.onnx", onnx_src),
        ("model.onnx", os.path.join(model_dir, "model_optimized.onnx")),
    ]
    for dst_name, src in plan:
        dst = os.path.join(model_dir, dst_name)
        if not os.path.isfile(dst) and os.path.isfile(src):
            try:
                shutil.copy2(src, dst)
                print(f"[BGE] 已生成 {dst_name}")
            except Exception as e:
                print(f"[BGE] 复制 {dst_name} 失败: {e}")
    return any(os.path.isfile(os.path.join(model_dir, name))
               for name in ("model.onnx", "model_optimized.onnx"))


class _LocalBgeEmbedder:
    """不依赖 fastembed：直接用 onnxruntime + tokenizers 跑 bge-small-en-v1.5。

    Win7 版只能钉 onnxruntime 1.14.1（1.15+ 导入 Win8+ API），而 fastembed 0.4.x 要求
    onnxruntime>=1.17，且它依赖的 tokenizers 0.20 / py-rust-stemmers 在 Win7 上也加载不了
    （导入 WaitOnAddress），所以 Win7 构建不装 fastembed，走这里的精简实现：
    与 fastembed 的 OnnxTextEmbedding 一致（BERT 分词 + CLS pooling + L2 归一化）。
    """

    def __init__(self, model_dir):
        import onnxruntime as ort
        from tokenizers import AddedToken, Tokenizer

        onnx_path = None
        for name in ("model_optimized.onnx", "model.onnx"):
            p = os.path.join(model_dir, name)
            if os.path.isfile(p):
                onnx_path = p
                break
        if not onnx_path:
            raise FileNotFoundError("缺少 model_optimized.onnx / model.onnx")

        with open(os.path.join(model_dir, "config.json"), "r", encoding="utf-8") as f:
            config = json.load(f)
        tcfg = {}
        tcfg_path = os.path.join(model_dir, "tokenizer_config.json")
        if os.path.isfile(tcfg_path):
            with open(tcfg_path, "r", encoding="utf-8") as f:
                tcfg = json.load(f)
        max_ctx = min(int(tcfg.get("model_max_length", 512) or 512),
                      int(tcfg.get("max_length", 512) or 512))
        tokenizer = Tokenizer.from_file(os.path.join(model_dir, "tokenizer.json"))
        tokenizer.enable_truncation(max_length=max_ctx)
        tokenizer.enable_padding(pad_id=int(config.get("pad_token_id", 0) or 0),
                                 pad_token=tcfg.get("pad_token", "[PAD]"))
        smap_path = os.path.join(model_dir, "special_tokens_map.json")
        if os.path.isfile(smap_path):
            with open(smap_path, "r", encoding="utf-8") as f:
                smap = json.load(f)
            for tok in smap.values():
                try:
                    if isinstance(tok, str):
                        tokenizer.add_special_tokens([tok])
                    elif isinstance(tok, dict):
                        tokenizer.add_special_tokens([AddedToken(**tok)])
                except Exception:
                    pass

        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._sess = ort.InferenceSession(
            onnx_path, providers=["CPUExecutionProvider"], sess_options=so)
        self._input_names = {i.name for i in self._sess.get_inputs()}
        self._tokenizer = tokenizer

    def embed(self, documents, batch_size=16, **kwargs):
        import numpy as np

        if isinstance(documents, str):
            documents = [documents]
        docs = list(documents)
        for start in range(0, len(docs), batch_size):
            enc = self._tokenizer.encode_batch(docs[start:start + batch_size])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids}
            if "attention_mask" in self._input_names:
                feed["attention_mask"] = mask
            if "token_type_ids" in self._input_names:
                feed["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
            out = self._sess.run(None, feed)[0]
            cls = np.asarray(out)[:, 0, :].astype(np.float32)
            norms = np.linalg.norm(cls, axis=1, keepdims=True)
            cls = cls / np.maximum(norms, 1e-12)
            for vec in cls:
                yield vec


def get_bge_model():
    """懒加载单例；不可用时返回 None，并把结论缓存下来避免重复探测。"""
    global _embedder, _initialized
    if _initialized:
        return _embedder
    _initialized = True

    model_dir = resolve_model_dir(MODEL_DIR_NAME)
    print(f"[BGE] 模型目录: {model_dir}")
    if not os.path.isdir(model_dir):
        print("[BGE] 未找到模型目录，回退 Jaccard/关键词覆盖")
        return None
    if not _prepare_model_files(model_dir):
        print("[BGE] 缺少 ONNX 模型文件，回退 Jaccard/关键词覆盖")
        return None

    embedder = None
    last_error = None
    if sys.platform == "android":
        try:
            from mobile.ort_embedder import AndroidBgeEmbedder
            embedder = AndroidBgeEmbedder(model_dir)
            list(embedder.embed(["warmup"]))
            print("[BGE] Android onnxruntime(JNI) 后端加载成功")
        except Exception as e:
            print(f"[BGE] Android ORT 后端加载失败，回退 Jaccard/关键词覆盖: {e}")
            embedder = None
    try:
        from fastembed import TextEmbedding
    except Exception as e:
        print(f"[BGE] fastembed 不可用，改用本地 onnxruntime 实现: {e}")
    else:
        # 只读本地模型，运行期不联网
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        # 不同 fastembed 版本的本地模型入口不同，逐个尝试，成功即用
        candidates = [
            dict(model_name="BAAI/bge-small-en-v1.5",
                 specific_model_path=model_dir, local_files_only=True),
            dict(model_name="BAAI/bge-small-en-v1.5",
                 cache_dir=os.path.dirname(model_dir), local_files_only=True),
            dict(model_name=model_dir, local_files_only=True),
        ]
        for kwargs in candidates:
            try:
                embedder = TextEmbedding(**kwargs)
                list(embedder.embed(["warmup"]))
                break
            except Exception as e:
                last_error = e
                embedder = None
        if embedder is None:
            print(f"[BGE] fastembed 加载模型失败，改用本地 onnxruntime 实现: {last_error}")

    if embedder is None and sys.platform != "android":
        try:
            embedder = _LocalBgeEmbedder(model_dir)
            list(embedder.embed(["warmup"]))
        except Exception as e:
            print(f"[BGE] 模型加载失败，回退 Jaccard/关键词覆盖: {e}")
            embedder = None

    if embedder is not None:
        _embedder = embedder
        print("[BGE] 模型加载成功，开放题将使用语义相似度")
    return _embedder


def _cosine(vec_a, vec_b):
    try:
        import numpy as np
    except ImportError:
        a = [float(x) for x in vec_a]
        b = [float(x) for x in vec_b]
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return sum(x * y for x, y in zip(a, b)) / (norm_a * norm_b)
    a = np.asarray(vec_a, dtype="float32")
    b = np.asarray(vec_b, dtype="float32")
    norm_a = float(np.linalg.norm(a))
    norm_b = float(np.linalg.norm(b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


def bge_score(cos):
    """BGE 余弦相似度 → 校准到 0~1 的得分（sigmoid 校准，2.8 批改校准）。

    BGE 的原始 cosine 分布很窄（无关句 ~0.5、同义句 ~0.8），直接线性映射会让
    “一句不答 / 答非所问”也拿到约 0.7 的底分。这里用 sigmoid(k*(cos-b)) 把
    0.5 附近压到低分、0.8 以上拉到高分，k/b 与上游 SoloTalk 2.8 的校准参数一致。
    """
    import math
    try:
        c = float(cos)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, 1.0 / (1.0 + math.exp(-12.0 * (c - 0.62)))))


def _cosine01(vec_a, vec_b):
    """两向量的余弦相似度 → 校准到 [0, 1]。"""
    return bge_score(_cosine(vec_a, vec_b))


def embedding_cosine_similarity(text1, text2, embedder):
    """两句英文的语义相似度，归一化到 0~1（sigmoid 校准）。"""
    if not text1.strip() or not text2.strip():
        return 0.0
    vecs = list(embedder.embed([text1, text2]))
    return _cosine01(vecs[0], vecs[1])


def keyword_semantic_scores(text, keywords_str, embedder,
                            threshold=KEY_POINT_THRESHOLD):
    """返回 (命中数, 要点总数, 每条要点的语义得分)。"""
    keywords = [kw.strip() for kw in (keywords_str or "").split(",") if kw.strip()]
    if not keywords or not text.strip():
        return 0, len(keywords), []
    vecs = list(embedder.embed([text] + keywords))
    text_vec, kw_vecs = vecs[0], vecs[1:]
    scores = [_cosine01(text_vec, kw) for kw in kw_vecs]
    found = sum(1 for s in scores if s >= threshold)
    return found, len(keywords), scores


def release_bge_model():
    """释放嵌入模型（离开练习页 / 批改结束后调用，降低内存占用）。"""
    global _embedder, _initialized
    _embedder = None
    _initialized = False
