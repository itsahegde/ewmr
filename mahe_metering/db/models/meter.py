import uuid

from datetime import datetime
from sqlalchemy import BigInteger, DateTime, ForeignKey, String, UniqueConstraint, func, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from mahe_metering.db.base import Base

class Meter(Base):
    __tablename__ = "meters"
    __table_args__ = (UniqueConstraint("site_id", "meter_number", name="uq_meters_site_meter_number"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    site_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False, index=True)
    meter_type_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("meter_types.id", ondelete="RESTRICT"), nullable=False, index=True)
    meter_number: Mapped[str] = mapped_column(String(100), nullable=False)
    qr_token: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, unique=True, server_default=text("gen_random_uuid()"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    site: Mapped["Site"] = relationship(back_populates="meters")
    meter_type: Mapped["MeterType"] = relationship(back_populates="meters")
    readings: Mapped[list["MeterReading"]] = relationship(back_populates="meter")
