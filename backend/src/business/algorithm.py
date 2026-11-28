"""Rank the next shift's room humidity forecasts for manual staffing."""

from .rolling_backtest import bounded_predict, evaluate, fit_ridge
from .shift_series import TIME_FORMAT, form_series

PRIORITY = "优先除湿巡查"
REGULAR = "常规巡查"
LABELS = {"ridge": "滞后岭回归", "baseline": "沿用最新读数基线"}


def project(history, next_shift):
    ridge = [float(value) for value in bounded_predict(fit_ridge(history), next_shift)]
    baseline = [item.current.inside_rh for item in next_shift]
    return ridge, baseline


def choose(selection, backtest_key, model_mae, baseline_mae):
    backtest = (
        f"本轮滚动回测 MAE：滞后岭回归 {model_mae:.3f}、最新读数基线 {baseline_mae:.3f} 百分点"
        f"（更支持{LABELS[backtest_key]}）。"
    )
    method_key = (selection or {}).get("method_key")
    if method_key not in LABELS:
        return backtest_key, "backtest", "尚无本班回填漏报比较，按滚动回测 MAE 选型。" + backtest
    previous = (selection or {}).get("rationale") or f"上次回填比较未改变选型。"
    return method_key, "backfill", f"沿用上次交班回填的选型（{LABELS[method_key]}）：{previous}" + backtest


def analyze(rows: list[dict], parameter: float, selection: dict | None = None) -> dict:
    if not 40 <= parameter <= 80:
        raise ValueError("湿度排班阈值应在 40% 至 80% 之间。")
    history, next_shift = form_series(rows)
    model_mae, baseline_mae, cases, folds = evaluate(history)
    backtest_key = "ridge" if model_mae < baseline_mae else "baseline"
    ridge, baseline = project(history, next_shift)
    method_key, source, rationale = choose(selection, backtest_key, model_mae, baseline_mae)
    forecasts = ridge if method_key == "ridge" else baseline

    result_rows = []
    for item, forecast, ridge_rh, baseline_rh in zip(next_shift, forecasts, ridge, baseline, strict=True):
        current = item.current
        expected = round(float(forecast), 2)
        gap = round(expected - parameter, 2)
        disposition = PRIORITY if gap >= 0 else REGULAR
        result_rows.append({
            "sample_id": current.sample_id,
            "room": current.room,
            "shift_at": item.target_at.strftime(TIME_FORMAT),
            "now_rh": current.inside_rh,
            "forecast_rh": expected,
            "threshold_gap": gap,
            "disposition": disposition,
            "ridge_rh": round(float(ridge_rh), 2),
            "baseline_rh": round(float(baseline_rh), 2),
        })
    result_rows.sort(key=lambda row: (-row["forecast_rh"], row["room"]))
    urgent = sum(row["threshold_gap"] >= 0 for row in result_rows)
    if not result_rows:
        raise ValueError("当前数据没有得到可交接的库房结果。")

    return {
        "summary": f"{'沿用回填漏报比较' if source == 'backfill' else '滚动回测'}选用{LABELS[method_key]}。"
                   f"{len(result_rows)} 个库房中有 {urgent} 个达到下一班湿度巡查阈值。",
        "selection": {
            "method_key": method_key,
            "method": LABELS[method_key],
            "source": source,
            "rationale": rationale,
            "backtest": {
                "supported": LABELS[backtest_key],
                "ridge_mae": round(model_mae, 3),
                "baseline_mae": round(baseline_mae, 3),
            },
        },
        "metrics": [
            {"label": "滞后岭回归 MAE（百分点）", "value": round(model_mae, 3)},
            {"label": "最新读数基线 MAE（百分点）", "value": round(baseline_mae, 3)},
            {"label": "回测班段", "value": folds},
            {"label": "留出库房班次", "value": cases},
            {"label": "优先巡查库房", "value": urgent},
        ],
        "rows": result_rows,
        "notes": [
            "每段以首个留出班次作为发报时点，训练数据的实际湿度观测时间不晚于该时点。",
            "留出班次以单步滚动方式评估。后续班次可使用已到场的交班读数，训练系数在这一回测段内保持固定。",
            "沿用最新读数基线把交班湿度当作下一个交班端点预测。MAE 并列时使用基线。",
            "选型在发报时定下：下一班优先巡查全查，其余库房随机抽查，名单和抽中概率随计算单保存。",
            "下次交班按名单回填实测，再以签发时的两种预测和抽中概率估计各自漏掉的超湿房；漏报少的以后优先使用，缺测可能改变优劣时沿用原选型。",
            "结果用于班长安排驻点巡查。实际设备操作由库房人员核查在场数据后决定。",
        ],
    }
