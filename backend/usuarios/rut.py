import re


def normalizar_rut(rut):
    """Devuelve el RUT en formato canonico 12.345.678-9 (K mayuscula).

    None y cadenas sin digitos se conservan para respetar campos opcionales.
    """
    if rut is None:
        return None
    limpio = re.sub(r"[^0-9kK]", "", str(rut)).upper()
    if len(limpio) < 2:
        return limpio
    cuerpo, dv = limpio[:-1], limpio[-1]
    cuerpo = re.sub(r"\B(?=(\d{3})+(?!\d))", ".", cuerpo)
    return f"{cuerpo}-{dv}"
