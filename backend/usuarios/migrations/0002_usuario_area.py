import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('usuarios', '0001_initial'),
        ('configuracion', '0001_initial'),
    ]

    operations = [
        # Se conservan las cuentas existentes sin inferir su unidad municipal.
        # El administrador completará las asignaciones desde el panel de usuarios.
        migrations.AddField(
            model_name='usuario',
            name='area',
            field=models.ForeignKey(
                blank=True,
                help_text='Dirección o unidad municipal. Obligatoria para directores e inspectores.',
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='usuarios',
                to='configuracion.area',
                verbose_name='Área municipal',
            ),
        ),
    ]
