(function () {
    function initStepOneDatePicker(root) {
        const scope = root || document;
        const stepOne = scope.querySelector('#step-1[data-booking-date-picker]');
        if (!stepOne || !window.BookingDatePicker) {
            return;
        }

        if (typeof window.BookingDatePicker.destroy === 'function') {
            window.BookingDatePicker.destroy();
        }

        const carId = stepOne.dataset.carId;
        const activeBookingReturnDate = stepOne.dataset.activeBookingReturnDate || null;
        window.BookingDatePicker.init(carId, activeBookingReturnDate);
    }

    function previewBookingImage(event, previewId) {
        const input = event.target;
        if (!input.files || !input.files[0]) {
            return;
        }

        const reader = new FileReader();
        reader.onload = function () {
            const preview = document.getElementById(previewId);
            if (!preview) {
                return;
            }

            preview.src = reader.result;
            preview.classList.remove('hidden');

            const placeholderId = previewId.replace('-preview', '-placeholder');
            const placeholder = document.getElementById(placeholderId);
            if (placeholder) {
                placeholder.classList.add('hidden');
            }

            const uploadArea = preview.closest('.border-dashed');
            if (!uploadArea) {
                return;
            }

            const existingText = uploadArea.querySelector('p.text-xs');
            if (existingText) {
                existingText.textContent = 'Click to change';
            }
        };
        reader.readAsDataURL(input.files[0]);
    }

    window.BookingIntake = {
        initStepOneDatePicker,
        previewBookingImage,
    };
    window.previewBookingImage = previewBookingImage;

    document.addEventListener('DOMContentLoaded', function () {
        initStepOneDatePicker(document);
    });

    document.body.addEventListener('htmx:afterSwap', function (event) {
        if (event.target && event.target.id === 'booking-form') {
            initStepOneDatePicker(event.target);
        }
    });
})();
