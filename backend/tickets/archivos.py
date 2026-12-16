import mimetypes
from urllib.parse import urlencode

from django.core import signing
from django.http import FileResponse, Http404
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from usuarios.acceso import es_administrador
from .acceso import tickets_visibles
from .models import (
    AdjuntoBorrador,
    FotoBorrador,
    TicketAdjunto,
    TipoAdjunto,
)


FIRMA_ARCHIVO_PUBLICO = 'tickets.archivo-publico'
VIGENCIA_ARCHIVO_PUBLICO = 15 * 60

MAX_FOTOS = 5
MAX_ADJUNTOS = 5
MAX_TAMANO_ARCHIVO = 10 * 1024 * 1024
EXTENSIONES_FOTO = {'jpg', 'jpeg', 'png', 'webp', 'gif'}
EXTENSIONES_ADJUNTO = {'pdf', 'doc', 'docx', 'xls', 'xlsx', 'csv', 'txt'}

_FIRMA_OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'


def _extension(archivo) -> str:
    nombre = getattr(archivo, 'name', '') or ''
    return nombre.rsplit('.', 1)[-1].lower() if '.' in nombre else ''


def _cabecera(archivo) -> bytes:
    try:
        archivo.seek(0)
        datos = archivo.read(16)
        archivo.seek(0)
        return datos
    except (AttributeError, OSError):
        return b''


def _firma_foto(extension: str, cabecera: bytes) -> bool:
    if extension in {'jpg', 'jpeg'}:
        return cabecera.startswith(b'\xff\xd8\xff')
    if extension == 'png':
        return cabecera.startswith(b'\x89PNG\r\n\x1a\n')
    if extension == 'gif':
        return cabecera.startswith((b'GIF87a', b'GIF89a'))
    if extension == 'webp':
        return cabecera.startswith(b'RIFF') and cabecera[8:12] == b'WEBP'
    return False


def _firma_adjunto(extension: str, cabecera: bytes) -> bool:
    if extension == 'pdf':
        return cabecera.startswith(b'%PDF-')
    if extension in {'docx', 'xlsx'}:
        return cabecera.startswith(b'PK\x03\x04')
    if extension in {'doc', 'xls'}:
        return cabecera.startswith(_FIRMA_OLE)
    if extension in {'csv', 'txt'}:
        return b'\x00' not in cabecera
    return False


def _validar_tamano(archivo):
    nombre = getattr(archivo, 'name', '') or 'archivo'
    tamano = getattr(archivo, 'size', 0) or 0
    if tamano <= 0:
        raise ValidationError({'detail': f'«{nombre}» está vacío.'})
    if tamano > MAX_TAMANO_ARCHIVO:
        raise ValidationError({'detail': f'«{nombre}» supera los 10 MB.'})


def validar_archivo_foto(archivo):
    nombre = getattr(archivo, 'name', '') or 'archivo'
    extension = _extension(archivo)
    if extension not in EXTENSIONES_FOTO:
        raise ValidationError({
            'detail': f'«{nombre}» no es una fotografía permitida (JPG, PNG, WEBP o GIF).'
        })
    _validar_tamano(archivo)
    if not _firma_foto(extension, _cabecera(archivo)):
        raise ValidationError({
            'detail': f'El contenido de «{nombre}» no corresponde a una fotografía válida.'
        })


def validar_archivo_adjunto(archivo):
    nombre = getattr(archivo, 'name', '') or 'archivo'
    extension = _extension(archivo)
    if extension not in EXTENSIONES_ADJUNTO:
        raise ValidationError({
            'detail': f'«{nombre}» no es un formato permitido. Adjunta PDF, Word, Excel, CSV o TXT.'
        })
    _validar_tamano(archivo)
    if not _firma_adjunto(extension, _cabecera(archivo)):
        raise ValidationError({
            'detail': f'El contenido de «{nombre}» no corresponde al formato declarado.'
        })


def clasificar_archivo(archivo) -> str:
    if _extension(archivo) in EXTENSIONES_FOTO:
        validar_archivo_foto(archivo)
        return TipoAdjunto.FOTOGRAFIA
    validar_archivo_adjunto(archivo)
    return TipoAdjunto.DOCUMENTO


def validar_archivos_adjuntos(archivos):
    fotos = 0
    adjuntos = 0
    for archivo in archivos or []:
        if clasificar_archivo(archivo) == TipoAdjunto.FOTOGRAFIA:
            fotos += 1
        else:
            adjuntos += 1
    if fotos > MAX_FOTOS:
        raise ValidationError({
            'detail': f'Puedes adjuntar hasta {MAX_FOTOS} fotografías por envío.'
        })
    if adjuntos > MAX_ADJUNTOS:
        raise ValidationError({
            'detail': f'Puedes adjuntar hasta {MAX_ADJUNTOS} antecedentes por envío.'
        })


def url_archivo_ticket(adjunto, consulta_publica=False):
    url = adjunto.archivo.url
    if consulta_publica:
        firma = signing.dumps(
            {'archivo': adjunto.archivo.name, 'ticket': adjunto.ticket_id},
            salt=FIRMA_ARCHIVO_PUBLICO,
        )
        url = f'{url}?{urlencode({"acceso": firma})}'
    return url


class ArchivoProtegidoView(APIView):
    """Sirve archivos conocidos por la aplicación, con el mismo alcance que su ticket."""
    permission_classes = [AllowAny]

    def get(self, request, ruta):
        adjunto = TicketAdjunto.objects.select_related('ticket').filter(archivo=ruta).first()
        if adjunto is not None:
            autorizado = False
            if request.user.is_authenticated:
                autorizado = tickets_visibles(request.user).filter(pk=adjunto.ticket_id).exists()
            if not autorizado and request.query_params.get('acceso'):
                try:
                    datos = signing.loads(
                        request.query_params['acceso'],
                        salt=FIRMA_ARCHIVO_PUBLICO,
                        max_age=VIGENCIA_ARCHIVO_PUBLICO,
                    )
                    autorizado = (
                        datos == {'archivo': ruta, 'ticket': adjunto.ticket_id}
                        and not adjunto.ticket.es_borrador
                    )
                except signing.BadSignature:
                    pass
            if not autorizado:
                raise Http404
            archivo = adjunto.archivo
            nombre = adjunto.nombre_archivo
        else:
            # Las fotografías y documentos de borradores son privados de su autor.
            if not request.user.is_authenticated:
                raise Http404
            registro = None
            for modelo in (FotoBorrador, AdjuntoBorrador):
                qs = modelo.objects.filter(archivo=ruta)
                if not es_administrador(request.user):
                    qs = qs.filter(borrador__usuario=request.user)
                registro = qs.first()
                if registro is not None:
                    break
            if registro is None:
                raise Http404
            archivo = registro.archivo
            nombre = registro.nombre_original

        tipo = mimetypes.guess_type(nombre)[0]
        es_imagen = tipo in ('image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/avif')
        try:
            respuesta = FileResponse(
                archivo.open('rb'), filename=nombre, as_attachment=not es_imagen,
                content_type=tipo if es_imagen else 'application/octet-stream',
            )
        except FileNotFoundError:
            raise Http404
        respuesta['Cache-Control'] = 'private, no-store'
        respuesta['X-Content-Type-Options'] = 'nosniff'
        return respuesta
