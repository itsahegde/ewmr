import csv
import io
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from mahe_metering.api.dependencies import get_current_user, get_db, require_roles
from mahe_metering.api.schemas import (
    CSVImportResult,
    CloudVisionResponseOut,
    MeterCreate,
    MeterOut,
    MeterScanOut,
    MeterTypeCreate,
    MeterTypeOut,
    MeterUpdate,
    ReadingCreate,
    ReadingOut,
    ReadingUpdate,
    SiteCreate,
    SiteOut,
    SiteUpdate,
    Token,
    UserCreate,
    UserOut,
    UserUpdate,
)
from mahe_metering.api.security import create_access_token, hash_password, verify_password
from mahe_metering.api.rate_limit import login_rate_limiter
from mahe_metering.db.models import Meter, MeterReading, MeterType, Role, Site, User, UserRole
from mahe_metering.qr import qr_png,scan_url

router = APIRouter()
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
AdminUser = Annotated[User, Depends(require_roles("ADMIN"))]
OperatorUser = Annotated[User, Depends(require_roles("ADMIN", "OPERATOR"))]


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        name=user.name,
        username=user.username,
        email=user.email,
        roles=sorted(link.role.name for link in user.user_roles),
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


def _commit_or_conflict(db: Session, message: str = "Conflicting or referenced data") -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=message) from exc


@router.post("/auth/token", response_model=Token, tags=["authentication"])
def issue_token(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: Db, request: Request) -> Token:
    client_ip = request.client.host if request.client else "unknown"
    retry_after = login_rate_limiter.retry_after(client_ip, form.username)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts; try again later",
            headers={"Retry-After": str(retry_after)},
        )
    user = db.scalar(select(User).where(User.username == form.username))
    if user is None or not verify_password(form.password, user.password_hash):
        login_rate_limiter.record_failure(client_ip, form.username)
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    login_rate_limiter.clear_username(client_ip, form.username)
    return Token(access_token=create_access_token(user.id))


@router.get("/auth/me", response_model=UserOut, tags=["authentication"])
def read_current_user(user: CurrentUser) -> UserOut:
    return _user_out(user)


@router.get("/users", response_model=list[UserOut], tags=["users"])
def list_users(db: Db, _: AdminUser, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> list[UserOut]:
    users = db.scalars(
        select(User).options(selectinload(User.user_roles).selectinload(UserRole.role))
        .order_by(User.id).limit(limit).offset(offset)
    ).all()
    return [_user_out(user) for user in users]


@router.post("/users", response_model=UserOut, status_code=201, tags=["users"])
def create_user(payload: UserCreate, db: Db, _: AdminUser) -> UserOut:
    requested = {name.upper() for name in payload.roles}
    roles = db.scalars(select(Role).where(Role.name.in_(requested))).all() if requested else []
    if len(roles) != len(requested):
        raise HTTPException(status_code=422, detail="One or more role names are unknown")
    user = User(
        name=payload.name,
        username=payload.username,
        email=str(payload.email),
        password_hash=hash_password(payload.password),
        user_roles=[UserRole(role=role) for role in roles],
    )
    db.add(user)
    _commit_or_conflict(db, "Username or email already exists")
    db.refresh(user)
    return _user_out(user)


@router.get("/users/{user_id}", response_model=UserOut, tags=["users"])
def get_user(user_id: int, db: Db, _: AdminUser) -> UserOut:
    user = db.scalar(
        select(User).options(selectinload(User.user_roles).selectinload(UserRole.role))
        .where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return _user_out(user)


@router.patch("/users/{user_id}", response_model=UserOut, tags=["users"])
def update_user(user_id: int, payload: UserUpdate, db: Db, _: AdminUser) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    values = payload.model_dump(exclude_unset=True)
    role_names = values.pop("roles", None)
    password = values.pop("password", None)
    for key, value in values.items():
        setattr(user, key, str(value) if key == "email" else value)
    if password is not None:
        user.password_hash = hash_password(password)
    if role_names is not None:
        requested = {name.upper() for name in role_names}
        roles = db.scalars(select(Role).where(Role.name.in_(requested))).all() if requested else []
        if len(roles) != len(requested):
            raise HTTPException(status_code=422, detail="One or more role names are unknown")
        user.user_roles = [UserRole(role=role) for role in roles]
    _commit_or_conflict(db, "Username or email already exists")
    db.refresh(user)
    return _user_out(user)


@router.delete("/users/{user_id}", status_code=204, tags=["users"])
def delete_user(user_id: int, db: Db, _: AdminUser) -> Response:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    db.delete(user)
    _commit_or_conflict(db, "User is referenced by readings and cannot be deleted")
    return Response(status_code=204)


@router.get("/sites", response_model=list[SiteOut], tags=["sites"])
def list_sites(db: Db, _: CurrentUser, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> list[Site]:
    return list(db.scalars(select(Site).order_by(Site.name).limit(limit).offset(offset)).all())


@router.post("/sites", response_model=SiteOut, status_code=201, tags=["sites"])
def create_site(payload: SiteCreate, db: Db, _: AdminUser) -> Site:
    site = Site(**payload.model_dump())
    db.add(site)
    _commit_or_conflict(db, "Site code already exists")
    db.refresh(site)
    return site


@router.get("/sites/{site_id}", response_model=SiteOut, tags=["sites"])
def get_site(site_id: int, db: Db, _: CurrentUser) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail="Site not found")
    return site


@router.patch("/sites/{site_id}", response_model=SiteOut, tags=["sites"])
def update_site(site_id: int, payload: SiteUpdate, db: Db, _: AdminUser) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail="Site not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(site, key, value)
    _commit_or_conflict(db, "Site code already exists")
    db.refresh(site)
    return site


@router.delete("/sites/{site_id}", status_code=204, tags=["sites"])
def delete_site(site_id: int, db: Db, _: AdminUser) -> Response:
    site = db.get(Site, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail="Site not found")
    db.delete(site)
    _commit_or_conflict(db, "Site is referenced by meters and cannot be deleted")
    return Response(status_code=204)


@router.get("/meter-types", response_model=list[MeterTypeOut], tags=["meters"])
def list_meter_types(db: Db, _: CurrentUser) -> list[MeterType]:
    return list(db.scalars(select(MeterType).order_by(MeterType.name)).all())


@router.post("/meter-types", response_model=MeterTypeOut, status_code=201, tags=["meters"])
def create_meter_type(payload: MeterTypeCreate, db: Db, _: AdminUser) -> MeterType:
    meter_type = MeterType(**payload.model_dump())
    db.add(meter_type)
    _commit_or_conflict(db, "Meter type name already exists")
    db.refresh(meter_type)
    return meter_type


@router.get("/meters", response_model=list[MeterOut], tags=["meters"])
def list_meters(
    db: Db,
    _: CurrentUser,
    site_id: int | None = Query(default=None, gt=0),
    meter_type_id: int | None = Query(default=None, gt=0),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[Meter]:
    query = select(Meter).order_by(Meter.site_id, Meter.meter_number)
    if site_id is not None:
        query = query.where(Meter.site_id == site_id)
    if meter_type_id is not None:
        query = query.where(Meter.meter_type_id == meter_type_id)
    return list(db.scalars(query.limit(limit).offset(offset)).all())


@router.post("/meters", response_model=MeterOut, status_code=201, tags=["meters"])
def create_meter(payload: MeterCreate, db: Db, _: AdminUser) -> Meter:
    meter = Meter(**payload.model_dump())
    db.add(meter)
    _commit_or_conflict(db, "Meter number already exists at this site or a referenced record is missing")
    db.refresh(meter)
    return meter

@router.get("/meters/by-qr/{token}", response_model=MeterScanOut, tags=["meters"])
def get_meter_by_qr(token: UUID, db: Db, _: CurrentUser) -> MeterScanOut:
    meter = db.scalar(
        select(Meter)
        .where(Meter.qr_token == token)
        .options(selectinload(Meter.site), selectinload(Meter.meter_type))
    )
    if meter is None:
        raise HTTPException(status_code=404, detail="No meter matches this QR code")
    last = db.scalar(
        select(MeterReading)
        .where(MeterReading.meter_id == meter.id)
        .order_by(MeterReading.reading_timestamp.desc())
        .limit(1)
    )
    return MeterScanOut(
        id=meter.id,
        qr_token=meter.qr_token,
        meter_number=meter.meter_number,
        site_id=meter.site_id,
        site_name=meter.site.name,
        site_code=meter.site.code,
        meter_type_id=meter.meter_type_id,
        meter_type_name=meter.meter_type.name,
        last_reading_value=last.reading_value if last else None,
        last_reading_unit=last.reading_unit if last else None,
        last_reading_timestamp=last.reading_timestamp if last else None,
    )


@router.get("/meters/{meter_id}/qr.png", tags=["meters"], response_class=Response)
def get_meter_qr_png(meter_id: int, db: Db, _: AdminUser) -> Response:
    meter = db.get(Meter, meter_id)
    if meter is None:
        raise HTTPException(status_code=404, detail="Meter not found")
    return Response(
        content=qr_png(scan_url(meter.qr_token)),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )

@router.get("/meters/{meter_id}", response_model=MeterOut, tags=["meters"])
def get_meter(meter_id: int, db: Db, _: CurrentUser) -> Meter:
    meter = db.get(Meter, meter_id)
    if meter is None:
        raise HTTPException(status_code=404, detail="Meter not found")
    return meter


@router.patch("/meters/{meter_id}", response_model=MeterOut, tags=["meters"])
def update_meter(meter_id: int, payload: MeterUpdate, db: Db, _: AdminUser) -> Meter:
    meter = db.get(Meter, meter_id)
    if meter is None:
        raise HTTPException(status_code=404, detail="Meter not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(meter, key, value)
    _commit_or_conflict(db, "Meter number already exists at this site or a referenced record is missing")
    db.refresh(meter)
    return meter


@router.delete("/meters/{meter_id}", status_code=204, tags=["meters"])
def delete_meter(meter_id: int, db: Db, _: AdminUser) -> Response:
    meter = db.get(Meter, meter_id)
    if meter is None:
        raise HTTPException(status_code=404, detail="Meter not found")
    db.delete(meter)
    _commit_or_conflict(db, "Meter has readings and cannot be deleted")
    return Response(status_code=204)


@router.get("/readings", response_model=list[ReadingOut], tags=["readings"])
def list_readings(
    db: Db,
    _: CurrentUser,
    meter_id: int | None = Query(default=None, gt=0),
    from_timestamp: datetime | None = None,
    to_timestamp: datetime | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[MeterReading]:
    query = select(MeterReading).order_by(MeterReading.reading_timestamp.desc())
    if meter_id is not None:
        query = query.where(MeterReading.meter_id == meter_id)
    if from_timestamp is not None:
        query = query.where(MeterReading.reading_timestamp >= from_timestamp)
    if to_timestamp is not None:
        query = query.where(MeterReading.reading_timestamp <= to_timestamp)
    return list(db.scalars(query.limit(limit).offset(offset)).all())


@router.post("/readings", response_model=ReadingOut, status_code=201, tags=["readings"])
def create_reading(payload: ReadingCreate, db: Db, user: OperatorUser) -> MeterReading:
    reading = MeterReading(**payload.model_dump(), captured_by=user.id)
    db.add(reading)
    _commit_or_conflict(db, "Meter does not exist or reading violates a database constraint")
    db.refresh(reading)
    return reading


@router.get("/readings/{reading_id}", response_model=ReadingOut, tags=["readings"])
def get_reading(reading_id: int, db: Db, _: CurrentUser) -> MeterReading:
    reading = db.get(MeterReading, reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail="Reading not found")
    return reading


@router.patch("/readings/{reading_id}", response_model=ReadingOut, tags=["readings"])
def update_reading(reading_id: int, payload: ReadingUpdate, db: Db, _: OperatorUser) -> MeterReading:
    reading = db.get(MeterReading, reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail="Reading not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(reading, key, value)
    _commit_or_conflict(db, "Meter does not exist or reading violates a database constraint")
    db.refresh(reading)
    return reading


@router.delete("/readings/{reading_id}", status_code=204, tags=["readings"])
def delete_reading(reading_id: int, db: Db, _: AdminUser) -> Response:
    reading = db.get(MeterReading, reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail="Reading not found")
    db.delete(reading)
    _commit_or_conflict(db, "Unable to delete reading")
    return Response(status_code=204)


MAX_CSV_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 10_000
CSV_REQUIRED_HEADERS = {"site_code", "meter_number", "reading_value", "reading_unit", "reading_timestamp"}
CSV_OPTIONAL_HEADERS = {"captured_by", "ocr_value", "ocr_confidence"}


def _parse_csv_timestamp(value: str, row_number: int) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"CSV row {row_number}: invalid ISO-8601 reading_timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise HTTPException(status_code=422, detail=f"CSV row {row_number}: reading_timestamp needs a timezone offset")
    return parsed


@router.post("/readings/import/csv", response_model=CSVImportResult, status_code=201, tags=["readings"])
async def import_readings_csv(
    db: Db,
    user: OperatorUser,
    file: UploadFile = File(...),
) -> CSVImportResult:
    data = await file.read(MAX_CSV_BYTES + 1)
    if len(data) > MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 10 MiB limit")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="CSV must be UTF-8 encoded") from exc
    reader = csv.DictReader(io.StringIO(content, newline=""))
    header_list = reader.fieldnames or []
    header_list = [header.strip() for header in header_list]
    reader.fieldnames = header_list
    if len(header_list) != len(set(header_list)):
        raise HTTPException(status_code=422, detail="CSV column names must be unique")
    headers = set(header_list)
    missing = CSV_REQUIRED_HEADERS - headers
    unknown = headers - CSV_REQUIRED_HEADERS - CSV_OPTIONAL_HEADERS
    if missing or unknown:
        raise HTTPException(
            status_code=422,
            detail={"missing_headers": sorted(missing), "unknown_headers": sorted(unknown)},
        )

    csv_rows = list(reader)
    if len(csv_rows) > MAX_CSV_ROWS:
        raise HTTPException(status_code=413, detail=f"CSV exceeds the {MAX_CSV_ROWS} row limit")
    if not csv_rows:
        raise HTTPException(status_code=422, detail="CSV contains no readings")
    for row_number, row in enumerate(csv_rows, start=2):
        if None in row:
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: too many values for the header")

    site_codes = {(row.get("site_code") or "").strip() for row in csv_rows}
    site_codes.discard("")
    sites = db.scalars(select(Site).where(Site.code.in_(site_codes))).all()
    sites_by_code = {site.code: site for site in sites}
    meter_pairs = {
        (sites_by_code[code].id, (row.get("meter_number") or "").strip())
        for row in csv_rows
        if (code := (row.get("site_code") or "").strip()) in sites_by_code
        and (row.get("meter_number") or "").strip()
    }
    meters = (
        db.scalars(
            select(Meter).where(tuple_(Meter.site_id, Meter.meter_number).in_(meter_pairs))
        ).all()
        if meter_pairs
        else []
    )
    meters_by_site_number = {(meter.site_id, meter.meter_number): meter for meter in meters}
    is_admin = "ADMIN" in {link.role.name for link in user.user_roles}
    captured_usernames = {
        (row.get("captured_by") or "").strip()
        for row in csv_rows
        if (row.get("captured_by") or "").strip()
    }
    users_by_name = {user.username: user}
    if is_admin and captured_usernames:
        captured_users = db.scalars(select(User).where(User.username.in_(captured_usernames))).all()
        users_by_name.update({captured_user.username: captured_user for captured_user in captured_users})

    pending: list[MeterReading] = []
    seen: set[tuple[int, datetime]] = set()
    for row_number, row in enumerate(csv_rows, start=2):
        site_code = (row.get("site_code") or "").strip()
        meter_number = (row.get("meter_number") or "").strip()
        unit = (row.get("reading_unit") or "").strip()
        if not site_code or not meter_number or not unit:
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: site_code, meter_number, and reading_unit are required")
        site = sites_by_code.get(site_code)
        if site is None:
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: unknown site_code")
        meter = meters_by_site_number.get((site.id, meter_number))
        if meter is None:
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: meter not found at site")
        timestamp = _parse_csv_timestamp(row.get("reading_timestamp") or "", row_number)
        duplicate_key = (meter.id, timestamp)
        if duplicate_key in seen:
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: duplicate meter/timestamp in file")
        seen.add(duplicate_key)
        try:
            value = Decimal((row.get("reading_value") or "").strip())
            ocr_value = Decimal(row["ocr_value"].strip()) if row.get("ocr_value", "").strip() else None
            ocr_confidence = Decimal(row["ocr_confidence"].strip()) if row.get("ocr_confidence", "").strip() else None
        except (InvalidOperation, AttributeError) as exc:
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: invalid decimal value") from exc
        if not value.is_finite() or value < 0 or value.as_tuple().exponent < -6 or value >= Decimal("1000000000000"):
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: reading_value is outside DECIMAL(18,6)")
        if ocr_value is not None and (not ocr_value.is_finite() or ocr_value < 0 or ocr_value.as_tuple().exponent < -6 or ocr_value >= Decimal("1000000000000")):
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: ocr_value is outside DECIMAL(18,6)")
        if ocr_confidence is not None and (not ocr_confidence.is_finite() or ocr_confidence < 0 or ocr_confidence > 1 or ocr_confidence.as_tuple().exponent < -4):
            raise HTTPException(status_code=422, detail=f"CSV row {row_number}: ocr_confidence must be from 0 to 1 with at most 4 decimal places")
        captured_by = user
        requested_username = (row.get("captured_by") or "").strip()
        if requested_username:
            if not is_admin and requested_username != user.username:
                raise HTTPException(status_code=403, detail=f"CSV row {row_number}: only admins may attribute readings to another user")
            captured_by = users_by_name.get(requested_username)
            if captured_by is None:
                raise HTTPException(status_code=422, detail=f"CSV row {row_number}: captured_by username not found")
        pending.append(
            MeterReading(
                meter_id=meter.id,
                captured_by=captured_by.id,
                reading_value=value,
                reading_unit=unit,
                reading_timestamp=timestamp,
                ocr_value=ocr_value,
                ocr_confidence=ocr_confidence,
            )
        )
    try:
        db.add_all(pending)
        db.flush()
        ids = [reading.id for reading in pending]
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="One or more readings violate a database constraint") from exc
    return CSVImportResult(imported=len(ids), reading_ids=ids)


@router.put("/readings/{reading_id}/ocr-response", response_model=CloudVisionResponseOut, tags=["readings"])
async def attach_cloud_vision_response(
    reading_id: int,
    request: Request,
    db: Db,
    _: OperatorUser,
) -> CloudVisionResponseOut:
    raw = await request.body()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Cloud Vision response exceeds the 5 MiB limit")
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=422, detail="Request body must be valid JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("responses"), list):
        raise HTTPException(status_code=422, detail="Expected a raw Cloud Vision API response object with a responses array")
    reading = db.get(MeterReading, reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail="Reading not found")
    reading.ocr_response = payload
    _commit_or_conflict(db, "Unable to save Cloud Vision response")
    return CloudVisionResponseOut(reading_id=reading.id, response=payload)


@router.get("/readings/{reading_id}/ocr-response", response_model=CloudVisionResponseOut, tags=["readings"])
def get_cloud_vision_response(reading_id: int, db: Db, _: OperatorUser) -> CloudVisionResponseOut:
    reading = db.get(MeterReading, reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail="Reading not found")
    if reading.ocr_response is None:
        raise HTTPException(status_code=404, detail="No Cloud Vision response is attached")
    return CloudVisionResponseOut(reading_id=reading.id, response=reading.ocr_response)
