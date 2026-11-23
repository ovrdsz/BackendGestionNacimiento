from django.conf import settings
from django.db import migrations, models
from django.db.models import F
import django.db.models.deletion


def asignar_creador_como_responsable(apps, schema_editor):
    Ticket = apps.get_model('tickets', 'Ticket')
    Ticket.objects.filter(
        responsable__isnull=True,
        creado_por__rol__in=['administrador', 'director', 'usuario_municipal'],
    ).update(responsable_id=F('creado_por_id'))


class Migration(migrations.Migration):

    dependencies = [
        ('tickets', '0007_alter_notificacion_tipo_alter_ticketactuacion_tipo'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='ticket',
            name='responsable',
            field=models.ForeignKey(
                blank=True,
                help_text='Inspector, director o administrador a cargo de la revisión del ticket',
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='tickets_responsables',
                to=settings.AUTH_USER_MODEL,
                verbose_name='Responsable municipal',
            ),
        ),
        migrations.RunPython(
            asignar_creador_como_responsable, migrations.RunPython.noop,
        ),
    ]
