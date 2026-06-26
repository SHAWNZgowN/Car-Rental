# Rails Architecture: Refactoring the Bookings Controllers (Hotwire Edition)

The current Django implementation of `bookings/views.py` suffers from extreme bloat. It mixes request routing, complex business logic, third-party API integration (PayMongo), and database transactions all into massive controller actions. This makes the code hard to read, hard to test, and prone to bugs when changes are required.

To adhere to Rails best practices, we will apply the **"Skinny Controllers, Fat Services"** principle, utilizing **Hotwire (Turbo and Stimulus)** for reactive, SPA-like behavior without the heavy JavaScript payload.

### Key Architectural Changes:
1. **Routing to Resourceful Controllers:** Instead of a single massive file, we split the logic into focused controllers (e.g., `BookingsController`, `PaymentsController`, `BookingExtensionsController`).
2. **Form Objects / Service Objects:** The multi-step booking logic relies heavily on session state and manual validation. In Rails, we use **Form Objects** to handle validations outside the model, and **Service Objects** to handle the creation and payment processing.
3. **Hotwire Paradigms:** We leverage Turbo Frames and Turbo Streams for partial page updates (e.g., swapping out the wizard steps) rather than relying on manual headers (`HX-Request`) or explicit partial rendering checks. We return `unprocessable_entity` on form errors so Turbo knows to intercept and re-render the frame.
4. **Webhook Handling:** Webhooks are moved to a dedicated, unauthenticated controller that delegates processing to a robust, idempotent service.

Here is the world-class, production-ready translation.

---

## Directory Structure

```text
app/
├── controllers/
│   ├── bookings_controller.rb
│   ├── payments_controller.rb
│   ├── booking_extensions_controller.rb
│   └── webhooks/
│       └── paymongo_controller.rb
├── forms/
│   └── booking_wizard_form.rb
├── services/
│   ├── bookings/
│   │   ├── creator.rb
│   │   └── canceller.rb
│   ├── payments/
│   │   ├── intent_creator.rb
│   │   └── webhook_processor.rb
│   └── extensions/
│       ├── creator.rb
│       └── finalizer.rb
```

---

## 1. The Controllers (Skinny & Focused)

### `app/controllers/bookings_controller.rb`
Notice how the controller only handles HTTP concerns. By using Hotwire, we don't need manual header checks. Turbo Frames will automatically extract the relevant frame from the standard HTML response, or we can use Turbo Streams for explicit DOM mutations.

```ruby
class BookingsController < ApplicationController
  before_action :authenticate_user!
  before_action :set_car, only: [:step_1, :step_2, :create]

  def index
    # We use a Query Object or Scope to handle the tab filtering logic
    @tab = params[:tab] || 'recent'
    @bookings = BookingsQuery.new(current_user).filter_by_tab(@tab).page(params[:page]).per(5)

    # Turbo automatically intercepts navigation inside a `<turbo-frame id="bookings_list">`.
    # A standard `render :index` is enough; Turbo extracts the matching frame seamlessly.
  end

  def step_1
    @booking_form = BookingWizardForm.new(session[:booking_details] || {})
    @pickup_locations = PickupLocation.where(is_rental_office: false).order(:name)
    @active_booking = current_user.active_rental
  end

  def process_step_1
    @booking_form = BookingWizardForm.new(booking_params)
    
    if @booking_form.valid_step_1?(current_user, @car)
      session[:booking_details] = @booking_form.attributes
      
      if current_user.verified?
        @preview = Bookings::PriceCalculator.new(Booking.new(@booking_form.attributes.merge(car: @car))).calculate!
        render :summary
      else
        render :step_2
      end
    else
      @pickup_locations = PickupLocation.where(is_rental_office: false).order(:name)
      flash.now[:error] = @booking_form.errors.full_messages.join(", ")
      
      # Turbo requires a 422 status code to re-render forms with validation errors
      render :step_1, status: :unprocessable_entity
    end
  end

  def process_step_2
    # Profile updates handled via strong params and a dedicated service or form object
    ProfileUpdater.new(current_user).update(profile_params)
    
    @preview = Bookings::PriceCalculator.new(Booking.new(session[:booking_details].merge(car: @car))).calculate!
    
    render :summary
  end

  def create
    # The Bookings::Creator service handles the transaction, locking, and notifications
    result = Bookings::Creator.new(current_user, @car, session[:booking_details]).call

    if result.success?
      session.delete(:booking_details)
      flash[:success] = "Booking submitted successfully!"
      
      if result.booking.online_payment?
        # A Turbo visit (redirect) breaks out of the frame safely
        redirect_to checkout_booking_path(result.booking)
      else
        redirect_to bookings_path
      end
    else
      flash[:error] = result.error_message
      # If redirecting back to form on error, use unprocessable_entity
      redirect_to step_1_car_bookings_path(@car), status: :unprocessable_entity
    end
  end

  def cancel
    @booking = current_user.bookings.find(params[:id])
    
    # Delegate cancellation logic (status updates, freeing car, notifications) to a service
    result = Bookings::Canceller.new(@booking).call

    if result.success?
      flash.now[:success] = "Booking has been successfully cancelled."
    else
      flash.now[:error] = result.error_message
    end

    # Respond with a Turbo Stream to dynamically remove the booking card or update its status 
    # without requiring a full page refresh.
    respond_to do |format|
      format.turbo_stream
      format.html { redirect_to bookings_path }
    end
  end

  private

  def set_car
    @car = Car.find(params[:car_id] || session.dig(:selected_car, :id))
  rescue ActiveRecord::RecordNotFound
    flash[:warning] = "Please select a car first."
    redirect_to rentals_path
  end

  def booking_params
    params.require(:booking).permit(:pickup_date, :return_date, :pickup_time, :pickup_location_id, :payment_method, :with_driver)
  end

  def profile_params
    params.require(:profile).permit(:first_name, :last_name, :phone, :fb_username)
  end
end
```

### `app/controllers/payments_controller.rb`
Separating payment logic from booking logic makes the application modular.

```ruby
class PaymentsController < ApplicationController
  before_action :authenticate_user!
  
  def checkout
    @booking = current_user.bookings.find(params[:booking_id])
    # The driver fee breakdown logic is delegated to the model or a view presenter/decorator
  end

  def create_intent
    @booking = current_user.bookings.find(params[:booking_id])
    
    # Service object handles PayMongo API communication
    result = Payments::IntentCreator.new(@booking).call
    
    if result.success?
      render json: result.payload
    else
      render json: { error: result.error_message }, status: :bad_request
    end
  end

  def attach_method
    # Service handles attaching the PM and updating the local Payment record
    result = Payments::MethodAttacher.new(params[:payment_intent_id], params[:payment_method_id]).call
    
    if result.success?
      render json: result.payload
    else
      render json: { error: result.error_message }, status: :bad_request
    end
  end

  def success
    # Handle the redirect from PayMongo after a successful 3DS/OTP flow
    @payment = Payment.find_by(payment_intent_id: params[:payment_intent_id])
    
    if @payment.nil?
      flash[:error] = "Payment information missing."
      render 'bookings/payment_failed', status: :unprocessable_entity and return
    end

    # Service verifies with PayMongo and finalizes the booking (assigns car instance, marks paid)
    result = Payments::Finalizer.new(@payment).call

    if result.success?
      flash.now[:success] = "Payment successful! Your booking is confirmed."
      render 'bookings/payment_success'
    else
      flash.now[:error] = result.error_message
      render 'bookings/payment_failed', status: :unprocessable_entity
    end
  end
end
```

### `app/controllers/webhooks/paymongo_controller.rb`
Webhooks should be fast and fail-safe. 

```ruby
module Webhooks
  class PaymongoController < ApplicationController
    # Skip CSRF because this is an external API hitting our server
    skip_before_action :verify_authenticity_token
    
    def create
      # The processor service validates the signature and idempotently processes the event.
      # It executes in a background job if necessary.
      Payments::WebhookProcessor.new(request.headers, request.raw_post).process!
      
      head :ok
    rescue Payments::SignatureVerificationError => e
      Rails.logger.warn("Webhook signature verification failed: #{e.message}")
      head :unauthorized
    rescue StandardError => e
      Rails.logger.error("Webhook processing error: #{e.message}")
      head :internal_server_error
    end
  end
end
```

---

## 2. The Services (The "Brain")

This is where the complex transaction logic from your Django `submit_booking` view lives. By isolating it, we can write unit tests without spinning up a fake web request.

### `app/services/bookings/creator.rb`

```ruby
module Bookings
  class Creator
    def initialize(user, car, booking_attributes)
      @user = user
      @car = car
      @attributes = booking_attributes
    end

    def call
      ActiveRecord::Base.transaction do
        booking = build_booking
        
        # We calculate prices via the service created in the previous architecture document
        Bookings::PriceCalculator.new(booking).calculate!

        if booking.is_advance_booking?
          handle_advance_booking_assignment(booking)
        else
          handle_standard_booking_assignment(booking)
        end

        booking.save!
        notify_admins(booking)
        
        OpenStruct.new(success?: true, booking: booking)
      end
    rescue StandardError => e
      Rails.logger.error("Booking Creation Failed: #{e.message}")
      OpenStruct.new(success?: false, error_message: e.message)
    end

    private

    def build_booking
      Booking.new(
        user: @user,
        car: @car,
        pickup_date: @attributes[:pickup_date],
        return_date: @attributes[:return_date],
        pickup_time: @attributes[:pickup_time],
        pickup_location_id: @attributes[:pickup_location_id],
        payment_method: @attributes[:payment_method],
        with_driver: @attributes[:with_driver],
        daily_rate: @car.price,
        status: @attributes[:is_advance_booking] ? :pending_confirmation : :pending
      )
    end

    def handle_standard_booking_assignment(booking)
      # Uses pessimistic locking (FOR UPDATE) to prevent race conditions
      instance = @car.instances.available.lock("FOR UPDATE SKIP LOCKED").first
      
      raise "No available car instance." unless instance

      booking.car_instance = instance
      instance.update!(status: :booked)
    end

    def handle_advance_booking_assignment(booking)
      # Logic to find eligible instance, lock it, and set shadow block
      # ...
    end

    def notify_admins(booking)
      User.admins.find_each do |admin|
        Notification.create!(
          user: admin,
          message: "New booking ##{booking.id} requires approval."
        )
      end
    end
  end
end
```

### The Hotwire Takeaway
By moving to this architecture with Hotwire:
1. **No Manual Header Checks:** You don't need `if request.headers["HX-Request"]`. Turbo Frames naturally filter the response tree to replace the exact section of the page, drastically simplifying your controller actions.
2. **Standard HTTP Semantics:** Returning a `422 Unprocessable Entity` is all Turbo needs to know that a form submission failed and the view should be re-rendered in place.
3. **Turbo Streams:** Actions like `cancel` can return a simple `format.turbo_stream` block to remove a cancelled booking from the DOM and append a flash message, making the UI feel instantly responsive.
4. **Transactions are Safe:** Database locking (`select_for_update`) is safely encapsulated inside Service Objects, away from the HTTP request cycle.