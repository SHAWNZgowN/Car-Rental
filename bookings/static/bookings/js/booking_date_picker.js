// Booking Date Picker with Flatpickr
// Handles date selection with occupied date disabling for car rentals

if (typeof window.BookingDatePicker === 'undefined') {
    window.BookingDatePicker = {
        carId: null,
        occupiedDates: [],
        blockedDates: [],      // NEW: Individual blocked dates for Flatpickr
        blockedRanges: [],     // NEW: Booking ranges for tooltip display
        earliestAvailable: null, // NEW: First available date
        pickupFlatpickr: null,
        returnFlatpickr: null,
        activeBookingReturnDate: null,

        init(carId, activeBookingReturnDate = null) {
            console.log('Initializing Booking Date Picker for car:', carId);
            console.log('Active booking return date:', activeBookingReturnDate);
            this.carId = carId;
            this.activeBookingReturnDate = activeBookingReturnDate;

            // Fetch occupied dates first, then initialize Flatpickr
            this.fetchOccupiedDates().then(() => {
                this.initializeDatePickers();
            });
        },

        async fetchOccupiedDates() {
            try {
                const url = `/bookings/api/occupied-dates/${this.carId}/`;
                console.log('Fetching occupied dates from:', url);

                const response = await fetch(url);
                console.log('Response status:', response.status);

                const data = await response.json();
                console.log('Response data:', data);

                if (data.success) {
                    // NEW: Use blocked_dates array (individual dates)
                    this.blockedDates = data.blocked_dates || [];
                    this.blockedRanges = data.blocked_ranges || [];
                    this.earliestAvailable = data.earliest_available;

                    console.log('Blocked dates loaded:', this.blockedDates.length, 'days');
                    console.log('Blocked ranges:', this.blockedRanges.length, 'bookings');

                    // Legacy compatibility
                    this.occupiedDates = this.blockedRanges;
                } else {
                    console.error('Failed to fetch occupied dates:', data.error);
                    this.blockedDates = [];
                    this.blockedRanges = [];
                    this.occupiedDates = [];
                }
            } catch (error) {
                console.error('Error fetching occupied dates:', error);
                this.blockedDates = [];
                this.blockedRanges = [];
                this.occupiedDates = [];
            }
        },

        initializeDatePickers() {
            // Check if Flatpickr is loaded
            if (typeof flatpickr === 'undefined') {
                console.error('Flatpickr library not loaded! Please ensure it is included in base.html');
                return;
            }

            const pickupInput = document.getElementById('pickup-date-input');
            const returnInput = document.getElementById('return-date-input');

            if (!pickupInput || !returnInput) {
                console.error('Date inputs not found');
                return;
            }

            // Get Alpine.js component for state management (if Alpine is available)
            let alpineComponent = null;
            try {
                if (typeof Alpine !== 'undefined') {
                    alpineComponent = Alpine.$data(document.getElementById('step-1'));
                }
            } catch (e) {
                console.log('Alpine.js not available, continuing without it');
            }

            // NEW: Use blocked_dates directly (already individual dates from API)
            const disabledDates = this.blockedDates || [];
            console.log('Dates to disable in picker:', disabledDates.length);

            // Calculate minimum date based on backend "Serial Booking" logic
            let minDate;

            if (this.earliestAvailable) {
                // Backend provided the specific start date (Latest Booking Return + Buffer + 1)
                minDate = new Date(this.earliestAvailable);
                minDate.setHours(0, 0, 0, 0);
                console.log('Using Backend Earliest Available:', minDate.toISOString());
            } else if (this.activeBookingReturnDate) {
                // Fallback: If user has active rental
                minDate = new Date(this.activeBookingReturnDate);
                minDate.setDate(minDate.getDate() + 1);
                minDate.setHours(0, 0, 0, 0);
                console.log('User has active rental. Minimum pickup date:', minDate.toISOString());
            } else {
                // Fallback: Tomorrow
                minDate = new Date();
                minDate.setDate(minDate.getDate() + 1);
                minDate.setHours(0, 0, 0, 0);
            }

            // Initialize Pickup Date Flatpickr
            console.log('Initializing Flatpickr on pickup input...');
            console.log('Blocked dates to disable:', disabledDates.length);

            this.pickupFlatpickr = flatpickr(pickupInput, {
                dateFormat: 'Y-m-d',
                minDate: minDate,
                disable: disabledDates,  // Disable ALL blocked dates (full ranges)
                allowInput: true,  // Allow manual input
                disableMobile: true,
                onChange: (selectedDates, dateStr) => {
                    console.log('Pickup date selected:', dateStr);

                    // Update Alpine.js state
                    if (alpineComponent) {
                        alpineComponent.pickupDate = dateStr;
                    }

                    // Update return date minimum
                    if (selectedDates.length > 0) {
                        const minReturnDate = new Date(selectedDates[0]);
                        minReturnDate.setDate(minReturnDate.getDate() + 1);

                        this.returnFlatpickr.set('minDate', minReturnDate);

                        // Clear return date if it's before new pickup date
                        const currentReturn = this.returnFlatpickr.selectedDates[0];
                        if (currentReturn && currentReturn <= selectedDates[0]) {
                            this.returnFlatpickr.clear();
                            if (alpineComponent) {
                                alpineComponent.returnDate = '';
                            }
                        }
                    }

                    this.hideError();
                },
                onOpen: () => {
                    // Show tooltip with occupied dates
                    this.showOccupiedDateInfo(pickupInput);
                }
            });

            // Initialize Return Date Flatpickr
            console.log('Initializing Flatpickr on return input...');

            this.returnFlatpickr = flatpickr(returnInput, {
                dateFormat: 'Y-m-d',
                minDate: minDate,
                allowInput: true,  // Allow manual input
                disableMobile: true,
                // Return date only disables past dates and today, not occupied dates
                onChange: (selectedDates, dateStr) => {
                    console.log('Return date selected:', dateStr);

                    // Update Alpine.js state
                    if (alpineComponent) {
                        alpineComponent.returnDate = dateStr;
                    }
                }
            });

            console.log('Flatpickr date pickers initialized');
        },

        showOccupiedDateInfo(inputElement) {
            // Remove existing tooltip
            const existingTooltip = document.getElementById('occupied-dates-tooltip');
            if (existingTooltip) {
                existingTooltip.remove();
            }

            // Use blockedRanges for display (shows booking periods)
            if (!this.blockedRanges || this.blockedRanges.length === 0) return;

            // Create tooltip
            const tooltip = document.createElement('div');
            tooltip.id = 'occupied-dates-tooltip';
            tooltip.className = 'absolute z-50 bg-amber-50 border-2 border-amber-200 rounded-lg p-3 text-sm shadow-lg mt-2 max-w-xs';
            tooltip.style.top = `${inputElement.offsetHeight + 5}px`;
            tooltip.innerHTML = `
                <div class="flex items-start gap-2">
                    <i class="fas fa-info-circle text-amber-600 mt-0.5"></i>
                    <div>
                        <p class="font-semibold text-amber-800 mb-2">Unavailable Periods:</p>
                        <p class="text-xs text-amber-700 mb-2">This car is booked during:</p>
                        <ul class="space-y-1 text-amber-700 text-xs">
                            ${this.blockedRanges.slice(0, 5).map(range =>
                `<li>• ${this.formatDate(range.from)} - ${this.formatDate(range.to)}</li>`
            ).join('')}
                            ${this.blockedRanges.length > 5 ? `<li class="text-amber-600 font-medium">+ ${this.blockedRanges.length - 5} more periods</li>` : ''}
                        </ul>
                        ${this.earliestAvailable ? `<p class="text-xs text-green-700 mt-2 font-medium"><i class="fas fa-check-circle mr-1"></i>Available from: ${this.formatDate(this.earliestAvailable)}</p>` : ''}
                    </div>
                </div>
            `;

            // Position relative to input
            const container = inputElement.parentElement;
            container.style.position = 'relative';
            container.appendChild(tooltip);

            // Auto-remove after 8 seconds
            setTimeout(() => {
                if (tooltip && tooltip.parentElement) {
                    tooltip.remove();
                }
            }, 8000);
        },

        formatDate(dateStr) {
            const date = new Date(dateStr);
            return date.toLocaleDateString('en-US', {
                month: 'short',
                day: 'numeric',
                year: 'numeric'
            });
        },

        showError(message) {
            const errorDiv = document.getElementById('pickup-date-error');
            const errorText = document.getElementById('pickup-date-error-text');

            if (errorDiv && errorText) {
                errorText.textContent = message;
                errorDiv.style.display = 'flex';
            }
        },

        hideError() {
            const errorDiv = document.getElementById('pickup-date-error');
            if (errorDiv) {
                errorDiv.style.display = 'none';
            }
        },

        destroy() {
            // Clean up Flatpickr instances
            if (this.pickupFlatpickr) {
                this.pickupFlatpickr.destroy();
            }
            if (this.returnFlatpickr) {
                this.returnFlatpickr.destroy();
            }
        }
    };
}
