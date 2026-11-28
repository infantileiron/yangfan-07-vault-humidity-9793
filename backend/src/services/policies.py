from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.policy import SelectionPolicy


def current(db: Session):
    """Newest decisive choice; before any backfill the backtest MAE makes the call."""
    return db.scalar(select(SelectionPolicy).order_by(
        SelectionPolicy.created_at.desc(), SelectionPolicy.id.desc()).limit(1))


def summary(db: Session):
    policy = current(db)
    if policy is None:
        return None
    return {
        "method_key": policy.method_key,
        "method": policy.method,
        "rationale": policy.rationale,
        "source_run_id": policy.source_run_id,
        "created_at": policy.created_at.isoformat() + "Z" if policy.created_at else None,
    }


def record_decision(db: Session, run_id, decision, methods, actor):
    """Carry the issued choice forward; switch only when the backfill clearly separates.

    A decisive comparison records the better forecast. An ambiguous one records the
    choice that was actually issued, so later runs keep using it as instructed
    rather than silently falling back to the backtest MAE.
    """
    previous = current(db)
    if previous is not None and previous.method_key == decision["method_key"]:
        return previous
    policy = SelectionPolicy(
        method_key=decision["method_key"], method=decision["method"], rationale=decision["rationale"],
        source_run_id=run_id, evidence=methods, actor=actor,
    )
    db.add(policy)
    db.flush()
    return policy
