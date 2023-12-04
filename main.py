from win32 import win32print
from zebra import Zebra
import json, eel, zpl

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
def imprimir(impresora):
    try:
        zebra.setqueue(impresora)
        zebra.setup()
        codigo = generate_eel("barcode", "8544784845")
        zebra.output(codigo)
        return '{"status": "success"}'
    except Exception as e:
        return '{"status": "error", "message": "%s"}' % e
    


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


@eel.expose
def hola_mundo(arg1, arg2):
    print("Hello from %s" % arg1)
    return "Hello World from %s" % arg2



eel.start('index.html', debug=True, size=(600, 400))
