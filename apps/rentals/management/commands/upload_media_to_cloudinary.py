from django.core.management.base import BaseCommand

from apps.rentals.models import Car, Driver
from apps.users.models import Profile


class Command(BaseCommand):
    help = (
        "Upload all local media files to Cloudinary by re-saving instances with images."
    )

    def handle(self, *args, **options):
        self.stdout.write("Starting bulk media upload to Cloudinary...\n")

        # Process Cars
        cars = Car.objects.exclude(image="")
        self.stdout.write(f"Found {cars.count()} cars with images.")
        for car in cars:
            if car.image:
                try:
                    self.stdout.write(
                        f"Uploading image for Car: {car.name} (ID: {car.id})"
                    )
                    # Force save will trigger the storage backend
                    car.save()
                except Exception as e:
                    self.stdout.write(
                        self.style.ERROR(f"Error on Car {car.id}: {str(e)}")
                    )

        # Process Drivers
        drivers = Driver.objects.all()
        driver_count = 0
        for driver in drivers:
            if driver.license_front or driver.license_back:
                driver_count += 1
        self.stdout.write(f"\nFound {driver_count} drivers with license images.")

        for driver in drivers:
            if driver.license_front or driver.license_back:
                try:
                    self.stdout.write(
                        f"Uploading licenses for Driver: {driver.full_name} (ID: {driver.id})"
                    )
                    driver.save()
                except Exception as e:
                    self.stdout.write(
                        self.style.ERROR(f"Error on Driver {driver.id}: {str(e)}")
                    )

        # Process Profiles
        profiles = Profile.objects.all()
        profile_count = 0
        for profile in profiles:
            if (
                profile.profile_picture
                or profile.valid_id_front
                or profile.valid_id_back
                or profile.drivers_license_front
                or profile.drivers_license_back
            ):
                profile_count += 1

        self.stdout.write(f"\nFound {profile_count} profiles with images.")

        for profile in profiles:
            has_image = (
                profile.profile_picture
                or profile.valid_id_front
                or profile.valid_id_back
                or profile.drivers_license_front
                or profile.drivers_license_back
            )
            if has_image:
                try:
                    self.stdout.write(
                        f"Uploading images for Profile: {profile.user.username} (ID: {profile.id})"
                    )
                    profile.save()
                except Exception as e:
                    self.stdout.write(
                        self.style.ERROR(f"Error on Profile {profile.id}: {str(e)}")
                    )

        self.stdout.write(self.style.SUCCESS("\nBulk upload complete!"))
