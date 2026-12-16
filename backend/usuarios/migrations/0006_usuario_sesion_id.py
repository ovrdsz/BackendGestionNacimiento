from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('usuarios', '0005_limites_autenticacion'),
    ]

    operations = [
        migrations.AddField(
            model_name='usuario',
            name='sesion_id',
            field=models.UUIDField(blank=True, editable=False, null=True, verbose_name='Identificador de la sesión activa'),
        ),
    ]
