from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('usuarios', '0006_usuario_sesion_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='usuario',
            name='puede_modificar_contratos',
            field=models.BooleanField(
                default=False,
                help_text='Permite crear y modificar contratos y órdenes de compra.',
                verbose_name='Puede administrar contratos y órdenes de compra',
            ),
        ),
    ]
