"""Сохранить время последней успешной отметки при последующих ошибках службы."""

from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


def fill_success(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    beats = apps.get_model("core", "ServiceBeat").objects.using(schema_editor.connection.alias)
    beats.filter(ok=True).update(last_success_at=models.F("seen_at"))


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [
        migrations.AddField(
            model_name="servicebeat",
            name="last_success_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="последний успех"),
        ),
        migrations.RunPython(fill_success, migrations.RunPython.noop),
    ]
