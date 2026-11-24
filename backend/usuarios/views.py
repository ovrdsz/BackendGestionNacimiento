from django.contrib.auth import authenticate
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from auditoria.models import AccionAuditoria
from auditoria.servicios import registrar_actividad
from .acceso import es_administrador
from .models import RolUsuario, Usuario
from .serializers import LoginSerializer, UsuarioSerializer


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

        if not user.check_password(password):
            return Response(
                {"error": "Correo o contraseña incorrectos."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active:
            return Response(
                {"error": "Tu cuenta está inactiva. Contacta al administrador."},
                status=status.HTTP_403_FORBIDDEN,
            )

        refresh = RefreshToken.for_user(user)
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
