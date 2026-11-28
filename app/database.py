from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import event
from app.deployment import admission_closed, schema_initialization

from app.config import settings

engine = create_async_engine(settings.database_url, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@event.listens_for(engine.sync_engine, 'before_cursor_execute')
def guard_deployment_writes(conn, cursor, statement, parameters, context, executemany):
    if admission_closed() and not schema_initialization.get() and not statement.lstrip().upper().startswith(('SELECT ', 'SELECT\n', 'PRAGMA MAIN.TABLE_INFO', 'PRAGMA TEMP.TABLE_INFO')):
        raise RuntimeError('Deployment admission is closed')


class Base(DeclarativeBase):
    pass


async def get_db():
    async with async_session() as session:
        yield session
