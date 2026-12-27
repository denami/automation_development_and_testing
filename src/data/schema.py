FEATURES = [
    "LIMIT_BAL",
    "PAY_0",
    *[f"PAY_{i}" for i in range(2, 7)],
    *[f"{prefix}{i}" for prefix in ("BILL_AMT", "PAY_AMT") for i in range(1, 7)],
]
