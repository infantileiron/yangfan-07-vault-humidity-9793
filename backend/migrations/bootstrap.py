"""Initial schema for a fresh Compose volume."""
from src.models.account import Account
from src.models.audit import Event
from src.models.dataset import Dataset
from src.models.policy import SelectionPolicy
from src.models.review import Review
from src.models.run import Run

SCHEMA = (Account, Dataset, Run, Review, Event, SelectionPolicy)


COLUMNS = (
    ("runs", "selection", "JSON"),
    ("reviews", "readings", "JSON"),
    ("reviews", "comparison", "JSON"),
)


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    # 已有数据卷补列：仅新增可空字段，无需重建。
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as connection:
        for table, column, kind in COLUMNS:
            connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {kind}")
