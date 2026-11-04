# Generated manually for adding supervisor to Contrato

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('contratos', '0002_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='contrato',
            name='supervisor',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='contratos',
                to='contratos.supervisor',
                verbose_name='Supervisor asignado',
            ),
        ),
    ]

