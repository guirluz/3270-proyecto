from pydantic import BaseModel
from typing import Optional


class MapeoRequest(BaseModel):
    id: str
    usuario: str
    password: str


class MapeoResponse(BaseModel):
    id: str
    usuario: str
    password: str
    estado: str
    descripcion: str
