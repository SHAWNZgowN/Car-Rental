from django.db import migrations
from django.utils.text import slugify


def backfill_car_slugs(apps, schema_editor):
    Car = apps.get_model("rentals", "Car")
    used_slugs = set(
        Car.objects.exclude(slug__isnull=True)
        .exclude(slug="")
        .values_list("slug", flat=True)
    )

    for car in Car.objects.order_by("pk"):
        if car.slug:
            continue
        brand_slug = slugify(car.brand or "")
        name_slug = slugify(car.name or "")
        if (
            brand_slug
            and name_slug
            and name_slug != brand_slug
            and not name_slug.startswith(f"{brand_slug}-")
        ):
            base = f"{brand_slug}-{name_slug}"
        else:
            base = name_slug or brand_slug or "vehicle"
        base = base[:130].strip("-") or "vehicle"

        candidate = base
        suffix = 2
        while candidate in used_slugs:
            candidate = f"{base[: 130 - len(str(suffix)) - 1]}-{suffix}"
            suffix += 1
        used_slugs.add(candidate)
        Car.objects.filter(pk=car.pk).update(slug=candidate)


class Migration(migrations.Migration):
    dependencies = [
        ("rentals", "0018_car_slug_nullable"),
    ]

    operations = [
        migrations.RunPython(backfill_car_slugs, migrations.RunPython.noop),
    ]
