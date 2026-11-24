from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tickets', '0008_ticket_responsable'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticket',
            name='fecha_vencimiento_original',
            field=models.DateField(
                blank=True,
                help_text='Se conserva al postergar el plazo del ticket',
                null=True,
                verbose_name='Fecha de vencimiento original',
            ),
        ),
    ]
