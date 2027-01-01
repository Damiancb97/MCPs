"""Estadísticas verificadas de LoL. Nunca acepta identificadores ni texto de la sesión."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .precios import ColaLoL, Moneda, normalizar_cola, normalizar_rango


class InventarioLoL(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True, allow_inf_nan=False)

    servidor: str = Field(pattern=r"^[A-Z0-9]{2,6}$")
    nivel: int | None = Field(None, ge=1)
    cola: ColaLoL | None = None
    rango: str = Field(
        pattern=r"^((Iron|Bronze|Silver|Gold|Platinum|Emerald|Diamond) (I|II|III|IV)|Master|Grandmaster|Challenger|Unranked)$"
    )
    lp: int | None = Field(None, ge=0)
    winrate_pct: float | None = Field(None, ge=0, le=100)
    campeones: int | None = Field(None, ge=0)
    skins: int | None = Field(None, ge=0)
    esencia_azul: int | None = Field(None, ge=0)
    rp: int | None = Field(None, ge=0)

    @field_validator("servidor", mode="before")
    @classmethod
    def _servidor(cls, valor):
        return valor.strip().upper() if isinstance(valor, str) else valor

    @field_validator("cola", mode="before")
    @classmethod
    def _cola(cls, valor):
        return normalizar_cola(valor) if isinstance(valor, str) else valor

    @field_validator("rango", mode="before")
    @classmethod
    def _rango(cls, valor):
        return normalizar_rango(valor) if isinstance(valor, str) else valor


Plazo = Literal["Instant", "20 min", "1 hour", "2 hours", "6 hours", "12 hours", "24 hours"]


def textos(cuenta: InventarioLoL) -> tuple[str, str]:
    rango = cuenta.rango + (f" {cuenta.cola}" if cuenta.cola else "")
    if cuenta.lp is not None and cuenta.rango != "Unranked":
        rango += f" ({cuenta.lp} LP)"
    partes = [cuenta.servidor, rango]
    if cuenta.nivel is not None:
        partes.append(f"Level {cuenta.nivel}")
    for cantidad, nombre in (
        (cuenta.skins, "skins"), (cuenta.campeones, "champions"),
        (cuenta.esencia_azul, "Blue Essence"), (cuenta.rp, "RP"),
    ):
        if cantidad is not None:
            partes.append(f"{cantidad:,} {nombre}")
    descripcion = "League of Legends account\n" + "\n".join(partes)
    if cuenta.winrate_pct is not None and cuenta.rango != "Unranked":
        etiqueta = f"{cuenta.cola} win rate" if cuenta.cola else "Win rate"
        descripcion += f"\n{etiqueta}: {cuenta.winrate_pct:g}%"
    while len(" | ".join(partes)) > 160:
        partes.pop()
    return " | ".join(partes), descripcion


MAX_PRECIO_USD = 20000


def a_usd(
    precio: float,
    moneda: Moneda,
    tipo_cambio_usd_eur: float | None,
    max_usd: float | None = MAX_PRECIO_USD,
) -> str:
    valor = Decimal(str(precio))
    if not valor.is_finite() or valor <= 0:
        raise ValueError("El precio debe ser positivo y finito.")
    if moneda == "EUR":
        if tipo_cambio_usd_eur is None:
            raise ValueError("Para EUR indica cuántos euros equivale 1 USD (tipo_cambio_usd_eur).")
        tasa = Decimal(str(tipo_cambio_usd_eur))
        if not tasa.is_finite() or tasa <= 0:
            raise ValueError("El tipo de cambio debe ser positivo y finito.")
        valor /= tasa
    valor = valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if not valor.is_finite() or valor <= 0:
        raise ValueError("El precio debe ser de al menos un céntimo de USD.")
    if max_usd is not None and valor > Decimal(str(max_usd)):
        raise ValueError(
            f"El precio convertido ({valor} USD) supera el máximo permitido de {max_usd:g} USD."
        )
    return str(valor)
