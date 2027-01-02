# -*- coding: utf-8 -*-
"""评分算法：文本相似度工具 + 按分制换算各项得分。

批改口径：除 Part A 模仿朗读（词级 WER）外，其余题目均按开放题批改——
按语义相似度（模型缺失时回退词面相似度）折算得分，连续给分而不是阈值二值。

相似度工具：
    levenshtein_wer       词级编辑距离 / WER（Part A 模仿朗读）
    jaccard_similarity    词集合 Jaccard（开放题词面回退）
    keyword_coverage      关键短语覆盖率（要点未配置时的回退）
    partC_point_scores    Part C 逐条要点得分（语义相似度 + 短要点词面兜底）
    is_failed_recognition 识别失败 / 空文本判定
    norm_words            统一的词归一化（去标点、展开缩写、数字转英文读法）

数字读法归一化（number_read_primary / number_read_variants）：
    参考答案常写阿拉伯数字（In 1969. / About 31 months.），Vosk 识别结果是英语读法
    （in nineteen sixty nine / about thirty one months）。比较前把数字统一展开成英语读法：
    年份按年份读（1969 → nineteen sixty nine），其余按基数词读（31 → thirty one）；
    年份等有多种读法时给出候选，语义比较逐个候选取最贴近的。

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


# ========== 数字读法归一化 ==========
# 参考答案里常写阿拉伯数字，语音识别结果是英语读法，两边先把数字统一成英语读法再比较。
# 数字串（可带千分位、小数、序数后缀、百分号）与时钟时刻（7:30）；
# 前后不能紧挨字母/数字，避免把 mp3 之类的拆开。
_NUM_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:(\d{1,2}):(\d{2})"                                   # 时刻：7:30
    r"|(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"         # 数字：1,969 / 1969 / 1.7
    r"(st|nd|rd|th)?(%?))"                                   # 序数后缀 / 百分号
    r"(?![A-Za-z0-9])",
    re.IGNORECASE)

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
         "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
         "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
         "eighty", "ninety"]


def _under_100(n):
    if n < 20:
        return _ONES[n]
    t, o = divmod(n, 10)
    return _TENS[t] if o == 0 else f"{_TENS[t]} {_ONES[o]}"


def _under_1000(n):
    h, r = divmod(n, 100)
    if not h:
        return _under_100(r)
    head = f"{_ONES[h]} hundred"
    return head if not r else f"{head} and {_under_100(r)}"


def cardinal_words(n):
    """整数 → 英语基数词（英式读法：百位/千位后带 and，如 two hundred and thirty four）。"""
    if n < 0:
        return "minus " + cardinal_words(-n)
    if n < 1000:
        return _under_1000(n)
    for unit, base in (("billion", 10 ** 9), ("million", 10 ** 6), ("thousand", 1000)):
        if n >= base:
            q, r = divmod(n, base)
            head = f"{cardinal_words(q)} {unit}"
            if not r:
                return head
            tail = cardinal_words(r)
            return f"{head} and {tail}" if r < 100 else f"{head} {tail}"
    return str(n)


def year_words(n):
    """4 位年份的年份读法；不在年份范围（1100–2099）或 2000–2009 时返回 None（走基数词）。

    1969 → nineteen sixty nine；1905 → nineteen oh five；1900 → nineteen hundred；
    2000 → two thousand；2008 → two thousand and eight；2024 → twenty twenty four。
    """
    if not (1100 <= n <= 2099):
        return None
    hi, lo = divmod(n, 100)
    if hi == 20 and lo < 10:
        return None
    if lo == 0:
        return f"{_under_100(hi)} hundred"
    if lo < 10:
        return f"{_under_100(hi)} oh {_ONES[lo]}"
    return f"{_under_100(hi)} {_under_100(lo)}"


def _ordinal_from_cardinal(words):
    """基数词尾词改序数词：twenty one → twenty first，one hundred → one hundredth。"""
    head, _, last = words.rpartition(" ")
    special = {"one": "first", "two": "second", "three": "third", "five": "fifth",
               "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
    if last in special:
        last = special[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last = last + "th"
    return f"{head} {last}".strip()


def _number_readings(token, ordinal_suffix=""):
    """一个数字串 → 可能的英语读法列表（首个为主读法）。"""
    plain = token.replace(",", "")
    if ordinal_suffix:
        if "." in plain:
            return [token]
        try:
            return [_ordinal_from_cardinal(cardinal_words(int(plain)))]
        except ValueError:
            return [token]
    if "." in plain:
        int_part, frac_part = plain.split(".", 1)
        head = _number_readings(int_part)[0]
        frac = " ".join(_ONES[int(c)] for c in frac_part if c.isdigit())
        return [f"{head} point {frac}".strip()]
    try:
        n = int(plain)
    except ValueError:
        return [token]
    readings = []
    y = year_words(n)
    if y:
        readings.append(y)
    c = cardinal_words(n)
    if c not in readings:
        readings.append(c)
    return readings


def _match_readings(m):
    """一个数字/时刻匹配 → 可能的英语读法列表（首个为主读法）。"""
    if m.group(1) is not None:                      # 时刻 7:30 → seven thirty；6:00 → six
        hour, minute = int(m.group(1)), int(m.group(2))
        head = cardinal_words(hour)
        if minute == 0:
            return [head]
        if minute < 10:
            return [f"{head} oh {_ONES[minute]}"]
        return [f"{head} {_under_100(minute)}"]
    readings = _number_readings(m.group(3), m.group(4) or "")
    if m.group(5):                                  # 百分号：50% → fifty percent
        readings = [f"{r} percent" for r in readings]
    return readings


def number_read_primary(text):
    """数字读法归一化：把文本里的阿拉伯数字换成首选英语读法（无数字时原样返回）。"""
    if not text:
        return text or ""
    return _NUM_TOKEN_RE.sub(lambda m: _match_readings(m)[0], text)


def number_read_variants(text, limit=8):
    """数字读法归一化：返回所有读法组合（无数字时返回 [text]）。

    年份等数字同时有年份读法与基数词读法两种，逐个候选比较取最贴近的一种；
    组合数超过 limit 时只保留首选读法，避免长文本组合爆炸。
    """
    if not text:
        return [text or ""]
    segs = []
    pos = 0
    for m in _NUM_TOKEN_RE.finditer(text):
        if m.start() > pos:
            segs.append([text[pos:m.start()]])
        segs.append(_match_readings(m))
        pos = m.end()
    if pos < len(text):
        segs.append([text[pos:]])
    if not segs:
        return [text]
    total = 1
    for options in segs:
        total *= len(options)
    if total > limit:
        return [number_read_primary(text)]
    out = [""]
    for options in segs:
        out = [prefix + opt for prefix in out for opt in options]
    return out


def is_failed_recognition(text):
    """识别失败 / 占位文本（[识别失败] / [格式不符]）或有意义字符为空。"""
    t = (text or "").strip()
    if not t:
        return True
    if _RE_FAILED_REC.match(t):
        return True
    return False


def norm_words(text):
    """统一词归一化：数字转英语读法、小写、去标点、展开缩写。"""
    t = number_read_primary(text or "").lower().replace("\u2019", "'")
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
    """返回 (命中数, 关键短语总数, 命中的短语列表)。数字先做读法归一化再比对。"""
    keywords = [number_read_primary(kw.strip()).lower()
                for kw in (keywords_str or "").split(",") if kw.strip()]
    if not keywords:
        return 0, 0, []
    if is_failed_recognition(text):
        return 0, len(keywords), []
    text_lower = number_read_primary(text).lower()
    found = [kw for kw in keywords if kw in text_lower]
    return len(found), len(keywords), found


def partC_point_scores(recognized, key_points_str, embedder, threshold=0.80):
    """Part C 信息转述逐条要点得分（开放题口径，按相似度给分）。

    对每条要点 p：
      1. 语义相似度 sem = 要点向量 vs 识别文本各滑动窗口（40 词窗、步长 20）的最大余弦；
      2. 词面兜底 wb = 要点中去重词的命中数 / 总去重词数（要点被逗号切成短片段时
         语义向量区分度差，用词面命中兜底；无语义模型时也走这里）；
      3. 本条得分 = max(wb, sem)（有语义模型时），并加字数惩罚（不足 20 词按平方衰减）。

    得分按逐条要点的平均相似度折算（见 compute_scores），不再按「命中/未命中」二值统计；
    threshold 仅用于「要点覆盖 x/y」的展示统计，不参与折算。
    要点与识别文本比较前都先做数字读法归一化（6,579 → six thousand five hundred and seventy nine）。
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
    # 每条要点展开成若干数字读法候选，逐候选算相似度取最高
    point_variants = [number_read_variants(p) for p in points]
    use_sem = embedder is not None
    win_embs = point_embs = None
    if use_sem:
        try:
            win_embs = list(embedder.embed(windows))
            flat = [v for vs in point_variants for v in vs]
            flat_embs = list(embedder.embed(flat))
            point_embs = []
            cursor = 0
            for vs in point_variants:
                point_embs.append(flat_embs[cursor:cursor + len(vs)])
                cursor += len(vs)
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
        score = wb
        if use_sem and win_embs is not None:
            try:
                from .semantic import _cosine01
                sem = max(_cosine01(pe, we) for pe in point_embs[idx] for we in win_embs)
                score = max(wb, sem)
            except Exception:
                score = wb
        scores.append(score)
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

    # Part B SecA：听选信息按开放题批改，similarity × 分值（连续给分）
    if on("B"):
        secA_list = eval_result.get("partB_secA", [])
        secA_per = scheme["partB_secA"]["per"]
        secA_max = (secA_per * scheme["partB_secA"]["count"] if full
                    else secA_per * len(secA_list))
        secA_score = 0.0
        for item in secA_list:
            sim = max(0.0, min(1.0, float(item.get("similarity", 0.0) or 0.0)))
            secA_score += sim * secA_per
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

    # Part C SecA：信息转述按开放题批改，逐要点相似度均值 × 满分（连续给分）；
    # 没有逐要点得分（未配置要点 / 识别失败回退）时，按要点覆盖率折算
    if on("C"):
        pcA = eval_result.get("partC_secA", {})
        pcA_max = scheme["partC_secA"]["per"] * scheme["partC_secA"]["count"]
        cov_total = pcA.get("total", 0)
        cov_found = pcA.get("found", 0)
        sim = pcA.get("semantic_sim")
        ratio = None
        if sim is not None:
            try:
                ratio = max(0.0, min(1.0, float(sim)))
            except (TypeError, ValueError):
                ratio = None
        if ratio is None:
            ratio = (cov_found / cov_total) if cov_total > 0 else 0.0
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
