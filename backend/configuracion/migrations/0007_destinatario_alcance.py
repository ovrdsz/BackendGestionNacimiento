import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('configuracion', '0006_correopendiente'),
        ('contratos', '0006_empresa_contactos_contrato_licitacion_monto'),
    ]

    operations = [
        migrations.AddField(
            model_name='destinatarionotificacion',
            name='area',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='destinatarios_notificacion',
                to='configuracion.area',
                verbose_name='Área',
            ),
        ),
        migrations.AddField(
            model_name='destinatarionotificacion',
            name='empresa',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='destinatarios_notificacion',
                to='contratos.empresa',
                verbose_name='Empresa',
            ),
        ),
        migrations.AddConstraint(
            model_name='destinatarionotificacion',
            constraint=models.CheckConstraint(
                condition=~models.Q(area__isnull=False, empresa__isnull=False),
                name='destinatario_un_solo_alcance',
            ),
        ),
    ]
