# service/scheme_service.py
import json

DATA_SOURCE = "data/all_schemes.json"

def fetch_schemes_from_government():
    with open(DATA_SOURCE) as f:
        schemes = json.load(f)
    return schemes
