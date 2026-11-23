from django.db import migrations, models


def copiar_area_a_areas(apps, schema_editor):
    Usuario = apps.get_model('usuarios', 'Usuario')
    for usuario in Usuario.objects.exclude(area_id=None).iterator():
        usuario.areas.add(usuario.area_id)


class Migration(migrations.Migration):

    dependencies = [
        ('configuracion', '0005_registroconfiguracion'),
        ('usuarios', '0002_usuario_area'),
    ]

    operations = [
        migrations.AddField(
            model_name='usuario',
            name='areas',
            field=models.ManyToManyField(
                blank=True,
                related_name='usuarios_asignados',
                to='configuracion.area',
                verbose_name='Áreas municipales',
            ),
        ),
        migrations.RunPython(copiar_area_a_areas, migrations.RunPython.noop),
    ]
