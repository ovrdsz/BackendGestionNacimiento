import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('contratos', '0005_remove_contrato_supervisor'),
    ]

    operations = [
        migrations.AddField(
            model_name='empresa',
            name='direccion_comercial',
            field=models.CharField(blank=True, max_length=250, null=True, verbose_name='Dirección comercial'),
        ),
        migrations.AddField(
            model_name='empresa',
            name='direccion_base',
            field=models.CharField(blank=True, max_length=250, null=True, verbose_name='Dirección base Nacimiento'),
        ),
        migrations.AddField(
            model_name='empresa',
            name='contacto_administrador_nombre',
            field=models.CharField(blank=True, max_length=150, null=True, verbose_name='Administrador de contrato / jefe zonal'),
        ),
        migrations.AddField(
            model_name='empresa',
            name='contacto_administrador_correo',
            field=models.EmailField(blank=True, max_length=150, null=True, verbose_name='Correo del administrador de contrato / jefe zonal'),
        ),
        migrations.AddField(
            model_name='empresa',
            name='contacto_administrador_telefono',
            field=models.CharField(blank=True, max_length=30, null=True, verbose_name='Teléfono del administrador de contrato / jefe zonal'),
        ),
        migrations.AddField(
            model_name='empresa',
            name='contacto_supervisor_nombre',
            field=models.CharField(blank=True, max_length=150, null=True, verbose_name='Supervisor (contraparte local)'),
        ),
        migrations.AddField(
            model_name='empresa',
            name='contacto_supervisor_correo',
            field=models.EmailField(blank=True, max_length=150, null=True, verbose_name='Correo del supervisor (contraparte local)'),
        ),
        migrations.AddField(
            model_name='empresa',
            name='contacto_supervisor_telefono',
            field=models.CharField(blank=True, max_length=30, null=True, verbose_name='Teléfono del supervisor (contraparte local)'),
        ),
        migrations.AddField(
            model_name='contrato',
            name='id_licitacion',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='ID de licitación'),
        ),
        migrations.AddField(
            model_name='contrato',
            name='monto_actual',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Monto vigente del contrato, actualizado por reajustes o modificaciones.', max_digits=14, null=True, validators=[django.core.validators.MinValueValidator(0)], verbose_name='Monto actualizado'),
        ),
        migrations.CreateModel(
            name='HistorialMontoContrato',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('monto_anterior', models.DecimalField(blank=True, decimal_places=2, max_digits=14, null=True, verbose_name='Monto anterior')),
                ('monto_nuevo', models.DecimalField(decimal_places=2, max_digits=14, verbose_name='Monto nuevo')),
                ('motivo', models.CharField(blank=True, default='', max_length=300, verbose_name='Motivo del cambio')),
                ('creado_en', models.DateTimeField(auto_now_add=True, verbose_name='Fecha del cambio')),
                ('contrato', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='historial_montos', to='contratos.contrato', verbose_name='Contrato')),
                ('usuario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='cambios_monto_contrato', to=settings.AUTH_USER_MODEL, verbose_name='Usuario')),
            ],
            options={
                'verbose_name': 'Historial de monto de contrato',
                'verbose_name_plural': 'Historial de montos de contratos',
                'db_table': 'contrato_historial_montos',
                'ordering': ['-creado_en', '-id'],
            },
        ),
    ]
