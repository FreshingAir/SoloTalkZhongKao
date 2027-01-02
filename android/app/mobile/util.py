# -*- coding: utf-8 -*-
import os
import time
import traceback

LOG_PATH = None


def set_log_path(p):
    global LOG_PATH
    LOG_PATH = p


def log(msg):
    line = time.strftime("[%H:%M:%S] ") + str(msg)
    try:
        print("SOLOTALK " + line)
    except Exception:
        pass
    try:
        if LOG_PATH:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


def log_exc(where=""):
    log("EXC " + where + ": " + traceback.format_exc())
