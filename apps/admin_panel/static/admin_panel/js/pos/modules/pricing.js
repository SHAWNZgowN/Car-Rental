export class PricingCalculator {
  constructor(manager) {
    this.manager = manager;
    this.breakdownContainer = document.getElementById('pos-pricing-breakdown');
  }

  async calculate(state) {
    if (!this.breakdownContainer) return;
    if (!state.selectedCar || !state.dates.start || !state.dates.end) {
      this.breakdownContainer.innerHTML = 'Pricing will appear here...';
      return;
    }

    this.breakdownContainer.innerHTML =
      '<span class="loading loading-spinner text-blue-500"></span> Calculating...';

    const withDriver = document.getElementById('pos-with-driver-toggle')?.checked || false;
    const params = new URLSearchParams({
      car_id: state.selectedCar.id,
      start_date: state.dates.start,
      end_date: state.dates.end,
      with_driver: withDriver ? 'true' : 'false',
    });

    try {
      const response = await fetch(`/admin_panel/pos/calculate/?${params.toString()}`);
      if (!response.ok) throw new Error('Failed to calculate pricing');
      this.breakdownContainer.innerHTML = await response.text();
    } catch {
      this.breakdownContainer.innerHTML =
        '<span class="text-red-400">Unable to calculate pricing</span>';
    }
  }
}
