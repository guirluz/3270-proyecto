import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from fastapi import FastAPI
from app.schemas import MapeoRequest, MapeoResponse
from mapeo_rr import ejecutar_mapeo

app = FastAPI(title="Mapeo RR API", version="1.0.0")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/mapeo", response_model=MapeoResponse)
def crear_mapeo(req: MapeoRequest):
    resultado = ejecutar_mapeo(req.usuario, req.password)

    if resultado["status"] == "ok" and resultado["resultado"] is True:
        estado = "Apto"
    else:
        estado = "No es Apto"

    return MapeoResponse(
        id=req.id,
        usuario=req.usuario,
        password=req.password,
        estado=estado,
        descripcion=resultado["mensaje"],
    )
