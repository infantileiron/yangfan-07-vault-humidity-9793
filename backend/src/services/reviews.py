"""Issue the fixed review list and settle it with the next shift's backfill."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.inspection import compare
from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.models.review import Review
from src.schemas.resources import review_view
from src.services import policies, runs
from src.services.audit import record


def lookup(db, run_id):
    return db.scalar(select(Review).where(Review.run_id == run_id))


def list_reviews():
    with Session() as db:
        return [review_view(review) for review in db.scalars(select(Review).order_by(Review.created_at.desc()))]


def sign(run_id, body, reviewer):
    with Session.begin() as db:
        run = runs.require(db, run_id)
        if run.status != Stage.SUCCEEDED.value:
            raise HTTPException(409, "计算成功后才能签审。")
        if lookup(db, run_id) is not None:
            raise HTTPException(409, "此计算单已有交接决定。")
        plan = (run.result or {}).get("inspection")
        if body.decision == Decision.APPROVE and plan is None:
            raise HTTPException(409, "此计算单没有保存抽查名单，请重新计算。")
        samples = [item["sample_id"] for item in plan["items"]] if plan and body.decision == Decision.APPROVE else []
        if body.decision == Decision.APPROVE:
            if not samples:
                raise HTTPException(422, "抽查名单为空，无法签发。")
            # 签发只认计算时落定的名单与概率；失败重试仍读到同一份。
            run.result["issued"] = {
                "by": reviewer,
                "method": run.result["selection"]["method"],
                "method_key": run.result["selection"]["method_key"],
                "rationale": run.result["selection"]["rationale"],
                "chance": plan["chance"],
                "rule": plan["rule"],
                "sample_size": plan["sample_size"],
            }
        review = Review(
            run_id=run_id, decision=body.decision.value, samples=samples, note=body.note, reviewer=reviewer,
        )
        db.add(review)
        record(db, reviewer, f"review_{body.decision.value}", run_id)
        try:
            db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "此计算单已有交接决定。") from exc
        return review_view(review)


def backfill(run_id, body, reviewer):
    """Read back every issued room, then estimate each forecast's missed wet rooms."""
    with Session.begin() as db:
        run = runs.require(db, run_id)
        review = lookup(db, run_id)
        if review is None or review.decision != Decision.APPROVE.value:
            raise HTTPException(409, "签发后才能回填实测。")
        if review.readings is not None:
            raise HTTPException(409, "此交接已回填比较，不能重写。")
        plan = (run.result or {}).get("inspection")
        issued = (run.result or {}).get("issued")
        if plan is None or issued is None:
            raise HTTPException(409, "此计算单没有签发时的抽查名单，无法回填。")
        try:
            outcome = compare(run.result["rows"], plan, body.readings, run.parameter, issued["method_key"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if run.parameter != plan["parameter"]:
            raise HTTPException(409, "计算单参数与抽查方案不一致，请重新计算。")
        review.readings = {key: round(float(value), 2) for key, value in body.readings.items()}
        review.comparison = outcome
        run.result["comparison"] = outcome
        policies.record_decision(db, run.id, outcome["decision"], outcome["methods"], reviewer)
        record(db, reviewer, "backfill_recorded", run_id)
        return outcome
