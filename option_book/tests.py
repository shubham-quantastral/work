"""Unit tests from Option Book Spec §8.4 (S2-1..S2-8, S1-1..S1-5) plus the
§6.2 cost example.   Run:  python tests.py
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

import config as C
import sleeve1 as S1
import sleeve2 as S2

FAILS = []


def check(name, cond, info=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {info}")
    if not cond:
        FAILS.append(name)


# ------------------------------------------------------------------ sleeve 2
def test_s2():
    check("S2-1 ATR recursion", round(S2.atr_step(33.49, 38.18), 2) == 33.96, f"{S2.atr_step(33.49, 38.18):.3f}")

    fu, fl, d, line = S2.band_step(23886.12, 23681.23, 23785.51, 23600.0, 23779.11, -1, 23779.11)
    check("S2-2 band carry", abs(fu - 23785.51) < 1e-9, f"final upper {fu}")

    fu, fl, d, line = S2.band_step(23886.12, 23694.15, 23785.51, 23600.0, 23779.11, -1, 23796.17)
    check("S2-3 flip", d == 1 and line == fl, f"dir {d} line {line} fl {fl}")

    check("S2-4 gate", S2.entry_side(-1, 1, 1, -1) == 0)
    check("S2-5 exit needs both", (not S2.exit_signal(1, -1, 1)) and S2.exit_signal(1, -1, -1))

    exps = [date(2026, 11, 3), date(2026, 11, 9), date(2026, 11, 17)]
    check("S2-6 expiry choice", S2.expiry_after(date(2026, 11, 3), exps) == date(2026, 11, 9))

    check("S2-7 last entry", (not S2.can_enter(pd.Timestamp("2026-11-04 15:05"))) and S2.can_enter(pd.Timestamp("2026-11-04 15:00")))

    # S2-8: two synthetic sessions of 1-min bars; at the 5m bar with E = 13:10 the
    # 1h state must come from the 11:15 bar and the 4h state from the previous day's 13:15 bar.
    rows = []
    for day in ("2026-11-03", "2026-11-04"):
        for t in pd.date_range(f"{day} 09:15", f"{day} 15:29", freq="1min"):
            x = 100 + np.sin(len(rows) / 37.0) * 5
            rows.append((t, x, x + 0.5, x - 0.5, x))
    m1 = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close"])
    st = S2.tf_states(m1)
    for tf in st:  # mark every bar so alignment is visible even during warm-up
        st[tf]["dir"] = 1
        st[tf]["line"] = np.arange(len(st[tf]), dtype=float)
    b5 = S2.align(st)
    r = b5[b5["E"] == pd.Timestamp("2026-11-04 13:10")].iloc[0]
    ok = r["L1h"] == pd.Timestamp("2026-11-04 11:15") and r["L4h"] == pd.Timestamp("2026-11-03 13:15")
    check("S2-8 higher-TF completion", ok, f"1h bar {r['L1h']}, 4h bar {r['L4h']}, 15m bar {r['L15m']}")
    # also: 4h bars are 09:15-13:15 and 13:15-15:30
    b4 = st["4h"]
    check("S2-8b 4h bar boundaries", list(b4["E"].dt.strftime("%H:%M").unique()) == ["13:15", "15:30"])

    # §6.2 cost example
    c = S2.s2_costs(161.10, 1152.45, 75)
    g = (1152.45 - 161.10) * 75
    check("S2 cost example §6.2", round(c, 2) == 412.13 and round(g - c) == 73939, f"costs {c:.2f} net {g - c:,.0f}")


# ------------------------------------------------------------------ sleeve 1
def _day(ce_path, pe_path):
    """Minute arrays 09:20..14:45 from {minute: price} step paths."""
    minutes = list(range(9 * 60 + 20, 14 * 60 + 46))
    def build(path):
        a, cur = [], None
        for m in minutes:
            cur = path.get(m, cur)
            a.append(cur)
        return np.array(a, dtype=float)
    return minutes, build(ce_path), build(pe_path)


def test_s1():
    m = lambda s: int(s[:2]) * 60 + int(s[3:])
    minutes, ce, pe = _day({m("09:20"): 100, m("09:35"): 160}, {m("09:20"): 100, m("09:35"): 60})
    r = S1.run_straddle(minutes, ce, pe, 65)
    ok = r.ce_exit == 160 and r.ce_exit_min == m("09:36") and r.pe_exit == 60 and r.gross == -1300 and r.exit_reason == "TIME"
    check("S1-1 one leg stops", ok, f"{r.exit_reason} gross {r.gross} CE out {r.ce_exit_min and S1.D.mstr(r.ce_exit_min)}")

    minutes, ce, pe = _day({m("09:20"): 100, m("10:00"): 80, m("11:00"): 95}, {m("09:20"): 100, m("10:00"): 80, m("11:00"): 95})
    r = S1.run_straddle(minutes, ce, pe, 65)
    check("S1-2 ratchet give-back", r.exit_reason == "TRAIL" and r.gross == 650 and r.final_lock == 1500,
          f"{r.exit_reason} gross {r.gross} lock {r.final_lock}")

    minutes, ce, pe = _day({m("09:20"): 100, m("10:00"): 90}, {m("09:20"): 100, m("10:00"): 95})
    r = S1.run_straddle(minutes, ce, pe, 65)
    check("S1-3 lock not armed", r.exit_reason == "TIME" and r.gross == 975, f"{r.exit_reason} gross {r.gross}")

    minutes, ce, pe = _day({m("09:20"): 100, m("10:00"): 147}, {m("09:20"): 100, m("10:00"): 147})
    r = S1.run_straddle(minutes, ce, pe, 65)
    check("S1-4 max loss", r.exit_reason == "MAXLOSS" and r.gross == -6110, f"{r.exit_reason} gross {r.gross}")

    # Expiry Tue 2026-03-03 with Mon 2026-03-02 a holiday (synthetic calendar)
    cal = [date(2026, 2, 25), date(2026, 2, 26), date(2026, 2, 27), date(2026, 3, 3), date(2026, 3, 4)]
    exp = date(2026, 3, 3)
    d = {x: S1.dte(x, exp, cal) for x in (date(2026, 3, 3), date(2026, 2, 27), date(2026, 2, 26))}
    check("S1-5 DTE", list(d.values()) == [0, 1, 2], str({str(k): v for k, v in d.items()}))

    # §3 formula. Note: §6.4 text says "peak 1,691 -> lock 0" but the §3 formula gives 500
    # (1691 >= 1500); the formula is followed (it also matches 2,438->1,000, 5,809->4,500, S1-2).
    check("lock levels §3/§6.4", [S1.lock_level(x, 1000, 500) for x in (975, 1200, 1691, 2438, 5809, 12525)] == [None, 0.0, 500, 1000, 4500, 11500])


if __name__ == "__main__":
    test_s2()
    test_s1()
    print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
    raise SystemExit(1 if FAILS else 0)
