export class GuestForm {
    constructor(manager) {
        this.manager = manager;
        this.form = document.getElementById('pos-guest-form');
        this.startDateInput = document.getElementById('pos-start-date');
        this.endDateInput = document.getElementById('pos-end-date');
        this.checkBtn = document.getElementById('pos-check-availability-btn');
        this.driverToggle = document.getElementById('pos-with-driver-toggle');
        this.driverSelect = document.getElementById('pos-driver-select');

        this.init();
    }

    init() {
        this.checkBtn.addEventListener('click', () => this.handleCheck());

        // With Driver Toggle logic
        if (this.driverToggle) {
            this.driverToggle.addEventListener('change', (e) => this.handleDriverToggle(e));
        }

        // Driver Selection Change
        if (this.driverSelect) {
            this.driverSelect.addEventListener('change', (e) => this.handleDriverSelection(e));
        }

        // Listen for date changes to update summary and check driver availability
        [this.startDateInput, this.endDateInput].forEach(input => {
            input.addEventListener('change', () => {
                const start = this.startDateInput.value;
                const end = this.endDateInput.value;
                if (start && end) {
                    this.manager.updateDates(start, end);
                    // Update summary display text
                    document.getElementById('pos-summary-pickup').textContent = new Date(start).toLocaleDateString();
                    document.getElementById('pos-summary-return').textContent = new Date(end).toLocaleDateString();

                    // Calculate duration
                    const days = Math.ceil((new Date(end) - new Date(start)) / (1000 * 60 * 60 * 24));
                    document.getElementById('pos-summary-duration').textContent = `${days} day${days > 1 ? 's' : ''}`;

                    // Always check driver availability when dates change
                    // This ensures checkbox is enabled/disabled based on availability
                    this.checkDriverAvailability(start, end);
                }
            });
        });

        // Real-time validation for guest inputs
        const guestInputs = ['pos-guest-name', 'pos-guest-phone'];
        guestInputs.forEach(id => {
            const el = document.getElementById(id);
            if (el) {
                el.addEventListener('input', () => this.manager.updateSubmitButton());
            }
        });
    }

    handleDriverToggle(event) {
        const driverSection = document.getElementById('pos-driver-selection');
        const driverWarning = document.getElementById('pos-driver-warning');
        const summaryDriverInfo = document.getElementById('pos-summary-driver-info');

        if (event.target.checked) {
            // Check if dates are selected
            const start = this.startDateInput.value;
            const end = this.endDateInput.value;

            if (start && end) {
                this.checkDriverAvailability(start, end);
            } else {
                // No dates selected, show dropdown anyway
                driverSection.classList.remove('hidden');
                if (driverWarning) driverWarning.classList.add('hidden');
            }

            // Update submit button validation
            this.manager.updateSubmitButton();
        } else {
            // Hide driver section and warning
            driverSection.classList.add('hidden');
            if (driverWarning) driverWarning.classList.add('hidden');
            if (summaryDriverInfo) summaryDriverInfo.classList.add('hidden');

            // Clear driver selection
            if (this.driverSelect) this.driverSelect.value = '';

            // Update submit button validation
            this.manager.updateSubmitButton();
        }
    }

    handleDriverSelection(event) {
        const selectedOption = event.target.selectedOptions[0];
        const driverName = selectedOption ? selectedOption.dataset.driverName : null;
        const summaryDriverInfo = document.getElementById('pos-summary-driver-info');
        const summaryDriverName = document.getElementById('pos-summary-driver-name');

        if (driverName && summaryDriverInfo && summaryDriverName) {
            summaryDriverName.textContent = driverName;
            summaryDriverInfo.classList.remove('hidden');
        } else if (summaryDriverInfo) {
            summaryDriverInfo.classList.add('hidden');
        }

        // Update submit button validation
        this.manager.updateSubmitButton();
    }

    checkDriverAvailability(startDate, endDate) {
        // Fetch available drivers for the date range
        const url = `/admin_panel/pos/drivers/?start_date=${startDate}&end_date=${endDate}`;

        fetch(url)
            .then(response => response.text())
            .then(html => {
                const driverSection = document.getElementById('pos-driver-selection');
                const driverWarning = document.getElementById('pos-driver-warning');
                const driverSelect = this.driverSelect;
                const driverToggle = this.driverToggle;
                const driverToggleLabel = driverToggle?.closest('label');

                // Parse the HTML to count available drivers
                const tempDiv = document.createElement('div');
                tempDiv.innerHTML = html;
                const options = tempDiv.querySelectorAll('option:not([disabled])');
                const hasDrivers = options.length > 0;

                if (hasDrivers) {
                    // Drivers available - enable the checkbox
                    if (driverToggle) {
                        driverToggle.disabled = false;
                        if (driverToggleLabel) {
                            driverToggleLabel.classList.remove('opacity-50', 'cursor-not-allowed');
                            driverToggleLabel.classList.add('cursor-pointer');
                        }
                    }

                    // Update select options with fetched data
                    if (driverSelect) {
                        driverSelect.innerHTML = html;
                    }

                    // Show dropdown only if checkbox is checked
                    if (driverToggle?.checked) {
                        driverSection.classList.remove('hidden');
                    }
                    if (driverWarning) driverWarning.classList.add('hidden');
                } else {
                    // No drivers available - disable the checkbox
                    if (driverToggle) {
                        driverToggle.checked = false;
                        driverToggle.disabled = true;
                        if (driverToggleLabel) {
                            driverToggleLabel.classList.add('opacity-50', 'cursor-not-allowed');
                            driverToggleLabel.classList.remove('cursor-pointer');
                        }
                    }

                    // Hide dropdown and show warning
                    driverSection.classList.add('hidden');
                    if (driverWarning) driverWarning.classList.remove('hidden');

                    // Hide driver info from summary
                    const summaryDriverInfo = document.getElementById('pos-summary-driver-info');
                    if (summaryDriverInfo) summaryDriverInfo.classList.add('hidden');
                }

                // Update submit button validation
                this.manager.updateSubmitButton();
            })
            .catch(error => {
                console.error('Error fetching drivers:', error);
            });
    }

    handleCheck() {
        const start = this.startDateInput.value;
        const end = this.endDateInput.value;

        if (!start || !end) {
            alert('Please select both pickup and return dates.');
            return;
        }

        // Visual transition: Enable the car selection panel
        const carPanel = document.getElementById('pos-car-selection');
        carPanel.classList.remove('opacity-50', 'pointer-events-none');
        document.getElementById('pos-car-status').textContent = 'Live Availability';
        document.getElementById('pos-car-status').classList.add('text-green-500');
        document.getElementById('pos-car-status').classList.remove('text-gray-400');
    }

    validate() {
        const requiredIds = ['pos-guest-name', 'pos-guest-phone'];
        let isValid = true;

        requiredIds.forEach(id => {
            const el = document.getElementById(id);
            if (!el.value.trim()) {
                el.classList.add('input-error');
                isValid = false;
            } else {
                el.classList.remove('input-error');
            }
        });

        return isValid;
    }

    checkValidity() {
        // Silent check for button state
        const requiredIds = ['pos-guest-name', 'pos-guest-phone'];
        return requiredIds.every(id => {
            const el = document.getElementById(id);
            return el && el.value.trim().length > 0;
        });
    }

    getData() {
        return {
            guestName: document.getElementById('pos-guest-name').value.trim(),
            contactNumber: document.getElementById('pos-guest-phone').value.trim(),
            licenseNumber: document.getElementById('pos-guest-license').value.trim(),
            facebookLink: document.getElementById('pos-guest-facebook').value.trim(),
            pickupTime: document.getElementById('pos-pickup-time').value
        };
    }

    reset() {
        // Clear text inputs
        const ids = ['pos-guest-name', 'pos-guest-phone', 'pos-guest-license', 'pos-guest-facebook'];
        ids.forEach(id => {
            const el = document.getElementById(id);
            if (el) {
                el.value = '';
                el.classList.remove('input-error');
            }
        });

        // Reset dates
        if (this.startDateInput) this.startDateInput.value = '';
        if (this.endDateInput) this.endDateInput.value = '';

        // Reset driver toggle
        if (this.driverToggle) {
            this.driverToggle.checked = false;
            this.driverToggle.disabled = true;
            this.handleDriverToggle({ target: { checked: false } });
        }

        // Disable car panel (visual reset)
        const carPanel = document.getElementById('pos-car-selection');
        if (carPanel) carPanel.classList.add('opacity-50', 'pointer-events-none');

        const carStatus = document.getElementById('pos-car-status');
        if (carStatus) {
            carStatus.textContent = 'Enter dates first';
            carStatus.classList.remove('text-green-500');
            carStatus.classList.add('text-gray-400');
        }
    }
}
