import uuid
from datetime import datetime, timezone
from sqlalchemy import ForeignKey, String, Text, create_engine, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from pgvector.sqlalchemy import Vector
from .config import settings, DIMENSIONS

engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args={'connect_timeout': 5})
Session = sessionmaker(engine)

class Base(DeclarativeBase):
    metadata = MetaData(schema='local_ai')

class Document(Base):
    __tablename__ = 'documents'
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    chunk_count: Mapped[int]
    embedding_model: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))

class Chunk(Base):
    __tablename__ = 'chunks'
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('local_ai.documents.id', ondelete='CASCADE'), index=True)
    position: Mapped[int]
    page: Mapped[int | None]
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))

