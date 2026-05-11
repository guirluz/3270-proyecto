import subprocess
import time
import os
import sys
import traceback
from datetime import datetime
import re

# Configuramos salida UTF-8
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# ========================================
# CONFIGURACIÓN - ADAPTADO PARA s3270 (Linux/Docker)
# ========================================
S3270_EXE = "s3270"
HOST = "192.168.5.25"
PUERTO = 992
TELEFONO = "3016650947"

LOG_DIR = "/app/logs"
MAX_LOG_FILES = 100
os.makedirs(LOG_DIR, exist_ok=True)


def depurar_logs():
    """Mantiene solo los ultimos MAX_LOG_FILES archivos en LOG_DIR, elimina los mas antiguos."""
    try:
        archivos = [
            os.path.join(LOG_DIR, f)
            for f in os.listdir(LOG_DIR)
            if os.path.isfile(os.path.join(LOG_DIR, f))
        ]
        if len(archivos) <= MAX_LOG_FILES:
            return
        archivos.sort(key=os.path.getmtime)
        eliminar = archivos[:len(archivos) - MAX_LOG_FILES]
        for f in eliminar:
            os.remove(f)
    except Exception:
        pass

# CONFIGURACION DE TIEMPOS
TIMEOUT_COMANDO = 5
TIMEOUT_PANTALLA = 8
MAX_REINTENTOS_DESBLOQUEO = 3
DURACION_MONITOREO_ERRORES = 2
INTERVALO_LECTURA_L24 = 0.15

# Errores tecnicos a ignorar (no son errores de pantalla RR)
ERRORES_IGNORAR = [
    "Ascii():", "Invalid argument", "ok", "error", "data:",
    "copyright", "Copyright", "U F U", "L F U", "connected"
]


def es_error_real(texto):
    """Verifica si es un error real del sistema RR"""
    if not texto or len(texto) < 4:
        return False
    if "COPYRIGHT" in texto.upper():
        return False
    if texto.startswith("F") and "=" in texto:
        return False
    for ignorar in ERRORES_IGNORAR:
        if ignorar.lower() in texto.lower():
            return False
    return True


def hex_to_text(hex_line):
    hex_bytes = re.findall(r'\b[0-9a-fA-F]{2}\b', hex_line)
    text = ""
    for byte in hex_bytes:
        try:
            char_code = int(byte, 16)
            if char_code == 0x40: text += " "
            elif 0x81 <= char_code <= 0x89: text += chr(char_code - 0x81 + ord('a'))
            elif 0x91 <= char_code <= 0x99: text += chr(char_code - 0x91 + ord('j'))
            elif 0xA2 <= char_code <= 0xA9: text += chr(char_code - 0xA2 + ord('s'))
            elif 0xC1 <= char_code <= 0xC9: text += chr(char_code - 0xC1 + ord('A'))
            elif 0xD1 <= char_code <= 0xD9: text += chr(char_code - 0xD1 + ord('J'))
            elif 0xE2 <= char_code <= 0xE9: text += chr(char_code - 0xE2 + ord('S'))
            elif 0xF0 <= char_code <= 0xF9: text += chr(char_code - 0xF0 + ord('0'))
            else:
                special = {0x4B: '.', 0x60: '-', 0x61: '/', 0x7C: '@', 0x5C: '*', 0x7B: '#'}
                text += special.get(char_code, '?')
        except: text += '?'
    return text


class S3270:
    def __init__(self):
        self.process = None
        self.log_file = None
        self.errores_capturados = []
        self.ultima_pantalla = None
        self.pantalla_actual = "DESCONOCIDA"
        self.contador_capturas = 0

    def log(self, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        print(line)
        if self.log_file:
            with open(self.log_file, 'a', encoding='utf-8') as f:
                f.write(line + '\n')

    def iniciar(self):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_file = os.path.join(LOG_DIR, f"mapeo_{ts}.log")

        self.log("=" * 70)
        self.log("MAPEO RR (s3270 - Linux/Docker)")
        self.log("=" * 70)

        try:
            self.process = subprocess.Popen(
                [S3270_EXE, "-noverifycert"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            time.sleep(0.5)

            self.log(f"Conectando a {HOST}:{PUERTO}...")
            resp = self.cmd(f"Connect(L:{HOST}:{PUERTO})")

            if "error" in resp.lower():
                self.log(f"Error de conexion: {resp}")
                return False

            time.sleep(2)
            self.log("Conectado")
            self.pantalla_actual = "LOGIN"
            self.log_pantalla("CONEXION")
            return True
        except Exception as e:
            self.log(f"Error de conexion: {e}")
            return False

    def cmd(self, comando, timeout=TIMEOUT_COMANDO):
        try:
            self.process.stdin.write(f"{comando}\n".encode())
            self.process.stdin.flush()

            resp_lines = []
            inicio = time.time()

            while True:
                if time.time() - inicio > timeout:
                    self.log(f"Timeout en comando: {comando}")
                    return "error: timeout"

                line = self.process.stdout.readline().decode('utf-8', errors='ignore')
                if not line:
                    break

                resp_lines.append(line)

                stripped = line.strip()
                if stripped == "ok" or stripped.startswith("error"):
                    break

            return ''.join(resp_lines)
        except Exception as e:
            self.log(f"Error en comando '{comando}': {e}")
            return f"error: {e}"

    def esperar_teclado_listo(self, max_intentos=MAX_REINTENTOS_DESBLOQUEO):
        for intento in range(1, max_intentos + 1):
            try:
                resp = self.cmd("Wait(10, InputField)", timeout=15)
                if "ok" in resp:
                    return True
                self.log(f"  Teclado no listo, Reset (intento {intento}/{max_intentos})")
                self.cmd("Reset()", timeout=5)
                time.sleep(1)
            except Exception as e:
                self.log(f"  Error en intento {intento}: {e}")
                time.sleep(1)

        self.log("  No se pudo desbloquear teclado")
        return False

    def esta_en_pantalla_login(self):
        try:
            p = self.pantalla()
            if p:
                return "Usuario . . . ." in p or "Contrasea" in p
            return False
        except:
            return False

    def limpiar_pantalla_login(self):
        try:
            self.log("  PF(3) para limpiar login")
            self.esperar_teclado_listo()
            self.cmd("PF(3)", timeout=5)
            time.sleep(1)
            self.log("  Login limpiado")
            return True
        except Exception as e:
            self.log(f"  Error limpiando login: {e}")
            return False

    def pantalla(self):
        try:
            resp = self.cmd("Ascii()", timeout=10)
            if "data:" in resp and "error" not in resp.lower():
                lineas = []
                for linea in resp.split('\n'):
                    if linea.strip().startswith("data:"):
                        dato = linea.replace("data:", "", 1).strip()
                        lineas.append(dato)
                pantalla_actual = '\n'.join(lineas) if lineas else None
                self.ultima_pantalla = pantalla_actual
                return pantalla_actual
        except Exception as e:
            self.log(f"Error Ascii(): {e}")
        return None

    def log_pantalla(self, etiqueta=""):
        """Imprime el contenido de la pantalla actual en el log"""
        p = self.pantalla()
        if p:
            self.log(f"  --- PANTALLA [{etiqueta or self.pantalla_actual}] ---")
            for i, linea in enumerate(p.split('\n'), 1):
                self.log(f"  {i:2}| {linea}")
            self.log(f"  --- FIN PANTALLA ---")
        else:
            self.log(f"  --- No se pudo leer pantalla [{etiqueta or self.pantalla_actual}] ---")

    def guardar_captura_pantalla(self, contexto, motivo="ERROR"):
        try:
            self.contador_capturas += 1
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")

            nombre_archivo = f"captura_{motivo}_{contexto}_{ts}_{self.contador_capturas}.txt"
            ruta_archivo = os.path.join(LOG_DIR, nombre_archivo)

            pantalla = self.pantalla()
            if pantalla:
                with open(ruta_archivo, 'w', encoding='utf-8') as f:
                    f.write("=" * 70 + "\n")
                    f.write(f"CAPTURA DE PANTALLA - {motivo}\n")
                    f.write(f"Contexto: {contexto}\n")
                    f.write(f"Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                    f.write("=" * 70 + "\n\n")
                    f.write(pantalla)
                    f.write("\n\n" + "=" * 70 + "\n")

                self.log(f"  Captura guardada: {nombre_archivo}")
                return ruta_archivo
            else:
                self.log(f"  No se pudo capturar pantalla para guardar")
                return None
        except Exception as e:
            self.log(f"  Error guardando captura: {e}")
            return None

    def verificar_cambio_pantalla(self, pantalla_anterior, timeout=TIMEOUT_PANTALLA):
        inicio = time.time()

        while time.time() - inicio < timeout:
            pantalla_actual = self.pantalla()

            if pantalla_actual and pantalla_actual != pantalla_anterior:
                self.log("  Pantalla cambio")
                return True

            time.sleep(0.5)

        self.log("  Pantalla no cambio (posible congelamiento)")
        return False

    def monitorear_errores_rapidos(self, contexto, duracion=DURACION_MONITOREO_ERRORES, intervalo=INTERVALO_LECTURA_L24):
        errores_vistos = set()
        errores_lista = []
        inicio = time.time()

        self.log(f"  Monitoreando errores en L24 durante {duracion}s...")

        while time.time() - inicio < duracion:
            try:
                p = self.pantalla()
                if p:
                    lineas = p.split('\n')
                    if len(lineas) >= 24:
                        error = lineas[23].strip()

                        if es_error_real(error) and error not in errores_vistos:

                            ts_ms = datetime.now().strftime("%H:%M:%S.%f")[:-3]

                            error_info = {
                                'timestamp': ts_ms,
                                'contexto': contexto,
                                'mensaje': error
                            }
                            self.errores_capturados.append(error_info)
                            errores_vistos.add(error)
                            errores_lista.append(error)

                            self.log(f"  ERROR [{ts_ms}] {error}")

                            self.guardar_captura_pantalla(contexto, motivo=f"ERROR_{len(errores_lista)}")

                time.sleep(intervalo)

            except Exception as e:
                self.log(f"  Error monitoreando L24: {e}")
                break

        if errores_lista:
            self.log(f"  Total errores capturados: {len(errores_lista)}")
        else:
            self.log(f"  No se detectaron errores")

        return errores_lista

    def ejecutar_accion(self, comando, descripcion, espera_cambio=True, duracion_monitor=3):
        """Ejecuta accion con monitoreo de errores y manejo de PF(3) en LOGIN"""
        self.log(f"-> {descripcion}")

        if not self.esperar_teclado_listo():
            return {"exito": False, "error": "No se pudo desbloquear", "errores_capturados": []}

        pantalla_antes = self.pantalla()

        resp = self.cmd(comando)
        if "timeout" in resp.lower():
            self.guardar_captura_pantalla(descripcion, motivo="TIMEOUT")
            return {"exito": False, "error": "Timeout", "errores_capturados": []}

        # Monitorear errores
        time.sleep(0.5)
        errores = self.monitorear_errores_rapidos(descripcion, duracion=duracion_monitor)

        # Si hay errores en LOGIN -> PF(3) para limpiar
        if errores and self.pantalla_actual == "LOGIN":
            if self.esta_en_pantalla_login():
                self.log("  Error en LOGIN - PF(3)")
                self.limpiar_pantalla_login()
                return {"exito": False, "error": errores[0], "errores_capturados": errores, "fase": "LOGIN"}

        # Verificar cambio de pantalla
        if espera_cambio:
            if not self.verificar_cambio_pantalla(pantalla_antes, TIMEOUT_PANTALLA):
                if self.pantalla_actual == "LOGIN":
                    self.limpiar_pantalla_login()
                self.guardar_captura_pantalla(descripcion, motivo="NO_CAMBIO")
                return {"exito": False, "error": "Pantalla no cambio", "errores_capturados": errores}

        if errores:
            return {"exito": False, "error": errores[0], "errores_capturados": errores}

        self.log(f"  {descripcion} - OK")
        self.log_pantalla(descripcion)
        return {"exito": True, "errores_capturados": []}

    def logout_seguro(self):
        try:
            self.log("\n=== LOGOUT ===")

            if self.pantalla_actual == "LOGIN" or self.esta_en_pantalla_login():
                self.log("  -> PF(3) para salir de login")
                self.limpiar_pantalla_login()
                return

            for intento in range(3):
                try:
                    self.esperar_teclado_listo()
                    self.cmd("PF(11)", timeout=5)
                    time.sleep(0.5)

                    self.esperar_teclado_listo()
                    self.cmd("MoveCursor(24,2)", timeout=5)
                    time.sleep(0.2)
                    self.cmd("String(90)", timeout=5)
                    time.sleep(0.2)
                    self.cmd("Enter()", timeout=5)
                    time.sleep(1)

                    self.log("Logout completado")
                    return
                except Exception as e:
                    self.log(f"Intento {intento+1} de logout fallo: {e}")
                    time.sleep(1)

            self.log("Logout no pudo completarse")
        except Exception as e:
            self.log(f"Error critico en logout: {e}")

    def guardar_resumen_errores(self):
        if self.errores_capturados:
            self.log("\n" + "=" * 70)
            self.log(f"RESUMEN DE ERRORES ({len(self.errores_capturados)} errores)")
            self.log("=" * 70)
            for i, err in enumerate(self.errores_capturados, 1):
                self.log(f"{i}. [{err['timestamp']}] {err['contexto']}: {err['mensaje']}")
            self.log("=" * 70)

    def cerrar(self):
        try:
            if self.process:
                self.cmd("Quit()", timeout=3)
                self.process.wait(timeout=5)
        except:
            pass
        try:
            if self.process:
                self.process.kill()
        except:
            pass


def ejecutar_mapeo(usuario, password):
    """
    Ejecuta el mapeo RR completo y retorna un dict con el resultado.
    """
    depurar_logs()
    emu = S3270()

    try:
        if not emu.iniciar():
            return {
                "status": "error",
                "resultado": None,
                "mensaje": "No se pudo conectar al mainframe",
                "log_file": emu.log_file
            }

        # LOGIN
        emu.log("\n=== LOGIN ===")
        emu.pantalla_actual = "LOGIN"
        emu.esperar_teclado_listo()
        emu.cmd("Home()")
        time.sleep(0.2)
        emu.cmd(f"String({usuario})")
        time.sleep(0.2)
        emu.cmd("Tab()")
        time.sleep(0.2)
        emu.cmd(f"String({password})")
        time.sleep(0.2)

        res = emu.ejecutar_accion("Enter()", "Enter Login", espera_cambio=True, duracion_monitor=3)
        if not res["exito"]:
            return {
                "status": "error",
                "resultado": None,
                "mensaje": res["error"],
                "log_file": emu.log_file
            }

        # INFO
        emu.log("\n=== INFO ===")
        emu.pantalla_actual = "INFO"
        res = emu.ejecutar_accion("Enter()", "Enter Info", espera_cambio=True, duracion_monitor=3)
        if not res["exito"]:
            return {
                "status": "error",
                "resultado": None,
                "mensaje": res["error"],
                "log_file": emu.log_file
            }

        # MENU
        emu.log("\n=== MENU ===")
        emu.pantalla_actual = "MENU"
        emu.esperar_teclado_listo()
        emu.cmd("Home()")
        time.sleep(0.2)
        emu.cmd("String(1)")
        time.sleep(0.2)
        res = emu.ejecutar_accion("Enter()", "Enter Menu", espera_cambio=True, duracion_monitor=2)
        if not res["exito"]:
            return {
                "status": "error",
                "resultado": None,
                "mensaje": res["error"],
                "log_file": emu.log_file
            }

        # BUSQUEDA
        emu.log("\n=== BUSQUEDA ===")
        emu.pantalla_actual = "BUSQUEDA"
        emu.esperar_teclado_listo()

        # Navegar al campo Telefono: Home + 17 Tabs
        emu.cmd("Home()")
        time.sleep(0.1)
        for i in range(17):
            emu.cmd("Tab()")
            time.sleep(0.05)
        time.sleep(0.2)
        emu.cmd(f'String("{TELEFONO}")')
        time.sleep(0.3)
        emu.log_pantalla("BUSQUEDA_CON_TELEFONO")
        res = emu.ejecutar_accion("PF(14)", "PF14 Busqueda", espera_cambio=True, duracion_monitor=2)
        if not res["exito"]:
            return {
                "status": "error",
                "resultado": None,
                "mensaje": res["error"],
                "log_file": emu.log_file
            }

        # CONSULTA
        emu.log("\n=== CONSULTA ===")
        emu.pantalla_actual = "CONSULTA"
        res = emu.ejecutar_accion("PF(19)", "PF19 Consulta", espera_cambio=True, duracion_monitor=2)
        if not res["exito"]:
            return {
                "status": "error",
                "resultado": False,
                "mensaje": res["error"],
                "log_file": emu.log_file
            }

        # VERIFICACION (la pantalla ya se imprimio en PF19 Consulta)
        emu.log("\n=== VERIFICACION ===")
        emu.pantalla_actual = "VERIFICACION"
        time.sleep(1)
        p = emu.pantalla()
        if p:
            lineas = p.split('\n')
            if len(lineas) >= 8:
                linea_permisos = lineas[7].strip()
                emu.log(f"Linea 008: {linea_permisos[:70]}")

                if linea_permisos and len(linea_permisos) > 10:
                    emu.log("\nCON PERMISOS")
                    return {
                        "status": "ok",
                        "resultado": True,
                        "mensaje": "CON PERMISOS",
                        "log_file": emu.log_file
                    }

        return {
            "status": "ok",
            "resultado": True,
            "mensaje": "CON PERMISOS (paso PF19)",
            "log_file": emu.log_file
        }

    except Exception as e:
        emu.log(f"\nERROR CRITICO: {e}")
        emu.guardar_captura_pantalla("EXCEPTION", motivo="CRITICAL_ERROR")
        emu.log(traceback.format_exc())
        return {
            "status": "error",
            "resultado": None,
            "mensaje": str(e),
            "log_file": emu.log_file
        }

    finally:
        emu.logout_seguro()
        emu.guardar_resumen_errores()
        emu.log(f"\nLOG: {emu.log_file}")
        time.sleep(0.5)
        emu.cerrar()


# Permite seguir ejecutando el script directamente para pruebas
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Mapeo RR - s3270")
    parser.add_argument("--usuario")
    parser.add_argument("--password")
    parser.add_argument("--id")
    args = parser.parse_args()

    print("=" * 80)
    r = ejecutar_mapeo(args.usuario, args.password, args.id)
    print("=" * 80)
    print(f"Resultado: {r}")
    print("=" * 80)
