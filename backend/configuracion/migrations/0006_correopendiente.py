from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('configuracion', '0005_registroconfiguracion'),
    ]

    operations = [
        migrations.CreateModel(
            name='CorreoPendiente',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('destinatarios', models.JSONField(default=list, verbose_name='Destinatarios')),
                ('asunto', models.CharField(max_length=255, verbose_name='Asunto')),
                ('cuerpo', models.TextField(verbose_name='Cuerpo')),
                ('titulo', models.CharField(default='Aviso de la plataforma', max_length=150, verbose_name='Título')),
                ('copia_oculta', models.BooleanField(default=True, verbose_name='Enviar en copia oculta')),
                ('creado_en', models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Fecha de creación')),
                ('intentos', models.PositiveSmallIntegerField(default=0, verbose_name='Intentos de envío')),
                ('proximo_intento', models.DateTimeField(blank=True, db_index=True, null=True, verbose_name='Próximo intento')),
                ('enviado_en', models.DateTimeField(blank=True, db_index=True, null=True, verbose_name='Enviado en')),
                ('ultimo_error', models.TextField(blank=True, default='', verbose_name='Último error')),
            ],
            options={
                'verbose_name': 'Correo pendiente',
                'verbose_name_plural': 'Correos pendientes',
                'db_table': 'correos_pendientes',
                'ordering': ['creado_en'],
            },
        ),
    ]
