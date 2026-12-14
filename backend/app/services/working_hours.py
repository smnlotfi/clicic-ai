import uuid
from datetime import time

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Principal
from app.models.clinic import WorkingHour
from app.schemas.appointments import WorkingHourItem
from app.services.exceptions import ConflictError, DomainError, NotFoundError


def _parse_time(val: str) -> time:
    try:
        return time.fromisoformat(val)
    except ValueError as exc:
        raise DomainError(f"Invalid time format: {val}") from exc


async def list_working_hours(db: AsyncSession, principal: Principal) -> list[dict]:
    if principal.doctor_id is None:
        return []
    res = await db.execute(
        select(WorkingHour)
        .where(WorkingHour.doctor_id == principal.doctor_id)
        .order_by(WorkingHour.weekday.asc(), WorkingHour.start_time.asc())
    )
    return [
        {
            "id": wh.id,
            "weekday": wh.weekday,
            "start_time": wh.start_time.strftime("%H:%M"),
            "end_time": wh.end_time.strftime("%H:%M"),
        }
        for wh in res.scalars().all()
    ]


async def replace_working_hours(
    db: AsyncSession,
    principal: Principal,
    items: list[WorkingHourItem],
) -> list[dict]:
    if principal.doctor_id is None:
        raise NotFoundError("Doctor profile not found")

    parsed: list[tuple[int, time, time]] = []
    by_day: dict[int, list[tuple[time, time]]] = {}
    for item in items:
        s = _parse_time(item.start_time)
        e = _parse_time(item.end_time)
        if s >= e:
            raise DomainError("end_time must be after start_time")
        day_list = by_day.setdefault(item.weekday, [])
        for existing_s, existing_e in day_list:
            if s < existing_e and e > existing_s:
                raise ConflictError(f"Overlapping working hours on weekday {item.weekday}")
        day_list.append((s, e))
        parsed.append((item.weekday, s, e))

    await db.execute(delete(WorkingHour).where(WorkingHour.doctor_id == principal.doctor_id))

    created: list[WorkingHour] = []
    for weekday, s, e in sorted(parsed, key=lambda x: (x[0], x[1])):
        wh = WorkingHour(
            id=uuid.uuid4(),
            doctor_id=principal.doctor_id,
            weekday=weekday,
            start_time=s,
            end_time=e,
        )
        db.add(wh)
        created.append(wh)

    await db.flush()
    return [
        {
            "id": wh.id,
            "weekday": wh.weekday,
            "start_time": wh.start_time.strftime("%H:%M"),
            "end_time": wh.end_time.strftime("%H:%M"),
        }
        for wh in created
    ]
