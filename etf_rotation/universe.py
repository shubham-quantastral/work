"""Instruments. Core from ETF Rotation Study.pdf Section 3.1 minus SILVERBEES; sector list replaced (Dec-2026):
SILVERBEES moved from core to the sector list (its ratio is then SILVERBEES / NIFTYBEES like every sector)."""
CORE = ["NIFTYBEES", "HDFCSML250", "GOLDBEES"]
SECTORS = ["PVTBANIETF", "MOCAPITAL", "PHARMABEES", "AUTOBEES", "METALIETF", "FMCGIETF", "GROWWPOWER", "FINIETF",
           "INFRAIETF", "HEALTHIETF", "OILIETF", "BFSI", "CHEMICAL", "ENERGY", "GROWWHOSPI", "INSUREIETF",
           "COMMOIETF", "MOSERVICE", "MIDBANKADD", "MODEFENCE", "CPSEETF", "GROWWRAIL", "CONSUMBEES", "GROWWNET",
           "MOTOUR", "GROWWEV", "MAKEINDIA", "CONSUMER", "SILVERBEES"]
BENCH = "NIFTYBEES"               # sector ratios are sector / NIFTYBEES; also the buy & hold benchmark
ALL_ETFS = CORE + SECTORS
