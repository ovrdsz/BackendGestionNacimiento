from datetime import timedelta
from uuid import uuid4

from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as ErrorValidacion
from django.db.models import F, Q
from django.utils import timezone
from django.utils.http import urlsafe_base64_decode
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from auditoria.models import AccionAuditoria
from auditoria.servicios import registrar_actividad
from .acceso import es_administrador
from .autenticacion import RefrescoSesionUnicaSerializer
from .models import RolUsuario, Usuario
from .recuperacion import enviar_recuperacion, token_recuperacion
from .serializers import (
    ActivarCuentaSerializer,
    LoginSerializer,
    RecuperarPasswordSerializer,
    UsuarioSerializer,
)

COOLDOWN_RECUPERACION = 300
MAX_INTENTOS_LOGIN = 5
BLOQUEO_LOGIN_MINUTOS = 15
MENSAJE_RECUPERACION = (
    "Si el correo está registrado, te enviamos un enlace para restablecer tu contraseña."
)


def _validar_password(password, usuario):
    try:
        validate_password(password, usuario)
    except ErrorValidacion as error:
        return Response(
            {"detail": " ".join(error.messages)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None


class LoginView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Autenticación"],
        summary="Inicio de sesión",
        description="Autentica a un usuario mediante correo institucional y contraseña, emitiendo tokens JWT.",
        request=LoginSerializer,
        responses={
            200: OpenApiResponse(
                description="Inicio de sesión exitoso con tokens JWT y datos de usuario.",
            ),
            400: OpenApiResponse(description="Datos de entrada incompletos o inválidos."),
            401: OpenApiResponse(description="Credenciales incorrectas."),
            403: OpenApiResponse(description="Cuenta inactiva."),
        },
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": "Ingresa tu correo y contraseña válidos."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        correo = serializer.validated_data["correo"].lower().strip()
        password = serializer.validated_data["password"]

        try:
            user = Usuario.objects.get(email__iexact=correo)
        except Usuario.DoesNotExist:
            return Response(
                {"error": "Correo o contraseña incorrectos."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        ahora = timezone.now()
        if user.bloqueo_login_hasta and user.bloqueo_login_hasta > ahora:
            return Response(
                {
                    "error": (
                        "Demasiados intentos fallidos. Espera unos minutos e intenta nuevamente."
                    )
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        if not user.check_password(password):
            Usuario.objects.filter(pk=user.pk).update(
                intentos_login_fallidos=F('intentos_login_fallidos') + 1
            )
            user.refresh_from_db(fields=['intentos_login_fallidos'])
            if user.intentos_login_fallidos >= MAX_INTENTOS_LOGIN:
                Usuario.objects.filter(pk=user.pk).update(
                    intentos_login_fallidos=0,
                    bloqueo_login_hasta=ahora + timedelta(minutes=BLOQUEO_LOGIN_MINUTOS),
                )
            return Response(
                {"error": "Correo o contraseña incorrectos."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active:
            return Response(
                {"error": "Tu cuenta está inactiva. Contacta al administrador."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if user.intentos_login_fallidos or user.bloqueo_login_hasta:
            Usuario.objects.filter(pk=user.pk).update(
                intentos_login_fallidos=0,
                bloqueo_login_hasta=None,
            )

        user.sesion_id = uuid4()
        user.save(update_fields=['sesion_id'])
        refresh = RefreshToken.for_user(user)
        refresh['sid'] = str(user.sesion_id)
        user_data = UsuarioSerializer(user).data
        user_data["rol"] = user_data.pop("rol_frontend", "MUNICIPAL")

        registrar_actividad(
            user,
            AccionAuditoria.INICIO_SESION,
            entidad='Sesión',
            detalle='Inicio de sesión exitoso',
            metodo='POST',
            ruta=request.path,
            estado_http=200,
        )

        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "usuario": user_data,
            },
            status=status.HTTP_200_OK,
        )


class RefrescoSesionView(TokenRefreshView):
    serializer_class = RefrescoSesionUnicaSerializer


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Autenticación"],
        summary="Obtener usuario en sesión",
        description="Devuelve el perfil, rol y permisos del usuario actualmente autenticado.",
        responses={200: UsuarioSerializer},
    )
    def get(self, request):
        user_data = UsuarioSerializer(request.user).data
        user_data["rol"] = user_data.pop("rol_frontend", "MUNICIPAL")
        return Response(user_data)


def _usuario_invitado(uidb64, token):
    try:
        uid = urlsafe_base64_decode(uidb64).decode()
        usuario = Usuario.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError, Usuario.DoesNotExist):
        return None
    if (
        usuario.rol != RolUsuario.SUPERVISOR_EMPRESA
        or not usuario.is_active
        or usuario.has_usable_password()
        or not default_token_generator.check_token(usuario, token)
    ):
        return None
    return usuario


class ActivarCuentaView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Autenticación"],
        summary="Validar invitación de supervisor",
        description="Comprueba que el enlace de invitación sea válido y no haya sido usado.",
        responses={
            200: OpenApiResponse(description="Invitación válida."),
            400: OpenApiResponse(description="Enlace inválido o expirado."),
        },
    )
    def get(self, request, uidb64, token):
        usuario = _usuario_invitado(uidb64, token)
        if not usuario:
            return Response(
                {"detail": "El enlace no es válido o expiró."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"nombre": usuario.nombre, "correo": usuario.email})

    @extend_schema(
        tags=["Autenticación"],
        summary="Crear contraseña desde una invitación",
        description="Activa la cuenta del supervisor y guarda su contraseña. El enlace queda invalidado.",
        request=ActivarCuentaSerializer,
        responses={
            200: OpenApiResponse(description="Contraseña creada correctamente."),
            400: OpenApiResponse(description="Enlace inválido, expirado o contraseña no válida."),
        },
    )
    def post(self, request, uidb64, token):
        usuario = _usuario_invitado(uidb64, token)
        if not usuario:
            return Response(
                {"detail": "El enlace no es válido o expiró."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ActivarCuentaSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        error_password = _validar_password(serializer.validated_data["password"], usuario)
        if error_password:
            return error_password

        usuario.set_password(serializer.validated_data["password"])
        usuario.sesion_id = uuid4()
        usuario.save(update_fields=["password", "sesion_id"])
        return Response({"detail": "Contraseña creada correctamente."})


class SolicitarRecuperacionView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Autenticación"],
        summary="Solicitar recuperación de contraseña",
        description=(
            "Envía por correo un enlace de un solo uso para restablecer la contraseña. "
            "La respuesta es siempre la misma para no revelar si el correo está registrado."
        ),
        request=RecuperarPasswordSerializer,
        responses={
            200: OpenApiResponse(description="Solicitud recibida."),
            400: OpenApiResponse(description="Correo inválido."),
        },
    )
    def post(self, request):
        serializer = RecuperarPasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"detail": "Ingresa un correo válido."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        correo = serializer.validated_data["correo"]
        usuario = Usuario.objects.filter(email__iexact=correo).first()
        if usuario and usuario.is_active and usuario.has_usable_password():
            ahora = timezone.now()
            desde = ahora - timedelta(seconds=COOLDOWN_RECUPERACION)
            actualizado = Usuario.objects.filter(pk=usuario.pk).filter(
                Q(ultima_recuperacion__isnull=True) | Q(ultima_recuperacion__lte=desde)
            ).update(ultima_recuperacion=ahora)
            if actualizado:
                enviar_recuperacion(usuario)

        return Response({"detail": MENSAJE_RECUPERACION})


def _usuario_recuperacion(uidb64, token):
    try:
        uid = urlsafe_base64_decode(uidb64).decode()
        usuario = Usuario.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError, Usuario.DoesNotExist):
        return None
    if (
        not usuario.is_active
        or not usuario.has_usable_password()
        or not token_recuperacion.check_token(usuario, token)
    ):
        return None
    return usuario


class RestablecerPasswordView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Autenticación"],
        summary="Validar enlace de recuperación",
        description="Comprueba que el enlace de recuperación sea válido y no haya sido usado.",
        responses={
            200: OpenApiResponse(description="Enlace válido."),
            400: OpenApiResponse(description="Enlace inválido o expirado."),
        },
    )
    def get(self, request, uidb64, token):
        usuario = _usuario_recuperacion(uidb64, token)
        if not usuario:
            return Response(
                {"detail": "El enlace no es válido o expiró."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"nombre": usuario.nombre, "correo": usuario.email})

    @extend_schema(
        tags=["Autenticación"],
        summary="Restablecer contraseña",
        description="Guarda la nueva contraseña. El enlace queda invalidado.",
        request=ActivarCuentaSerializer,
        responses={
            200: OpenApiResponse(description="Contraseña actualizada correctamente."),
            400: OpenApiResponse(description="Enlace inválido, expirado o contraseña no válida."),
        },
    )
    def post(self, request, uidb64, token):
        usuario = _usuario_recuperacion(uidb64, token)
        if not usuario:
            return Response(
                {"detail": "El enlace no es válido o expiró."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ActivarCuentaSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        error_password = _validar_password(serializer.validated_data["password"], usuario)
        if error_password:
            return error_password

        usuario.set_password(serializer.validated_data["password"])
        usuario.sesion_id = uuid4()
        usuario.save(update_fields=["password", "sesion_id"])
        registrar_actividad(
            usuario,
            AccionAuditoria.MODIFICAR,
            entidad='Usuario',
            detalle='Restableció su contraseña',
            metodo='POST',
            ruta=request.path,
            estado_http=200,
        )
        return Response({"detail": "Contraseña actualizada correctamente."})


class InspectorListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Autenticación"],
        summary="Listar inspectores municipales y sus áreas",
        description="El administrador y el director obtienen todos los inspectores activos; el resto solo su propio registro.",
    )
    def get(self, request):
        qs = Usuario.objects.filter(
            rol=RolUsuario.USUARIO_MUNICIPAL, is_active=True,
        ).prefetch_related('areas').order_by('nombre')
        if not (es_administrador(request.user) or request.user.rol == RolUsuario.DIRECTOR):
            qs = qs.filter(pk=request.user.pk)

        return Response([
            {
                'id': usuario.id,
                'nombre': usuario.nombre,
                'areas': [area.nombre for area in usuario.areas_activas()],
            }
            for usuario in qs
        ])


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Autenticación"],
        summary="Cierre de sesión",
        description="Invalida la sesión del usuario autenticado.",
        request=None,
        responses={200: OpenApiResponse(description="Sesión cerrada correctamente.")},
    )
    def post(self, request):
        request.user.sesion_id = uuid4()
        request.user.save(update_fields=["sesion_id"])
        registrar_actividad(
            request.user,
            AccionAuditoria.CIERRE_SESION,
            entidad='Sesión',
            detalle='Cierre de sesión',
            metodo='POST',
            ruta=request.path,
            estado_http=200,
        )
        return Response({"detail": "Sesión cerrada correctamente."})
