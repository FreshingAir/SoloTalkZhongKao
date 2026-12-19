# -*- coding: utf-8 -*-
"""评分算法：文本相似度工具 + 按分制换算各项得分。

相似度工具：
    levenshtein_wer       词级编辑距离 / WER（Part A 模仿朗读）
    jaccard_similarity    词集合 Jaccard（Part B/C 口头回答）
    keyword_coverage      关键短语覆盖率（Part C 信息转述）
    partC_point_scores    Part C 逐条要点得分（词袋命中率 + 语义相似度）
    is_failed_recognition 识别失败 / 空文本判定
    norm_words            统一的词归一化（去标点、展开缩写、数字转英文读法）

批改校准（2.8）：
    语义相似度经 sigmoid 校准到 0~1，避免“一句不答也有底分”；
    识别失败 / 占位文本如实归零；Part A 参考答案不再因标点被误扣分。
"""

import re

from .config import get_scheme

# 识别失败 / 占位文本（[识别失败] / [格式不符]）
_RE_FAILED_REC = re.compile(r"^\[[^\]]*\]$")

# 口语里的数字：Part A 朗读文本常散写，参考原文常写成数字
_A_NUM_WORDS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
    "10": "ten", "11": "eleven", "12": "twelve", "13": "thirteen",
    "14": "fourteen", "15": "fifteen", "16": "sixteen", "17": "seventeen",
    "18": "eighteen", "19": "nineteen", "20": "twenty", "30": "thirty",
    "40": "forty", "50": "fifty", "60": "sixty", "70": "seventy",
    "80": "eighty", "90": "ninety", "100": "hundred",
}

_A_CONTRACTIONS = {
    "aren't": "are not", "can't": "cannot", "couldn't": "could not",
    "didn't": "did not", "doesn't": "does not", "don't": "do not",
    "hadn't": "had not", "hasn't": "has not", "haven't": "have not",
    "he'd": "he would", "he'll": "he will", "he's": "he is",
    "i'd": "i would", "i'll": "i will", "i'm": "i am", "i've": "i have",
    "isn't": "is not", "it's": "it is", "let's": "let us",
    "mustn't": "must not", "shan't": "shall not", "she'd": "she would",
    "she'll": "she will", "she's": "she is", "shouldn't": "should not",
    "that's": "that is", "there's": "there is", "they'd": "they would",
    "they'll": "they will", "they're": "they are", "they've": "they have",
    "wasn't": "was not", "we'd": "we would", "we'll": "we will",
    "we're": "we are", "we've": "we have", "weren't": "were not",
    "what's": "what is", "where's": "where is", "who's": "who is",
    "won't": "will not", "wouldn't": "would not", "you'd": "you would",
    "you'll": "you will", "you're": "you are", "you've": "you have",
}

_WORD_RE = re.compile(r"[a-z0-9']+")


def is_failed_recognition(text):
    """识别失败 / 占位文本（[识别失败] / [格式不符]）或有意义字符为空。"""
    t = (text or "").strip()
    if not t:
        return True
    if _RE_FAILED_REC.match(t):
        return True
    return False


def norm_words(text):
    """统一词归一化：小写、去标点、展开缩写、数字转英文读法。"""
    t = (text or "").lower().replace("\u2019", "'")
    t = t.replace("-", " ")
    words = _WORD_RE.findall(t)
    out = []
    for w in words:
        if w in _A_CONTRACTIONS:
            out.extend(_A_CONTRACTIONS[w].split())
            continue
        if w in _A_NUM_WORDS:
            out.append(_A_NUM_WORDS[w])
            continue
        if w.endswith("'s"):
            out.append(w[:-2])
            continue
        if "'" in w:
            w = w.replace("'", "")
        out.append(w)
    return out


def levenshtein_wer(ref, hyp):
    """返回 (wer, accuracy)，按词级编辑距离计算。

    denom = max(len(ref), len(hyp))：避免 hyp 多吐词（重复读、结巴、Vosk 误插）
    时 wer>1 被 clamp 成 0 分；识别失败 / 原文为空仍记 0 分。
    """
    if is_failed_recognition(hyp):
        return 1.0, 0.0
    ref_words = norm_words(ref)
    hyp_words = norm_words(hyp)
    m, k = len(ref_words), len(hyp_words)
    if m == 0:
        return 1.0, 0.0
    dp = [[0] * (k + 1) for _ in range(m + 1)]
    for i in range(m + 1):
        dp[i][0] = i
    for j in range(k + 1):
        dp[0][j] = j
    for i in range(1, m + 1):
        for j in range(1, k + 1):
            cost = 0 if ref_words[i - 1] == hyp_words[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
    denom = max(m, k)
    wer = dp[m][k] / denom
    return wer, max(0.0, min(1.0, 1.0 - wer))


def jaccard_similarity(text1, text2):
    if is_failed_recognition(text2):
        return 0.0
    set1 = set(norm_words(text1))
    set2 = set(norm_words(text2))
    if not set1 and not set2:
        return 1.0
    if not set1 or not set2:
        return 0.0
    return len(set1 & set2) / len(set1 | set2)


def keyword_coverage(text, keywords_str):
    """返回 (命中数, 关键短语总数, 命中的短语列表)。"""
    keywords = [kw.strip().lower() for kw in (keywords_str or "").split(",") if kw.strip()]
    if not keywords:
        return 0, 0, []
    if is_failed_recognition(text):
        return 0, len(keywords), []
    text_lower = text.lower()
    found = [kw for kw in keywords if kw in text_lower]
    return len(found), len(keywords), found


def partC_point_scores(recognized, key_points_str, embedder, threshold=0.80):
    """Part C 逐条要点评分。

    对每条要点 p：
      1. 词袋命中率 wb = 要点中去重词的命中数 / 总去重词数；
      2. 语义相似度 sem = 要点向量 vs 识别文本各滑动窗口（40 词窗、步长 20）的最大余弦；
      3. 本条得分 = max(wb, sem)，并加字数惩罚（不足 20 词按平方衰减）。

    返回 (每条得分列表, 是否使用了语义相似度)。
    """
    points = [p.strip() for p in (key_points_str or "").split(",") if p.strip()]
    if not points:
        return [], False
    if is_failed_recognition(recognized):
        return [0.0] * len(points), False
    hyp_words = norm_words(recognized)
    windows = []
    for i in range(0, max(1, len(hyp_words)), 20):
        win = " ".join(hyp_words[i:i + 40])
        if win.strip():
            windows.append(win)
    if not windows:
        windows = [recognized.lower()]
    use_sem = embedder is not None
    win_embs = point_embs = None
    if use_sem:
        try:
            win_embs = list(embedder.embed(windows))
            point_embs = list(embedder.embed(points))
        except Exception:
            use_sem = False
    hyp_set = set(hyp_words)
    scores = []
    for idx, p in enumerate(points):
        pw = norm_words(p)
        if not pw:
            scores.append(0.0)
            continue
        distinct = set(pw)
        hit = sum(1 for w in distinct if w in hyp_set)
        wb = hit / len(distinct)
        sem = 0.0
        if use_sem and win_embs is not None:
            try:
                from .semantic import _cosine01
                sem = max(_cosine01(point_embs[idx], we) for we in win_embs)
            except Exception:
                sem = 0.0
        scores.append(max(wb, sem))
    word_count = max(1, len(hyp_words))
    length_penalty = min(1.0, (word_count / 20.0) ** 2)
    if length_penalty < 1.0:
        scores = [s * length_penalty for s in scores]
    return scores, use_sem


def compute_scores(eval_result, scheme_key, parts=None):
    """根据批改结果和分制计算各项得分。

    parts=None 表示整卷（练习 / 模考），分制满分保持不变；
    专项训练传入 ["A", "B"] 时只计算选中篇目，满分分母同步缩小，
    避免没练的篇目被当成 0 分拉低总分。
    """
    scheme = get_scheme(scheme_key)
    full = parts is None
    on = (lambda letter: True) if full else (lambda letter: letter in parts)
    scores = {
        "scheme": str(scheme_key),
        "scheme_name": scheme["name"],
        "total_max": scheme["total"],
        "detail": {},
    }
    total = 0.0
    total_max = 0.0

    # Part A：accuracy × 满分
    if on("A"):
        pa = eval_result.get("partA", {})
        pa_max = scheme["partA"]["per"] * scheme["partA"]["count"]
        pa_score = round(max(0.0, min(1.0, pa.get("accuracy", 0.0))) * pa_max, 2)
        scores["detail"]["partA"] = {"score": pa_score, "max": pa_max}
        total += pa_score
        total_max += pa_max

    # Part B SecA：听选信息，与正确选项文本相似度 ≥ 0.5 得满分
    if on("B"):
        secA_list = eval_result.get("partB_secA", [])
        secA_per = scheme["partB_secA"]["per"]
        secA_max = (secA_per * scheme["partB_secA"]["count"] if full
                    else secA_per * len(secA_list))
        secA_score = 0.0
        for item in secA_list:
            if item.get("similarity", 0.0) >= 0.5:
                secA_score += secA_per
        secA_score = round(min(secA_score, secA_max), 2)
        scores["detail"]["partB_secA"] = {"score": secA_score, "max": secA_max,
                                          "items": len(secA_list)}
        total += secA_score
        total_max += secA_max

    # Part B SecB：similarity 折算
    if on("B"):
        secB_list = eval_result.get("partB_secB", [])
        secB_per = scheme["partB_secB"]["per"]
        secB_max = (secB_per * scheme["partB_secB"]["count"] if full
                    else secB_per * len(secB_list))
        secB_score = 0.0
        for item in secB_list:
            sim = max(0.0, min(1.0, item.get("similarity", 0.0)))
            secB_score += sim * secB_per
        secB_score = round(min(secB_score, secB_max), 2)
        scores["detail"]["partB_secB"] = {"score": secB_score, "max": secB_max,
                                          "items": len(secB_list)}
        total += secB_score
        total_max += secB_max

    # Part C SecA：要点覆盖率 × 满分；有语义匹配度时取较大值折算
    if on("C"):
        pcA = eval_result.get("partC_secA", {})
        pcA_max = scheme["partC_secA"]["per"] * scheme["partC_secA"]["count"]
        cov_total = pcA.get("total", 0)
        cov_found = pcA.get("found", 0)
        sim = pcA.get("semantic_sim")
        if sim is not None:
            try:
                sim = max(0.0, min(1.0, float(sim)))
            except (TypeError, ValueError):
                sim = None
        ratio = (cov_found / cov_total) if cov_total > 0 else 0.0
        ratio = max(ratio, sim or 0.0)
        pcA_score = round(ratio * pcA_max, 2)
        scores["detail"]["partC_secA"] = {"score": pcA_score, "max": pcA_max,
                                          "coverage": f"{cov_found}/{cov_total}"}
        total += pcA_score
        total_max += pcA_max

    # Part C SecB：similarity 折算
    if on("C"):
        pcB_list = eval_result.get("partC_secB", [])
        pcB_per = scheme["partC_secB"]["per"]
        pcB_max = (pcB_per * scheme["partC_secB"]["count"] if full
                   else pcB_per * len(pcB_list))
        pcB_score = 0.0
        for item in pcB_list:
            sim = max(0.0, min(1.0, item.get("similarity", 0.0)))
            pcB_score += sim * pcB_per
        pcB_score = round(min(pcB_score, pcB_max), 2)
        scores["detail"]["partC_secB"] = {"score": pcB_score, "max": pcB_max,
                                          "items": len(pcB_list)}
        total += pcB_score
        total_max += pcB_max

    scores["total"] = round(total, 2)
    if not full:
        scores["total_max"] = round(total_max, 2)
    return scores
