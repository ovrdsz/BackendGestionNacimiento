import mimetypes
from urllib.parse import urlencode

from django.core import signing
from django.http import FileResponse, Http404
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from usuarios.acceso import es_administrador
from .acceso import tickets_visibles
from .models import TicketAdjunto, FotoBorrador, AdjuntoBorrador


FIRMA_ARCHIVO_PUBLICO = 'tickets.archivo-publico'
VIGENCIA_ARCHIVO_PUBLICO = 15 * 60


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
