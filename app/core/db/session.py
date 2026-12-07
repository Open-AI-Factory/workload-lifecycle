from contextvars import ContextVar, Token
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session, scoped_session
from sqlalchemy.ext.declarative import declarative_base
from typing import Union

from app.core.config import config

session_context: ContextVar[str] = ContextVar("session_context")


def get_session_id() -> str:
    return session_context.get()


def set_session_context(session_id: str) -> Token:
    return session_context.set(session_id)


def reset_session_context(context: Token) -> None:
    session_context.reset(context)

db_url = f"postgresql://{config.DB_USER_NAME}:{config.DB_PASSWORD}@{config.DB_HOST}:{config.DB_PORT}/{config.DB_DATABASE_NAME}"
engine = create_engine(db_url, pool_recycle=3600)
session_factory = sessionmaker(bind=engine, class_=Session)
session: Union[Session, scoped_session] = scoped_session(
    session_factory=session_factory,
    scopefunc=get_session_id,
)
Base = declarative_base()

def init_db():
    if config.ENV == "prod":
        return

    # Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)