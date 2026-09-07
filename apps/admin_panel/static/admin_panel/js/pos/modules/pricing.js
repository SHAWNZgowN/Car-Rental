export class PricingCalculator {
    constructor(manager) {
        this.manager = manager;
        this.breakdownContainer = document.getElementById('pos-pricing-breakdown');
    }

    calculate(state) {
        if (!state.selectedCar || !state.dates.start || !state.dates.end) {
            this.breakdownContainer.innerHTML = 'Pricing will appear here...';
            return;
        }

        this.breakdownContainer.innerHTML = '<span class="loading loading-spinner text-blue-500"></span> Calculating...';

        // Simulate network delay for effect (Mocking the HTMX call here for the JS preview)
        // In reality, this would trigger an htmx.ajax call

        setTimeout(() => {
            const start = new Date(state.dates.start);
            const end = new Date(state.dates.end);
            const diffTime = Math.abs(end - start);
            const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));
            const rate = parseFloat(state.selectedCar.rate);
            const total = diffDays * rate;

            this.breakdownContainer.innerHTML = `
                <div class="w-full space-y-2 text-sm text-gray-600">
                    <div class="flex justify-between">
                        <span>Rate per day</span>
                        <span>₱${rate.toLocaleString()}</span>
                    </div>
                    <div class="flex justify-between">
                        <span>Duration</span>
                        <span>${diffDays} Days</span>
                    </div>
                    <div class="border-t border-gray-200 pt-2 flex justify-between font-bold text-lg text-gray-900">
                        <span>Total Due</span>
                        <span>₱${total.toLocaleString()}</span>
                    </div>
                </div>
            `;
        }, 600);
    }
}
