"""Does an ordinary program notice that ephemerides is there?

The same work, full of native code that looks at types, before the first
followed call, after it, and followed itself.

    pip install msgpack numpy orjson pandas pydantic sqlalchemy
    python bench/ordinary_program.py
"""

from __future__ import annotations

import os
import pickle
import sys
from datetime import date, datetime, timedelta, timezone
from unittest import mock

import msgpack
import numpy as np
import orjson
import pandas as pd
import pydantic
import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from ephemerides import until  # noqa: E402


class Model(pydantic.BaseModel):
    at: datetime
    day: date
    lasts: timedelta


class Base(DeclarativeBase):
    pass


class Row(Base):
    __tablename__ = "rows"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=datetime.now)
    day: Mapped[date]


def work() -> str:
    m = Model(at=datetime.now(), day=date.today(), lasts=timedelta(days=2))
    assert Model.model_validate_json(m.model_dump_json()) == m
    engine = sa.create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Row(day=date.today()))
        session.commit()
        row = session.scalars(sa.select(Row).where(Row.day == date.today())).one()
        assert type(row.at) is datetime
    frame = pd.DataFrame({"t": [datetime.now(), datetime(2020, 1, 1)]})
    assert str(frame.t.dtype).startswith("datetime64")
    assert np.array([datetime.now()], dtype="datetime64[us]").shape == (1,)
    assert orjson.dumps({"a": datetime.now(timezone.utc)}) and msgpack.packb({"a": datetime.now(timezone.utc)}, datetime=True)
    assert type(pickle.loads(pickle.dumps(datetime.now()))) is datetime
    with mock.patch(__name__ + ".datetime", wraps=datetime) as fake:
        fake.now.return_value = datetime(2000, 1, 1)
        assert datetime.now().year == 2000
    return "the same"


def rows_of_the_day() -> list:
    engine = sa.create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Row(day=date.today(), at=datetime(2020, 1, 1)))
        session.commit()
        return [(r.id, r.day) for r in session.scalars(sa.select(Row).where(Row.day == date.today()))]


if __name__ == "__main__":
    print("before any followed call:", work())
    until(date.today)
    print("after one:               ", work())
    print("followed:                ", until(work).result())
    until(rows_of_the_day)  # the first call discovers the functions that sqlalchemy generates
    r = until(rows_of_the_day)
    print("rows of the day:         ", r.value, "until", r.valid_until)
