from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .textutil import normalize_text

ROLES = ("viewer", "editor", "admin")
SEXES = ("M", "F", "U")
LIFE_STATUSES = ("unknown", "living", "deceased")
UNION_TYPES = ("married", "partners", "unknown")
RELATIONS = ("biological", "adopted", "foster")
PERSON_EVENT_TYPES = (
    "birth", "baptism", "confirmation", "death", "burial", "residence", "occupation", "education",
    "religion", "nationality", "military", "migration", "other",
)
FAMILY_EVENT_TYPES = ("marriage", "engagement", "divorce", "separation", "other")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="viewer")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def has_role(self, minimum: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(minimum)


class AuditMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class Place(Base):
    __tablename__ = "places"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)


media_people = Table(
    "media_people",
    Base.metadata,
    Column("media_id", ForeignKey("media.id", ondelete="CASCADE"), primary_key=True),
    Column("person_id", ForeignKey("people.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class Media(AuditMixin, Base):
    __tablename__ = "media"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stored_name: Mapped[str] = mapped_column(String(40), unique=True)
    original_name: Mapped[str] = mapped_column(String(255), default="")
    mime: Mapped[str] = mapped_column(String(20))
    size: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    caption: Mapped[str] = mapped_column(String(500), default="")

    people: Mapped[list["Person"]] = relationship(secondary=media_people, back_populates="media")


class Source(AuditMixin, Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    author: Mapped[str] = mapped_column(String(255), default="")
    details: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(500), default="")
    notes: Mapped[str] = mapped_column(Text, default="")


class ChangeLog(Base):
    """Quem alterou o quê e quando. Sem chaves estrangeiras para sobreviver a eliminações."""

    __tablename__ = "change_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(8))
    entity_type: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    person_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    summary: Mapped[str] = mapped_column(String(255), default="")


class Person(AuditMixin, Base):
    __tablename__ = "people"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    given_names: Mapped[str] = mapped_column(String(200), default="")
    surname: Mapped[str] = mapped_column(String(200), default="", index=True)
    birth_surname: Mapped[str] = mapped_column(String(200), default="")
    nickname: Mapped[str] = mapped_column(String(120), default="")
    sex: Mapped[str] = mapped_column(String(1), default="U")
    life_status: Mapped[str] = mapped_column(String(10), default="unknown")
    notes: Mapped[str] = mapped_column(Text, default="")
    search_text: Mapped[str] = mapped_column(String(800), default="")

    events: Mapped[list["Event"]] = relationship(
        back_populates="person", cascade="all, delete-orphan", foreign_keys="Event.person_id"
    )
    child_links: Mapped[list["FamilyChild"]] = relationship(
        back_populates="person", cascade="all, delete-orphan"
    )
    media: Mapped[list[Media]] = relationship(secondary=media_people, back_populates="people")

    @property
    def display_name(self) -> str:
        return " ".join(part for part in (self.given_names, self.surname) if part)

    @property
    def life_years(self) -> str:
        def year(kind: str) -> str:
            for event in self.events:
                if event.type == kind and event.date1:
                    return event.date1[:4]
            return ""

        born, died = year("birth"), year("death")
        if born and not died and self.life_status == "deceased":
            return f"{born}–?"
        return f"{born}–{died}" if born or died else ""


class Family(AuditMixin, Base):
    __tablename__ = "families"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    partner1_id: Mapped[int | None] = mapped_column(
        ForeignKey("people.id", ondelete="SET NULL"), nullable=True, index=True
    )
    partner2_id: Mapped[int | None] = mapped_column(
        ForeignKey("people.id", ondelete="SET NULL"), nullable=True, index=True
    )
    union_type: Mapped[str] = mapped_column(String(16), default="unknown")
    notes: Mapped[str] = mapped_column(Text, default="")

    partner1: Mapped[Person | None] = relationship(foreign_keys=[partner1_id])
    partner2: Mapped[Person | None] = relationship(foreign_keys=[partner2_id])
    children: Mapped[list["FamilyChild"]] = relationship(
        back_populates="family", cascade="all, delete-orphan"
    )
    events: Mapped[list["Event"]] = relationship(
        back_populates="family", cascade="all, delete-orphan", foreign_keys="Event.family_id"
    )

    @property
    def label(self) -> str:
        names = [p.display_name for p in (self.partner1, self.partner2) if p and p.display_name]
        return " & ".join(names)


class FamilyChild(Base):
    __tablename__ = "family_children"

    family_id: Mapped[int] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[int] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    relation: Mapped[str] = mapped_column(String(16), default="biological")

    family: Mapped[Family] = relationship(back_populates="children")
    person: Mapped[Person] = relationship(back_populates="child_links")


class Event(AuditMixin, Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("(person_id IS NOT NULL) <> (family_id IS NOT NULL)", name="one_owner"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int | None] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), nullable=True, index=True
    )
    family_id: Mapped[int | None] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), nullable=True, index=True
    )
    type: Mapped[str] = mapped_column(String(24))
    date_qual: Mapped[str | None] = mapped_column(String(8), nullable=True)
    date1: Mapped[str | None] = mapped_column(String(10), nullable=True)
    date2: Mapped[str | None] = mapped_column(String(10), nullable=True)
    sort_key: Mapped[int | None] = mapped_column(Integer, nullable=True)
    place_id: Mapped[int | None] = mapped_column(
        ForeignKey("places.id", ondelete="SET NULL"), nullable=True
    )
    description: Mapped[str] = mapped_column(String(255), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_detail: Mapped[str] = mapped_column(String(255), default="")

    person: Mapped[Person | None] = relationship(back_populates="events", foreign_keys=[person_id])
    family: Mapped[Family | None] = relationship(back_populates="events", foreign_keys=[family_id])
    place: Mapped[Place | None] = relationship()
    source: Mapped[Source | None] = relationship()


def sorted_events(events) -> list[Event]:
    """Eventos por data; os sem data ficam no fim."""
    return sorted(events, key=lambda e: (e.sort_key is None, e.sort_key or 0, e.id or 0))


@event.listens_for(Person, "before_insert")
@event.listens_for(Person, "before_update")
def _refresh_search_text(_mapper, _connection, person: Person) -> None:
    person.search_text = normalize_text(
        " ".join((person.given_names, person.surname, person.birth_surname, person.nickname))
    )
