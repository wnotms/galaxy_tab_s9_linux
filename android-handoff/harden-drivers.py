#!/usr/bin/env python3
"""Apply audited safety fixes and clean refactors to SM-X710 out-of-tree drivers.

Every patch uses exact single-match anchors against verified pristine sources so
builds are 100% deterministic and reproducible.
"""
from pathlib import Path
import sys


def sub_once(text: str, old: str, new: str, label: str) -> str:
    n = text.count(old)
    if n != 1:
        raise AssertionError(f"Patch anchor '{label}' matched {n} times (expected 1)")
    return text.replace(old, new, 1)


def patch_sm5714_battery(src: Path) -> None:
    path = src / "drivers/power/supply/sm5714_battery.c"
    b = path.read_text()

    # 1. Hard float voltage safety ceiling + JEITA cold/warm thermal states
    b = sub_once(
        b,
        "#define SM5714_POLL_INTERVAL_MS\t\t1000\n"
        "#define SM5714_CAPACITY_POLL_DIVIDER\t10\n\n"
        "enum sm5714_charge_thermal_state {\n"
        "\tSM5714_THERMAL_NORMAL,\n"
        "\tSM5714_THERMAL_REDUCED,\n"
        "\tSM5714_THERMAL_STOP,\n"
        "};",
        "#define SM5714_POLL_INTERVAL_MS\t\t1000\n"
        "#define SM5714_CAPACITY_POLL_DIVIDER\t10\n"
        "#define SM5714_MIN_SAFE_FLOAT_UV\t3700000U\n"
        "#define SM5714_MAX_SAFE_FLOAT_UV\t4450000U\n\n"
        "enum sm5714_charge_thermal_state {\n"
        "\tSM5714_THERMAL_NORMAL,\n"
        "\tSM5714_THERMAL_COLD_REDUCED,\n"
        "\tSM5714_THERMAL_WARM_REDUCED,\n"
        "\tSM5714_THERMAL_STOP,\n"
        "};",
        "sm5714 thermal enum & float ceiling",
    )

    # 2. Charge-limit struct fields
    b = sub_once(
        b,
        "\tbool fast_charge;\n};",
        "\tbool fast_charge;\n"
        "\tunsigned int charge_start_threshold;\n"
        "\tunsigned int charge_end_threshold;\n"
        "\tenum power_supply_charge_behaviour charge_behaviour;\n"
        "\tbool charge_limited;\n};",
        "sm5714 struct fields",
    )

    # 3. Forward declarations + charge limit evaluator
    b = sub_once(
        b,
        "static int sm5714_get_temp(struct sm5714_battery *sm, int *val);",
        "static int sm5714_get_temp(struct sm5714_battery *sm, int *val);\n"
        "static int sm5714_get_capacity(struct sm5714_battery *sm, int *val);\n\n"
        "static bool sm5714_eval_charge_limit(struct sm5714_battery *sm, int capacity)\n"
        "{\n"
        "\tunsigned int end = READ_ONCE(sm->charge_end_threshold);\n"
        "\tunsigned int start = READ_ONCE(sm->charge_start_threshold);\n"
        "\tenum power_supply_charge_behaviour beh = READ_ONCE(sm->charge_behaviour);\n"
        "\tbool limited = READ_ONCE(sm->charge_limited);\n\n"
        "\tif (beh == POWER_SUPPLY_CHARGE_BEHAVIOUR_INHIBIT_CHARGE) {\n"
        "\t\tlimited = true;\n"
        "\t} else if (end >= 100) {\n"
        "\t\tlimited = false;\n"
        "\t} else if (capacity >= 0) {\n"
        "\t\tunsigned int resume_at = min(start, end > 0 ? end - 1 : 0);\n\n"
        "\t\tif (capacity >= (int)end)\n"
        "\t\t\tlimited = true;\n"
        "\t\telse if (capacity <= (int)resume_at)\n"
        "\t\t\tlimited = false;\n"
        "\t}\n"
        "\tWRITE_ONCE(sm->charge_limited, limited);\n"
        "\treturn limited;\n"
        "}",
        "sm5714 eval helper",
    )

    # 4. Safe disable-charging helper + hard float voltage clamp
    b = sub_once(
        b,
        "static int sm5714_set_float_voltage(struct sm5714_battery *sm)\n"
        "{\n"
        "\tif (!sm->float_uv)\n"
        "\t\treturn 0;\n\n"
        "\treturn sm5714_chg_update_bits(sm, SM5714_CHG_REG_CHGCNTL4,\n"
        "\t\t\t\t      SM5714_CHG_BATREG_MASK,\n"
        "\t\t\t\t      sm5714_batreg_offset(sm->float_uv));\n"
        "}",
        "static int sm5714_disable_charging_locked(struct sm5714_battery *sm)\n"
        "{\n"
        "\treturn sm5714_chg_update_bits(sm, SM5714_CHG_REG_CNTL1,\n"
        "\t\t\t\t      SM5714_CHG_CNTL1_ENQ4FET, 0);\n"
        "}\n\n"
        "static int sm5714_set_float_voltage(struct sm5714_battery *sm)\n"
        "{\n"
        "\tunsigned int safe_uv;\n\n"
        "\tif (!sm->float_uv)\n"
        "\t\treturn 0;\n\n"
        "\tsafe_uv = clamp(sm->float_uv, SM5714_MIN_SAFE_FLOAT_UV,\n"
        "\t\t\tSM5714_MAX_SAFE_FLOAT_UV);\n"
        "\treturn sm5714_chg_update_bits(sm, SM5714_CHG_REG_CHGCNTL4,\n"
        "\t\t\t\t      SM5714_CHG_BATREG_MASK,\n"
        "\t\t\t\t      sm5714_batreg_offset(safe_uv));\n"
        "}",
        "sm5714 float voltage clamp & helper",
    )

    # 5. Fix unsigned underflow in sm5714_input_current_reg()
    b = sub_once(
        b,
        "static u8 sm5714_input_current_reg(unsigned int ma)\n"
        "{\n"
        "\treturn clamp_val((ma - 100) / 25, 0, 0x7f);\n"
        "}",
        "static u8 sm5714_input_current_reg(unsigned int ma)\n"
        "{\n"
        "\tif (ma <= 100)\n"
        "\t\treturn 0;\n\n"
        "\treturn clamp_val((ma - 100) / 25, 0U, 0x7fU);\n"
        "}",
        "sm5714 input_current_reg underflow fix",
    )

    # 6. Full JEITA cold + hot thermal protection with hysteresis
    b = sub_once(
        b,
        "static enum sm5714_charge_thermal_state\n"
        "sm5714_charge_thermal_state(struct sm5714_battery *sm, int temp)\n"
        "{\n"
        "\t/*\n"
        "\t * The stock X710 battery data uses 50.0 C as the wired\n"
        "\t * warm/overheat boundary.  Add a conservative reduced-current band from\n"
        "\t * 46.0 C, matching the stock mixed-temperature threshold.  A hard stop\n"
        "\t * recovers into that reduced band below 46.0 C; full current returns\n"
        "\t * only below the stock warm/normal boundary of 42.0 C.\n"
        "\t */\n"
        "\tif (sm->thermal_state == SM5714_THERMAL_STOP) {\n"
        "\t\tif (temp >= 460)\n"
        "\t\t\treturn SM5714_THERMAL_STOP;\n"
        "\t\tif (temp > 420)\n"
        "\t\t\treturn SM5714_THERMAL_REDUCED;\n"
        "\t}\n"
        "\tif (sm->thermal_state == SM5714_THERMAL_REDUCED && temp > 420) {\n"
        "\t\tif (temp >= 500)\n"
        "\t\t\treturn SM5714_THERMAL_STOP;\n"
        "\t\treturn SM5714_THERMAL_REDUCED;\n"
        "\t}\n\n"
        "\tif (temp >= 500)\n"
        "\t\treturn SM5714_THERMAL_STOP;\n"
        "\tif (temp >= 460)\n"
        "\t\treturn SM5714_THERMAL_REDUCED;\n"
        "\treturn SM5714_THERMAL_NORMAL;\n"
        "}",
        "static enum sm5714_charge_thermal_state\n"
        "sm5714_charge_thermal_state(struct sm5714_battery *sm, int temp)\n"
        "{\n"
        "\tenum sm5714_charge_thermal_state cur = READ_ONCE(sm->thermal_state);\n\n"
        "\t/*\n"
        "\t * Full JEITA envelope for Li-ion safety:\n"
        "\t *  - <= 0.0 C or >= 50.0 C: hard stop (prevents lithium plating & overheat)\n"
        "\t *  - < 10.0 C: cold reduced (<= 1.0 A), exits >= 13.0 C; stop exits >= 3.0 C\n"
        "\t *  - >= 46.0 C: warm reduced (<= 2.1 A), exits <= 42.0 C; stop exits < 46.0 C\n"
        "\t */\n"
        "\tif (temp <= 0 || temp >= 500)\n"
        "\t\treturn SM5714_THERMAL_STOP;\n\n"
        "\tswitch (cur) {\n"
        "\tcase SM5714_THERMAL_STOP:\n"
        "\t\tif (temp < 30 || temp >= 460)\n"
        "\t\t\treturn SM5714_THERMAL_STOP;\n"
        "\t\tif (temp < 130)\n"
        "\t\t\treturn SM5714_THERMAL_COLD_REDUCED;\n"
        "\t\tif (temp > 420)\n"
        "\t\t\treturn SM5714_THERMAL_WARM_REDUCED;\n"
        "\t\treturn SM5714_THERMAL_NORMAL;\n"
        "\tcase SM5714_THERMAL_COLD_REDUCED:\n"
        "\t\tif (temp >= 460)\n"
        "\t\t\treturn SM5714_THERMAL_WARM_REDUCED;\n"
        "\t\tif (temp < 130)\n"
        "\t\t\treturn SM5714_THERMAL_COLD_REDUCED;\n"
        "\t\treturn SM5714_THERMAL_NORMAL;\n"
        "\tcase SM5714_THERMAL_WARM_REDUCED:\n"
        "\t\tif (temp < 100)\n"
        "\t\t\treturn SM5714_THERMAL_COLD_REDUCED;\n"
        "\t\tif (temp > 420)\n"
        "\t\t\treturn SM5714_THERMAL_WARM_REDUCED;\n"
        "\t\treturn SM5714_THERMAL_NORMAL;\n"
        "\tdefault:\n"
        "\t\tif (temp < 100)\n"
        "\t\t\treturn SM5714_THERMAL_COLD_REDUCED;\n"
        "\t\tif (temp >= 460)\n"
        "\t\t\treturn SM5714_THERMAL_WARM_REDUCED;\n"
        "\t\treturn SM5714_THERMAL_NORMAL;\n"
        "\t}\n"
        "}",
        "sm5714 JEITA cold+hot thermal state",
    )

    # 7. Guard configure_charging against direct_charging, unreadable temp, charge limit, JEITA bands
    b = sub_once(
        b,
        "\tmutex_lock(&sm->chg_lock);\n"
        "\tif (READ_ONCE(sm->otg_active)) {\n"
        "\t\tret = -EBUSY;\n"
        "\t\tgoto out_unlock;\n"
        "\t}\n\n"
        "\ttypec_mv = sm->typec_mv;\n"
        "\ttypec_ma = sm->typec_ma;\n"
        "\tusb_type = sm5714_get_usb_type(sm);\n"
        "\tif (usb_type < 0) {\n"
        "\t\tret = usb_type;\n"
        "\t\tgoto out_unlock;\n"
        "\t}\n\n"
        "\tthermal_state = sm->thermal_state;\n"
        "\tif (!sm5714_get_temp(sm, &temp)) {\n"
        "\t\tthermal_state = sm5714_charge_thermal_state(sm, temp);\n"
        "\t\tsm->thermal_state = thermal_state;\n"
        "\t}\n\n"
        "\tif (thermal_state == SM5714_THERMAL_STOP) {\n"
        "\t\tret = sm5714_chg_update_bits(sm, SM5714_CHG_REG_CNTL1,\n"
        "\t\t\t\t\t     SM5714_CHG_CNTL1_ENQ4FET, 0);\n"
        "\t\tif (!ret)\n"
        "\t\t\tdev_warn(sm->dev,\n"
        "\t\t\t\t \"charging suspended at battery temperature %d.%d C\\n\",\n"
        "\t\t\t\t temp / 10, abs(temp % 10));\n"
        "\t\tgoto out_unlock;\n"
        "\t}",
        "\tmutex_lock(&sm->chg_lock);\n"
        "\tif (READ_ONCE(sm->otg_active) || READ_ONCE(sm->direct_charging)) {\n"
        "\t\tret = -EBUSY;\n"
        "\t\tgoto out_unlock;\n"
        "\t}\n\n"
        "\ttypec_mv = READ_ONCE(sm->typec_mv);\n"
        "\ttypec_ma = READ_ONCE(sm->typec_ma);\n"
        "\tusb_type = sm5714_get_usb_type(sm);\n"
        "\tif (usb_type < 0) {\n"
        "\t\tret = usb_type;\n"
        "\t\tgoto out_unlock;\n"
        "\t}\n\n"
        "\ttemp = 0;\n"
        "\tret = sm5714_get_temp(sm, &temp);\n"
        "\tif (ret) {\n"
        "\t\tdev_warn_ratelimited(sm->dev,\n"
        "\t\t\t\t     \"battery temperature unreadable (%d); suspending charging\\n\",\n"
        "\t\t\t\t     ret);\n"
        "\t\tWRITE_ONCE(sm->thermal_state, SM5714_THERMAL_STOP);\n"
        "\t\tret = sm5714_disable_charging_locked(sm);\n"
        "\t\tgoto out_unlock;\n"
        "\t}\n\n"
        "\tthermal_state = sm5714_charge_thermal_state(sm, temp);\n"
        "\tWRITE_ONCE(sm->thermal_state, thermal_state);\n\n"
        "\tif (thermal_state == SM5714_THERMAL_STOP) {\n"
        "\t\tret = sm5714_disable_charging_locked(sm);\n"
        "\t\tif (!ret)\n"
        "\t\t\tdev_warn_ratelimited(sm->dev,\n"
        "\t\t\t\t\t     \"charging suspended at battery temperature %d.%d C\\n\",\n"
        "\t\t\t\t\t     temp / 10, abs(temp % 10));\n"
        "\t\tgoto out_unlock;\n"
        "\t}\n\n"
        "\t{\n"
        "\t\tint cap = READ_ONCE(sm->last_capacity);\n\n"
        "\t\tif (sm5714_get_capacity(sm, &cap))\n"
        "\t\t\tcap = READ_ONCE(sm->last_capacity);\n"
        "\t\tif (sm5714_eval_charge_limit(sm, cap)) {\n"
        "\t\t\tret = sm5714_disable_charging_locked(sm);\n"
        "\t\t\tgoto out_unlock;\n"
        "\t\t}\n"
        "\t}",
        "sm5714 configure_charging safety guards",
    )

    b = sub_once(
        b,
        "\t\tif (sm->fast_charge) {",
        "\t\tif (READ_ONCE(sm->fast_charge)) {",
        "sm5714 fast_charge READ_ONCE",
    )

    b = sub_once(
        b,
        "\tif (thermal_state == SM5714_THERMAL_REDUCED) {\n"
        "\t\t/*\n"
        "\t\t * Keep the fixed-PD input budget available: the panel/GPU can\n"
        "\t\t * consume most of a 9 W cap by themselves.  The stock switching\n"
        "\t\t * charger uses 2.1 A battery current on this board, so use that\n"
        "\t\t * well-tested value in the warm band and reserve the hard cutoff\n"
        "\t\t * for 50 C.\n"
        "\t\t */\n"
        "\t\tfast_ma = min(fast_ma, 2100U);\n"
        "\t}",
        "\tif (thermal_state == SM5714_THERMAL_COLD_REDUCED) {\n"
        "\t\tfast_ma = min(fast_ma, 1000U);\n"
        "\t} else if (thermal_state == SM5714_THERMAL_WARM_REDUCED) {\n"
        "\t\t/*\n"
        "\t\t * Keep the fixed-PD input budget available: the panel/GPU can\n"
        "\t\t * consume most of a 9 W cap by themselves.  The stock switching\n"
        "\t\t * charger uses 2.1 A battery current on this board, so use that\n"
        "\t\t * well-tested value in the warm band and reserve the hard cutoff\n"
        "\t\t * for 50 C.\n"
        "\t\t */\n"
        "\t\tfast_ma = min(fast_ma, 2100U);\n"
        "\t}",
        "sm5714 cold & warm fast_ma caps",
    )

    # 8. Harden sm5714_battery_set_direct_charge() under chg_lock
    b = sub_once(
        b,
        "\tif (active) {\n"
        "\t\tret = sm5714_get_temp(sm, &temp);\n"
        "\t\tif (ret)\n"
        "\t\t\tgoto out;\n"
        "\t\tif (temp < 100 || temp >= 420) {\n"
        "\t\t\tret = -ERANGE;\n"
        "\t\t\tgoto out;\n"
        "\t\t}\n\n"
        "\t\tWRITE_ONCE(sm->direct_charging, true);\n"
        "\t\tmutex_lock(&sm->chg_lock);\n"
        "\t\tret = sm5714_chg_update_bits(sm, SM5714_CHG_REG_CNTL1,\n"
        "\t\t\t\t\t     SM5714_CHG_CNTL1_ENQ4FET, 0);\n"
        "\t\tmutex_unlock(&sm->chg_lock);\n"
        "\t\tif (ret)\n"
        "\t\t\tWRITE_ONCE(sm->direct_charging, false);\n"
        "\t} else {",
        "\tif (active) {\n"
        "\t\tmutex_lock(&sm->chg_lock);\n"
        "\t\tif (READ_ONCE(sm->otg_active) ||\n"
        "\t\t    READ_ONCE(sm->charge_limited) ||\n"
        "\t\t    READ_ONCE(sm->thermal_state) == SM5714_THERMAL_STOP ||\n"
        "\t\t    sm5714_get_online(sm) <= 0) {\n"
        "\t\t\tret = -EBUSY;\n"
        "\t\t\tmutex_unlock(&sm->chg_lock);\n"
        "\t\t\tgoto out;\n"
        "\t\t}\n"
        "\t\tret = sm5714_get_temp(sm, &temp);\n"
        "\t\tif (ret) {\n"
        "\t\t\tmutex_unlock(&sm->chg_lock);\n"
        "\t\t\tgoto out;\n"
        "\t\t}\n"
        "\t\tif (temp < 100 || temp >= 420) {\n"
        "\t\t\tret = -ERANGE;\n"
        "\t\t\tmutex_unlock(&sm->chg_lock);\n"
        "\t\t\tgoto out;\n"
        "\t\t}\n\n"
        "\t\tret = sm5714_disable_charging_locked(sm);\n"
        "\t\tif (!ret)\n"
        "\t\t\tWRITE_ONCE(sm->direct_charging, true);\n"
        "\t\tmutex_unlock(&sm->chg_lock);\n"
        "\t} else {",
        "sm5714 direct_charge atomic arbitration",
    )

    # 9. Keep sm5714_global_lock across restore_charging in set_otg() (no UAF, consistent lock order)
    b = sub_once(
        b,
        "out_notify:\n"
        "\tpower_supply_changed(sm->psy_usb);\n"
        "\tpower_supply_changed(sm->psy_bat);\n"
        "out_global:\n"
        "\tmutex_unlock(&sm5714_global_lock);\n\n"
        "\t/*\n"
        "\t * configure_charging() takes chg_lock and consults the exported state;\n"
        "\t * run it after dropping the global lock used by TCPM callbacks.\n"
        "\t */\n"
        "\tif (!ret && restore_charging)\n"
        "\t\tret = sm5714_configure_charging(sm);\n\n"
        "\treturn ret;",
        "\tif (!ret && restore_charging && !READ_ONCE(sm->direct_charging))\n"
        "\t\tret = sm5714_configure_charging(sm);\n\n"
        "out_notify:\n"
        "\tpower_supply_changed(sm->psy_usb);\n"
        "\tpower_supply_changed(sm->psy_bat);\n"
        "out_global:\n"
        "\tmutex_unlock(&sm5714_global_lock);\n\n"
        "\treturn ret;",
        "sm5714 set_otg lock safety",
    )

    # 10. Expose native charge limit properties + safe set_property
    b = sub_once(
        b,
        "\tcase POWER_SUPPLY_PROP_VOLTAGE_MIN_DESIGN:\n"
        "\t\tif (!sm->info ||\n"
        "\t\t    sm->info->voltage_min_design_uv < 0)\n"
        "\t\t\treturn -ENODATA;\n"
        "\t\tval->intval = sm->info->voltage_min_design_uv;\n"
        "\t\treturn 0;\n"
        "\tdefault:\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n\n"
        "\treturn ret;\n"
        "}",
        "\tcase POWER_SUPPLY_PROP_VOLTAGE_MIN_DESIGN:\n"
        "\t\tif (!sm->info ||\n"
        "\t\t    sm->info->voltage_min_design_uv < 0)\n"
        "\t\t\treturn -ENODATA;\n"
        "\t\tval->intval = sm->info->voltage_min_design_uv;\n"
        "\t\treturn 0;\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_CONTROL_START_THRESHOLD:\n"
        "\t\tval->intval = READ_ONCE(sm->charge_start_threshold);\n"
        "\t\treturn 0;\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_CONTROL_END_THRESHOLD:\n"
        "\t\tval->intval = READ_ONCE(sm->charge_end_threshold);\n"
        "\t\treturn 0;\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_BEHAVIOUR:\n"
        "\t\tval->intval = READ_ONCE(sm->charge_behaviour);\n"
        "\t\treturn 0;\n"
        "\tdefault:\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n\n"
        "\treturn ret;\n"
        "}\n\n"
        "static int sm5714_bat_property_is_writeable(struct power_supply *psy,\n"
        "\t\t\t\t\t    enum power_supply_property psp)\n"
        "{\n"
        "\tswitch (psp) {\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_CONTROL_START_THRESHOLD:\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_CONTROL_END_THRESHOLD:\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_BEHAVIOUR:\n"
        "\t\treturn 1;\n"
        "\tdefault:\n"
        "\t\treturn 0;\n"
        "\t}\n"
        "}\n\n"
        "static int sm5714_bat_set_property(struct power_supply *psy,\n"
        "\t\t\t\t   enum power_supply_property psp,\n"
        "\t\t\t\t   const union power_supply_propval *val)\n"
        "{\n"
        "\tstruct sm5714_battery *sm = power_supply_get_drvdata(psy);\n"
        "\tint cap;\n\n"
        "\tswitch (psp) {\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_CONTROL_START_THRESHOLD:\n"
        "\t\tif (val->intval < 0 || val->intval > 99)\n"
        "\t\t\treturn -EINVAL;\n"
        "\t\tWRITE_ONCE(sm->charge_start_threshold, val->intval);\n"
        "\t\tbreak;\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_CONTROL_END_THRESHOLD:\n"
        "\t\tif (val->intval < 50 || val->intval > 100)\n"
        "\t\t\treturn -EINVAL;\n"
        "\t\tWRITE_ONCE(sm->charge_end_threshold, val->intval);\n"
        "\t\tif (READ_ONCE(sm->charge_start_threshold) >= val->intval)\n"
        "\t\t\tWRITE_ONCE(sm->charge_start_threshold,\n"
        "\t\t\t\t   val->intval > 5 ? val->intval - 5 : 0);\n"
        "\t\tbreak;\n"
        "\tcase POWER_SUPPLY_PROP_CHARGE_BEHAVIOUR:\n"
        "\t\tif (val->intval != POWER_SUPPLY_CHARGE_BEHAVIOUR_AUTO &&\n"
        "\t\t    val->intval != POWER_SUPPLY_CHARGE_BEHAVIOUR_INHIBIT_CHARGE)\n"
        "\t\t\treturn -EINVAL;\n"
        "\t\tWRITE_ONCE(sm->charge_behaviour, val->intval);\n"
        "\t\tbreak;\n"
        "\tdefault:\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n\n"
        "\tif (sm5714_get_capacity(sm, &cap))\n"
        "\t\tcap = READ_ONCE(sm->last_capacity);\n"
        "\tsm5714_eval_charge_limit(sm, cap);\n"
        "\tif (sm5714_get_online(sm) > 0 && !READ_ONCE(sm->direct_charging))\n"
        "\t\tsm5714_configure_charging(sm);\n"
        "\tpower_supply_changed(sm->psy_bat);\n"
        "\treturn 0;\n"
        "}",
        "sm5714 bat_get/set_property",
    )

    b = sub_once(
        b,
        "\tPOWER_SUPPLY_PROP_CHARGE_FULL_DESIGN,\n"
        "\tPOWER_SUPPLY_PROP_TEMP,\n"
        "};",
        "\tPOWER_SUPPLY_PROP_CHARGE_FULL_DESIGN,\n"
        "\tPOWER_SUPPLY_PROP_TEMP,\n"
        "\tPOWER_SUPPLY_PROP_CHARGE_CONTROL_START_THRESHOLD,\n"
        "\tPOWER_SUPPLY_PROP_CHARGE_CONTROL_END_THRESHOLD,\n"
        "\tPOWER_SUPPLY_PROP_CHARGE_BEHAVIOUR,\n"
        "};",
        "sm5714 bat_props",
    )

    b = sub_once(
        b,
        "static const struct power_supply_desc sm5714_bat_desc = {\n"
        "\t.name\t\t= \"sm5714-battery\",\n"
        "\t.type\t\t= POWER_SUPPLY_TYPE_BATTERY,\n"
        "\t.properties\t= sm5714_bat_props,\n"
        "\t.num_properties\t= ARRAY_SIZE(sm5714_bat_props),\n"
        "\t.get_property\t= sm5714_bat_get_property,\n"
        "};",
        "static const struct power_supply_desc sm5714_bat_desc = {\n"
        "\t.name\t\t\t= \"sm5714-battery\",\n"
        "\t.type\t\t\t= POWER_SUPPLY_TYPE_BATTERY,\n"
        "\t.charge_behaviours\t= BIT(POWER_SUPPLY_CHARGE_BEHAVIOUR_AUTO) |\n"
        "\t\t\t\t  BIT(POWER_SUPPLY_CHARGE_BEHAVIOUR_INHIBIT_CHARGE),\n"
        "\t.properties\t\t= sm5714_bat_props,\n"
        "\t.num_properties\t\t= ARRAY_SIZE(sm5714_bat_props),\n"
        "\t.get_property\t\t= sm5714_bat_get_property,\n"
        "\t.set_property\t\t= sm5714_bat_set_property,\n"
        "\t.property_is_writeable\t= sm5714_bat_property_is_writeable,\n"
        "};",
        "sm5714 bat_desc",
    )

    # 11. Harden poll_work: lock thermal_state, charge limit, and unplug ENQ4FET write
    b = sub_once(
        b,
        "\told_thermal_state = sm->thermal_state;\n"
        "\tif (online > 0 && !sm5714_get_temp(sm, &temp))\n"
        "\t\tsm->thermal_state = sm5714_charge_thermal_state(sm, temp);\n"
        "\tif (online > 0 && sm->thermal_state != old_thermal_state) {\n"
        "\t\tdev_info(sm->dev, \"charging thermal state %d -> %d at %d.%d C\\n\",\n"
        "\t\t\t old_thermal_state, sm->thermal_state,\n"
        "\t\t\t temp / 10, abs(temp % 10));\n"
        "\t\tsm5714_configure_charging(sm);\n"
        "\t\tstatus = sm5714_get_status(sm);\n"
        "\t}\n\n"
        "\t/*\n"
        "\t * Samsung's shutdown leaves Q4 open.  Recover it at boot or after a\n"
        "\t * cable insertion, but do not override thermal/full-charge decisions\n"
        "\t * when the charging path is already enabled.\n"
        "\t */\n"
        "\tif (online > 0 && !READ_ONCE(sm->direct_charging) &&\n"
        "\t    status == POWER_SUPPLY_STATUS_NOT_CHARGING &&\n"
        "\t    sm->thermal_state != SM5714_THERMAL_STOP) {\n"
        "\t\tcntl1 = i2c_smbus_read_byte_data(sm->chg, SM5714_CHG_REG_CNTL1);\n"
        "\t\tif (cntl1 >= 0 && !(cntl1 & SM5714_CHG_CNTL1_ENQ4FET) &&\n"
        "\t\t    !sm5714_configure_charging(sm))\n"
        "\t\t\tstatus = sm5714_get_status(sm);\n"
        "\t}\n\n"
        "\tif (status >= 0 &&\n"
        "\t    (status != sm->last_status || capacity != sm->last_capacity)) {\n"
        "\t\tsm->last_status = status;\n"
        "\t\tsm->last_capacity = capacity;\n"
        "\t\tpower_supply_changed(sm->psy_bat);\n"
        "\t}\n\n"
        "\tif (online >= 0 && !!online != sm->last_online) {\n"
        "\t\tsm->last_online = online;\n"
        "\t\tif (!online)\n"
        "\t\t\tsm5714_chg_update_bits(sm, SM5714_CHG_REG_CNTL1,\n"
        "\t\t\t\t\t       SM5714_CHG_CNTL1_ENQ4FET, 0);",
        "\told_thermal_state = READ_ONCE(sm->thermal_state);\n"
        "\tif (online > 0 && !sm5714_get_temp(sm, &temp)) {\n"
        "\t\tenum sm5714_charge_thermal_state new_state;\n\n"
        "\t\tnew_state = sm5714_charge_thermal_state(sm, temp);\n"
        "\t\tif (new_state != old_thermal_state) {\n"
        "\t\t\tWRITE_ONCE(sm->thermal_state, new_state);\n"
        "\t\t\tdev_info(sm->dev, \"charging thermal state %d -> %d at %d.%d C\\n\",\n"
        "\t\t\t\t old_thermal_state, new_state,\n"
        "\t\t\t\t temp / 10, abs(temp % 10));\n"
        "\t\t\tif (!READ_ONCE(sm->direct_charging)) {\n"
        "\t\t\t\tsm5714_configure_charging(sm);\n"
        "\t\t\t\tstatus = sm5714_get_status(sm);\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n\n"
        "\t{\n"
        "\t\tbool old_limited = READ_ONCE(sm->charge_limited);\n"
        "\t\tbool new_limited = sm5714_eval_charge_limit(sm, capacity);\n\n"
        "\t\tif (online > 0 && new_limited != old_limited) {\n"
        "\t\t\tdev_info(sm->dev, \"charge limit %s at %d%% (end=%u%% start=%u%%)\\n\",\n"
        "\t\t\t\t new_limited ? \"reached\" : \"cleared\", capacity,\n"
        "\t\t\t\t READ_ONCE(sm->charge_end_threshold),\n"
        "\t\t\t\t READ_ONCE(sm->charge_start_threshold));\n"
        "\t\t\tif (!READ_ONCE(sm->direct_charging)) {\n"
        "\t\t\t\tsm5714_configure_charging(sm);\n"
        "\t\t\t\tstatus = sm5714_get_status(sm);\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n\n"
        "\t/*\n"
        "\t * Samsung's shutdown leaves Q4 open.  Recover it at boot or after a\n"
        "\t * cable insertion, but do not override thermal/full-charge decisions\n"
        "\t * when the charging path is already enabled.\n"
        "\t */\n"
        "\tif (online > 0 && !READ_ONCE(sm->direct_charging) &&\n"
        "\t    status == POWER_SUPPLY_STATUS_NOT_CHARGING &&\n"
        "\t    READ_ONCE(sm->thermal_state) != SM5714_THERMAL_STOP &&\n"
        "\t    !READ_ONCE(sm->charge_limited)) {\n"
        "\t\tcntl1 = i2c_smbus_read_byte_data(sm->chg, SM5714_CHG_REG_CNTL1);\n"
        "\t\tif (cntl1 >= 0 && !(cntl1 & SM5714_CHG_CNTL1_ENQ4FET) &&\n"
        "\t\t    !sm5714_configure_charging(sm))\n"
        "\t\t\tstatus = sm5714_get_status(sm);\n"
        "\t}\n\n"
        "\tif (status >= 0 &&\n"
        "\t    (status != sm->last_status || capacity != sm->last_capacity)) {\n"
        "\t\tsm->last_status = status;\n"
        "\t\tWRITE_ONCE(sm->last_capacity, capacity);\n"
        "\t\tpower_supply_changed(sm->psy_bat);\n"
        "\t}\n\n"
        "\tif (online >= 0 && !!online != sm->last_online) {\n"
        "\t\tsm->last_online = online;\n"
        "\t\tif (!online) {\n"
        "\t\t\tmutex_lock(&sm->chg_lock);\n"
        "\t\t\tsm5714_disable_charging_locked(sm);\n"
        "\t\t\tmutex_unlock(&sm->chg_lock);\n"
        "\t\t}",
        "sm5714 poll_work locking & charge limit",
    )

    # 12. Harden fast_charge_store() & sm5714_battery_fast_charge_enabled()
    b = sub_once(
        b,
        "\treturn sysfs_emit(buf, \"%d\\n\", sm->fast_charge);\n"
        "}\n\n"
        "static ssize_t fast_charge_store(struct device *dev,\n"
        "\t\t\t\t struct device_attribute *attr,\n"
        "\t\t\t\t const char *buf, size_t count)\n"
        "{\n"
        "\tstruct sm5714_battery *sm = dev_get_drvdata(dev);\n"
        "\tbool enabled;\n"
        "\tint ret;\n\n"
        "\tret = kstrtobool(buf, &enabled);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\tif (sm->fast_charge == enabled)\n"
        "\t\treturn count;\n\n"
        "\tsm->fast_charge = enabled;\n"
        "\tdev_info(dev, \"fast charging %s\\n\",\n"
        "\t\t enabled ? \"enabled\" : \"disabled\");\n"
        "\tsm5714_configure_charging(sm);\n\n"
        "\treturn count;\n"
        "}",
        "\treturn sysfs_emit(buf, \"%d\\n\", READ_ONCE(sm->fast_charge));\n"
        "}\n\n"
        "static ssize_t fast_charge_store(struct device *dev,\n"
        "\t\t\t\t struct device_attribute *attr,\n"
        "\t\t\t\t const char *buf, size_t count)\n"
        "{\n"
        "\tstruct sm5714_battery *sm = dev_get_drvdata(dev);\n"
        "\tbool enabled;\n"
        "\tint ret;\n\n"
        "\tret = kstrtobool(buf, &enabled);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\tif (READ_ONCE(sm->fast_charge) == enabled)\n"
        "\t\treturn count;\n\n"
        "\tWRITE_ONCE(sm->fast_charge, enabled);\n"
        "\tdev_info(dev, \"fast charging %s\\n\",\n"
        "\t\t enabled ? \"enabled\" : \"disabled\");\n"
        "\tif (sm5714_get_online(sm) > 0 && !READ_ONCE(sm->direct_charging))\n"
        "\t\tsm5714_configure_charging(sm);\n\n"
        "\treturn count;\n"
        "}",
        "sm5714 fast_charge_store safety",
    )

    b = sub_once(
        b,
        "bool sm5714_battery_fast_charge_enabled(void)\n"
        "{\n"
        "\tstruct sm5714_battery *sm;\n\n"
        "\tmutex_lock(&sm5714_global_lock);\n"
        "\tsm = sm5714_primary;\n"
        "\tmutex_unlock(&sm5714_global_lock);\n\n"
        "\treturn sm && sm->fast_charge;\n"
        "}",
        "bool sm5714_battery_fast_charge_enabled(void)\n"
        "{\n"
        "\tstruct sm5714_battery *sm;\n"
        "\tbool enabled = false;\n\n"
        "\tmutex_lock(&sm5714_global_lock);\n"
        "\tsm = sm5714_primary;\n"
        "\tif (sm)\n"
        "\t\tenabled = READ_ONCE(sm->fast_charge) &&\n"
        "\t\t\t  !READ_ONCE(sm->charge_limited) &&\n"
        "\t\t\t  !READ_ONCE(sm->otg_active) &&\n"
        "\t\t\t  READ_ONCE(sm->thermal_state) != SM5714_THERMAL_STOP;\n"
        "\tmutex_unlock(&sm5714_global_lock);\n\n"
        "\treturn enabled;\n"
        "}",
        "sm5714 fast_charge_enabled lock safety",
    )

    # 13. Probe defaults + float voltage clamp + safe .shutdown callback
    b = sub_once(
        b,
        "\tsm->dev = dev;\n\tsm->chg = client;",
        "\tsm->dev = dev;\n"
        "\tsm->chg = client;\n"
        "\tsm->charge_start_threshold = 95;\n"
        "\tsm->charge_end_threshold = 100;\n"
        "\tsm->charge_behaviour = POWER_SUPPLY_CHARGE_BEHAVIOUR_AUTO;",
        "sm5714 probe defaults",
    )

    b = sub_once(
        b,
        "\tif (sm->info && sm->info->voltage_max_design_uv > 0) {\n"
        "\t\tsm->float_uv = sm->info->voltage_max_design_uv;\n"
        "\t\tret = sm5714_set_float_voltage(sm);",
        "\tif (sm->info && sm->info->voltage_max_design_uv > 0) {\n"
        "\t\tif (sm->info->voltage_max_design_uv > SM5714_MAX_SAFE_FLOAT_UV)\n"
        "\t\t\tdev_warn(dev, \"clamping float voltage %d uV to %u uV\\n\",\n"
        "\t\t\t\t sm->info->voltage_max_design_uv,\n"
        "\t\t\t\t SM5714_MAX_SAFE_FLOAT_UV);\n"
        "\t\tsm->float_uv = clamp_t(unsigned int,\n"
        "\t\t\t\t       sm->info->voltage_max_design_uv,\n"
        "\t\t\t\t       SM5714_MIN_SAFE_FLOAT_UV,\n"
        "\t\t\t\t       SM5714_MAX_SAFE_FLOAT_UV);\n"
        "\t\tmutex_lock(&sm->chg_lock);\n"
        "\t\tret = sm5714_set_float_voltage(sm);\n"
        "\t\tmutex_unlock(&sm->chg_lock);",
        "sm5714 probe float voltage clamp",
    )

    b = sub_once(
        b,
        "static struct i2c_driver sm5714_driver = {\n"
        "\t.driver = {\n"
        "\t\t.name = \"sm5714-battery\",\n"
        "\t\t.of_match_table = sm5714_of_match,\n"
        "\t\t.pm = pm_sleep_ptr(&sm5714_pm_ops),\n"
        "\t},\n"
        "\t.probe = sm5714_probe,\n"
        "\t.id_table = sm5714_i2c_id,\n"
        "};",
        "static void sm5714_shutdown(struct i2c_client *client)\n"
        "{\n"
        "\tstruct sm5714_battery *sm = i2c_get_clientdata(client);\n\n"
        "\tcancel_delayed_work_sync(&sm->poll_work);\n"
        "\tmutex_lock(&sm->chg_lock);\n"
        "\tif (READ_ONCE(sm->otg_active)) {\n"
        "\t\tsm5714_chg_update_bits(sm, SM5714_CHG_REG_CNTL2,\n"
        "\t\t\t\t       SM5714_CHG_CNTL2_MODE_MASK,\n"
        "\t\t\t\t       SM5714_CHG_CNTL2_CHARGING);\n"
        "\t\tsm5714_muic_set_otg_path(sm, false);\n"
        "\t\tWRITE_ONCE(sm->otg_active, false);\n"
        "\t}\n"
        "\tsm5714_disable_charging_locked(sm);\n"
        "\ti2c_smbus_write_byte_data(sm->chg, SM5714_CHG_REG_VBUSCNTL,\n"
        "\t\t\t\t  sm5714_input_current_reg(500));\n"
        "\tmutex_unlock(&sm->chg_lock);\n"
        "}\n\n"
        "static struct i2c_driver sm5714_driver = {\n"
        "\t.driver = {\n"
        "\t\t.name = \"sm5714-battery\",\n"
        "\t\t.of_match_table = sm5714_of_match,\n"
        "\t\t.pm = pm_sleep_ptr(&sm5714_pm_ops),\n"
        "\t},\n"
        "\t.probe = sm5714_probe,\n"
        "\t.shutdown = sm5714_shutdown,\n"
        "\t.id_table = sm5714_i2c_id,\n"
        "};",
        "sm5714 safe shutdown",
    )

    path.write_text(b)
    print("Hardened sm5714_battery.c")


def patch_sm5440_direct(src: Path) -> None:
    path = src / "drivers/power/supply/sm5440_direct.c"
    s = path.read_text()

    # 1. Separate error code from signed value in psy_get (negative temps != errno)
    s = sub_once(
        s,
        "static int sm5440_psy_get(struct power_supply *psy,\n"
        "\t\t\t  enum power_supply_property prop)\n"
        "{\n"
        "\tunion power_supply_propval val;\n"
        "\tint ret;\n\n"
        "\tret = power_supply_get_property(psy, prop, &val);\n"
        "\treturn ret ? ret : val.intval;\n"
        "}",
        "static int sm5440_psy_get_val(struct power_supply *psy,\n"
        "\t\t\t      enum power_supply_property prop, int *out)\n"
        "{\n"
        "\tunion power_supply_propval val;\n"
        "\tint ret;\n\n"
        "\tret = power_supply_get_property(psy, prop, &val);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\t*out = val.intval;\n"
        "\treturn 0;\n"
        "}",
        "sm5440 psy_get_val",
    )

    s = sub_once(
        s,
        "\tbattery_uv = sm5440_psy_get(sm->battery, POWER_SUPPLY_PROP_VOLTAGE_NOW);\n"
        "\tif (battery_uv < 0)\n"
        "\t\treturn battery_uv;",
        "\tret = sm5440_psy_get_val(sm->battery, POWER_SUPPLY_PROP_VOLTAGE_NOW,\n"
        "\t\t\t\t &battery_uv);\n"
        "\tif (ret)\n"
        "\t\treturn ret;",
        "sm5440 refresh_pps psy_get_val",
    )

    # 2. Clamp switching frequency against underflow/overflow
    s = sub_once(
        s,
        "static int sm5440_set_freq(struct sm5440_direct *sm, int khz)\n"
        "{\n"
        "\treturn i2c_smbus_write_byte_data(sm->client, SM5440_REG_CNTL7,\n"
        "\t\t\t\t\t (khz - 250) / 50);\n"
        "}",
        "static int sm5440_set_freq(struct sm5440_direct *sm, int khz)\n"
        "{\n"
        "\tkhz = clamp(khz, 250, 1500);\n"
        "\treturn i2c_smbus_write_byte_data(sm->client, SM5440_REG_CNTL7,\n"
        "\t\t\t\t\t (khz - 250) / 50);\n"
        "}",
        "sm5440 set_freq clamp",
    )

    # 3. Upper-bound VBUS OVP check before turning pump ON
    s = sub_once(
        s,
        "\t\tif (vbus_mv >= target_mv - 500)\n"
        "\t\t\treturn 0;",
        "\t\tif (vbus_mv > 10800) {\n"
        "\t\t\tdev_warn(sm->dev,\n"
        "\t\t\t\t \"PPS bus over-voltage: measured=%dmV (target=%dmV)\\n\",\n"
        "\t\t\t\t vbus_mv, target_mv);\n"
        "\t\t\treturn -ERANGE;\n"
        "\t\t}\n"
        "\t\tif (vbus_mv >= target_mv - 500)\n"
        "\t\t\treturn 0;",
        "sm5440 wait_vbus_settled ovp guard",
    )

    # 4. Update sm5440_start() to use psy_get_val & re-check fast_charge before pump_on
    s = sub_once(
        s,
        "\tbattery_uv = sm5440_psy_get(sm->battery,\n"
        "\t\t\t\t    POWER_SUPPLY_PROP_VOLTAGE_NOW);\n"
        "\tif (battery_uv < 0)\n"
        "\t\treturn battery_uv;",
        "\tret = sm5440_psy_get_val(sm->battery,\n"
        "\t\t\t\t POWER_SUPPLY_PROP_VOLTAGE_NOW, &battery_uv);\n"
        "\tif (ret)\n"
        "\t\treturn ret;",
        "sm5440 start psy_get_val",
    )

    s = sub_once(
        s,
        "\tret = sm5440_pump_on(sm);\n"
        "\tif (ret)\n"
        "\t\tgoto restore;",
        "\tif (!sm5714_battery_fast_charge_enabled()) {\n"
        "\t\tret = -ECANCELED;\n"
        "\t\tgoto restore;\n"
        "\t}\n\n"
        "\tret = sm5440_pump_on(sm);\n"
        "\tif (ret)\n"
        "\t\tgoto restore;",
        "sm5440 start pre-pump_on guard",
    )

    # 5. Update sm5440_eligible() to respect charge_control_end_threshold and psy_get_val
    s = sub_once(
        s,
        "static bool sm5440_eligible(struct sm5440_direct *sm)\n"
        "{\n"
        "\tint capacity, online, temp, voltage;\n\n"
        "\tonline = sm5440_psy_get(sm->tcpm, POWER_SUPPLY_PROP_ONLINE);\n"
        "\tcapacity = sm5440_psy_get(sm->battery, POWER_SUPPLY_PROP_CAPACITY);\n"
        "\ttemp = sm5440_psy_get(sm->battery, POWER_SUPPLY_PROP_TEMP);\n"
        "\tvoltage = sm5440_psy_get(sm->battery, POWER_SUPPLY_PROP_VOLTAGE_NOW);\n\n"
        "\treturn online > 0 && capacity >= 5 && capacity < 90 &&\n"
        "\t       temp >= 100 && temp < 420 &&\n"
        "\t       voltage >= 3500000 && voltage < 4350000;\n"
        "}",
        "static bool sm5440_eligible(struct sm5440_direct *sm)\n"
        "{\n"
        "\tint capacity, online, temp, voltage, end_thresh;\n"
        "\tint cap_ceiling = 90;\n\n"
        "\tif (sm5440_psy_get_val(sm->tcpm, POWER_SUPPLY_PROP_ONLINE, &online) ||\n"
        "\t    sm5440_psy_get_val(sm->battery, POWER_SUPPLY_PROP_CAPACITY, &capacity) ||\n"
        "\t    sm5440_psy_get_val(sm->battery, POWER_SUPPLY_PROP_TEMP, &temp) ||\n"
        "\t    sm5440_psy_get_val(sm->battery, POWER_SUPPLY_PROP_VOLTAGE_NOW, &voltage))\n"
        "\t\treturn false;\n\n"
        "\tif (!sm5440_psy_get_val(sm->battery,\n"
        "\t\t\t\tPOWER_SUPPLY_PROP_CHARGE_CONTROL_END_THRESHOLD,\n"
        "\t\t\t\t&end_thresh) && end_thresh < cap_ceiling)\n"
        "\t\tcap_ceiling = end_thresh;\n\n"
        "\treturn online > 0 && capacity >= 5 && capacity < cap_ceiling &&\n"
        "\t       temp >= 100 && temp < 420 &&\n"
        "\t       voltage >= 3500000 && voltage < 4350000;\n"
        "}",
        "sm5440 eligible safe checks",
    )

    # 6. Tighten runtime cold cutoff (8.0 C) and fix negative-temp/errno conflation
    s = sub_once(
        s,
        "\tcapacity = sm5440_psy_get(sm->battery, POWER_SUPPLY_PROP_CAPACITY);\n"
        "\tpack_temp = sm5440_psy_get(sm->battery, POWER_SUPPLY_PROP_TEMP);\n"
        "\top_mode = i2c_smbus_read_byte_data(sm->client, SM5440_REG_CNTL5);\n"
        "\tstatus3 = i2c_smbus_read_byte_data(sm->client, SM5440_REG_STATUS3);\n"
        "\tvbus = sm5440_adc_vbus_mv(sm);\n"
        "\tibus = sm5440_adc_ibus_ma(sm);\n"
        "\tvbat = sm5440_adc_vbat_mv(sm);\n"
        "\tdie_temp = sm5440_adc_die_temp(sm);\n\n"
        "\tif (capacity < 0 || pack_temp < 0 || op_mode < 0 || status3 < 0 ||\n"
        "\t    vbus < 0 || ibus < 0 || vbat < 0 || die_temp < 0 ||\n"
        "\t    capacity >= 90 || pack_temp >= 450 ||",
        "\tif (sm5440_psy_get_val(sm->battery, POWER_SUPPLY_PROP_CAPACITY, &capacity))\n"
        "\t\tcapacity = -1;\n"
        "\tret = sm5440_psy_get_val(sm->battery, POWER_SUPPLY_PROP_TEMP, &pack_temp);\n"
        "\top_mode = i2c_smbus_read_byte_data(sm->client, SM5440_REG_CNTL5);\n"
        "\tstatus3 = i2c_smbus_read_byte_data(sm->client, SM5440_REG_STATUS3);\n"
        "\tvbus = sm5440_adc_vbus_mv(sm);\n"
        "\tibus = sm5440_adc_ibus_ma(sm);\n"
        "\tvbat = sm5440_adc_vbat_mv(sm);\n"
        "\tdie_temp = sm5440_adc_die_temp(sm);\n\n"
        "\tif (ret || capacity < 0 || op_mode < 0 || status3 < 0 ||\n"
        "\t    vbus < 0 || ibus < 0 || vbat < 0 || die_temp < 0 ||\n"
        "\t    capacity >= 90 || pack_temp < 80 || pack_temp >= 450 ||",
        "sm5440 work temp/error guard",
    )

    # 7. Atomic suspending flag, hibernation events, and .shutdown callback
    s = sub_once(
        s,
        "\tif (!sm->suspending)\n"
        "\t\tschedule_delayed_work(&sm->work, delay);",
        "\tif (!READ_ONCE(sm->suspending))\n"
        "\t\tschedule_delayed_work(&sm->work, delay);",
        "sm5440 READ_ONCE suspending",
    )

    s = sub_once(
        s,
        "\tswitch (action) {\n"
        "\tcase PM_SUSPEND_PREPARE:\n"
        "\t\tsm->suspending = true;\n"
        "\t\tcancel_delayed_work_sync(&sm->work);\n"
        "\t\tif (sm->active) {\n"
        "\t\t\tsm5440_pump_off(sm);\n"
        "\t\t\tsm5440_restore_switching(sm);\n"
        "\t\t\tdev_info(sm->dev,\n"
        "\t\t\t\t \"system suspending: back to the fixed contract\\n\");\n"
        "\t\t}\n"
        "\t\tbreak;\n"
        "\tcase PM_POST_SUSPEND:\n"
        "\t\tsm->suspending = false;\n"
        "\t\tschedule_delayed_work(&sm->work,\n"
        "\t\t\t\t      msecs_to_jiffies(SM5440_POLL_MS));\n"
        "\t\tbreak;\n"
        "\t}",
        "\tswitch (action) {\n"
        "\tcase PM_HIBERNATION_PREPARE:\n"
        "\tcase PM_SUSPEND_PREPARE:\n"
        "\t\tWRITE_ONCE(sm->suspending, true);\n"
        "\t\tcancel_delayed_work_sync(&sm->work);\n"
        "\t\tif (sm->active) {\n"
        "\t\t\tsm5440_pump_off(sm);\n"
        "\t\t\tsm5440_restore_switching(sm);\n"
        "\t\t\tdev_info(sm->dev,\n"
        "\t\t\t\t \"system suspending: back to the fixed contract\\n\");\n"
        "\t\t}\n"
        "\t\tbreak;\n"
        "\tcase PM_POST_HIBERNATION:\n"
        "\tcase PM_POST_SUSPEND:\n"
        "\t\tWRITE_ONCE(sm->suspending, false);\n"
        "\t\tschedule_delayed_work(&sm->work,\n"
        "\t\t\t\t      msecs_to_jiffies(SM5440_POLL_MS));\n"
        "\t\tbreak;\n"
        "\t}",
        "sm5440 pm_notify atomic & hibernation",
    )

    s = sub_once(
        s,
        "static struct i2c_driver sm5440_driver = {\n"
        "\t.driver = {\n"
        "\t\t.name = \"sm5440-direct\",\n"
        "\t\t.of_match_table = sm5440_of_match,\n"
        "\t},\n"
        "\t.probe = sm5440_probe,\n"
        "};",
        "static void sm5440_shutdown(struct i2c_client *client)\n"
        "{\n"
        "\tstruct sm5440_direct *sm = i2c_get_clientdata(client);\n\n"
        "\tWRITE_ONCE(sm->suspending, true);\n"
        "\tcancel_delayed_work_sync(&sm->work);\n"
        "\tif (sm->active) {\n"
        "\t\tsm5440_pump_off(sm);\n"
        "\t\tsm5440_restore_switching(sm);\n"
        "\t} else {\n"
        "\t\tsm5440_pump_off(sm);\n"
        "\t}\n"
        "}\n\n"
        "static struct i2c_driver sm5440_driver = {\n"
        "\t.driver = {\n"
        "\t\t.name = \"sm5440-direct\",\n"
        "\t\t.of_match_table = sm5440_of_match,\n"
        "\t},\n"
        "\t.probe = sm5440_probe,\n"
        "\t.shutdown = sm5440_shutdown,\n"
        "};",
        "sm5440 safe shutdown",
    )

    path.write_text(s)
    print("Hardened sm5440_direct.c")


def patch_sm5714_usbpd(src: Path) -> None:
    path = src / "drivers/usb/typec/tcpm/sm5714_usbpd.c"
    u = path.read_text()

    # 1. Serialize polarity/vconn/roles under sm->lock
    u = sub_once(
        u,
        "static int sm5714_usbpd_set_polarity(struct tcpc_dev *tcpc,\n"
        "\t\t\t\t     enum typec_cc_polarity polarity)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = tcpc_to_sm5714(tcpc);\n\n"
        "\tsm->polarity = polarity;\n"
        "\treturn 0;\n"
        "}\n\n"
        "static int sm5714_usbpd_set_vconn(struct tcpc_dev *tcpc, bool on)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = tcpc_to_sm5714(tcpc);\n"
        "\tu8 val;\n\n"
        "\tif (!on)\n"
        "\t\tval = 0x18;\n"
        "\telse\n"
        "\t\tval = sm->polarity == TYPEC_POLARITY_CC1 ? 0x19 : 0x1a;\n\n"
        "\treturn regmap_write(sm->regmap, SM5714_REG_CC_CNTL5, val);\n"
        "}",
        "static int sm5714_usbpd_set_polarity(struct tcpc_dev *tcpc,\n"
        "\t\t\t\t     enum typec_cc_polarity polarity)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = tcpc_to_sm5714(tcpc);\n\n"
        "\tmutex_lock(&sm->lock);\n"
        "\tsm->polarity = polarity;\n"
        "\tmutex_unlock(&sm->lock);\n"
        "\treturn 0;\n"
        "}\n\n"
        "static int sm5714_usbpd_set_vconn(struct tcpc_dev *tcpc, bool on)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = tcpc_to_sm5714(tcpc);\n"
        "\tu8 val;\n"
        "\tint ret;\n\n"
        "\tmutex_lock(&sm->lock);\n"
        "\tif (!on)\n"
        "\t\tval = 0x18;\n"
        "\telse\n"
        "\t\tval = sm->polarity == TYPEC_POLARITY_CC1 ? 0x19 : 0x1a;\n"
        "\tret = regmap_write(sm->regmap, SM5714_REG_CC_CNTL5, val);\n"
        "\tmutex_unlock(&sm->lock);\n"
        "\treturn ret;\n"
        "}",
        "sm5714_usbpd polarity/vconn locking",
    )

    u = sub_once(
        u,
        "static int sm5714_usbpd_set_roles(struct tcpc_dev *tcpc, bool attached,\n"
        "\t\t\t\t  enum typec_role role,\n"
        "\t\t\t\t  enum typec_data_role data)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = tcpc_to_sm5714(tcpc);\n"
        "\tunsigned int val;\n"
        "\tint ret;\n\n"
        "\tret = regmap_read(sm->regmap, SM5714_REG_PD_CNTL2, &val);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n\n"
        "\tif (role == TYPEC_SOURCE)\n"
        "\t\tval |= BIT(1);\n"
        "\telse\n"
        "\t\tval &= ~BIT(1);\n"
        "\tif (data == TYPEC_HOST)\n"
        "\t\tval |= BIT(0);\n"
        "\telse\n"
        "\t\tval &= ~BIT(0);\n\n"
        "\treturn regmap_write(sm->regmap, SM5714_REG_PD_CNTL2, val);\n"
        "}",
        "static int sm5714_usbpd_set_roles(struct tcpc_dev *tcpc, bool attached,\n"
        "\t\t\t\t  enum typec_role role,\n"
        "\t\t\t\t  enum typec_data_role data)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = tcpc_to_sm5714(tcpc);\n"
        "\tunsigned int val = 0;\n"
        "\tint ret;\n\n"
        "\tif (role == TYPEC_SOURCE)\n"
        "\t\tval |= BIT(1);\n"
        "\tif (data == TYPEC_HOST)\n"
        "\t\tval |= BIT(0);\n\n"
        "\tmutex_lock(&sm->lock);\n"
        "\tret = regmap_update_bits(sm->regmap, SM5714_REG_PD_CNTL2,\n"
        "\t\t\t\t BIT(1) | BIT(0), val);\n"
        "\tmutex_unlock(&sm->lock);\n"
        "\treturn ret;\n"
        "}",
        "sm5714_usbpd set_roles locking",
    )

    # 2. Bounds check in pd_transmit()
    u = sub_once(
        u,
        "\tcount = pd_header_cnt_le(msg->header);\n"
        "\tret = regmap_bulk_write(sm->regmap, SM5714_REG_TX_HEADER,",
        "\tcount = pd_header_cnt_le(msg->header);\n"
        "\tif (count > PD_MAX_PAYLOAD) {\n"
        "\t\tret = -EINVAL;\n"
        "\t\tgoto out;\n"
        "\t}\n"
        "\tret = regmap_bulk_write(sm->regmap, SM5714_REG_TX_HEADER,",
        "sm5714_usbpd transmit bounds check",
    )

    # 3. Fix AB-BA deadlock: never invoke tcpm_* callbacks while holding sm->lock
    u = sub_once(
        u,
        "static void sm5714_usbpd_receive(struct sm5714_usbpd *sm)\n"
        "{\n"
        "\tstruct pd_message msg = {};\n"
        "\tenum tcpm_transmit_type sop;\n"
        "\tunsigned int origin;\n"
        "\tunsigned int status;\n"
        "\tunsigned int count;\n"
        "\tu8 type;\n"
        "\tint ret;\n\n"
        "\tret = regmap_bulk_read(sm->regmap, SM5714_REG_RX_HEADER,\n"
        "\t\t\t       &msg.header, sizeof(msg.header));\n"
        "\tif (ret)\n"
        "\t\treturn;\n"
        "\tcount = pd_header_cnt_le(msg.header);\n"
        "\tif (count > PD_MAX_PAYLOAD)\n"
        "\t\tgoto acknowledge;\n"
        "\tif (count) {\n"
        "\t\tret = regmap_bulk_read(sm->regmap, SM5714_REG_RX_PAYLOAD,\n"
        "\t\t\t\t       msg.payload,\n"
        "\t\t\t\t       count * sizeof(msg.payload[0]));\n"
        "\t\tif (ret)\n"
        "\t\t\tgoto acknowledge;\n"
        "\t}\n"
        "\tret = regmap_read(sm->regmap, SM5714_REG_RX_SRC, &origin);\n"
        "\tif (ret)\n"
        "\t\tgoto acknowledge;\n\n"
        "\tswitch (origin & 0x0f) {\n"
        "\tcase 0:\n"
        "\t\tsop = TCPC_TX_SOP;\n"
        "\t\tbreak;\n"
        "\tcase 1:\n"
        "\t\tsop = TCPC_TX_SOP_PRIME;\n"
        "\t\tbreak;\n"
        "\tcase 2:\n"
        "\t\tsop = TCPC_TX_SOP_PRIME_PRIME;\n"
        "\t\tbreak;\n"
        "\tdefault:\n"
        "\t\tgoto acknowledge;\n"
        "\t}\n\n"
        "\ttype = pd_header_type_le(msg.header);\n"
        "\tif (sop == TCPC_TX_SOP && !count && type == PD_CTRL_PR_SWAP) {\n"
        "\t\tret = regmap_read(sm->regmap, SM5714_REG_CC_STATUS, &status);\n"
        "\t\tif (!ret) {\n"
        "\t\t\tif ((status & SM5714_CC_ATTACH_MASK) ==\n"
        "\t\t\t    SM5714_CC_ATTACH_SINK)\n"
        "\t\t\t\tsm->pr_swap_src_to_snk = true;\n"
        "\t\t\telse if ((status & SM5714_CC_ATTACH_MASK) ==\n"
        "\t\t\t\t SM5714_CC_ATTACH_SOURCE)\n"
        "\t\t\t\tsm->pr_swap_snk_to_src = true;\n"
        "\t\t}\n"
        "\t}\n"
        "\tif (sop == TCPC_TX_SOP && !count && type == PD_CTRL_PS_RDY &&\n"
        "\t    sm->pr_swap_src_to_snk) {\n"
        "\t\tret = sm5714_usbpd_set_cc_hold(sm, 0);\n"
        "\t\tif (!ret) {\n"
        "\t\t\tsm->pr_swap_src_to_snk = false;\n"
        "\t\t\tdev_info(sm->dev,\n"
        "\t\t\t\t \"Source-to-Sink PR_SWAP: CC hold released\\n\");\n"
        "\t\t}\n"
        "\t}\n"
        "\ttcpm_pd_receive(sm->port, &msg, sop);\n\n"
        "acknowledge:\n"
        "\tregmap_write(sm->regmap, SM5714_REG_RX_BUF, 0x80);\n"
        "}\n\n"
        "static irqreturn_t sm5714_usbpd_irq(int irq, void *data)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = data;\n"
        "\tu8 intr[5];\n"
        "\tint ret;\n\n"
        "\tmutex_lock(&sm->lock);\n"
        "\tret = regmap_bulk_read(sm->regmap, SM5714_REG_INT1,\n"
        "\t\t\t       intr, sizeof(intr));\n"
        "\tif (ret) {\n"
        "\t\tmutex_unlock(&sm->lock);\n"
        "\t\treturn IRQ_NONE;\n"
        "\t}\n\n"
        "\tif (intr[3] & SM5714_INT4_RX_DONE)\n"
        "\t\tsm5714_usbpd_receive(sm);\n"
        "\tif (intr[3] & SM5714_INT4_TX_DONE)\n"
        "\t\ttcpm_pd_transmit_complete(sm->port, TCPC_TX_SUCCESS);\n"
        "\telse if (intr[3] & SM5714_INT4_TX_DISCARD)\n"
        "\t\ttcpm_pd_transmit_complete(sm->port, TCPC_TX_DISCARDED);\n"
        "\telse if (intr[3] & SM5714_INT4_TX_SOP_ERR)\n"
        "\t\ttcpm_pd_transmit_complete(sm->port, TCPC_TX_FAILED);\n"
        "\tif (intr[3] & SM5714_INT4_HRST_RX)\n"
        "\t\ttcpm_pd_hard_reset(sm->port);\n\n"
        "\tmutex_unlock(&sm->lock);",
        "static bool sm5714_usbpd_read_rx_locked(struct sm5714_usbpd *sm,\n"
        "\t\t\t\t\tstruct pd_message *msg,\n"
        "\t\t\t\t\tenum tcpm_transmit_type *sop_out)\n"
        "{\n"
        "\tenum tcpm_transmit_type sop;\n"
        "\tunsigned int origin;\n"
        "\tunsigned int status;\n"
        "\tunsigned int count;\n"
        "\tbool valid = false;\n"
        "\tu8 type;\n"
        "\tint ret;\n\n"
        "\tmemset(msg, 0, sizeof(*msg));\n"
        "\tret = regmap_bulk_read(sm->regmap, SM5714_REG_RX_HEADER,\n"
        "\t\t\t       &msg->header, sizeof(msg->header));\n"
        "\tif (ret)\n"
        "\t\treturn false;\n"
        "\tcount = pd_header_cnt_le(msg->header);\n"
        "\tif (count > PD_MAX_PAYLOAD)\n"
        "\t\tgoto acknowledge;\n"
        "\tif (count) {\n"
        "\t\tret = regmap_bulk_read(sm->regmap, SM5714_REG_RX_PAYLOAD,\n"
        "\t\t\t\t       msg->payload,\n"
        "\t\t\t\t       count * sizeof(msg->payload[0]));\n"
        "\t\tif (ret)\n"
        "\t\t\tgoto acknowledge;\n"
        "\t}\n"
        "\tret = regmap_read(sm->regmap, SM5714_REG_RX_SRC, &origin);\n"
        "\tif (ret)\n"
        "\t\tgoto acknowledge;\n\n"
        "\tswitch (origin & 0x0f) {\n"
        "\tcase 0:\n"
        "\t\tsop = TCPC_TX_SOP;\n"
        "\t\tbreak;\n"
        "\tcase 1:\n"
        "\t\tsop = TCPC_TX_SOP_PRIME;\n"
        "\t\tbreak;\n"
        "\tcase 2:\n"
        "\t\tsop = TCPC_TX_SOP_PRIME_PRIME;\n"
        "\t\tbreak;\n"
        "\tdefault:\n"
        "\t\tgoto acknowledge;\n"
        "\t}\n\n"
        "\ttype = pd_header_type_le(msg->header);\n"
        "\tif (sop == TCPC_TX_SOP && !count && type == PD_CTRL_PR_SWAP) {\n"
        "\t\tret = regmap_read(sm->regmap, SM5714_REG_CC_STATUS, &status);\n"
        "\t\tif (!ret) {\n"
        "\t\t\tif ((status & SM5714_CC_ATTACH_MASK) ==\n"
        "\t\t\t    SM5714_CC_ATTACH_SINK)\n"
        "\t\t\t\tsm->pr_swap_src_to_snk = true;\n"
        "\t\t\telse if ((status & SM5714_CC_ATTACH_MASK) ==\n"
        "\t\t\t\t SM5714_CC_ATTACH_SOURCE)\n"
        "\t\t\t\tsm->pr_swap_snk_to_src = true;\n"
        "\t\t}\n"
        "\t}\n"
        "\tif (sop == TCPC_TX_SOP && !count && type == PD_CTRL_PS_RDY &&\n"
        "\t    sm->pr_swap_src_to_snk) {\n"
        "\t\tret = sm5714_usbpd_set_cc_hold(sm, 0);\n"
        "\t\tif (!ret) {\n"
        "\t\t\tsm->pr_swap_src_to_snk = false;\n"
        "\t\t\tdev_info(sm->dev,\n"
        "\t\t\t\t \"Source-to-Sink PR_SWAP: CC hold released\\n\");\n"
        "\t\t}\n"
        "\t}\n"
        "\t*sop_out = sop;\n"
        "\tvalid = true;\n\n"
        "acknowledge:\n"
        "\tregmap_write(sm->regmap, SM5714_REG_RX_BUF, 0x80);\n"
        "\treturn valid;\n"
        "}\n\n"
        "static irqreturn_t sm5714_usbpd_irq(int irq, void *data)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = data;\n"
        "\tstruct pd_message rx_msg;\n"
        "\tenum tcpm_transmit_type rx_sop = TCPC_TX_SOP;\n"
        "\tbool has_rx = false;\n"
        "\tu8 intr[5];\n"
        "\tint ret;\n\n"
        "\tmutex_lock(&sm->lock);\n"
        "\tret = regmap_bulk_read(sm->regmap, SM5714_REG_INT1,\n"
        "\t\t\t       intr, sizeof(intr));\n"
        "\tif (ret) {\n"
        "\t\tmutex_unlock(&sm->lock);\n"
        "\t\treturn IRQ_NONE;\n"
        "\t}\n\n"
        "\tif (intr[3] & SM5714_INT4_RX_DONE)\n"
        "\t\thas_rx = sm5714_usbpd_read_rx_locked(sm, &rx_msg, &rx_sop);\n"
        "\tmutex_unlock(&sm->lock);\n\n"
        "\t/* Invoke TCPM callbacks unlocked to avoid AB-BA deadlock with port->lock. */\n"
        "\tif (has_rx)\n"
        "\t\ttcpm_pd_receive(sm->port, &rx_msg, rx_sop);\n"
        "\tif (intr[3] & SM5714_INT4_TX_DONE)\n"
        "\t\ttcpm_pd_transmit_complete(sm->port, TCPC_TX_SUCCESS);\n"
        "\telse if (intr[3] & SM5714_INT4_TX_DISCARD)\n"
        "\t\ttcpm_pd_transmit_complete(sm->port, TCPC_TX_DISCARDED);\n"
        "\telse if (intr[3] & SM5714_INT4_TX_SOP_ERR)\n"
        "\t\ttcpm_pd_transmit_complete(sm->port, TCPC_TX_FAILED);\n"
        "\tif (intr[3] & SM5714_INT4_HRST_RX)\n"
        "\t\ttcpm_pd_hard_reset(sm->port);",
        "sm5714_usbpd irq deadlock fix",
    )

    # 4. Safe IRQ teardown in remove() + .shutdown callback
    u = sub_once(
        u,
        "static void sm5714_usbpd_remove(struct i2c_client *client)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = i2c_get_clientdata(client);\n\n"
        "\tcancel_delayed_work_sync(&sm->cc_resync_work);\n"
        "\tcancel_delayed_work_sync(&sm->otg_det_work);\n"
        "\tif (sm->otg_det_gpio)\n"
        "\t\tgpiod_set_value_cansleep(sm->otg_det_gpio, 0);\n"
        "\tdisable_irq_wake(client->irq);\n"
        "\ttcpm_unregister_port(sm->port);\n"
        "\tfwnode_handle_put(sm->connector);\n"
        "}\n\n"
        "static const struct of_device_id sm5714_usbpd_of_match[] = {\n"
        "\t{ .compatible = \"siliconmitus,sm5714-usbpd\" },\n"
        "\t{ }\n"
        "};\n"
        "MODULE_DEVICE_TABLE(of, sm5714_usbpd_of_match);\n\n"
        "static struct i2c_driver sm5714_usbpd_driver = {\n"
        "\t.driver = {\n"
        "\t\t.name = \"sm5714-usbpd\",\n"
        "\t\t.of_match_table = sm5714_usbpd_of_match,\n"
        "\t},\n"
        "\t.probe = sm5714_usbpd_probe,\n"
        "\t.remove = sm5714_usbpd_remove,\n"
        "};",
        "static void sm5714_usbpd_remove(struct i2c_client *client)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = i2c_get_clientdata(client);\n\n"
        "\tdisable_irq_wake(client->irq);\n"
        "\tdisable_irq(client->irq);\n"
        "\tcancel_delayed_work_sync(&sm->cc_resync_work);\n"
        "\tcancel_delayed_work_sync(&sm->otg_det_work);\n"
        "\tif (sm->otg_det_gpio)\n"
        "\t\tgpiod_set_value_cansleep(sm->otg_det_gpio, 0);\n"
        "\ttcpm_unregister_port(sm->port);\n"
        "\tfwnode_handle_put(sm->connector);\n"
        "}\n\n"
        "static void sm5714_usbpd_shutdown(struct i2c_client *client)\n"
        "{\n"
        "\tstruct sm5714_usbpd *sm = i2c_get_clientdata(client);\n"
        "\tstatic const u8 mask_all[5] = { 0xff, 0xff, 0xff, 0xff, 0xff };\n\n"
        "\tdisable_irq_wake(client->irq);\n"
        "\tdisable_irq(client->irq);\n"
        "\tcancel_delayed_work_sync(&sm->cc_resync_work);\n"
        "\tcancel_delayed_work_sync(&sm->otg_det_work);\n"
        "\tif (sm->otg_det_gpio)\n"
        "\t\tgpiod_set_value_cansleep(sm->otg_det_gpio, 0);\n"
        "\tmutex_lock(&sm->lock);\n"
        "\tregmap_bulk_write(sm->regmap, SM5714_REG_MASK1, mask_all, sizeof(mask_all));\n"
        "\tregmap_write(sm->regmap, SM5714_REG_CC_CNTL5, 0x18);\n"
        "\tmutex_unlock(&sm->lock);\n"
        "}\n\n"
        "static const struct of_device_id sm5714_usbpd_of_match[] = {\n"
        "\t{ .compatible = \"siliconmitus,sm5714-usbpd\" },\n"
        "\t{ }\n"
        "};\n"
        "MODULE_DEVICE_TABLE(of, sm5714_usbpd_of_match);\n\n"
        "static struct i2c_driver sm5714_usbpd_driver = {\n"
        "\t.driver = {\n"
        "\t\t.name = \"sm5714-usbpd\",\n"
        "\t\t.of_match_table = sm5714_usbpd_of_match,\n"
        "\t},\n"
        "\t.probe = sm5714_usbpd_probe,\n"
        "\t.remove = sm5714_usbpd_remove,\n"
        "\t.shutdown = sm5714_usbpd_shutdown,\n"
        "};",
        "sm5714_usbpd remove & shutdown",
    )

    path.write_text(u)
    print("Hardened sm5714_usbpd.c")


def patch_ps5169(src: Path) -> None:
    path = src / "drivers/usb/typec/mux/ps5169.c"
    p = path.read_text()

    p = sub_once(
        p,
        "\tmutex_init(&ps->lock);\n",
        "\tret = devm_mutex_init(dev, &ps->lock);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\ti2c_set_clientdata(client, ps);\n",
        "ps5169 devm_mutex_init",
    )

    p = sub_once(
        p,
        "\ti2c_set_clientdata(client, ps);\n\treturn 0;",
        "\treturn 0;",
        "ps5169 remove duplicate clientdata",
    )

    p = sub_once(
        p,
        "\ttypec_retimer_unregister(ps->retimer);\n"
        "\ttypec_switch_unregister(ps->sw);",
        "\ttypec_retimer_unregister(ps->retimer);\n"
        "\ttypec_switch_unregister(ps->sw);\n"
        "\tmutex_lock(&ps->lock);\n"
        "\tps5169_set_safe(ps);\n"
        "\tmutex_unlock(&ps->lock);",
        "ps5169 safe remove",
    )

    path.write_text(p)
    print("Hardened ps5169.c")


def patch_wacom_wez01(src: Path) -> None:
    path = src / "drivers/input/touchscreen/wacom-wez01.c"
    w = path.read_text()

    w = sub_once(
        w,
        "#include <linux/timer.h>\n",
        "#include <linux/spinlock.h>\n"
        "#include <linux/timer.h>\n",
        "wacom spinlock include",
    )

    w = sub_once(
        w,
        "\tbool prox;\n"
        "\tstruct timer_list prox_timer;\n"
        "};",
        "\tspinlock_t lock;\n"
        "\tbool prox;\n"
        "\tstruct timer_list prox_timer;\n"
        "};",
        "wacom struct spinlock",
    )

    # Fix softirq vs threaded IRQ race on w->prox/input + replace timer_shutdown_sync with timer_delete_sync
    w = sub_once(
        w,
        "static void wacom_wez01_leave_range(struct wacom_wez01 *w)\n"
        "{\n"
        "\tif (atomic_cmpxchg(&wez01_pen_proximity, 1, 0) == 1) {\n"
        "\t\tif (w->prox) {\n"
        "\t\t\tinput_report_abs(w->input, ABS_PRESSURE, 0);\n"
        "\t\t\tinput_report_abs(w->input, ABS_DISTANCE, 0);\n"
        "\t\t\tinput_report_key(w->input, BTN_TOUCH, 0);\n"
        "\t\t\tinput_report_key(w->input, BTN_STYLUS, 0);\n"
        "\t\t\tinput_report_key(w->input, BTN_TOOL_PEN, 0);\n"
        "\t\t\tinput_report_key(w->input, BTN_TOOL_RUBBER, 0);\n"
        "\t\t\tinput_sync(w->input);\n"
        "\t\t\tw->prox = false;\n"
        "\t\t}\n"
        "\t}\n"
        "}",
        "static void wacom_wez01_leave_range(struct wacom_wez01 *w)\n"
        "{\n"
        "\tunsigned long flags;\n\n"
        "\tspin_lock_irqsave(&w->lock, flags);\n"
        "\tatomic_set(&wez01_pen_proximity, 0);\n"
        "\tif (w->prox) {\n"
        "\t\tinput_report_abs(w->input, ABS_PRESSURE, 0);\n"
        "\t\tinput_report_abs(w->input, ABS_DISTANCE, 0);\n"
        "\t\tinput_report_key(w->input, BTN_TOUCH, 0);\n"
        "\t\tinput_report_key(w->input, BTN_STYLUS, 0);\n"
        "\t\tinput_report_key(w->input, BTN_TOOL_PEN, 0);\n"
        "\t\tinput_report_key(w->input, BTN_TOOL_RUBBER, 0);\n"
        "\t\tinput_sync(w->input);\n"
        "\t\tw->prox = false;\n"
        "\t}\n"
        "\tspin_unlock_irqrestore(&w->lock, flags);\n"
        "}",
        "wacom leave_range lock",
    )

    w = sub_once(
        w,
        "\tif (!(data[0] & WEZ01_RDY)) {\n"
        "\t\ttimer_shutdown_sync(&w->prox_timer);\n"
        "\t\twacom_wez01_leave_range(w);\n"
        "\t\treturn IRQ_HANDLED;\n"
        "\t}\n\n"
        "\tinput_report_key(w->input, BTN_TOOL_RUBBER, !!(data[0] & WEZ01_ERASER));\n"
        "\tinput_report_key(w->input, BTN_TOOL_PEN, !(data[0] & WEZ01_ERASER));\n"
        "\tinput_report_key(w->input, BTN_TOUCH, !!(data[0] & WEZ01_TIP));\n"
        "\tinput_report_key(w->input, BTN_STYLUS, !!(data[0] & WEZ01_SIDE));\n"
        "\t/*\n"
        "\t * The digitizer sits in the same orientation as the FTS sensor:\n"
        "\t * invert-x + swap maps raw coordinates onto the landscape panel.\n"
        "\t * Report native digitizer coordinates (100 units/mm); libinput\n"
        "\t * maps them to the output using the resolution and physical size.\n"
        "\t */\n"
        "\t{\n"
        "\t\tint px, py;\n\n"
        "\t\tpx = get_unaligned_be16(&data[3]);\n"
        "\t\tpy = w->max_x - get_unaligned_be16(&data[1]);\n"
        "\t\tpx = clamp(px, pen_x_min, pen_x_max);\n"
        "\t\tpy = clamp(py, pen_y_min, pen_y_max);\n"
        "\t\tinput_report_abs(w->input, ABS_X, px);\n"
        "\t\tinput_report_abs(w->input, ABS_Y, py);\n"
        "\t}\n"
        "\tinput_report_abs(w->input, ABS_PRESSURE,\n"
        "\t\t\t ((data[5] & 0x0f) << 8) | data[6]);\n"
        "\tinput_report_abs(w->input, ABS_DISTANCE, data[7]);\n"
        "\tinput_report_abs(w->input, ABS_TILT_X, (s8)data[8]);\n"
        "\tinput_report_abs(w->input, ABS_TILT_Y, (s8)data[9]);\n"
        "\tinput_sync(w->input);\n"
        "\tw->prox = true;\n"
        "\tatomic_set(&wez01_pen_proximity, 1);\n"
        "\tmod_timer(&w->prox_timer,\n"
        "\t\t  jiffies + msecs_to_jiffies(WEZ01_PROXIMITY_TIMEOUT_MS));",
        "\tif (!(data[0] & WEZ01_RDY)) {\n"
        "\t\ttimer_delete_sync(&w->prox_timer);\n"
        "\t\twacom_wez01_leave_range(w);\n"
        "\t\treturn IRQ_HANDLED;\n"
        "\t}\n\n"
        "\t{\n"
        "\t\tint x_lo = READ_ONCE(pen_x_min), x_hi = READ_ONCE(pen_x_max);\n"
        "\t\tint y_lo = READ_ONCE(pen_y_min), y_hi = READ_ONCE(pen_y_max);\n"
        "\t\tint px = get_unaligned_be16(&data[3]);\n"
        "\t\tint py = (int)w->max_x - (int)get_unaligned_be16(&data[1]);\n"
        "\t\tunsigned long flags;\n\n"
        "\t\tif (x_lo <= x_hi)\n"
        "\t\t\tpx = clamp(px, x_lo, x_hi);\n"
        "\t\tif (y_lo <= y_hi)\n"
        "\t\t\tpy = clamp(py, y_lo, y_hi);\n\n"
        "\t\tspin_lock_irqsave(&w->lock, flags);\n"
        "\t\tinput_report_key(w->input, BTN_TOOL_RUBBER, !!(data[0] & WEZ01_ERASER));\n"
        "\t\tinput_report_key(w->input, BTN_TOOL_PEN, !(data[0] & WEZ01_ERASER));\n"
        "\t\tinput_report_key(w->input, BTN_TOUCH, !!(data[0] & WEZ01_TIP));\n"
        "\t\tinput_report_key(w->input, BTN_STYLUS, !!(data[0] & WEZ01_SIDE));\n"
        "\t\tinput_report_abs(w->input, ABS_X, px);\n"
        "\t\tinput_report_abs(w->input, ABS_Y, py);\n"
        "\t\tinput_report_abs(w->input, ABS_PRESSURE,\n"
        "\t\t\t\t ((data[5] & 0x0f) << 8) | data[6]);\n"
        "\t\tinput_report_abs(w->input, ABS_DISTANCE, data[7]);\n"
        "\t\tinput_report_abs(w->input, ABS_TILT_X, (s8)data[8]);\n"
        "\t\tinput_report_abs(w->input, ABS_TILT_Y, (s8)data[9]);\n"
        "\t\tinput_sync(w->input);\n"
        "\t\tw->prox = true;\n"
        "\t\tatomic_set(&wez01_pen_proximity, 1);\n"
        "\t\tmod_timer(&w->prox_timer,\n"
        "\t\t\t  jiffies + msecs_to_jiffies(WEZ01_PROXIMITY_TIMEOUT_MS));\n"
        "\t\tspin_unlock_irqrestore(&w->lock, flags);\n"
        "\t}",
        "wacom irq_handler timer_delete_sync & spinlock",
    )

    w = sub_once(
        w,
        "\tw->client = client;\n"
        "\ti2c_set_clientdata(client, w);",
        "\tw->client = client;\n"
        "\tspin_lock_init(&w->lock);\n"
        "\ti2c_set_clientdata(client, w);",
        "wacom spin_lock_init",
    )

    # Register input before IRQ so devm teardown frees IRQ before input_dev
    w = sub_once(
        w,
        "\tret = devm_request_threaded_irq(dev, client->irq, NULL,\n"
        "\t\t\t\t\twacom_wez01_irq_handler, IRQF_ONESHOT,\n"
        "\t\t\t\t\tclient->name, w);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to request irq\\n\");\n\n"
        "\tret = input_register_device(input);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to register input\\n\");",
        "\tret = input_register_device(input);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to register input\\n\");\n\n"
        "\tret = devm_request_threaded_irq(dev, client->irq, NULL,\n"
        "\t\t\t\t\twacom_wez01_irq_handler, IRQF_ONESHOT,\n"
        "\t\t\t\t\tclient->name, w);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to request irq\\n\");",
        "wacom input/irq registration order",
    )

    w = sub_once(
        w,
        "\tdisable_irq(w->client->irq);\n"
        "\ttimer_shutdown_sync(&w->prox_timer);",
        "\tdisable_irq(w->client->irq);\n"
        "\ttimer_delete_sync(&w->prox_timer);",
        "wacom suspend timer_delete_sync",
    )

    path.write_text(w)
    print("Hardened wacom-wez01.c")


def patch_fts1ba90a(src: Path) -> None:
    path = src / "drivers/input/touchscreen/fts1ba90a.c"
    f = path.read_text()

    f = sub_once(
        f,
        "\treturn sysfs_emit(buf, \"%d\\n\", ts->dtw_enabled);",
        "\treturn sysfs_emit(buf, \"%d\\n\", READ_ONCE(ts->dtw_enabled));",
        "fts dtw READ_ONCE",
    )

    f = sub_once(
        f,
        "\tts->dtw_enabled = enabled;",
        "\tWRITE_ONCE(ts->dtw_enabled, enabled);",
        "fts dtw WRITE_ONCE",
    )

    # Register input before requesting IRQ for clean devm teardown order
    f = sub_once(
        f,
        "\tret = devm_request_threaded_irq(dev, client->irq, NULL,\n"
        "\t\t\t\t\tfts1ba90a_irq_handler, IRQF_ONESHOT,\n"
        "\t\t\t\t\tclient->name, ts);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to request irq\\n\");\n\n"
        "\tret = input_register_device(input);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to register input\\n\");",
        "\tret = input_register_device(input);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to register input\\n\");\n\n"
        "\tret = devm_request_threaded_irq(dev, client->irq, NULL,\n"
        "\t\t\t\t\tfts1ba90a_irq_handler, IRQF_ONESHOT,\n"
        "\t\t\t\t\tclient->name, ts);\n"
        "\tif (ret)\n"
        "\t\treturn dev_err_probe(dev, ret, \"failed to request irq\\n\");",
        "fts input/irq order",
    )

    # Release active fingers on normal suspend power_off path & clean up on resume failure
    f = sub_once(
        f,
        "\tif (!ts->dtw_enabled || !device_may_wakeup(dev))\n"
        "\t\tgoto power_off;",
        "\tif (!READ_ONCE(ts->dtw_enabled) || !device_may_wakeup(dev))\n"
        "\t\tgoto power_off;",
        "fts suspend READ_ONCE",
    )

    f = sub_once(
        f,
        "power_off:\n"
        "\tdisable_irq(ts->client->irq);\n"
        "\tfts1ba90a_power_off(ts);",
        "power_off:\n"
        "\tdisable_irq(ts->client->irq);\n"
        "\tfts1ba90a_suppress_touch(ts);\n"
        "\tfts1ba90a_power_off(ts);",
        "fts suspend release fingers",
    )

    f = sub_once(
        f,
        "\tret = fts1ba90a_start(ts);\n"
        "\tif (ret)\n"
        "\t\treturn ret;",
        "\tret = fts1ba90a_start(ts);\n"
        "\tif (ret) {\n"
        "\t\tfts1ba90a_power_off(ts);\n"
        "\t\treturn ret;\n"
        "\t}",
        "fts resume power_off on error",
    )

    path.write_text(f)
    print("Hardened fts1ba90a.c")


def patch_hi1337(src: Path) -> None:
    path = src / "drivers/media/i2c/hi1337_gts9u.c"
    h = path.read_text()

    # Remove leftover 500ms debug sleep and DBG: dev_info spam
    h = sub_once(
        h,
        "static int hi1337_start_streaming(struct hi1337 *sensor)\n"
        "{\n"
        "\tconst struct hi1337_mode *mode = &sensor->variant->mode;\n"
        "\tu16 dbg_val = 0;\n"
        "\tint ret;\n\n"
        "\tdev_info(sensor->dev, \"DBG: start_streaming %s (%ux%u)\\n\",\n"
        "\t\t mode->name, mode->width, mode->height);\n\n"
        "\tret = hi1337_write_table(sensor, hi1337_global_regs,\n"
        "\t\t\t\t ARRAY_SIZE(hi1337_global_regs));\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\tret = hi1337_write_table(sensor, mode->regs, mode->num_regs);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n\n"
        "\t/* DBG: confirm what the sensor actually reads back after the tables. */\n"
        "\tret = hi1337_read_reg(sensor, HI1337_REG_MODE_SELECT, &dbg_val);\n"
        "\tdev_info(sensor->dev, \"DBG: after tables MODE_SELECT=0x%04x (r=%d)\\n\",\n"
        "\t\t dbg_val, ret);\n"
        "\tret = hi1337_read_reg(sensor, HI1337_REG_MODEL_ID, &dbg_val);\n"
        "\tdev_info(sensor->dev, \"DBG: after tables MODEL_ID=0x%04x (r=%d)\\n\",\n"
        "\t\t dbg_val, ret);\n"
        "\tret = hi1337_read_reg(sensor, HI1337_REG_FRAME_LENGTH, &dbg_val);\n"
        "\tdev_info(sensor->dev, \"DBG: after tables FRAME_LENGTH=0x%04x (r=%d)\\n\",\n"
        "\t\t dbg_val, ret);\n\n"
        "\tsensor->streaming = true;\n"
        "\tret = __v4l2_ctrl_handler_setup(&sensor->ctrl_handler);\n"
        "\tif (ret)\n"
        "\t\tgoto clear_streaming;\n"
        "\tret = hi1337_write_reg(sensor, HI1337_REG_MODE_SELECT,\n"
        "\t\t\t       HI1337_MODE_STREAMING);\n"
        "\tif (ret)\n"
        "\t\tgoto clear_streaming;\n\n"
        "\t/* DBG: prove the stream-on write stuck. */\n"
        "\tret = hi1337_read_reg(sensor, HI1337_REG_MODE_SELECT, &dbg_val);\n"
        "\tdev_info(sensor->dev, \"DBG: after stream-on MODE_SELECT=0x%04x (r=%d)\\n\",\n"
        "\t\t dbg_val, ret);\n"
        "\tmsleep(500);\n"
        "\tret = hi1337_read_reg(sensor, HI1337_REG_MODE_SELECT, &dbg_val);\n"
        "\tdev_info(sensor->dev, \"DBG: 500ms later MODE_SELECT=0x%04x (r=%d)\\n\",\n"
        "\t\t dbg_val, ret);\n"
        "\treturn 0;",
        "static int hi1337_start_streaming(struct hi1337 *sensor)\n"
        "{\n"
        "\tconst struct hi1337_mode *mode = &sensor->variant->mode;\n"
        "\tint ret;\n\n"
        "\tdev_dbg(sensor->dev, \"start_streaming %s (%ux%u)\\n\",\n"
        "\t\tmode->name, mode->width, mode->height);\n\n"
        "\tret = hi1337_write_table(sensor, hi1337_global_regs,\n"
        "\t\t\t\t ARRAY_SIZE(hi1337_global_regs));\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\tret = hi1337_write_table(sensor, mode->regs, mode->num_regs);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n\n"
        "\tsensor->streaming = true;\n"
        "\tret = __v4l2_ctrl_handler_setup(&sensor->ctrl_handler);\n"
        "\tif (ret)\n"
        "\t\tgoto clear_streaming;\n"
        "\tret = hi1337_write_reg(sensor, HI1337_REG_MODE_SELECT,\n"
        "\t\t\t       HI1337_MODE_STREAMING);\n"
        "\tif (ret)\n"
        "\t\tgoto clear_streaming;\n\n"
        "\treturn 0;",
        "hi1337 remove 500ms debug stall",
    )

    h = sub_once(
        h,
        "\tv4l2_async_unregister_subdev(sd);\n"
        "\tv4l2_async_nf_unregister(&sensor->notifier);\n"
        "\tv4l2_async_nf_cleanup(&sensor->notifier);\n"
        "\tmedia_entity_cleanup(&sd->entity);\n"
        "\tv4l2_ctrl_handler_free(&sensor->ctrl_handler);\n"
        "\tif (sensor->streaming)\n"
        "\t\thi1337_power_off(sensor);",
        "\tv4l2_async_nf_unregister(&sensor->notifier);\n"
        "\tv4l2_async_nf_cleanup(&sensor->notifier);\n"
        "\tv4l2_async_unregister_subdev(sd);\n"
        "\tmedia_entity_cleanup(&sd->entity);\n"
        "\tv4l2_ctrl_handler_free(&sensor->ctrl_handler);\n"
        "\tmutex_lock(&sensor->mutex);\n"
        "\tsensor->streaming = false;\n"
        "\thi1337_power_off(sensor);\n"
        "\tmutex_unlock(&sensor->mutex);",
        "hi1337 remove teardown order",
    )

    path.write_text(h)
    print("Hardened hi1337_gts9u.c")


def patch_dw9808(src: Path) -> None:
    path = src / "drivers/media/i2c/dw9808_vcm.c"
    d = path.read_text()

    # Fix unbalanced regulator_disable() on shared rear_cam_vio rail
    d = sub_once(
        d,
        "\tu16 position;\n"
        "\tbool inited;\n"
        "};",
        "\tu16 position;\n"
        "\tbool inited;\n"
        "\tbool vcc_enabled;\n"
        "};",
        "dw9808 vcc_enabled field",
    )

    d = sub_once(
        d,
        "\tif (!regulator_is_enabled(dw9808->vcc)) {\n"
        "\t\tdw9808->inited = false;\n"
        "\t\treturn 0;\n"
        "\t}\n\n"
        "\tfor (position = dw9808->position & ~(DW9808_CTRL_STEPS - 1);\n"
        "\t     position >= 0; position -= DW9808_CTRL_STEPS) {\n"
        "\t\tint step_ret = dw9808_set_position(client, position);\n\n"
        "\t\tif (step_ret && !ret)\n"
        "\t\t\tret = step_ret;\n"
        "\t\tusleep_range(DW9808_CTRL_DELAY_US, DW9808_CTRL_DELAY_US + 100);\n"
        "\t}\n"
        "\tif (dw9808_write(client, DW9808_REG_CONTROL, 0x01) && !ret)\n"
        "\t\tret = -EIO;\n"
        "\tregulator_disable(dw9808->vcc);\n"
        "\tdw9808->inited = false;\n"
        "\treturn ret;",
        "\tif (dw9808->inited && regulator_is_enabled(dw9808->vcc)) {\n"
        "\t\tfor (position = dw9808->position & ~(DW9808_CTRL_STEPS - 1);\n"
        "\t\t     position >= 0; position -= DW9808_CTRL_STEPS) {\n"
        "\t\t\tint step_ret = dw9808_set_position(client, position);\n\n"
        "\t\t\tif (step_ret && !ret)\n"
        "\t\t\t\tret = step_ret;\n"
        "\t\t\tusleep_range(DW9808_CTRL_DELAY_US, DW9808_CTRL_DELAY_US + 100);\n"
        "\t\t}\n"
        "\t\tif (dw9808_write(client, DW9808_REG_CONTROL, 0x01) && !ret)\n"
        "\t\t\tret = -EIO;\n"
        "\t}\n"
        "\tif (dw9808->vcc_enabled) {\n"
        "\t\tregulator_disable(dw9808->vcc);\n"
        "\t\tdw9808->vcc_enabled = false;\n"
        "\t}\n"
        "\tdw9808->inited = false;\n"
        "\treturn ret;",
        "dw9808 suspend regulator balance",
    )

    d = sub_once(
        d,
        "\tret = regulator_enable(dw9808->vcc);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\tusleep_range(1000, 1100);\n\n"
        "\tret = dw9808_ensure_ready(dw9808, client);\n"
        "\tif (ret) {\n"
        "\t\tregulator_disable(dw9808->vcc);\n"
        "\t\t/* The shared rail may be off while the sensor is idle; keep the\n"
        "\t\t * open() alive and retry initialisation from dw9808_set_control()\n"
        "\t\t * once the sensor streams. */\n"
        "\t\treturn 0;\n"
        "\t}",
        "\tret = regulator_enable(dw9808->vcc);\n"
        "\tif (ret)\n"
        "\t\treturn ret;\n"
        "\tdw9808->vcc_enabled = true;\n"
        "\tusleep_range(1000, 1100);\n\n"
        "\tret = dw9808_ensure_ready(dw9808, client);\n"
        "\tif (ret) {\n"
        "\t\tregulator_disable(dw9808->vcc);\n"
        "\t\tdw9808->vcc_enabled = false;\n"
        "\t\t/* The shared rail may be off while the sensor is idle; keep the\n"
        "\t\t * open() alive and retry initialisation from dw9808_set_control()\n"
        "\t\t * once the sensor streams. */\n"
        "\t\treturn 0;\n"
        "\t}",
        "dw9808 resume regulator balance",
    )

    path.write_text(d)
    print("Hardened dw9808_vcm.c")


def patch_pogo_keyboard(src: Path) -> None:
    path = src / "drivers/input/keyboard/keyboard-samsung-pogo.c"
    p = path.read_text()

    p = sub_once(
        p,
        "\tstruct delayed_work hello_work;\n"
        "\tunsigned int hello_tries;",
        "\tstruct delayed_work hello_work;\n"
        "\tunsigned int hello_tries;\n"
        "\tunsigned int hard_rearm_tries;\n"
        "\tunsigned long last_rearm_jiffies;",
        "pogo struct fields",
    )

    p = sub_once(
        p,
        "\tp->event_enabled = false;\n"
        "\tp->ready = false;\n"
        "\tpogo_release_keys(p);\n"
        "\tpogo_power_off(p);\n"
        "\tdev_info(&p->client->dev, \"pogo: rail off, state=DETACHED\\n\");",
        "\tp->event_enabled = false;\n"
        "\tp->ready = false;\n"
        "\tif (time_after(jiffies, p->last_rearm_jiffies + msecs_to_jiffies(2000)))\n"
        "\t\tp->hard_rearm_tries = 0;\n"
        "\tpogo_release_keys(p);\n"
        "\tpogo_power_off(p);\n"
        "\tdev_info(&p->client->dev, \"pogo: rail off, state=DETACHED\\n\");",
        "pogo detach reset",
    )

    p = sub_once(
        p,
        "#define POGO_HELLO_TRIES\t5\n\n"
        "static void pogo_hello_work(struct work_struct *work)\n"
        "{\n"
        "\tstruct samsung_pogo *p = container_of(to_delayed_work(work),\n"
        "\t\t\t\t\t     struct samsung_pogo, hello_work);\n"
        "\tint ret;\n\n"
        "\tmutex_lock(&p->lock);\n"
        "\tif (!p->powered || !p->event_enabled) {\n"
        "\t\tmutex_unlock(&p->lock);\n"
        "\t\treturn;\n"
        "\t}\n"
        "\tret = pogo_read_mcu(p);\n"
        "\tif (!ret)\n"
        "\t\tpogo_stock_tail(p);\n"
        "\tmutex_unlock(&p->lock);\n"
        "\tif (ret) {\n"
        "\t\tif (++p->hello_tries < POGO_HELLO_TRIES) {\n"
        "\t\t\tdev_dbg(&p->client->dev,\n"
        "\t\t\t\t\"handshake retry %u/%u failed (%d)\\n\",\n"
        "\t\t\t\tp->hello_tries, POGO_HELLO_TRIES, ret);\n"
        "\t\t\tmod_delayed_work(system_percpu_wq, &p->hello_work,\n"
        "\t\t\t\t\t msecs_to_jiffies(100));\n"
        "\t\t} else {\n"
        "\t\t\tdev_warn(&p->client->dev,\n"
        "\t\t\t\t \"handshake gave up after %u attempts\\n\",\n"
        "\t\t\t\t p->hello_tries);\n"
        "\t\t}\n"
        "\t} else {\n"
        "\t\tdev_info(&p->client->dev,\n"
        "\t\t\t \"handshake completed after %u retr%s\\n\", p->hello_tries,\n"
        "\t\t\t p->hello_tries == 1 ? \"y\" : \"ies\");\n"
        "\t\tp->hello_tries = 0;\n"
        "\t}\n"
        "}",
        "#define POGO_HELLO_TRIES\t8\n"
        "#define POGO_HARD_REARM_MAX\t2\n\n"
        "static void pogo_hello_work(struct work_struct *work)\n"
        "{\n"
        "\tstruct samsung_pogo *p = container_of(to_delayed_work(work),\n"
        "\t\t\t\t\t     struct samsung_pogo, hello_work);\n"
        "\tint ret;\n"
        "\tbool do_rearm = false;\n"
        "\tunsigned int attempt = 0;\n\n"
        "\tmutex_lock(&p->lock);\n"
        "\tif (!p->powered || !p->event_enabled) {\n"
        "\t\tmutex_unlock(&p->lock);\n"
        "\t\treturn;\n"
        "\t}\n"
        "\tret = pogo_read_mcu(p);\n"
        "\tif (!ret) {\n"
        "\t\tif (p->ready) {\n"
        "\t\t\tp->hard_rearm_tries = 0;\n"
        "\t\t\tpogo_stock_tail(p);\n"
        "\t\t} else {\n"
        "\t\t\tret = -EAGAIN;\n"
        "\t\t}\n"
        "\t}\n"
        "\tif (ret && p->hello_tries + 1 >= POGO_HELLO_TRIES &&\n"
        "\t    gpiod_get_value_cansleep(p->connected) > 0 &&\n"
        "\t    p->hard_rearm_tries < POGO_HARD_REARM_MAX) {\n"
        "\t\tp->hard_rearm_tries++;\n"
        "\t\tattempt = p->hard_rearm_tries;\n"
        "\t\tp->last_rearm_jiffies = jiffies;\n"
        "\t\tp->rearm_mode = 2;\n"
        "\t\tdo_rearm = true;\n"
        "\t}\n"
        "\tmutex_unlock(&p->lock);\n"
        "\tif (ret) {\n"
        "\t\tif (++p->hello_tries < POGO_HELLO_TRIES) {\n"
        "\t\t\tdev_dbg(&p->client->dev,\n"
        "\t\t\t\t\"handshake retry %u/%u failed (%d)\\n\",\n"
        "\t\t\t\tp->hello_tries, POGO_HELLO_TRIES, ret);\n"
        "\t\t\tmod_delayed_work(system_percpu_wq, &p->hello_work,\n"
        "\t\t\t\t\t msecs_to_jiffies(200));\n"
        "\t\t} else if (do_rearm) {\n"
        "\t\t\tdev_warn(&p->client->dev,\n"
        "\t\t\t\t \"handshake stalled after %u attempts; auto-rearming (%u/%u)\\n\",\n"
        "\t\t\t\t p->hello_tries, attempt, POGO_HARD_REARM_MAX);\n"
        "\t\t\tp->hello_tries = 0;\n"
        "\t\t\tmod_delayed_work(system_percpu_wq, &p->connect_work,\n"
        "\t\t\t\t\t msecs_to_jiffies(200));\n"
        "\t\t} else {\n"
        "\t\t\tdev_warn(&p->client->dev,\n"
        "\t\t\t\t \"handshake gave up after %u attempts\\n\",\n"
        "\t\t\t\t p->hello_tries);\n"
        "\t\t}\n"
        "\t} else {\n"
        "\t\tdev_info(&p->client->dev,\n"
        "\t\t\t \"handshake completed after %u retr%s\\n\", p->hello_tries,\n"
        "\t\t\t p->hello_tries == 1 ? \"y\" : \"ies\");\n"
        "\t\tp->hello_tries = 0;\n"
        "\t}\n"
        "}",
        "pogo_hello_work auto-rearm",
    )

    p = sub_once(
        p,
        "\tret = pogo_read_mcu(p);\n"
        "\tif (!ret)\n"
        "\t\tpogo_stock_tail(p);\n"
        "\t/* Never attempt to rewrite keyboard firmware. */\n"
        "\treturn ret;",
        "\tret = pogo_read_mcu(p);\n"
        "\tif (!ret) {\n"
        "\t\tif (p->ready) {\n"
        "\t\t\tp->hard_rearm_tries = 0;\n"
        "\t\t\tpogo_stock_tail(p);\n"
        "\t\t} else {\n"
        "\t\t\tret = -EAGAIN;\n"
        "\t\t}\n"
        "\t}\n"
        "\t/* Never attempt to rewrite keyboard firmware. */\n"
        "\treturn ret;",
        "pogo_hello mode-4 retry",
    )

    # Lock p->lock in rearm_store() and add .shutdown callback
    p = sub_once(
        p,
        "\tif (sysfs_streq(buf, \"soft\"))\n"
        "\t\tp->rearm_mode = 1;\n"
        "\telse if (sysfs_streq(buf, \"hard\"))\n"
        "\t\tp->rearm_mode = 2;\n"
        "\telse\n"
        "\t\treturn -EINVAL;\n"
        "\tmod_delayed_work(system_percpu_wq, &p->connect_work, 0);",
        "\tmutex_lock(&p->lock);\n"
        "\tif (sysfs_streq(buf, \"soft\")) {\n"
        "\t\tp->rearm_mode = 1;\n"
        "\t} else if (sysfs_streq(buf, \"hard\")) {\n"
        "\t\tp->rearm_mode = 2;\n"
        "\t} else {\n"
        "\t\tmutex_unlock(&p->lock);\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n"
        "\tp->hard_rearm_tries = 0;\n"
        "\tmutex_unlock(&p->lock);\n"
        "\tmod_delayed_work(system_percpu_wq, &p->connect_work, 0);",
        "pogo rearm_store locking",
    )

    p = sub_once(
        p,
        "static struct i2c_driver pogo_driver = {\n"
        "\t.probe = pogo_probe,\n"
        "\t.driver = {",
        "static void pogo_shutdown(struct i2c_client *client)\n"
        "{\n"
        "\tstruct samsung_pogo *p = i2c_get_clientdata(client);\n\n"
        "\tif (p)\n"
        "\t\tpogo_remove(p);\n"
        "}\n\n"
        "static struct i2c_driver pogo_driver = {\n"
        "\t.probe = pogo_probe,\n"
        "\t.shutdown = pogo_shutdown,\n"
        "\t.driver = {",
        "pogo shutdown callback",
    )

    path.write_text(p)
    print("Hardened keyboard-samsung-pogo.c")


def patch_sec_log(src: Path) -> None:
    path = src / "drivers/soc/qcom/samsung-gts9wifi-sec-log.c"
    l = path.read_text()

    # 1. Flush actual written offset instead of offset 0
    l = sub_once(
        l,
        "\tindex = READ_ONCE(log->header->index);\n"
        "\tfirst = min_t(size_t, count, log->data_size - index % log->data_size);\n"
        "\tmemcpy(&log->header->data[index % log->data_size], text, first);\n"
        "\tif (first != count)\n"
        "\t\tmemcpy(log->header->data, text + first, count - first);\n\n"
        "\t/*\n"
        "\t * Match the downstream ring: index is monotonically increasing.  Keep\n"
        "\t * previous_index current as well.  Samsung's boot path normally\n"
        "\t * snapshots it on a firmware-driven reset, but a manual key reboot from\n"
        "\t * a mainline panic bypasses that step.  Recovery uses previous_index as\n"
        "\t * the length of /proc/last_kmsg, so updating it here preserves the\n"
        "\t * mainline stream in both cases.\n"
        "\t */\n"
        "\tindex += count;\n"
        "\tWRITE_ONCE(log->header->index, index);\n"
        "\tWRITE_ONCE(log->header->previous_index, index);\n\n"
        "\t/*\n"
        "\t * Push the new bytes and the indices out to DRAM.  The ring is mapped\n"
        "\t * write-back, and recovery reads physical memory after a warm reset -\n"
        "\t * a reset does not flush our caches, so without this the log that was\n"
        "\t * just written is exactly the part that disappears.  This is why every\n"
        "\t * capture before this fix found the ring holding only the bootloader's\n"
        "\t * own (uncached) log.\n"
        "\t */\n"
        "\tgts9wifi_sec_log_flush(log->header, sizeof(*log->header) + first);\n"
        "\tif (first != count)\n"
        "\t\tgts9wifi_sec_log_flush(log->header->data, count - first);",
        "\tindex = READ_ONCE(log->header->index);\n"
        "\t{\n"
        "\t\tsize_t pos = index % log->data_size;\n\n"
        "\t\tfirst = min_t(size_t, count, log->data_size - pos);\n"
        "\t\tmemcpy(&log->header->data[pos], text, first);\n"
        "\t\tif (first != count)\n"
        "\t\t\tmemcpy(log->header->data, text + first, count - first);\n\n"
        "\t\tindex += count;\n"
        "\t\tWRITE_ONCE(log->header->index, index);\n"
        "\t\tWRITE_ONCE(log->header->previous_index, index);\n\n"
        "\t\tgts9wifi_sec_log_flush(log->header, sizeof(*log->header));\n"
        "\t\tgts9wifi_sec_log_flush(&log->header->data[pos], first);\n"
        "\t\tif (first != count)\n"
        "\t\t\tgts9wifi_sec_log_flush(log->header->data, count - first);\n"
        "\t}",
        "sec_log flush offset fix",
    )

    # 2. Prevent byte ring from overwriting reserved markers + tail window
    l = sub_once(
        l,
        "\tif (size > GTS9_SEC_LOG_TAIL_SIZE + GTS9_SEC_LOG_MARKER_AREA + 0x1000) {\n"
        "\t\tlog->tail = (u8 *)memory + size - GTS9_SEC_LOG_TAIL_SIZE;\n"
        "\t\tlog->markers = (u8 *)memory + size - GTS9_SEC_LOG_TAIL_SIZE -\n"
        "\t\t\t       GTS9_SEC_LOG_MARKER_AREA;",
        "\tif (size > GTS9_SEC_LOG_TAIL_SIZE + GTS9_SEC_LOG_MARKER_AREA + 0x1000) {\n"
        "\t\tlog->data_size -= GTS9_SEC_LOG_TAIL_SIZE + GTS9_SEC_LOG_MARKER_AREA;\n"
        "\t\tlog->tail = (u8 *)memory + size - GTS9_SEC_LOG_TAIL_SIZE;\n"
        "\t\tlog->markers = (u8 *)memory + size - GTS9_SEC_LOG_TAIL_SIZE -\n"
        "\t\t\t       GTS9_SEC_LOG_MARKER_AREA;",
        "sec_log reserve tail from ring",
    )

    path.write_text(l)
    print("Hardened samsung-gts9wifi-sec-log.c")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: {sys.argv[0]} <linux-src-dir>")
    src = Path(sys.argv[1])
    patch_sm5714_battery(src)
    patch_sm5440_direct(src)
    patch_sm5714_usbpd(src)
    patch_ps5169(src)
    patch_wacom_wez01(src)
    patch_fts1ba90a(src)
    patch_hi1337(src)
    patch_dw9808(src)
    patch_pogo_keyboard(src)
    patch_sec_log(src)


if __name__ == "__main__":
    main()
