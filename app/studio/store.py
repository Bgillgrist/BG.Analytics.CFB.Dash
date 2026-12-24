"""Owner-only persistent state. PostgreSQL in deployment, SQLite for isolated tests."""
from datetime import datetime, timezone
from sqlalchemy import (
    MetaData,
    Table,
    Column as C,
    Integer,
    String,
    JSON,
    LargeBinary,
    DateTime,
    Text,
    select,
    update,
    text,
)
from sqlalchemy.schema import CreateSchema

meta = MetaData(schema="bg_studio")
settings = Table(
    "settings",
    meta,
    C("key", String, primary_key=True),
    C("value", JSON, nullable=False),
)
drafts = Table(
    "drafts",
    meta,
    C("id", Integer, primary_key=True),
    C("slot", String, index=True),
    C("revision", String, unique=True),
    C("created", DateTime(timezone=True)),
    C("status", String),
    C("caption", Text),
    C("partners", Text),
    C("source", JSON),
    C("metrics", JSON),
    C("archive", LargeBinary),
)
jobs = Table(
    "jobs",
    meta,
    C("id", Integer, primary_key=True),
    C("created", DateTime(timezone=True)),
    C("trigger", String),
    C("report", JSON),
)


def init(engine):
    if engine.dialect.name == "sqlite":
        engine = engine.execution_options(schema_translate_map={"bg_studio": None})
    with engine.begin() as c:
        if engine.dialect.name == "postgresql":
            c.execute(text("SELECT pg_advisory_xact_lock(8753221)"))
            c.execute(CreateSchema("bg_studio", if_not_exists=True))
        meta.create_all(c)
    return engine


def get(engine, key, default=None):
    with engine.connect() as c:
        v = c.scalar(select(settings.c.value).where(settings.c.key == key))
        return default if v is None else v


def put(engine, key, value):
    with engine.begin() as c:
        if not c.execute(
            update(settings).where(settings.c.key == key).values(value=value)
        ).rowcount:
            c.execute(settings.insert().values(key=key, value=value))


def history(engine):
    with engine.connect() as c:
        return list(
            c.execute(
                select(*(col for col in drafts.c if col.name != "archive")).order_by(
                    drafts.c.id.desc()
                )
            ).mappings()
        )


def fetch(engine, id):
    with engine.connect() as c:
        return c.execute(select(drafts).where(drafts.c.id == id)).mappings().one()


def revise(engine, id, **values):
    with engine.begin() as c:
        c.execute(update(drafts).where(drafts.c.id == id).values(**values))


def now():
    return datetime.now(timezone.utc)


def log(engine, trigger, report):
    with engine.begin() as c:
        c.execute(jobs.insert().values(created=now(), trigger=trigger, report=report))


def save(engine, **values):
    from sqlalchemy.dialects.postgresql import insert

    with engine.begin() as c:
        if c.dialect.name == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        stmt = insert(drafts).values(
            **values, created=now(), status="Draft", metrics={}
        )
        return c.execute(
            stmt.on_conflict_do_nothing(index_elements=["revision"])
        ).rowcount
