import sys
import os

# Agregar scripts/ al path para importar mapeo_rr
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from app.celery_app import celery
from mapeo_rr import ejecutar_mapeo


@celery.task(bind=True, name="mapeo_rr.ejecutar")
def tarea_mapeo(self, usuario, password, id):
    """
    Tarea Celery que ejecuta el mapeo RR.
    """
    self.update_state(state="STARTED", meta={"mensaje": "Conectando al mainframe..."})

    resultado = ejecutar_mapeo(usuario, password)

    # Datos de entrada
    resultado["id"] = id
    resultado["usuario"] = usuario
    resultado["password"] = password

    # Veredicto y descripcion
    if resultado["status"] == "ok" and resultado["resultado"] is True:
        resultado["estado"] = "Apto"
        resultado["descripcion"] = resultado["mensaje"]
    else:
        resultado["estado"] = "No es Apto"
        resultado["descripcion"] = resultado["mensaje"]

    return resultado
