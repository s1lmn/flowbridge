"""Small, deliberately non-executable workflow language."""

import re
from typing import Literal, Self

from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .db import audit

Target = Literal["warehouse", "crm", "legacy", "notify"]
Column = Literal["order_id", "sku", "qty", "amount", "currency"]
Kind = Literal["map", "http", "filter", "condition", "delay", "notify"]
Scenario = Literal[
    "ok", "recover", "rate", "slow", "reject", "permanent", "disconnect", "ambiguous", "pending", "bad"
]
REQUIRED = {"order_id", "sku", "qty"}
LIMITS = {"qty": (1, 999), "amount": (0, 10_000_000)}
PATTERNS = {
    "order_id": r"(?:ORD|NL)-[A-Z0-9-]{1,24}",
    "sku": r"SKU-[A-Z0-9-]{1,16}",
    "currency": r"RUB|USD|EUR|CNY",
}
SOURCE = r"^[a-z][a-z0-9-]{1,31}$"
SAMPLE = {"order_id": "NL-701", "sku": "SKU-42", "qty": "2", "amount": 6980}
ALIASES = {"number": "order_id", "product": "sku", "units": "qty", "total": "amount"}


class Invalid(Exception):
    def __init__(self, detail: str, status: int = 422):
        self.detail, self.status = detail, status
        super().__init__(detail)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Rule(Strict):
    field: Column
    source: (
        Literal["number", "product", "units", "total", "order_id", "sku", "qty", "amount", "currency"] | None
    ) = None
    type: Literal["integer", "string"]
    required: bool = False
    default: int | str | None = None
    constant: int | str | None = None

    @model_validator(mode="after")
    def valid(self) -> Self:
        if (self.field in LIMITS) != (self.type == "integer"):
            raise ValueError("Field type mismatch")
        if self.field in REQUIRED and not self.required:
            raise ValueError("Required fields must be explicit")
        if (self.source is None) == (self.constant is None) or (
            self.constant is not None and self.default is not None
        ):
            raise ValueError("Choose either source or constant")
        if self.source and ALIASES.get(self.source, self.source) != self.field:
            raise ValueError("Incompatible source")
        for value in (self.default, self.constant):
            if value is not None:
                convert(self.field, value)
        return self


def convert(field: str, value: object) -> str | int:
    if field in LIMITS:
        low, high = LIMITS[field]
        if (
            type(value) in (str, int)
            and re.fullmatch(r"[0-9]{1,9}", str(value))
            and low <= int(str(value)) <= high
        ):
            return int(str(value))
    elif isinstance(value, str) and re.fullmatch(PATTERNS[field], value):
        return value
    raise Invalid("Неверный тип или диапазон: " + field)


def schema(values: dict) -> dict:
    # Never reflect arbitrary user-supplied field names.
    return {k: type(v).__name__ for k, v in values.items() if k in LIMITS or k in PATTERNS or k in ALIASES}


def safe_view(values: dict) -> dict:
    visible = {}
    for key in schema(values):
        try:
            convert(ALIASES.get(key, key), values[key])
            visible[key] = values[key]
        except Invalid:
            visible[key] = "×"
    return visible


class Step(Strict):
    kind: Kind
    rules: list[Rule] | None = Field(None, max_length=5)
    target: Target | None = None
    threshold: int | None = Field(None, ge=1, le=999)
    seconds: int | None = Field(None, ge=1, le=3600)

    @model_validator(mode="after")
    def valid(self) -> Self:
        allowed = {
            "map": "rules",
            "http": "target",
            "filter": "threshold",
            "condition": "threshold",
            "delay": "seconds",
            "notify": "target",
        }
        if set(self.model_dump(exclude_none=True)) != {"kind", allowed[self.kind]}:
            raise ValueError("Invalid step parameters")
        if self.kind == "map":
            names = [r.field for r in self.rules or []]
            if not REQUIRED.issubset(names) or len(names) != len(set(names)):
                raise ValueError("A mapping needs order_id, sku and qty once")
        if (
            self.kind == "notify"
            and self.target != "notify"
            or self.kind == "http"
            and self.target == "notify"
        ):
            raise ValueError("Invalid target")
        return self


def mapped(step: Step, payload: dict) -> dict:
    result = {}
    for rule in step.rules or []:
        value = rule.constant if rule.constant is not None else payload.get(rule.source)
        if value is None:
            value = rule.default
        if value is None and rule.required:
            raise Invalid("Отсутствует обязательное поле: " + rule.field)
        if value is not None:
            result[rule.field] = convert(rule.field, value)
    return result


class Draft(Strict):
    title: str = Field(min_length=3, max_length=56, pattern=r"^[A-Za-zА-Яа-яЁё0-9 .→_/-]+$")
    steps: list[Step] = Field(min_length=2, max_length=12)
    max_attempts: int = Field(3, ge=1, le=8)
    every_minutes: int | None = Field(None, ge=1, le=10080)
    sample: dict = Field(default_factory=lambda: dict(SAMPLE))
    base_version: int = Field(0, ge=0)

    @model_validator(mode="after")
    def sequence(self) -> Self:
        if self.steps[0].kind != "map" or any(s.kind == "map" for s in self.steps[1:]):
            raise ValueError("First step must be the only mapping")
        if not any(s.kind == "http" for s in self.steps):
            raise ValueError("At least one HTTP action required")
        if any(
            st.kind == "condition"
            and (i + 1 == len(self.steps) or self.steps[i + 1].kind not in ("http", "notify"))
            for i, st in enumerate(self.steps)
        ):
            raise ValueError("Condition applies to the next HTTP or notification")
        return self


def preview(draft: Draft) -> dict:
    result = mapped(draft.steps[0], draft.sample)
    trace = []
    skip = stopped = False
    for st in draft.steps:
        state = "skip" if skip or stopped else "would_run"
        skip = False
        if (
            state == "would_run"
            and st.kind in {"condition", "filter"}
            and result["qty"] < (st.threshold or 1)
        ):
            skip, stopped = st.kind == "condition", st.kind == "filter"
            state = "false"
        trace.append({"kind": st.kind, "target": st.target, "state": state})
    return {"before": safe_view(draft.sample), "after": result, "steps": trace}


def template(legacy: bool = False) -> Draft:
    return Draft.model_validate(
        {
            "title": "Заказ → Архив" if legacy else "Заказ → CRM",
            "steps": [
                {
                    "kind": "map",
                    "rules": [
                        {"field": "order_id", "source": "order_id", "type": "string", "required": True},
                        {"field": "sku", "source": "sku", "type": "string", "required": True},
                        {"field": "qty", "source": "qty", "type": "integer", "required": True},
                        {"field": "amount", "source": "amount", "type": "integer", "default": 0},
                        {"field": "currency", "constant": "RUB", "type": "string"},
                    ],
                },
                {"kind": "http", "target": "warehouse"},
                {"kind": "http", "target": "legacy" if legacy else "crm"},
                {"kind": "notify", "target": "notify"},
            ],
        }
    )


def publish(conn: Connection[dict], actor: str, source: str, draft: Draft) -> dict:
    result = preview(draft)
    if not re.fullmatch(SOURCE, source):
        raise Invalid("Недопустимое имя источника")
    conn.execute(
        "INSERT INTO workflow(source,title) VALUES (%s,%s) ON CONFLICT DO NOTHING", (source, draft.title)
    )
    current = conn.execute("SELECT version FROM workflow WHERE source=%s FOR UPDATE", (source,)).fetchone()
    if not current or current["version"] != draft.base_version:
        raise Invalid("Версия изменилась. Откройте сценарий заново.", 409)
    version = draft.base_version + 1
    conn.execute(
        "INSERT INTO workflow_version(source,version,max_attempts,every_minutes,sample) VALUES (%s,%s,%s,%s,%s)",
        (source, version, draft.max_attempts, draft.every_minutes, Jsonb(result["before"])),
    )
    for position, st in enumerate(draft.steps):
        conn.execute(
            "INSERT INTO step VALUES (%s,%s,%s,%s)",
            (source, version, position, Jsonb(st.model_dump(exclude_none=True))),
        )
    conn.execute(
        "UPDATE workflow SET title=%s,version=%s,every_minutes=%s,next_tick=now()+(%s::int * interval '1 minute') WHERE source=%s",
        (draft.title, version, draft.every_minutes, draft.every_minutes, source),
    )
    audit(conn, actor, "published", f"{source} · v{version}")
    return {"source": source, "version": version}
