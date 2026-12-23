from typing import ClassVar, Optional

from sqlalchemy import Column, String
from sqlmodel import Field, Relationship, SQLModel


class Team(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    heroes: list["Hero"] = Relationship(back_populates="team")


class Hero(SQLModel, table=True):
    __tablename__ = "super_heroes"
    id: Optional[int] = Field(default=None, primary_key=True)
    secret_name: str = Field(sa_column=Column("secret", String))
    registry: ClassVar[dict] = {}


class HeroCreate(SQLModel):
    name: str
    secret_name: str
