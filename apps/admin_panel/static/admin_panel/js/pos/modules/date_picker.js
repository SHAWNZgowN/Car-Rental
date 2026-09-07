export class POSDatePicker {
    constructor(posManager) {
        this.posManager = posManager;
        this.pickupFlatpickr = null;
        this.returnFlatpickr = null;
        this.blockedDates = [];
        this.carId = null;

        this.init();
        console.log('POS Date Picker Module Initialized');
    }

    init() {
        // Initialize Flatpickr on inputs
        const pickupInput = document.getElementById('pos-start-date');
        const returnInput = document.getElementById('pos-end-date');

        if (!pickupInput || !returnInput) {
            console.error('POS Date inputs not found');
            return;
        }

        const dateConfig = {
            minDate: "today",
            dateFormat: "Y-m-d",
            disableMobile: true,
            onChange: (selectedDates, dateStr, instance) => {
                this.handleDateChange(instance.element.id, selectedDates, dateStr);
            }
        };

        this.pickupFlatpickr = flatpickr(pickupInput, {
            ...dateConfig,
            onChange: (selectedDates, dateStr) => {
                // When pickup changes, update return minDate
                if (selectedDates.length > 0) {
                    const minReturn = new Date(selectedDates[0]);
                    // Only allow return on same day or later
                    this.returnFlatpickr.set('minDate', minReturn);

                    // If return is now before pickup, clear it
                    const currentReturn = this.returnFlatpickr.selectedDates[0];
                    if (currentReturn && currentReturn < selectedDates[0]) {
                        this.returnFlatpickr.clear();
                        this.posManager.updateDates(dateStr, null);
                    } else if (currentReturn) {
                        // Both valid
                        this.posManager.updateDates(dateStr, this.formatDate(currentReturn));
                    } else {
                        // Only pickup set
                        this.posManager.updateDates(dateStr, null);
                    }
                } else {
                    // Cleared
                    this.posManager.updateDates(null, null);
                }
            }
        });

        this.returnFlatpickr = flatpickr(returnInput, {
            ...dateConfig,
            onChange: (selectedDates, dateStr) => {
                const pickupDate = this.pickupFlatpickr.selectedDates[0];
                const pickupStr = pickupDate ? this.formatDate(pickupDate) : null;
                this.posManager.updateDates(pickupStr, dateStr);
            }
        });
    }

    formatDate(date) {
        const offset = date.getTimezoneOffset();
        const localDate = new Date(date.getTime() - (offset * 60 * 1000));
        return localDate.toISOString().split('T')[0];
    }

    async updateCar(carId) {
        this.carId = carId;
        if (!carId) {
            this.blockedDates = [];
            this.updateBlockedDates();
            return;
        }

        // Fetch occupied dates for this car
        try {
            // Using the existing bookings API
            const response = await fetch(`/bookings/api/occupied-dates/${carId}/`);
            const data = await response.json();

            if (data.success) {
                this.blockedDates = data.blocked_dates || [];
                console.log(`Loaded ${this.blockedDates.length} blocked dates for car ${carId}`);
            } else {
                console.error('Failed to load blocked dates:', data.error);
                this.blockedDates = [];
            }
        } catch (error) {
            console.error('Error fetching occupied dates:', error);
            this.blockedDates = [];
        }

        this.updateBlockedDates();
    }

    updateBlockedDates() {
        if (this.pickupFlatpickr) {
            this.pickupFlatpickr.set('disable', this.blockedDates);
        }
        if (this.returnFlatpickr) {
            this.returnFlatpickr.set('disable', this.blockedDates);
        }
    }

    reset() {
        if (this.pickupFlatpickr) {
            this.pickupFlatpickr.clear();
        }
        if (this.returnFlatpickr) {
            this.returnFlatpickr.clear();
        }
        this.blockedDates = [];
        this.carId = null;
    }
}
