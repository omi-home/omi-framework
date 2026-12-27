"""The HTTP statuses that say a model is down, for every harness adapter."""

MODEL_DOWN = (502, 503, 504, 529)   # 429 is a usage limit, not a model that is down
