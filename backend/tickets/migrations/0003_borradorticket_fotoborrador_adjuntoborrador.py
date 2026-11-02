import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('tickets', '0002_notificacion_ticketenlaceconsulta'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='BorradorTicket',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('datos', models.JSONField(default=dict, verbose_name='Datos del formulario')),
                ('version', models.PositiveIntegerField(default=1, verbose_name='Versión de concurrencia')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Última actualización')),
                ('usuario', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='borradores_tickets', to=settings.AUTH_USER_MODEL, verbose_name='Usuario creador')),
            ],
            options={
                'verbose_name': 'Borrador de Ticket',
                'verbose_name_plural': 'Borradores de Tickets',
                'db_table': 'ticket_borradores',
                'ordering': ['-updated_at'],
            },
        ),
        migrations.CreateModel(
            name='FotoBorrador',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre_original', models.CharField(max_length=255, verbose_name='Nombre original')),
                ('tamano', models.BigIntegerField(default=0, verbose_name='Tamaño')),
                ('orden', models.PositiveIntegerField(default=0, verbose_name='Orden')),
                ('archivo', models.FileField(upload_to='borradores/%Y/%m/', verbose_name='Archivo')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('borrador', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='fotos', to='tickets.borradorticket', verbose_name='Borrador')),
            ],
            options={
                'db_table': 'ticket_borrador_fotos',
                'ordering': ['orden', 'id'],
            },
        ),
        migrations.CreateModel(
            name='AdjuntoBorrador',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre_original', models.CharField(max_length=255, verbose_name='Nombre original')),
                ('tamano', models.BigIntegerField(default=0, verbose_name='Tamaño')),
                ('tipo', models.CharField(default='application/octet-stream', max_length=100, verbose_name='Tipo MIME')),
                ('orden', models.PositiveIntegerField(default=0, verbose_name='Orden')),
                ('archivo', models.FileField(upload_to='borradores/%Y/%m/', verbose_name='Archivo')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('borrador', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='adjuntos', to='tickets.borradorticket', verbose_name='Borrador')),
            ],
            options={
                'db_table': 'ticket_borrador_adjuntos',
                'ordering': ['orden', 'id'],
            },
        ),
    ]

