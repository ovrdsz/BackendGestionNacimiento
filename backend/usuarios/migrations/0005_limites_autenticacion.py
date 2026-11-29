from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('usuarios', '0004_alter_usuario_area'),
    ]

    operations = [
        migrations.AddField(
            model_name='usuario',
            name='bloqueo_login_hasta',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Bloqueo de inicio de sesión hasta'),
        ),
        migrations.AddField(
            model_name='usuario',
            name='intentos_login_fallidos',
            field=models.PositiveSmallIntegerField(default=0, verbose_name='Intentos de inicio de sesión fallidos'),
        ),
        migrations.AddField(
            model_name='usuario',
            name='ultima_recuperacion',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Última solicitud de recuperación'),
        ),
    ]
