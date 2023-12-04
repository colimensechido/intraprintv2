from zebra import Zebra
import zpl

l = zpl.Label(100, 100)
# Crea una instancia de la clase Zebra
zebra = Zebra()

# Intenta con un nombre de impresora diferente
zebra.setqueue("ZDesigner GX430t (Copy 1)")

# Configura la impresora


# Comando EPL2 para imprimir "Hola Mundo"


# Envía el comando a la impresora
#zebra.output(hello_world_command)


def generate_eel(type, data):
    #clean the label
    l = zpl.Label(100, 100)
    if type == "barcode":
        l.barcode('U','8544784845', height=70, check_digit=True)
        l.endorigin()
        return l.dumpZPL()
    elif type == "qr":
        l.barcode('Q','HOLA MUNDO', magnification=5)
        l.endorigin()
        return l.dumpZPL()


#zebra.setup()
#codigo = generate_eel("barcode", "8544784845")
#zebra.output(codigo)
#print(codigo)
#zebra.setup()
#qr = generate_eel("qr", "HOLA MUNDO")
#print(qr)
#zebra.output(qr)
# Finaliza la conexión con la impresora


# IMPORTAR LIBRERIA PARA OBTENER IMPRESORAS CONECTADAS

from win32 import win32print

# OBTENER IMPRESORAS CONECTADAS
def obtener_impresoras():
    impresoras = [printer[2] for printer in win32print.EnumPrinters(2)]
    return impresoras

if __name__ == "__main__":
    impresoras = obtener_impresoras()

    if impresoras:
        print("Impresoras disponibles:")
        for impresora in impresoras:
            print(impresora)
    else:
        print("No se encontraron impresoras.")