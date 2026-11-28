"""Draw the next shift's review list and estimate missed wet rooms from backfill."""

from random import Random

PRIORITY = "优先除湿巡查"
METHODS = ("ridge", "baseline")
LABELS = {"ridge": "滞后岭回归", "baseline": "沿用最新读数基线"}


def forecast_of(row, method):
    """Both forecasts are published together, so either can be read for every room."""
    field = "ridge_rh" if method == "ridge" else "baseline_rh"
    if field not in row:
        raise ValueError("此计算单没有保存两种预测，请重新计算后再签发。")
    return float(row[field])


def build_plan(rows: list[dict], parameter: float, method_key: str, seed: str, sample_rooms: int) -> dict:
    """All priority rooms are reviewed; the rest each get an equal chance of being drawn.

    The list and chance are fixed here and stored with the run, so a signing that
    fails and is retried in the same shift reuses the same rooms and probability.
    """
    if not rows:
        raise ValueError("没有可巡查的库房。")
    if sample_rooms < 1:
        raise ValueError("常规巡查抽查间数应至少为 1。")
    if method_key not in LABELS:
        raise ValueError("未知的预测选型。")
    priority = [row for row in rows if forecast_of(row, method_key) >= parameter]
    others = [row for row in rows if forecast_of(row, method_key) < parameter]
    if not others:
        picked, chance = [], 0.0
        rule = "没有常规巡查库房，全部为优先巡查。"
    elif len(others) <= sample_rooms:
        picked, chance = list(others), 1.0
        if priority:
            rule = f"优先巡查库房 {len(priority)} 间照查；常规库房仅 {len(others)} 间，不足 {sample_rooms} 间，全部纳入复查。"
        else:
            rule = f"没有优先巡查库房；全部 {len(others)} 间库房纳入复查。"
    else:
        picked = Random(seed).sample(others, sample_rooms)
        chance = sample_rooms / len(others)
        if priority:
            rule = (
                f"{len(priority)} 间优先巡查库房照查；其余 {len(others)} 间随机抽 "
                f"{sample_rooms} 间，每间抽中概率 {chance:.1%}。"
            )
        else:
            rule = (
                f"没有优先巡查库房；全部 {len(others)} 间库房随机抽 {sample_rooms} 间，"
                f"每间抽中概率 {chance:.1%}。"
            )
    position = {row["sample_id"]: index for index, row in enumerate(rows)}
    items = [_item(row, "优先巡查", 1.0, True) for row in priority]
    items += [_item(row, "随机抽查", chance, False) for row in picked]
    items.sort(key=lambda item: position[item["sample_id"]])
    return {
        "seed": seed,
        "method_key": method_key,
        "method": LABELS[method_key],
        "parameter": parameter,
        "rooms": len(rows),
        "priority_total": len(priority),
        "others_total": len(others),
        "sample_rooms": len(picked),
        "sample_size": len(items),
        "chance": round(chance, 6),
        "rule": rule,
        "items": items,
    }


def _item(row, role, chance, priority):
    return {
        "sample_id": row["sample_id"],
        "room": row["room"],
        "role": role,
        "priority": priority,
        "chance": round(chance, 6),
        "disposition": row["disposition"],
        "forecast_rh": row["forecast_rh"],
        "ridge_rh": row["ridge_rh"],
        "baseline_rh": row["baseline_rh"],
    }


def compare(rows: list[dict], plan: dict, readings: dict, parameter: float, issued_key: str) -> dict:
    """Put a share on wet rooms each forecast would leave unreviewed.

    Every sampled room is re-measured. Misses among the all-inspected priority
    rooms are counted exactly; misses among the randomly drawn regular rooms are
    scaled by the inverse of their chance of being drawn, because the rooms left
    unmeasured were each equally likely to be picked.
    """
    planned = {item["sample_id"]: item for item in plan["items"]}
    stranger = set(readings) - set(planned)
    if stranger:
        raise ValueError("回填读数只能来自本班抽查名单。")
    missing = [item["room"] for item in plan["items"] if item["sample_id"] not in readings]
    if missing:
        raise ValueError(f"{'、'.join(missing)} 缺少回填实测，请补齐后再比较。")
    actual = {sample: float(value) for sample, value in readings.items()}
    if any(not 0 <= value <= 100 for value in actual.values()):
        raise ValueError("回填湿度应在 0% 至 100% 之间。")
    total = len(rows)
    chance = plan["chance"]
    unseen = [row for row in rows if row["sample_id"] not in planned]

    methods = {}
    for method in METHODS:
        known = [
            item for item in plan["items"]
            if actual[item["sample_id"]] >= parameter and forecast_of(item, method) < parameter
        ]
        drawn = [
            item for item in known if not item["priority"]
        ]
        unseen_missable = sum(1 for row in unseen if forecast_of(row, method) < parameter)
        # 抽中概率 p 的随机样本中每间代表未测名单里 1/p-1 间。
        expanded = len(drawn) * (1 / chance - 1) if chance else 0.0
        estimate = len(known) + expanded
        methods[method] = {
            "method": LABELS[method],
            "known_misses": len(known),
            "sampled_misses": len(drawn),
            "expanded_misses": round(expanded, 2),
            "missed_estimate": round(estimate, 2),
            "missed_share": round(estimate / total, 4),
        "missed_share_lower": round(len(known) / total, 4),
            "known_share": round(len(known) / total, 4),
            "lower": len(known),
            "upper": len(known) + unseen_missable,
            "upper_share": round((len(known) + unseen_missable) / total, 4),
        }

    return {
        "parameter": parameter,
        "rooms": total,
        "measured": len(actual),
        "chance": chance,
        "methods": methods,
        "decision": _decide(methods, issued_key),
    }


def _decide(methods, issued_key):
    """Switch only when one forecast's worst case still beats the other's best case.

    The unmeasured rooms were equal-chance draws, so the misses seen in the sample
    leave a band of possible totals; overlapping bands mean missing readings could
    flip the verdict, and the issued choice stands.
    """
    ridge, baseline = methods["ridge"], methods["baseline"]
    if ridge["upper"] < baseline["lower"]:
        winner = "ridge"
    elif baseline["upper"] < ridge["lower"]:
        winner = "baseline"
    else:
        winner = None
    issued = issued_key if issued_key in LABELS else "baseline"
    chosen = winner or issued
    observed = (
        f"实测漏报 {ridge['known_misses']} 间对 {baseline['known_misses']} 间；"
        f"按抽中概率展开估计，滞后岭回归漏报 {ridge['missed_estimate']} 间"
        f"（占全班 {ridge['missed_share'] * 100:.1f}%），最新读数基线漏报 {baseline['missed_estimate']} 间"
        f"（{baseline['missed_share'] * 100:.1f}%）。"
        f"未测库房若全湿，可能范围 {ridge['lower']}–{ridge['upper']} 间对 "
        f"{baseline['lower']}–{baseline['upper']} 间。"
    )
    if winner is None:
        return {
            "method_key": issued,
            "method": LABELS[issued],
            "winner": None,
            "changed": False,
            "issued_method": LABELS[issued],
            "rationale": observed + f"两种预测的漏报可能范围重叠，缺测可能改变优劣，沿用签发时的{LABELS[issued]}。",
        }
    action = "改" if winner != issued else "继续"
    return {
        "method_key": winner,
        "method": LABELS[winner],
        "winner": winner,
        "changed": winner != issued,
        "issued_method": LABELS[issued],
        "rationale": observed + f"{LABELS[winner]}漏报的可能范围更小，以后{action}用{LABELS[winner]}。",
    }
