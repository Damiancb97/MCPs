"""Consulta por SSH. Solo admite un ID y un cambio opcional por la entrada estándar."""

import json
import sys

from pydantic import BaseModel, ConfigDict, Field

from .server import preparar_publicacion


class Consulta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    borrador_id: int = Field(gt=0)
    tipo_cambio_usd_eur: float | None = Field(default=None, gt=0)


def main() -> None:
    try:
        peticion = Consulta.model_validate_json(sys.stdin.buffer.read(512))
        resultado = preparar_publicacion(**peticion.model_dump())
    except Exception:
        sys.exit("No se pudo preparar el borrador. Revisa el ID, el estado y la moneda.")
    print(json.dumps(resultado, ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    main()
