from decimal import Decimal
import math
from typing import Any
import unicodedata

from pydantic import BaseModel, ConfigDict, field_validator


def validate_title(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("O título deve ser um texto.")

    for ch in value:
        code = ord(ch)
        if (
            code < 32
            or code == 127
            or (0x80 <= code <= 0x9F)
            or unicodedata.category(ch) in ("Cc", "Cf")
        ):
            raise ValueError("O título contém caracteres de controle não permitidos.")

    cleaned = value.strip()
    if len(cleaned) < 1 or len(cleaned) > 120:
        raise ValueError("O título deve ter entre 1 e 120 caracteres.")

    return cleaned


def validate_rating(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("A nota deve ser um número válido entre 0 e 100.")

    if not math.isfinite(value):
        raise ValueError("A nota deve ser um número finito.")

    if value < 0 or value > 100:
        raise ValueError("A nota deve estar entre 0 e 100.")

    dec = Decimal(str(value)).normalize()
    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -1:
        raise ValueError("A nota deve ter no máximo 1 casa decimal.")

    result = float(round(dec, 1))
    return 0.0 if result == 0 else result


class MovieCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    rating: float

    @field_validator("title", mode="before")
    @classmethod
    def _check_title(cls, value: Any) -> str:
        return validate_title(value)

    @field_validator("rating", mode="before")
    @classmethod
    def _check_rating(cls, value: Any) -> float:
        return validate_rating(value)


class MovieRatingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: float

    @field_validator("rating", mode="before")
    @classmethod
    def _check_rating(cls, value: Any) -> float:
        return validate_rating(value)


class MovieResponse(BaseModel):
    id: int
    title: str
    rating: float
    created_at: str
    updated_at: str
