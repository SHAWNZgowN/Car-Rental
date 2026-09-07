export class CarSelector {
    constructor(manager) {
        this.manager = manager;
        this.gridContainer = document.getElementById('pos-car-grid-container');
        this.selectedCarId = null;
    }

    checkAvailability(start, end) {
        // In a real implementation, this is handled by HTMX via the button click.
        // This method might be used for extra logic/cleanup.
        this.selectedCarId = null;
        this.manager.updateSelectedCar(null);
    }

    handleSelection(carElement) {
        // Deselect previous
        const previous = this.gridContainer.querySelector('.ring-blue-500');
        if (previous) {
            this.deselect(previous);
        }

        // Select new
        this.select(carElement);

        // Extract data
        const carData = {
            id: carElement.dataset.carId,
            name: carElement.dataset.carName,
            rate: carElement.dataset.carRate,
            img: carElement.dataset.carImg,
            category: carElement.dataset.carCategory
        };

        this.selectedCarId = carData.id;
        this.manager.updateSelectedCar(carData);
    }

    select(element) {
        element.classList.add('ring-2', 'ring-blue-500', 'bg-blue-50');
        element.classList.remove('border-gray-200');
        element.classList.add('border-blue-500');

        const checkmark = element.querySelector('.checkmark-overlay');
        checkmark.classList.remove('opacity-0', 'scale-0');
    }

    deselect(element) {
        element.classList.remove('ring-2', 'ring-blue-500', 'bg-blue-50');
        element.classList.add('border-gray-200');
        element.classList.remove('border-blue-500');

        const checkmark = element.querySelector('.checkmark-overlay');
        checkmark.classList.add('opacity-0', 'scale-0');
    }

    reset() {
        if (this.selectedCarId) {
            const selectedEl = this.gridContainer.querySelector(`[data-car-id="${this.selectedCarId}"]`);
            if (selectedEl) {
                this.deselect(selectedEl);
            }
        }
        this.selectedCarId = null;
    }
}
