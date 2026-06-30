"""
ASX Daily Technical Scanner - Web App (Flask)
----------------------------------------------
Same scanning logic as the desktop version, but exposed as a small web app:
  - GET  /                -> dashboard page
  - GET  /api/results      -> latest cached scan results (JSON)
  - POST /api/scan         -> trigger a fresh scan right now (JSON)
  - GET  /api/settings     -> current settings (JSON)
  - POST /api/settings     -> update settings (JSON body)

A background scheduler also runs the scan automatically once a day at a
configurable time (see settings). For reliable "always runs even if no one
has the site open" behaviour when deployed on a free host, see
DEPLOY.md - it's safer to also set up an external Cron Job that calls
POST /api/scan once a day, since free web hosts can sleep an idle app and
silently skip the in-app scheduler.
"""

import csv
import json
import os
import threading
import time
from datetime import datetime, date

import numpy as np
import pandas as pd
import yfinance as yf
from flask import Flask, jsonify, request, render_template

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(APP_DIR, "scanner_settings.json")
RESULTS_DIR = os.path.join(APP_DIR, "scan_results")
LATEST_RESULTS_FILE = os.path.join(RESULTS_DIR, "latest.json")
os.makedirs(RESULTS_DIR, exist_ok=True)

DEFAULT_WATCHLIST = [
    "BHP", "CBA", "CSL", "NAB", "WBC", "ANZ", "WES", "MQG", "WOW", "TLS",
    "GMG", "RIO", "TCL", "FMG", "WDS", "STO", "QBE", "REA", "ALL", "COL",
    "JHX", "S32", "NEM", "RMD", "AMC", "ASX", "ORG", "BXB", "SCG", "QAN",
    "XRO", "WTC", "CPU", "SUN", "IAG", "MIN", "PME", "SEK", "APA", "MPL",
]

DEFAULT_SETTINGS = {
    "watchlist": DEFAULT_WATCHLIST,
    "macd_fast": 8,
    "macd_slow": 13,
    "macd_signal": 5,
    "rsi_period": 6,
    "rsi_overbought": 70,
    "rsi_oversold": 30,
    "ema_period": 8,
    "history_period": "3mo",
    "auto_run_enabled": True,
    "auto_run_time": "17:30",   # 24h HH:MM, server local time
    "last_auto_run_date": "",
}

app = Flask(__name__)
scan_lock = threading.Lock()
scan_in_progress = False


# --------------------------------------------------------------------------
# Settings persistence
# --------------------------------------------------------------------------

def load_settings() -> dict:
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r") as f:
                data = json.load(f)
            merged = DEFAULT_SETTINGS.copy()
            merged.update(data)
            return merged
        except Exception:
            pass
    return DEFAULT_SETTINGS.copy()


def save_settings(settings: dict) -> None:
    with open(SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=2)


# --------------------------------------------------------------------------
# Indicator math
# --------------------------------------------------------------------------

def ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def rsi(series: pd.Series, period: int) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - (100 / (1 + rs))
    return out.fillna(100)


def macd(series: pd.Series, fast: int, slow: int, signal: int):
    macd_line = ema(series, fast) - ema(series, slow)
    signal_line = ema(macd_line, signal)
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def normalise_ticker(t: str) -> str:
    t = t.strip().upper()
    if not t:
        return ""
    if not t.endswith(".AX"):
        t += ".AX"
    return t


def scan_ticker(raw_ticker: str, settings: dict):
    ticker = normalise_ticker(raw_ticker)
    if not ticker:
        return None
    try:
        df = yf.download(
            ticker, period=settings["history_period"], interval="1d",
            progress=False, auto_adjust=True,
        )
    except Exception as e:
        return {"ticker": raw_ticker, "error": str(e), "flagged": False}

    min_len = max(settings["rsi_period"], settings["macd_slow"]) + 5
    if df is None or df.empty or len(df) < min_len:
        return {"ticker": raw_ticker, "error": "Insufficient data", "flagged": False}

    close = df["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]

    rsi_series = rsi(close, settings["rsi_period"])
    macd_line, signal_line, hist = macd(
        close, settings["macd_fast"], settings["macd_slow"], settings["macd_signal"]
    )
    ema_series = ema(close, settings["ema_period"])

    last_rsi = float(rsi_series.iloc[-1])
    prev_rsi = float(rsi_series.iloc[-2])
    ob = settings["rsi_overbought"]
    os_ = settings["rsi_oversold"]

    signal_text = ""
    if prev_rsi < ob <= last_rsi:
        signal_text = f"RSI crossed ABOVE {ob} (overbought)"
    elif prev_rsi > os_ >= last_rsi:
        signal_text = f"RSI crossed BELOW {os_} (oversold)"

    base = {
        "ticker": raw_ticker,
        "date": df.index[-1].strftime("%Y-%m-%d"),
        "close": round(float(close.iloc[-1]), 4),
        "rsi": round(last_rsi, 2),
        "prev_rsi": round(prev_rsi, 2),
        "macd": round(float(macd_line.iloc[-1]), 4),
        "macd_signal": round(float(signal_line.iloc[-1]), 4),
        "macd_hist": round(float(hist.iloc[-1]), 4),
        "ema": round(float(ema_series.iloc[-1]), 4),
    }

    if signal_text:
        base["flagged"] = True
        base["signal"] = signal_text
    else:
        base["flagged"] = False
        base["signal"] = ""
    return base


def run_full_scan(settings: dict) -> list:
    results = []
    for t in settings["watchlist"]:
        res = scan_ticker(t, settings)
        if res:
            results.append(res)
    return results


def save_latest_results(results: list):
    payload = {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "results": results,
    }
    with open(LATEST_RESULTS_FILE, "w") as f:
        json.dump(payload, f, indent=2)
    dated_path = os.path.join(RESULTS_DIR, f"scan_{date.today().isoformat()}.csv")
    flagged = [r for r in results if r.get("flagged")]
    fieldnames = ["ticker", "date", "close", "rsi", "prev_rsi", "signal",
                  "macd", "macd_signal", "macd_hist", "ema"]
    with open(dated_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in flagged:
            writer.writerow(r)


def load_latest_results():
    if os.path.exists(LATEST_RESULTS_FILE):
        with open(LATEST_RESULTS_FILE, "r") as f:
            return json.load(f)
    return {"run_at": None, "results": []}


def perform_scan():
    global scan_in_progress
    with scan_lock:
        if scan_in_progress:
            return
        scan_in_progress = True
    try:
        settings = load_settings()
        results = run_full_scan(settings)
        save_latest_results(results)
    finally:
        scan_in_progress = False


# --------------------------------------------------------------------------
# Background daily scheduler (best-effort; see DEPLOY.md for a more
# reliable approach using an external cron service)
# --------------------------------------------------------------------------

def auto_run_watcher():
    while True:
        time.sleep(30)
        settings = load_settings()
        if not settings.get("auto_run_enabled"):
            continue
        target = settings.get("auto_run_time", "")
        now_str = datetime.now().strftime("%H:%M")
        today_str = date.today().isoformat()
        if now_str == target and settings.get("last_auto_run_date") != today_str:
            settings["last_auto_run_date"] = today_str
            save_settings(settings)
            perform_scan()


_watcher_thread = threading.Thread(target=auto_run_watcher, daemon=True)
_watcher_thread.start()


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/results", methods=["GET"])
def api_results():
    return jsonify(load_latest_results())


@app.route("/api/scan", methods=["POST"])
def api_scan():
    if scan_in_progress:
        return jsonify({"status": "already_running"}), 202
    threading.Thread(target=perform_scan, daemon=True).start()
    return jsonify({"status": "started"})


@app.route("/api/scan-status", methods=["GET"])
def api_scan_status():
    return jsonify({"running": scan_in_progress})


@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    return jsonify(load_settings())


@app.route("/api/settings", methods=["POST"])
def api_set_settings():
    settings = load_settings()
    body = request.get_json(force=True)
    for key in (
        "macd_fast", "macd_slow", "macd_signal", "rsi_period",
        "rsi_overbought", "rsi_oversold", "ema_period", "history_period",
        "auto_run_enabled", "auto_run_time",
    ):
        if key in body:
            settings[key] = body[key]
    if "watchlist" in body and isinstance(body["watchlist"], list):
        settings["watchlist"] = [str(t).strip() for t in body["watchlist"] if str(t).strip()]
    save_settings(settings)
    return jsonify(settings)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
