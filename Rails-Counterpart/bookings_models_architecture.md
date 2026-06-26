# Rails Architecture: Refactoring the Bookings Domain

Look, as we discussed, the Django implementation had a classic "God Model" problem. In a monolithic Rails application, if you jam all your business logic, fee calculations, and state transitions into Active Record callbacks, you're going to create a system that is impossible to test, maintain, or scale. 

To do this right in Rails, we adhere strictly to **Skinny Models, Fat Services**. We use **ActiveRecord** strictly for associations, validations, and state definition (Enums). We extract shared behaviors into **Concerns** (DRY principle), and we push complex business logic like pricing and validation into **Service Objects**.

Here is the world-class, production-ready translation of your `bookings` app into a Rails monolith.

## Directory Structure

```text
app/
├── models/
│   ├── booking.rb
│   ├── payment.rb
│   ├── pickup_location.rb
│   ├── penalty.rb
│   ├── booking_extension.rb
│   ├── advance_booking_request.rb
│   └── concerns/
│       ├── booking_extendable.rb
│       └── walk_in_customer.rb
└── services/
    └── bookings/
        ├── price_calculator.rb
        └── extension_validator.rb
```

---

## 1. Core Models

### `app/models/booking.rb`
Notice how clean this is. No massive `before_save` hooks calculating prices. Just pure data definition, state, and relationships.

```ruby
class Booking < ApplicationRecord
  include WalkInCustomer
  include BookingExtendable

  # --- Associations ---
  belongs_to :user, optional: true
  belongs_to :car
  belongs_to :car_instance, optional: true
  belongs_to :pickup_location, optional: true
  belongs_to :driver, optional: true
  
  # Self-referential and specialized associations
  belongs_to :declined_by, class_name: 'User', optional: true
  belongs_to :processed_by, class_name: 'User', optional: true
  belongs_to :blocks_car_instance, class_name: 'CarInstance', optional: true
  belongs_to :conflicting_with_active_booking, class_name: 'Booking', optional: true

  has_one :payment, dependent: :destroy
  has_one :advance_request, class_name: 'AdvanceBookingRequest', dependent: :destroy
  has_many :penalties, dependent: :destroy
  has_many :extensions, class_name: 'BookingExtension', dependent: :destroy

  # --- Enums ---
  enum status: {
    pending: "pending",
    approved: "approved",
    canceled: "canceled",
    declined: "declined",
    completed: "completed",
    paid: "paid",
    unpaid: "unpaid",
    penalty: "penalty",
    pending_confirmation: "pending_confirmation"
  }

  enum payment_method: {
    online_payment: "online payment",
    counter_payment: "counter_payment"
  }

  enum penalty_status: {
    none_status: "none", # 'none' is a reserved word in Ruby/Rails in some contexts, suffixing is safer
    unpaid: "unpaid",
    paid: "paid"
  }, _prefix: :penalty

  # --- Validations ---
  validates :pickup_date, :return_date, :payment_method, :daily_rate, presence: true
  validates :number_of_days, numericality: { greater_than: 0 }
  
  # Only validate driver availability via a custom validator or service, 
  # NOT tightly coupled in the model lifecycle.

  # --- Instance Methods ---
  def action_date
    case status
    when "paid"
      payment&.created_at || updated_at
    when "completed", "canceled"
      updated_at
    when "penalty"
      penalties.order(created_at: :desc).first&.created_at || updated_at
    when "declined"
      declined_at || updated_at
    else
      created_at
    end
  end
end
```

### `app/models/payment.rb`
```ruby
class Payment < ApplicationRecord
  belongs_to :booking

  enum status: {
    pending: 'pending',
    processing: 'processing',
    succeeded: 'succeeded',
    failed: 'failed',
    cancelled: 'cancelled',
    awaiting_next_action: 'awaiting_next_action',
    awaiting_payment_method: 'awaiting_payment_method'
  }

  validates :amount, presence: true, numericality: { greater_than_or_equal_to: 0 }
  validates :payment_intent_id, presence: true, uniqueness: true

  # Automatically generate receipt number before validation on create
  before_validation :generate_receipt_number, on: :create

  private

  def generate_receipt_number
    self.receipt_number ||= SecureRandom.uuid
  end
end
```

### `app/models/pickup_location.rb`
```ruby
class PickupLocation < ApplicationRecord
  validates :name, presence: true, uniqueness: true

  # Rails alternative to Django's UniqueConstraint on a boolean
  validates :is_rental_office, uniqueness: { conditions: -> { where(is_rental_office: true) } }, if: :is_rental_office?

  before_save :ensure_single_rental_office, if: -> { is_rental_office_changed?(to: true) }

  def self.rental_office
    find_by(is_rental_office: true)
  end

  private

  def ensure_single_rental_office
    PickupLocation.where.not(id: id).update_all(is_rental_office: false)
  end
end
```

### `app/models/booking_extension.rb`
```ruby
class BookingExtension < ApplicationRecord
  belongs_to :booking

  enum status: {
    pending: "pending",
    reserved: "reserved",
    paid: "paid",
    failed: "failed",
    cancelled: "cancelled"
  }

  validates :previous_return_date, :new_return_date, presence: true
  before_validation :generate_receipt_number, on: :create

  def mark_paid!(intent_id = nil)
    update!(
      status: :paid,
      payment_intent_id: intent_id || payment_intent_id,
      reserved_until: nil
    )
  end

  def reservation_expired?
    reserved? && reserved_until.present? && Time.current > reserved_until
  end

  private

  def generate_receipt_number
    self.receipt_number ||= SecureRandom.uuid
  end
end
```

---

## 2. Concerns (Modularization & DRY)

### `app/models/concerns/walk_in_customer.rb`
We isolate the walk-in logic. This keeps the `Booking` model clean and explicitly documents which fields and methods belong to the Walk-In domain.

```ruby
module WalkInCustomer
  extend ActiveSupport::Concern

  included do
    # Any scopes related to walk-ins can go here
    scope :walk_ins, -> { where(user_id: nil) }
  end

  def walk_in?
    user_id.nil?
  end

  def customer_display_name
    return user.full_name.presence || user.username if user.present?
    guest_name.presence || "Walk-in Guest"
  end

  def customer_contact
    return user.email if user.present?
    guest_contact.presence || "—"
  end
end
```

### `app/models/concerns/booking_extendable.rb`
Extracting the complex extension checks. While some of this could go into a Service, keeping read-only state checks in a Concern is a valid Rails pattern.

```ruby
module BookingExtendable
  extend ActiveSupport::Concern

  def can_extend?
    return false unless paid? && car_instance&.in_use?
    return false if user_has_future_bookings?
    return false if shadow_locked_by_advance_booking?

    true
  end

  def extension_info
    # We delegate complex logic to our dedicated Service Object
    # to avoid muddying the model with external dependencies (like Turnaround Hours settings)
    Bookings::ExtensionValidator.new(self).analyze
  end

  private

  def user_has_future_bookings?
    Booking.where(user: user)
           .where('pickup_date > ?', return_date)
           .where(status: [:pending, :approved, :paid])
           .exists?
  end

  def shadow_locked_by_advance_booking?
    Booking.where(blocks_car_instance: car_instance)
           .where('pickup_date <= ?', return_date + 30.days)
           .where(status: [:pending_confirmation, :pending, :approved])
           .where.not(id: id)
           .exists?
  end
end
```

---

## 3. Service Objects (The "Brain")

This is the most critical fix. In your Django code, `save()` recalculates money and queries driver counts. That is a massive violation of the Single Responsibility Principle. In Rails, we use a Service Object to calculate and build the booking before saving.

### `app/services/bookings/price_calculator.rb`
```ruby
module Bookings
  class PriceCalculator
    CONVENIENCE_FEE_RATE = BigDecimal('0.026')

    def initialize(booking)
      @booking = booking
    end

    def calculate!
      calculate_totals
      @booking
    end

    private

    def calculate_totals
      @booking.total_price = (@booking.daily_rate * @booking.number_of_days).round(2)
      @booking.driver_fee = calculate_driver_fee
      @booking.convenience_fee = calculate_convenience_fee
      @booking.grand_total = (@booking.total_price + @booking.driver_fee + @booking.convenience_fee).round(2)
    end

    def calculate_driver_fee
      return BigDecimal('0.0') unless @booking.with_driver?
      
      # NOTE: In a real scenario, we'd throw an error or handle invalid state here if a driver isn't available,
      # but ideally that validation happens BEFORE we calculate pricing.
      
      weekdays, weekends = count_days
      driver_weekday_rate = @booking.car.driver_price_per_day || BigDecimal('1500.0')
      driver_weekend_rate = @booking.car.driver_weekend_rate || BigDecimal('2000.0')

      ((weekdays * driver_weekday_rate) + (weekends * driver_weekend_rate)).round(2)
    end

    def calculate_convenience_fee
      return BigDecimal('0.0') unless @booking.online_payment?

      base_for_fee = @booking.total_price + @booking.driver_fee
      (base_for_fee * CONVENIENCE_FEE_RATE).round(2)
    end

    def count_days
      weekdays = 0
      weekends = 0

      return [0, 0] unless @booking.pickup_date && @booking.return_date

      (@booking.pickup_date..(@booking.return_date - 1.day)).each do |date|
        if date.saturday? || date.sunday?
          weekends += 1
        else
          weekdays += 1
        end
      end

      [weekdays, weekends]
    end
  end
end
```

### Usage of the Service
Instead of relying on an implicit `save` override, your Rails Controller (or a `BookingCreator` service) would explicitly do this:

```ruby
# In a controller or higher-level service:
booking = Booking.new(booking_params)

# Validate inventory and driver availability...
# Bookings::AvailabilityValidator.new(booking).validate!

# Calculate the financials strictly in memory
Bookings::PriceCalculator.new(booking).calculate!

# Then, and only then, hit the database
booking.save!
```

### The Takeaway
By breaking this down into Models, Concerns, and Services, we achieve a highly robust architecture. 
1. The **Models** are completely isolated from complex date-math and external app dependencies.
2. The **Concerns** make the codebase DRY and logically grouped.
3. The **Service Objects** make testing your financial math trivial—you no longer have to mock the database or bypass validations just to test if a weekend driver fee calculates correctly. It's pure Ruby logic. 

That is how you build reliable software.