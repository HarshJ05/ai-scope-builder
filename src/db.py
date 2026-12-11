"""
Database layer, written with SQLAlchemy (an ORM: you work with Python classes,
it writes the SQL for you).

Uses MySQL when MYSQL_PASSWORD is set in .env, otherwise SQLite (one file in data/).
The same code works on both, because SQLAlchemy translates for each database.

Tables
  clients             who we are scoping for
  discovery_sessions  one row per discovery / scoping session (+ timing metrics)
  requirements        goals, users, constraints, integrations, risks... extracted by AI
  clarifications      clarifying questions the AI asked + the answers given
  modules             functional blocks of the solution, with priority + complexity
  user_stories        "As a ..., I want ..., so that ..." + acceptance criteria
"""

from datetime import datetime

from sqlalchemy.exc import OperationalError
from sqlalchemy import URL, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from src import config


class Base(DeclarativeBase):
    pass


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    sessions: Mapped[list["DiscoverySession"]] = relationship(back_populates="client")


class DiscoverySession(Base):
    __tablename__ = "discovery_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    title: Mapped[str] = mapped_column(String(300))
    problem_statement: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="")
    budget_band: Mapped[str] = mapped_column(String(50))
    deadline_weeks: Mapped[int] = mapped_column(Integer)
    team_size: Mapped[int] = mapped_column(Integer, default=3)
    status: Mapped[str] = mapped_column(String(20), default="Draft")
    is_demo: Mapped[int] = mapped_column(Integer, default=0)  # 1 = sample data, not a real session
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    seconds_to_scope: Mapped[float] = mapped_column(Float, default=0)  # how long discovery -> scope took
    total_dev_days: Mapped[float] = mapped_column(Float, default=0)
    total_weeks: Mapped[float] = mapped_column(Float, default=0)
    model_used: Mapped[str] = mapped_column(String(100), default="")

    client: Mapped[Client] = relationship(back_populates="sessions")
    requirements: Mapped[list["Requirement"]] = relationship(cascade="all, delete-orphan")
    clarifications: Mapped[list["Clarification"]] = relationship(cascade="all, delete-orphan")
    modules: Mapped[list["Module"]] = relationship(cascade="all, delete-orphan", order_by="Module.order_idx")


class Requirement(Base):
    __tablename__ = "requirements"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("discovery_sessions.id"))
    kind: Mapped[str] = mapped_column(String(30))  # goal / user / constraint / integration / data / assumption / risk / out_of_scope
    text: Mapped[str] = mapped_column(Text)


class Clarification(Base):
    __tablename__ = "clarifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("discovery_sessions.id"))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text, default="")


class Module(Base):
    __tablename__ = "modules"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("discovery_sessions.id"))
    order_idx: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(10))    # Must / Should / Could  (MoSCoW)
    complexity: Mapped[str] = mapped_column(String(5))   # S / M / L / XL
    est_days: Mapped[float] = mapped_column(Float)
    stories: Mapped[list["UserStory"]] = relationship(cascade="all, delete-orphan")


class UserStory(Base):
    __tablename__ = "user_stories"
    id: Mapped[int] = mapped_column(primary_key=True)
    module_id: Mapped[int] = mapped_column(ForeignKey("modules.id"))
    as_a: Mapped[str] = mapped_column(String(200))
    i_want: Mapped[str] = mapped_column(Text)
    so_that: Mapped[str] = mapped_column(Text)
    acceptance_criteria: Mapped[str] = mapped_column(Text)  # one criterion per line
    points: Mapped[int] = mapped_column(Integer, default=3)


def _mysql_url(database: str | None):
    # URL.create safely handles special characters (like @ or #) in the password
    return URL.create(
        "mysql+pymysql",
        username=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        host=config.MYSQL_HOST,
        port=config.MYSQL_PORT,
        database=database,
        query={"charset": "utf8mb4"},
    )


def _make_engine():
    """
    Try MySQL first (if configured). Create the database if it doesn't exist yet.
    If anything fails, fall back to SQLite so the app still works, and remember why.
    Returns (engine, backend_label, warning_or_empty).
    """
    if config.USE_MYSQL:
        try:
            server = create_engine(_mysql_url(None), pool_pre_ping=True)
            with server.connect() as conn:
                conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{config.MYSQL_DATABASE}` CHARACTER SET utf8mb4"))
            server.dispose()
            engine = create_engine(_mysql_url(config.MYSQL_DATABASE), pool_pre_ping=True, pool_recycle=3600)
            with engine.connect():
                pass
            return engine, f"MySQL · {config.MYSQL_DATABASE}@{config.MYSQL_HOST}", ""
        except Exception as e:  # wrong password, server not running, etc.
            warning = f"Could not connect to MySQL ({type(e).__name__}: {str(e)[:160]}). Using SQLite instead."
    else:
        warning = ""
    (config.ROOT / "data").mkdir(exist_ok=True)
    return create_engine(config.SQLITE_URL), "SQLite · data/scope_builder.db", warning


engine, BACKEND, DB_WARNING = _make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db():
    """Creates all tables if they don't exist (CREATE TABLE IF NOT EXISTS)."""
    try:
        Base.metadata.create_all(engine)
    except OperationalError as e:
        # Two visitors starting the app at the same moment can both try to create a table.
        # The second one fails with "already exists": the tables are there, so carry on.
        if "already exists" not in str(e):
            raise
        Base.metadata.create_all(engine)


def get_or_create_client(db, name: str, industry: str) -> Client:
    client = db.scalar(select(Client).where(Client.name == name))
    if client is None:
        client = Client(name=name, industry=industry)
        db.add(client)
        db.flush()
    return client
