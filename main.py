from win32 import win32print
from zebra import Zebra
import json, eel, zpl, requests, psutil

zebra = Zebra()


eel.init('views', allowed_extensions=['.js', '.html'])


@eel.expose
def obtener_data():
    # Obtener impresoras
    impresoras = [printer[2] for printer in win32print.EnumPrinters(2)]

    #Obtener impresora default
    default_printer = win32print.GetDefaultPrinter()


    impresoras = [{'Id': i, 'Txt': impresoras[i]} for i in range(len(impresoras))]
    data = {
        'impresoras': impresoras,
        'default_printer': default_printer
    }

    
    data = json.dumps(data)
    return data


@eel.expose
def imprimir(impresora,qr, titulo,subtitulo,texto,cantidad,codigo):
    try:
        zebra.setqueue(impresora)
        zebra.setup()
        #convert cantidad to int
        cantidad = int(cantidad)
        total = 0

        codigo = codigo.replace('@QR', qr)
        codigo = codigo.replace('@TITULO', titulo)
        codigo = codigo.replace('@SUBTITULO', subtitulo)
        codigo = codigo.replace('@TEXTO', texto)
        

        print(qr, titulo,subtitulo,texto,cantidad,codigo)
        for i in range(cantidad):
            zebra.output(codigo)
            total += 1
        return '{"status": "success", "message": "Impresion exitosa", "total": "%s"}' % total
    except Exception as e:
        return '{"status": "error", "message": "%s"}' % e

@eel.expose
def get_intra(idpantalla, op, accion, idjson, datjson, id_user):
    response = request_intra(idpantalla, op, accion, idjson, datjson, id_user)
    return json.dumps(response)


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
    response = requests.post(INTRA_URL, headers=headers, json=data)
    return response.json()

def generate_eel(type, data):
    #clean the label
    l = zpl.Label(25, 25)
    if type == "barcode":
        l.barcode('U',data, height=70, check_digit=True)
        l.endorigin()
        return l.dumpZPL()
    elif type == "qr":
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
                if '127.0.0.1' not in addr.address and addr.family == psutil.AF_INET:
                    ip_local = addr.address
                    mac_address = info[0].address if info[0].address else "No disponible"
                    return ip_local, mac_address

        return None, None
    except Exception as e:
        print(f"No se pudo obtener la información de red en Windows: {e}")
        return None, None


eel.start('index.html', debug=True, size=(600, 400))
