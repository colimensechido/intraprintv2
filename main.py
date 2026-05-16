from win32 import win32print
from zebra import Zebra
import json, eel, zpl, requests, psutil
import os, threading, sys, logging, socket
from typing import Optional
try:
    from cryptography.fernet import Fernet, InvalidToken
except Exception:
    Fernet = None  # cryptography not installed yet
    InvalidToken = Exception

zebra = Zebra()


# -----------------------------
# Logging setup
# -----------------------------
if getattr(sys, 'frozen', False):
    _proc_name = os.path.basename(getattr(sys, 'executable', 'python'))
else:
    _proc_name = os.path.basename(getattr(sys, 'argv', [''])[0]) or 'python'


def _mk_logger(base_dir: str):
    logger = logging.getLogger('IntraPrint')
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter('%(asctime)s %(levelname)s [%(processName)s/%(threadName)s] %(name)s: %(message)s')

    # Ensure logs directory exists
    logs_dir = os.path.join(base_dir, 'logs')
    try:
        os.makedirs(logs_dir, exist_ok=True)
    except Exception:
        # Fallback to base dir if cannot create logs dir
        logs_dir = base_dir

    log_path = os.path.join(logs_dir, 'app.log')
    try:
        fh = logging.FileHandler(log_path, encoding='utf-8')
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass

    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    logging.captureWarnings(True)
    return logger


def _resource_path(relative: str) -> str:
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, relative)
    return os.path.join(os.path.dirname(__file__), relative)


# Base dir for writable files (next to exe when frozen)
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(__file__)

# Initialize logger now that BASE_DIR is known
logger = _mk_logger(BASE_DIR)
logger.info('Proceso iniciado: %s', _proc_name)


VIEWS_DIR = _resource_path('views')
eel.init(VIEWS_DIR, allowed_extensions=['.js', '.html'])
logger.debug('Eel inicializado. VIEWS_DIR=%s', VIEWS_DIR)


# -----------------------------
# Config manager (JSON stored)
# -----------------------------
CONFIG_PATH = os.path.join(BASE_DIR, 'config.json')
SECRETS_DIR = os.path.join(BASE_DIR, 'secrets')
FERNET_KEY_PATH = os.path.join(SECRETS_DIR, 'fernet.key')
_config_lock = threading.Lock()


def _default_config():
    cfg = {
        "active": "",
        "profiles": {},
        "settings": {
            "printing": {
                "selected_printer": "",
                "label_template": ""
            }
        }
    }
    logger.debug('Generada configuración inicial vacía (sin perfiles)')
    return cfg


def _load_config():
    with _config_lock:
        try:
            if not os.path.exists(CONFIG_PATH):
                logger.warning('Config no existe, creando inicial vacía en %s', CONFIG_PATH)
                cfg = _default_config()
                with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
                    json.dump(cfg, f, ensure_ascii=False, indent=2)
                return cfg
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                cfg = json.load(f)
            # minimal validation
            if not isinstance(cfg, dict) or 'profiles' not in cfg or 'active' not in cfg:
                raise ValueError('Invalid config structure')
            # Ensure settings section exists for backward compatibility
            if 'settings' not in cfg:
                cfg['settings'] = _default_config()['settings']
                logger.debug('Se añadió sección settings por compatibilidad')
            # Sanitizar campos legacy si existen
            if isinstance(cfg.get('profiles'), dict):
                for _n, _p in cfg['profiles'].items():
                    if isinstance(_p, dict) and 'password' in _p and _p.get('password') is None:
                        _p['password'] = ''
            logger.debug('Config cargada. Activo=%s, Perfiles=%s', cfg.get('active'), list(cfg.get('profiles', {}).keys()))
            return cfg
        except Exception as e:
            # recreate a sane default if file is corrupted
            logger.exception('Error cargando config, recreando inicial vacía: %s', e)
            cfg = _default_config()
            with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            return cfg


def _save_config(cfg: dict):
    with _config_lock:
        logger.debug('Guardando config. Activo=%s', cfg.get('active'))
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)


# -----------------------------
# Secrets management (password encryption)
# -----------------------------
def _ensure_secrets_dir():
    try:
        os.makedirs(SECRETS_DIR, exist_ok=True)
    except Exception as e:
        logger.warning('No se pudo crear secrets dir: %s', e)


def _get_fernet() -> Optional[Fernet]:
    if Fernet is None:
        logger.warning('cryptography no instalado; no se puede cifrar contraseñas')
        return None
    _ensure_secrets_dir()
    try:
        if os.path.exists(FERNET_KEY_PATH):
            with open(FERNET_KEY_PATH, 'rb') as f:
                key = f.read()
        else:
            key = Fernet.generate_key()
            with open(FERNET_KEY_PATH, 'wb') as f:
                f.write(key)
        return Fernet(key)
    except Exception as e:
        logger.exception('Error obteniendo/generando clave Fernet: %s', e)
        return None


def _encrypt_pw(plain: str) -> str:
    if not plain:
        return ''
    f = _get_fernet()
    if not f:
        return ''
    try:
        token = f.encrypt(plain.encode('utf-8'))
        return token.decode('utf-8')
    except Exception as e:
        logger.exception('Error cifrando contraseña: %s', e)
        return ''


def _decrypt_pw(token: str) -> str:
    if not token:
        return ''
    f = _get_fernet()
    if not f:
        return ''
    try:
        txt = f.decrypt(token.encode('utf-8'))
        return txt.decode('utf-8')
    except InvalidToken:
        logger.warning('Token de contraseña inválido o clave cambiada')
        return ''
    except Exception as e:
        logger.exception('Error descifrando contraseña: %s', e)
        return ''


def _get_active_profile(cfg: dict = None):
    cfg = cfg or _load_config()
    active = cfg.get('active')
    profiles = cfg.get('profiles', {})
    logger.debug('Perfil activo solicitado: %s', active)
    return profiles.get(active)


def _get_active_endpoint() -> str:
    prof = _get_active_profile()
    if prof and prof.get('endpoint'):
        logger.debug('Endpoint activo obtenido desde perfil: %s', prof.get('endpoint'))
        return prof['endpoint']
    logger.warning('No hay perfil activo o endpoint configurado')
    return None


# -----------------------------
# Settings (printing) APIs
# -----------------------------
@eel.expose
def settings_get():
    logger.debug('API settings_get llamada')
    cfg = _load_config()
    return json.dumps(cfg.get('settings', {}))


@eel.expose
def settings_save(selected_printer: str = "", label_template: str = ""):
    logger.debug('API settings_save llamada: selected_printer=%s, label_template(len)=%s', selected_printer, len(label_template or ''))
    cfg = _load_config()
    settings = cfg.setdefault('settings', {}).setdefault('printing', {})
    settings['selected_printer'] = selected_printer or ''
    settings['label_template'] = label_template or ''
    _save_config(cfg)
    return json.dumps({"ok": True})


@eel.expose
def printers_list():
    logger.debug('API printers_list llamada: enumerando impresoras')
    impresoras = [printer[2] for printer in win32print.EnumPrinters(2)]
    try:
        default_printer = win32print.GetDefaultPrinter()
    except Exception as e:
        logger.exception('No se pudo obtener impresora predeterminada: %s', e)
        default_printer = None
    impresoras = [{'Id': i, 'Txt': impresoras[i]} for i in range(len(impresoras))]
    data = {'impresoras': impresoras, 'default_printer': default_printer}
    logger.debug('Impresoras encontradas: %d, default=%s', len(impresoras), default_printer)
    return json.dumps(data)


@eel.expose
def config_get():
    logger.debug('API config_get llamada')
    cfg = _load_config()
    # No exponer contraseñas (ni cifradas)
    scrub = dict(cfg)
    if isinstance(scrub.get('profiles'), dict):
        cleaned = {}
        for name, p in scrub['profiles'].items():
            d = dict(p)
            d.pop('password', None)
            d.pop('password_enc', None)
            cleaned[name] = d
        scrub['profiles'] = cleaned
    return json.dumps(scrub)


@eel.expose
def config_save_profile(name: str, endpoint: str, username: str = "", password: str = "", make_active: bool = False, remember: bool = False):
    logger.debug('API config_save_profile llamada: name=%s, endpoint=%s, make_active=%s, remember=%s', name, endpoint, make_active, remember)
    cfg = _load_config()
    if 'profiles' not in cfg:
        cfg['profiles'] = {}
    if not name or not str(name).strip():
        return json.dumps({"status": "error", "message": "Nombre de perfil requerido"})
    # Mantener contraseña cifrada si remember=True; si no, vaciar
    enc_pw = ''
    if bool(remember):
        if password:
            enc_pw = _encrypt_pw(password)
        else:
            # Si no se proporcionó password pero ya existía una guardada, conservarla
            prev = cfg['profiles'].get(name, {}).get('password_enc', '')
            enc_pw = prev

    cfg['profiles'][name] = {
        'name': name,
        'endpoint': endpoint or "",
        'username': username or "",
        'password': "",  # nunca guardar en claro
        'password_enc': enc_pw,
        'remember': bool(remember),
    }
    if make_active:
        cfg['active'] = name
    _save_config(cfg)
    return json.dumps(cfg)


@eel.expose
def config_set_active(name: str):
    logger.debug('API config_set_active llamada: name=%s', name)
    cfg = _load_config()
    if name in cfg.get('profiles', {}):
        cfg['active'] = name
        _save_config(cfg)
    return json.dumps(cfg)


@eel.expose
def config_list_profiles():
    logger.debug('API config_list_profiles llamada')
    cfg = _load_config()
    # No exponer contraseñas (ni cifradas)
    profiles_out = []
    for p in cfg.get('profiles', {}).values():
        d = dict(p)
        d.pop('password', None)
        d.pop('password_enc', None)
        profiles_out.append(d)
    return json.dumps({
        'active': cfg.get('active'),
        'profiles': profiles_out
    })


@eel.expose
def config_delete_profile(name: str):
    logger.debug('API config_delete_profile llamada: name=%s', name)
    cfg = _load_config()
    profiles = cfg.get('profiles', {})
    if name in profiles:
        del profiles[name]
        if cfg.get('active') == name:
            # Elegir otro perfil si existe; si no, dejar vacío
            if profiles:
                cfg['active'] = next(iter(profiles.keys()))
            else:
                cfg['active'] = ""
        _save_config(cfg)
    return json.dumps(cfg)


@eel.expose
def config_test_endpoint(url: str):
    logger.debug('API config_test_endpoint llamada: url=%s', url)
    if not url:
        return json.dumps({'ok': False, 'status': None, 'message': 'URL vacía'})
    try:
        r = requests.request('HEAD', url, timeout=5)
        return json.dumps({'ok': True, 'status': r.status_code})
    except Exception as e1:
        try:
            r = requests.get(url, timeout=5)
            return json.dumps({'ok': True, 'status': r.status_code})
        except Exception as e2:
            logger.warning('Fallo test endpoint: %s | %s', e1, e2)
            return json.dumps({'ok': False, 'status': None, 'message': str(e2)})


@eel.expose
def get_saved_credentials():
    logger.debug('API get_saved_credentials llamada')
    prof = _get_active_profile()
    if not prof:
        return json.dumps({"username": "", "password": ""})
    if prof.get('remember'):
        pw = prof.get('password', '')
        if not pw:
            pw = _decrypt_pw(prof.get('password_enc', ''))
        return json.dumps({"username": prof.get('username', ''), "password": pw})
    return json.dumps({"username": "", "password": ""})


@eel.expose
def obtener_data():
    # Obtener impresoras
    logger.debug('API obtener_data llamada: enumerando impresoras')
    impresoras = [printer[2] for printer in win32print.EnumPrinters(2)]

    #Obtener impresora default
    try:
        default_printer = win32print.GetDefaultPrinter()
    except Exception as e:
        logger.exception('No se pudo obtener impresora predeterminada: %s', e)
        default_printer = None


    impresoras = [{'Id': i, 'Txt': impresoras[i]} for i in range(len(impresoras))]
    data = {
        'impresoras': impresoras,
        'default_printer': default_printer
    }

    logger.debug('Impresoras encontradas: %d, default=%s', len(impresoras), default_printer)
    data = json.dumps(data)
    return data


@eel.expose
def imprimir(impresora,qr, titulo,subtitulo,texto,cantidad,codigo):
    try:
        logger.debug('API imprimir llamada: impresora=%s, qr(len)=%s, titulo=%s, subtitulo=%s, texto(len)=%s, cantidad=%s',
                     impresora, len(str(qr)) if qr is not None else 0, titulo, subtitulo, len(str(texto)) if texto is not None else 0, cantidad)
        zebra.setqueue(impresora)
        zebra.setup()
        #convert cantidad to int
        cantidad = int(cantidad)
        total = 0

        codigo = codigo.replace('@QR', qr)
        codigo = codigo.replace('@TITULO', titulo)
        codigo = codigo.replace('@SUBTITULO', subtitulo)
        codigo = codigo.replace('@TEXTO', texto)
        

        logger.debug('Plantilla ZPL aplicada. Longitud codigo=%s', len(codigo))
        for i in range(cantidad):
            zebra.output(codigo)
            total += 1
        logger.info('Impresión completada: total=%s en impresora=%s', total, impresora)
        return '{"status": "success", "message": "Impresion exitosa", "total": "%s"}' % total
    except Exception as e:
        logger.exception('Error en imprimir: %s', e)
        return '{"status": "error", "message": "%s"}' % e

@eel.expose
def get_intra(idpantalla, op, accion, idjson, datjson, id_user):
    logger.debug('API get_intra llamada: idpantalla=%s, op=%s, accion=%s, idjson=%s, datjson(len)=%s, id_user=%s',
                 idpantalla, op, accion, idjson, len(str(datjson)) if datjson is not None else 0, id_user)
    response = request_intra(idpantalla, op, accion, idjson, datjson, id_user)
    return json.dumps(response)


# Kept for fallback/reference; active URL comes from config
INTRA_URL = 'https://intra.mascelular.com.mx/ApiIntraDev/api/principal/Funcion'
def request_intra(idpantalla, op, accion, idjson, datjson, id_user):
    ip_local, mac_address = obtener_info_red_windows()
    headers = {'Content-Type': 'application/json'}
    data = {
        "Id": id_user,
        "TokenUsr": f"",
        "IDApp":"PRINT-DEV",
        "DatEquipo": f"{ip_local}|{mac_address}",
        "IdPantalla": int(idpantalla),
        "Op": int(op),
        "IdAccion": int(accion),
        "IdJson": int(idjson),
        "DatJson": datjson
    }
    url = _get_active_endpoint()
    if not url:
        logger.error('Intento de llamar a Intra sin endpoint configurado')
        return {"status": "error", "message": "No hay perfil activo o endpoint configurado"}
    logger.debug('POST Intra: url=%s payload.keys=%s', url, list(data.keys()))
    try:
        response = requests.post(url, headers=headers, json=data, timeout=30)
        logger.info('Respuesta Intra: status=%s', response.status_code)
        try:
            return response.json()
        except ValueError:
            logger.warning('Respuesta Intra no es JSON. Texto=%s', response.text[:500])
            return {"status": "error", "message": "Respuesta no JSON", "raw": response.text[:1000]}
    except requests.RequestException as e:
        logger.exception('Error de red al llamar a Intra: %s', e)
        return {"status": "error", "message": str(e)}

def generate_eel(type, data):
    #clean the label
    l = zpl.Label(25, 25)
    if type == "barcode":
        logger.debug('Generando ZPL barcode para datos(len)=%s', len(str(data)) if data is not None else 0)
        l.barcode('U',data, height=70, check_digit=True)
        l.endorigin()
        return l.dumpZPL()
    elif type == "qr":
        logger.debug('Generando ZPL QR estatico de prueba')
        l.barcode('Q','HOLA MUNDO', magnification=5)
        l.endorigin()
        return l.dumpZPL()
    

def obtener_info_red_windows():
    try:
        # Obtener información de red
        interfaces = psutil.net_if_addrs()

        # Buscar la interfaz activa
        for nombre, info in interfaces.items():
            for addr in info:
                if '127.0.0.1' not in addr.address and addr.family == socket.AF_INET:
                    ip_local = addr.address
                    mac_address = info[0].address if info[0].address else "No disponible"
                    logger.debug('Red detectada: interfaz=%s ip=%s mac=%s', nombre, ip_local, mac_address)
                    return ip_local, mac_address

        return None, None
    except Exception as e:
        logger.exception("No se pudo obtener la información de red en Windows: %s", e)
        return None, None


def _excepthook(exc_type, exc_value, exc_traceback):
    if issubclass(exc_type, KeyboardInterrupt):
        return
    logger.exception('Excepción no manejada', exc_info=(exc_type, exc_value, exc_traceback))


sys.excepthook = _excepthook


try:
    logger.info('Iniciando UI Eel: index.html tamaño=(600, 400)')
    eel.start('index.html', size=(600, 400))
except Exception as e:
    logger.exception('Error iniciando Eel: %s', e)
    raise
