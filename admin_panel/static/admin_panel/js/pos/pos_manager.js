import { GuestForm } from './modules/guest_form.js';
import { CarSelector } from './modules/car_selector.js';
import { PricingCalculator } from './modules/pricing.js';
import { ReceiptHandler } from './modules/receipt.js';
import { POSDatePicker } from './modules/date_picker.js';

export class POSManager {
    constructor() {
        this.state = {
            step: 1,
            guest: {},
            dates: {},
            selectedCar: null
        };

        this.initModules();
        this.initEventListeners();
        console.log('POS Manager Initialized');
    }

    initModules() {
        this.guestForm = new GuestForm(this);
        this.carSelector = new CarSelector(this);
        this.pricing = new PricingCalculator(this);
        this.pricing = new PricingCalculator(this);
        this.receipt = new ReceiptHandler(this);
        this.datePicker = new POSDatePicker(this);
    }

    initEventListeners() {
        // Global event listeners if needed
    }

    // Called by CarSelector when a car is clicked
    selectCar(carElement) {
        this.carSelector.handleSelection(carElement);
    }

    // Called by GuestForm when dates change
    updateDates(start, end) {
        this.state.dates = { start, end };
        this.carSelector.checkAvailability(start, end);
        this.updateSummary();
    }

    // Called when car selection changes
    updateSelectedCar(carData) {
        this.state.selectedCar = carData;
        this.updateSummary();
        this.pricing.calculate(this.state);

        // Notify date picker to load busy slots for this car
        if (this.datePicker) {
            this.datePicker.updateCar(carData ? carData.id : null);
        }
    }

    updateSummary() {
        // Update the UI summary panel state (enable/disable button, show preview)
        const summaryCarName = document.getElementById('pos-summary-car-name');
        const summaryCarCategory = document.getElementById('pos-summary-car-category');
        const summaryCarImg = document.getElementById('pos-summary-car-img');
        const summaryContainer = document.getElementById('pos-summary-car');
        const placeholder = document.getElementById('pos-summary-car-placeholder');

        if (this.state.selectedCar) {
            summaryContainer.classList.remove('hidden');
            placeholder.classList.add('hidden');

            summaryCarName.textContent = this.state.selectedCar.name;
            summaryCarCategory.textContent = this.state.selectedCar.category;
            summaryCarImg.style.backgroundImage = `url('${this.state.selectedCar.img}')`;
        } else {
            summaryContainer.classList.add('hidden');
            placeholder.classList.remove('hidden');
        }

        // Update submit button state
        this.updateSubmitButton();
    }

    updateSubmitButton() {
        const submitBtn = document.getElementById('pos-submit-btn');
        const driverToggle = document.getElementById('pos-with-driver-toggle');
        const driverSelect = document.getElementById('pos-driver-select');

        // Check all conditions
        const hasSelectedCar = this.state.selectedCar !== null;
        const hasValidDates = this.state.dates && this.state.dates.start && this.state.dates.end;
        const hasGuestInfo = this.guestForm.checkValidity();

        // If driver is requested, ensure one is selected
        let driverValid = true;
        if (driverToggle && driverToggle.checked) {
            driverValid = driverSelect && driverSelect.value !== '';
        }

        // Enable button only if all conditions met
        if (submitBtn) {
            submitBtn.disabled = !(hasSelectedCar && hasValidDates && driverValid && hasGuestInfo);
        }
    }

    async submitBooking() {
        if (!this.guestForm.validate()) {
            const event = new CustomEvent('showToast', {
                detail: { message: 'Please complete all required guest information.', level: 'error' }
            });
            document.body.dispatchEvent(event);
            return;
        }

        const submitBtn = document.getElementById('pos-submit-btn');
        const originalText = submitBtn.innerHTML;

        try {
            submitBtn.disabled = true;
            submitBtn.innerHTML = '<i class="fas fa-spinner fa-spin mr-2"></i>Processing...';

            const guestData = this.guestForm.getData();
            const withDriver = document.getElementById('pos-with-driver-toggle')?.checked || false;
            const driverId = document.getElementById('pos-driver-select')?.value || '';

            const payload = {
                guest_name: guestData.guestName,
                guest_contact: guestData.contactNumber,
                guest_license: guestData.licenseNumber,
                guest_facebook: guestData.facebookLink,
                car_id: this.state.selectedCar.id,
                pickup_location: document.getElementById('pos-location')?.value || 'Walk-in Counter',
                start_date: this.state.dates.start,
                pickup_time: guestData.pickupTime,
                end_date: this.state.dates.end,
                with_driver: withDriver,
                driver_id: driverId
            };

            const response = await fetch('/admin_panel/pos/create/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': window.csrfToken
                },
                body: JSON.stringify(payload)
            });

            const result = await response.json();

            if (result.success) {
                // Show success toast
                const successEvent = new CustomEvent('showToast', {
                    detail: { message: `Booking #${result.booking_id} created successfully!`, level: 'success' }
                });
                document.body.dispatchEvent(successEvent);

                // Open receipt modal via HTMX
                const modalContainer = document.getElementById('pos-receipt-modal-container');
                if (modalContainer) {
                    htmx.ajax('GET', `/admin_panel/booking-receipt-modal/${result.booking_id}/`, {
                        target: '#pos-receipt-modal-container',
                        swap: 'innerHTML'
                    }).then(() => {
                        const modal = document.getElementById('booking-receipt-modal');
                        if (modal && typeof modal.showModal === 'function') {
                            modal.showModal();
                        }
                    });
                }

                // Reset form to default state for next customer
                this.reset();

            } else {
                throw new Error(result.error || 'Booking creation failed');
            }

        } catch (error) {
            console.error('Booking Error:', error);
            const errorEvent = new CustomEvent('showToast', {
                detail: { message: error.message || 'Failed to process booking. Please try again.', level: 'error' }
            });
            document.body.dispatchEvent(errorEvent);
        } finally {
            submitBtn.disabled = false;
            submitBtn.innerHTML = originalText;
        }
    }

    reset() {
        console.log('Resetting POS to default state...');

        // Reset Logic
        this.guestForm.reset();
        this.carSelector.reset();

        if (this.datePicker) {
            this.datePicker.reset();
        }

        // Clear State
        this.state = {
            step: 1,
            guest: {},
            dates: {},
            selectedCar: null
        };

        // Update UI
        this.updateSummary();
    }
}
