"""Google Chat alerts for the daily run. Webhook comes from GCHAT_WEBHOOK_URL in .env (never commit it).

    python3 notify.py "message text"        # used by run_backtest.sh when Python itself cannot start
"""
import json
import os
import sys
import urllib.request


def send_gchat(text: str) -> bool:
    url = os.environ.get("GCHAT_WEBHOOK_URL")
    if not url:
        print("[notify] GCHAT_WEBHOOK_URL not set - skipping Google Chat alert")
        return False
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json; charset=UTF-8"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            ok = 200 <= r.status < 300
    except Exception as e:  # an alert failure must never break the run itself
        print(f"[notify] Google Chat alert failed: {e}")
        return False
    print("[notify] Google Chat alert sent" if ok else "[notify] Google Chat alert rejected")
    return ok


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    send_gchat(" ".join(sys.argv[1:]) or "test message")
