import re

from bluetti_bt_lib.utils.device_info import get_type_by_bt_name

CAPACITY_WH = {
    "AC2A": 204,
    "AC50B": 448,
    "AC60": 403,
    "AC60P": 504,
    "AC70": 768,
    "AC70P": 864,
    "AC180": 1152,
    "AC180P": 1440,
    "AC200L": 2048,
    "AC200M": 2048,
    "AC200PL": 2304,
    "EB3A": 268,
    "EL30V2": 288,
    "EL100V2": 1024,
    "EP500": 5100,
    "EP500P": 5100,
}

EXPERIMENTAL = {"PR200V2": "PR100V2"}
EXPERIMENTAL_NAME = re.compile("^(" + "|".join(EXPERIMENTAL) + r")(\d+)$")


def model_of(name):
    kind = get_type_by_bt_name(name)
    if kind:
        return kind, kind
    match = EXPERIMENTAL_NAME.match(name or "")
    if match:
        return match[1], EXPERIMENTAL[match[1]]
    return None, None


def station_label(station):
    if not station:
        return ""
    name = station["name"]
    kind = station.get("type") or model_of(name)[0] or ""
    serial = name[len(kind):] if kind and name.startswith(kind) else ""
    label = f"{kind} · {serial}" if serial else name
    return label + " · experimental" if kind in EXPERIMENTAL else label


def capacity_of(config):
    if config.get("capacity_wh"):
        return config["capacity_wh"]
    station = config.get("station") or {}
    return CAPACITY_WH.get(station.get("type"))
