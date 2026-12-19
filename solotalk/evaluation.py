# -*- coding: utf-8 -*-
"""对一次练习会话做离线批改。

Part A      ：Levenshtein WER
Part B SecA ：Jaccard 与正确选项文本比对（听选信息，三选一）
Part B SecB ：BGE 语义相似度；模型缺失时回退 Jaccard
Part C SecA ：关键短语覆盖；有 BGE 时按语义命中要点
Part C SecB ：BGE 语义相似度；模型缺失时回退 Jaccard

支持：
  - 多版本参考答案（hidden_answers 列表，逐条算相似度取最大值）；
  - 只重新批改某一部分（existing_eval + selection）；
  - 进度回调 progress_cb(step, total, label) 供后台批改线程上报。
"""

from .asr import recognize_audio_file
from .scoring import (is_failed_recognition, jaccard_similarity,
                      keyword_coverage, levenshtein_wer, partC_point_scores)
from .semantic import embedding_cosine_similarity, get_bge_model


def _answer_refs(item):
    """取一题的「标准答案」列表（兼容 hidden_answers 列表与单条字段）。"""
    if not isinstance(item, dict):
        return []
    refs = []
    extra = item.get("hidden_answers")
    if isinstance(extra, (list, tuple)):
        for x in extra:
            s = str(x or "").strip()
            if s and s not in refs:
                refs.append(s)
    elif isinstance(extra, str) and extra.strip():
        refs.append(extra.strip())
    for key in ("hidden_answer", "hidden_question", "correct_option_text"):
        legacy = str(item.get(key) or "").strip()
        if legacy and legacy not in refs:
            refs.insert(0, legacy)
    return refs


def _ref_similarity(refs, hyp, bge):
    """多条标准答案 → 逐条算相似度取最大值（最贴近的那条算分）。"""
    if is_failed_recognition(hyp):
        return 0.0
    if not refs:
        return jaccard_similarity("", hyp)
    best = 0.0
    for ref in refs:
        if bge and hyp.strip() and ref.strip():
            s = embedding_cosine_similarity(ref, hyp, bge)
        else:
            s = jaccard_similarity(ref, hyp)
        if s > best:
            best = s
    return best


def _similarity(ref, hyp, bge):
    """单参考答案相似度：有 BGE 用语义相似度，否则回退 Jaccard。"""
    return _ref_similarity([ref] if (ref or "").strip() else [], hyp, bge)


def evaluate_recordings(session, pkg, vosk_model, existing_eval=None, selection=None,
                        progress_cb=None):
    """返回批改结果字典。

    existing_eval 用于“只重新批改某一部分”时保留其它部分的旧结果；
    selection 为 None 时全量批改，否则形如 {"partA": True, "partB_secA": True,
    "partB_secB": True, "partC_secA": True, "partC_secB": True}。
    """
    eval_result = dict(existing_eval) if existing_eval else {}
    _all = (selection is None)

    # 进度统计（先算总数，再在首个槽位前开始上报）
    secB_qs = pkg.partB_secB.get("questions", [])
    secC_qs = pkg.partC_secB.get("questions", [])
    if _all:
        _prog_total = 1 + 1 + len(secB_qs) + 1 + len(secC_qs)
    else:
        _prog_total = 0
        for key in ("partA", "partB_secA", "partB_secB", "partC_secA", "partC_secB"):
            if selection.get(key):
                _prog_total += 1
    _prog_step = 0

    def _tick(label):
        nonlocal _prog_step
        _prog_step += 1
        if progress_cb:
            try:
                progress_cb(_prog_step, max(1, _prog_total), label)
            except Exception:
                pass

    bge = get_bge_model()

    # Part A
    if _all or selection.get('partA'):
        _tick("Part A 模仿朗读")
        if session.partA_recording:
            hyp = recognize_audio_file(session.partA_recording, vosk_model)
            if is_failed_recognition(hyp):
                wer, acc = 1.0, 0.0
            else:
                wer, acc = levenshtein_wer(pkg.partA_hidden_text, hyp)
            eval_result['partA'] = {'recognized': hyp, 'wer': wer, 'accuracy': acc}
        else:
            eval_result['partA'] = {'recognized': '', 'wer': 1.0, 'accuracy': 0.0}

    # Part B SecA（听选信息：与正确选项词面比对，保持原判定口径）
    old_a = eval_result.get('partB_secA', [])
    new_a = []
    rec_idx = 0
    for seg_idx, seg in enumerate(pkg.partB_secA):
        for q_idx, q in enumerate(seg.get("questions", [])[:2]):
            if _all or (selection and selection.get('partB_secA')):
                if rec_idx < len(session.partB_secA_recordings):
                    rec = session.partB_secA_recordings[rec_idx]
                    hyp = recognize_audio_file(rec, vosk_model) if rec else ""
                    correct_text = q.get("correct_option_text", "")
                    sim = _ref_similarity(_answer_refs(q), hyp, None) if hyp else 0.0
                    if not correct_text and hyp and q.get("hidden_answers"):
                        correct_text = str(q["hidden_answers"][0])
                    new_a.append({"seg": seg_idx + 1, "q": q_idx + 1,
                                  "recognized": hyp, "correct": correct_text,
                                  "similarity": sim})
                else:
                    new_a.append({"seg": seg_idx + 1, "q": q_idx + 1,
                                  "recognized": "", "correct": "",
                                  "similarity": 0.0})
            else:
                new_a.append(old_a[rec_idx] if rec_idx < len(old_a) else
                             {"seg": seg_idx + 1, "q": q_idx + 1, "similarity": 0.0})
            rec_idx += 1
    if _all or (selection and selection.get('partB_secA')):
        _tick("Part B 听选信息")
    eval_result['partB_secA'] = new_a

    # Part B SecB（回答问题：开放题，优先语义相似度）
    old_b = eval_result.get('partB_secB', [])
    new_b = []
    for i, q in enumerate(secB_qs):
        if _all or (selection and selection.get('partB_secB')):
            _tick(f"Part B 回答问题 {i + 1}")
            if i < len(session.partB_secB_recordings) and session.partB_secB_recordings[i]:
                rec = session.partB_secB_recordings[i]
                hyp = recognize_audio_file(rec, vosk_model)
                refs = _answer_refs(q)
                ref = refs[0] if refs else q.get("hidden_answer", "")
                sim = _ref_similarity(refs, hyp, bge)
                new_b.append({"q": i + 1, "recognized": hyp,
                              "correct": ref, "corrects": refs, "similarity": sim})
            else:
                new_b.append({"q": i + 1, "recognized": "", "correct": "", "similarity": 0.0})
        else:
            new_b.append(old_b[i] if i < len(old_b) else
                         {"q": i + 1, "recognized": "", "correct": "", "similarity": 0.0})
    eval_result['partB_secB'] = new_b

    # Part C SecA（信息转述：逐条要点得分，有 BGE 时按语义命中）
    if _all or selection.get('partC_secA'):
        _tick("Part C 信息转述")
        ref_points = pkg.partC_secA.get("hidden_answer_points", "")
        if session.partC_secA_recording:
            hyp = recognize_audio_file(session.partC_secA_recording, vosk_model)
            if is_failed_recognition(hyp):
                scores, used_sem = [], False
            else:
                scores, used_sem = partC_point_scores(hyp, ref_points, bge)
            if scores:
                total = len(scores)
                found = sum(1 for s in scores if s >= 0.80)
                matching = sum(scores) / total
                eval_result['partC_secA'] = {'recognized': hyp,
                                              'coverage': f"{found}/{total}",
                                              'found': found, 'total': total,
                                              'points': scores,
                                              'semantic_sim': matching,
                                              'used_semantic': used_sem}
            else:
                found, total, _ = keyword_coverage(hyp, ref_points)
                eval_result['partC_secA'] = {'recognized': hyp,
                                              'coverage': f"{found}/{total}",
                                              'found': found, 'total': total,
                                              'points': [], 'semantic_sim': None}
        else:
            eval_result['partC_secA'] = {'recognized': '', 'coverage': '0/0',
                                          'found': 0, 'total': 0, 'points': []}

    # Part C SecB（询问信息：开放题，优先语义相似度）
    old_c = eval_result.get('partC_secB', [])
    new_c = []
    for i, q in enumerate(secC_qs):
        if _all or (selection and selection.get('partC_secB')):
            _tick(f"Part C 询问信息 {i + 1}")
            if i < len(session.partC_secB_recordings) and session.partC_secB_recordings[i]:
                rec = session.partC_secB_recordings[i]
                hyp = recognize_audio_file(rec, vosk_model)
                refs = _answer_refs(q)
                ref = refs[0] if refs else q.get("hidden_question", "")
                sim = _ref_similarity(refs, hyp, bge)
                new_c.append({"q": i + 1, "recognized": hyp,
                              "correct": ref, "corrects": refs, "similarity": sim})
            else:
                new_c.append({"q": i + 1, "recognized": "", "correct": "", "similarity": 0.0})
        else:
            new_c.append(old_c[i] if i < len(old_c) else
                         {"q": i + 1, "recognized": "", "correct": "", "similarity": 0.0})
    eval_result['partC_secB'] = new_c

    return eval_result
