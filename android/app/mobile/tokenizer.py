# -*- coding: utf-8 -*-
"""纯 Python 的 BERT WordPiece 分词器（bge-small-en-v1.5 / BertTokenizer uncased）。"""
import unicodedata


class BertTokenizer(object):
    def __init__(self, vocab_path):
        self.vocab = {}
        with open(vocab_path, "r", encoding="utf-8", errors="ignore") as f:
            for i, line in enumerate(f):
                self.vocab[line.rstrip("\n")] = i
        self.cls_id = self.vocab.get("[CLS]", 101)
        self.sep_id = self.vocab.get("[SEP]", 102)
        self.unk_id = self.vocab.get("[UNK]", 100)

    @staticmethod
    def _is_whitespace(ch):
        if ch in (" ", "\t", "\n", "\r"):
            return True
        return unicodedata.category(ch) == "Zs"

    @staticmethod
    def _is_control(ch):
        if ch in ("\t", "\n", "\r"):
            return False
        return unicodedata.category(ch).startswith("C")

    @staticmethod
    def _is_punctuation(ch):
        cp = ord(ch)
        if (33 <= cp <= 47) or (58 <= cp <= 64) or (91 <= cp <= 96) or (123 <= cp <= 126):
            return True
        return unicodedata.category(ch).startswith("P")

    @staticmethod
    def _is_chinese_char(cp):
        return ((0x4E00 <= cp <= 0x9FFF) or (0x3400 <= cp <= 0x4DBF)
                or (0x20000 <= cp <= 0x2A6DF) or (0x2A700 <= cp <= 0x2B73F)
                or (0x2B740 <= cp <= 0x2B81F) or (0x2B820 <= cp <= 0x2CEAF)
                or (0xF900 <= cp <= 0xFAFF) or (0x2F800 <= cp <= 0x2FA1F))

    def _clean(self, text):
        out = []
        for ch in text:
            cp = ord(ch)
            if cp == 0 or cp == 0xFFFD or self._is_control(ch):
                continue
            if self._is_whitespace(ch):
                out.append(" ")
            elif self._is_chinese_char(cp):
                out.append(" ")
                out.append(ch)
                out.append(" ")
            else:
                out.append(ch)
        text = "".join(out)
        text = unicodedata.normalize("NFD", text)
        text = "".join(c for c in text if unicodedata.category(c) != "Mn")
        return text.lower()

    def _basic_tokenize(self, text):
        text = self._clean(text)
        split_tokens = []
        for token in text.split():
            cur = []
            for ch in token:
                if self._is_punctuation(ch):
                    if cur:
                        split_tokens.append("".join(cur))
                        cur = []
                    split_tokens.append(ch)
                else:
                    cur.append(ch)
            if cur:
                split_tokens.append("".join(cur))
        return split_tokens

    def _wordpiece(self, token):
        if len(token) > 100:
            return ["[UNK]"]
        sub_tokens = []
        start = 0
        n = len(token)
        while start < n:
            end = n
            cur = None
            while start < end:
                s = token[start:end]
                if start > 0:
                    s = "##" + s
                if s in self.vocab:
                    cur = s
                    break
                end -= 1
            if cur is None:
                return ["[UNK]"]
            sub_tokens.append(cur)
            start = end
        return sub_tokens

    def encode(self, text, max_len=510):
        toks = ["[CLS]"]
        for t in self._basic_tokenize(text or ""):
            toks.extend(self._wordpiece(t))
            if len(toks) >= max_len + 1:
                break
        toks = toks[:max_len + 1]
        toks.append("[SEP]")
        return [self.vocab.get(t, self.unk_id) for t in toks]
