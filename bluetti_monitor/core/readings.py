from bluetti_bt_lib.registers import ReadableRegisters

from .text import number

ALIASES = [
    ("ac_input_voltage", "grid_p1_voltage"),
    ("ac_input_frequency", "grid_frequency"),
    ("ctrl_ac", "ac_output_on"),
    ("ctrl_dc", "dc_output_on"),
    ("ctrl_power_lifting", "power_lifting_on"),
    ("ctrl_eco_ac", "ctrl_eco"),
]

NEEDED = {
    "total_battery_percent",
    "dc_output_power",
    "ac_output_power",
    "dc_input_power",
    "ac_input_power",
    "ac_input_frequency",
    "ac_input_voltage",
    "ac_input_current",
    "ctrl_ac",
    "ctrl_dc",
    "ctrl_eco_ac",
    "ctrl_eco_dc",
    "ctrl_charging_mode",
    "ctrl_power_lifting",
    "grid_p1_voltage",
    "grid_frequency",
    "ac_output_on",
    "dc_output_on",
    "power_lifting_on",
    "ctrl_eco",
}


def grid_state(data, threshold):
    voltage = number(data.get("ac_input_voltage"))
    if voltage is not None:
        return voltage >= threshold
    power = number(data.get("ac_input_power"))
    if power is not None:
        return power > 0
    return None


def load_of(data):
    return (number(data.get("ac_output_power")) or 0) + (number(data.get("dc_output_power")) or 0)


def seconds_left(data, capacity_wh):
    soc = number(data.get("total_battery_percent"))
    if soc is None or not capacity_wh:
        return None
    drain = (number(data.get("ac_output_power")) or 0) + (number(data.get("dc_output_power")) or 0)
    drain -= number(data.get("dc_input_power")) or 0
    if drain < 5:
        return None
    return soc / 100 * capacity_wh * 0.9 / drain * 3600


def plan_registers(device, span):
    fields = sorted((field for field in device.fields if field.name in NEEDED), key=lambda field: field.address)
    groups = []
    for field in fields:
        end = field.address + field.size
        if groups and end - groups[-1][0] <= span:
            groups[-1][1] = max(groups[-1][1], end)
        else:
            groups.append([field.address, end])
    return [ReadableRegisters(start, end - start) for start, end in groups]
