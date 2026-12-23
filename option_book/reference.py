"""Reference numbers from Option Book Spec §1 / §8 (NIFTY rows only) used for
reconciliation in the summary / PDF. SENSEX rows are omitted (not in scope)."""

# §8.1 expected totals by slippage (0%, 0.1%, 0.25% base, 0.5%, 1%)
EXPECTED = {
    "S1 NIFTY (0/1 DTE)": {"trades": 218, 0.0: 54_136, 0.001: 51_923, 0.0025: 44_577, 0.005: 32_104, 0.01: 7_120},
    "S2 STD all trades": {"trades": 167, 0.0: 124_560, 0.001: 120_761, 0.0025: 115_121, 0.005: 105_693, 0.01: 86_834},
    "S2 STD book window": {"trades": 166, 0.0025: 122_116},
}
# Spec book incl. SENSEX was +242,645; the NIFTY-only equivalent is S1 NIFTY + S2 book window.
EXPECTED_BOOK_NIFTY = 44_577 + 122_116

# §8.2 sleeve-2 reference trades
S2_TRADES = [
    dict(entry="2026-11-04 13:10", side="LONG", option="23850C", expiry="2026-11-09", exit="2026-11-09 15:20",
         reason="FORCED", px_in=161.10, px_out=1152.45, gross=74_351, net=73_939, close5=23796.17, line5=23694.15),
    dict(entry="2026-03-30 10:55", side="SHORT", option="22500P", expiry="2026-04-07", exit="2026-04-01 09:30",
         reason="SIGNAL", px_in=430.35, px_out=155.15, gross=-20_640, net=-20_819, close5=22489.23, line5=22649.94),
    dict(entry="2025-02-13 13:30", side="SHORT", option="23200P", expiry="2025-02-20", exit="2025-02-14 14:45",
         reason="SIGNAL", px_in=187.00, px_out=286.85, gross=7_489, net=7_324, close5=23165.90, line5=23227.23),
    dict(entry="2025-05-07 09:30", side="LONG", option="24400C", expiry="2025-05-08", exit="2025-05-07 10:10",
         reason="SIGNAL", px_in=100.75, px_out=37.20, gross=-4_766, net=-4_839, close5=24399.92, line5=24310.94),
    dict(entry="2025-08-28 12:25", side="SHORT", option="24600P", expiry="2025-09-02", exit="2025-09-01 10:00",
         reason="SIGNAL", px_in=110.85, px_out=78.75, gross=-2_408, net=-2_495, close5=24586.43, line5=24672.22),
]

# §8.3 sleeve-1 reference trades (NIFTY)
S1_TRADES = [
    dict(date="2024-11-21", dte=0, strike=23350, qty=75, ce_in=93.25, pe_in=95.20, reason="TIME", gross=12_960, net=12_809),
    dict(date="2025-05-28", dte=1, strike=24900, qty=75, ce_in=194.00, pe_in=211.95, reason="TIME", gross=11_715, net=11_452),
    dict(date="2025-01-29", dte=1, strike=23050, qty=75, ce_in=126.80, pe_in=136.10, reason="MAXLOSS", gross=-7_740, net=-7_996),
    dict(date="2026-03-30", dte=0, strike=22500, qty=65, ce_in=109.75, pe_in=116.85, reason="MAXLOSS", gross=-6_874, net=-7_093),
]

# §1 headline (both indexes) - shown for context only
SPEC_BOOK_TOTAL = 242_645
SPEC_PERIODS = [("2024-10-01", "2025-09-30"), ("2025-10-01", "2026-03-31"), ("2026-04-01", "2026-11-30")]
