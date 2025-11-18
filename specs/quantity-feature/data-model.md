# Data Model Specification - Quantity Feature

## Overview
This document defines the data model changes required to implement the Car/CarInstance split, enabling multiple physical vehicle instances per car type.

---

## Current State Analysis

### Car Model (rentals/models.py)

#### Type-Level Fields (KEEP in Car model)
These fields describe the car type/model and apply to all instances:

- **Identity & Branding**
  - `name` - CharField(100) - Car model name
  - `brand` - CharField(50, choices) - Manufacturer
  - `image` - ImageField - Representative photo

- **Specifications**
  - `fuel_type` - CharField(50, choices) - Gasoline/Diesel
  - `transmission` - CharField(10, choices) - Manual/Automatic
  - `category` - CharField(20, choices) - Sedan/SUV/Truck/etc.
  - `seats` - PositiveIntegerField - Passenger capacity
  - `price` - DecimalField(7,2) - Daily rental rate (₱)

- **Inventory Management**
  - `quantity` - PositiveIntegerField - Number of physical vehicles

- **Driver Service Configuration**
  - `driver_available` - BooleanField - Whether driver service offered
  - `driver_price_per_day` - DecimalField(10,2) - Weekday driver rate
  - `driver_weekend_rate` - DecimalField(10,2) - Weekend driver rate
  - `max_driver_bookings` - PositiveIntegerField - Concurrent driver limit
  - `driver_notes` - TextField - Additional driver service info

- **Timestamps**
  - `created_at` - DateTimeField
  - `updated_at` - DateTimeField

#### Instance-Level Fields (MOVE to CarInstance model)
These fields vary per physical vehicle:

- `plate_number` - CharField(20, unique) - **MOVE** - Unique per vehicle
- `mileage` - PositiveIntegerField - **MOVE** - Changes per vehicle
- `status` - CharField(20, choices) - **MOVE** - Each vehicle has own availability

---

## New CarInstance Model

### Purpose
Represents an individual physical vehicle instance of a Car type. Each instance has its own:
- Unique plate number
- Current mileage
- Availability status
- Maintenance notes

### Model Definition

```python
# Location: rentals/models.py

class CarInstance(models.Model):
    """
    Represents an individual physical vehicle instance of a Car type.
    Each instance has its own plate number, status, and mileage.
    """
    
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        BOOKED = "booked", "Booked"
        IN_USE = "in_use", "In Use"
        MAINTENANCE = "maintenance", "Maintenance"
    
    # Foreign Key to Car type
    car = models.ForeignKey(
        Car, 
        on_delete=models.CASCADE, 
        related_name='instances',
        help_text="The car type this instance belongs to"
    )
    
    # Unique vehicle identifier
    plate_number = models.CharField(
        max_length=20, 
        unique=True,
        help_text="Unique vehicle plate number"
    )
    
    # Instance-specific status
    status = models.CharField(
        max_length=20, 
        choices=Status.choices, 
        default=Status.AVAILABLE
    )
    
    # Current mileage
    mileage = models.PositiveIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(1_000_000)],
        help_text="Current mileage in kilometers"
    )
    
    # Maintenance and operational notes
    notes = models.TextField(
        blank=True,
        help_text="Maintenance notes or other remarks"
    )
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['plate_number']
        verbose_name = 'Car Instance'
        verbose_name_plural = 'Car Instances'
        indexes = [
            models.Index(fields=['status'], name='rentals_carinstance_status_idx'),
            models.Index(fields=['car'], name='rentals_carinstance_car_idx'),
        ]
    
    def __str__(self):
        return f"{self.car.brand} {self.car.name} - {self.plate_number} ({self.get_status_display()})"
```

### Field Specifications

| Field | Type | Constraints | Purpose |
|-------|------|-------------|---------|
| `car` | ForeignKey | CASCADE, indexed | Links to Car type |
| `plate_number` | CharField(20) | UNIQUE, NOT NULL | Unique vehicle identifier |
| `status` | CharField(20) | Choices, default=AVAILABLE | Current availability |
| `mileage` | PositiveIntegerField | 0-1,000,000 | Current kilometers |
| `notes` | TextField | Blank=True | Maintenance/operation notes |
| `created_at` | DateTimeField | Auto | Creation timestamp |
| `updated_at` | DateTimeField | Auto | Last update timestamp |

### Status Values

- **AVAILABLE** - Ready to be booked
- **BOOKED** - Assigned to approved/paid booking
- **IN_USE** - Currently rented (picked up by customer)
- **MAINTENANCE** - Under repair/service (unavailable)

### Database Indexes

1. **status index** - Fast filtering of available vehicles
   - Used in: Availability queries, admin dashboards
   
2. **car_id index** - Fast FK lookups
   - Used in: Instance lists per car type, assignment queries

---

## Booking Model Changes

### New Field Addition

```python
# Location: bookings/models.py

class Booking(models.Model):
    # ... existing fields ...
    
    # Existing FK (type-level reference)
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    
    # NEW: Assigned vehicle instance (nullable)
    car_instance = models.ForeignKey(
        'rentals.CarInstance',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bookings',
        help_text="Specific vehicle assigned to this booking"
    )
    
    # ... rest of fields ...
```

### Field Relationships

```
Booking
├── car (ForeignKey) → Car [REQUIRED]
│   └── Purpose: Defines car type, pricing, specifications
│   └── Set at: Booking creation
│
└── car_instance (ForeignKey) → CarInstance [NULLABLE]
    └── Purpose: Identifies specific physical vehicle
    └── Set at: Booking approval or payment
    └── on_delete: SET_NULL (preserve booking history)
```

### Assignment Timing

| Booking Stage | car | car_instance |
|---------------|-----|--------------|
| **Created (PENDING)** | ✅ Set | ❌ NULL |
| **Approved/Paid** | ✅ Set | ✅ **Assigned** |
| **In Progress** | ✅ Set | ✅ Set |
| **Completed** | ✅ Set | ✅ Set (historical) |
| **Canceled** | ✅ Set | ❌ Cleared to NULL |

### Why SET_NULL on delete?

- Preserves booking history if vehicle instance is deleted
- Allows reporting on past bookings even if vehicle retired
- Prevents cascade deletion of bookings

---

## Data Relationships Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                         Car (Type)                              │
│  • Toyota Vios 2023                                            │
│  • Price: ₱1,500/day                                           │
│  • Quantity: 3                                                  │
└────────────────┬────────────────────────────────────────────────┘
                 │
                 │ (one-to-many)
                 │
      ┌──────────┴──────────┬──────────────┬──────────────┐
      │                     │              │              │
      ▼                     ▼              ▼              ▼
┌──────────────┐   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
│ CarInstance  │   │ CarInstance  │  │ CarInstance  │  │ CarInstance  │
│ ABC-1234     │   │ ABC-5678     │  │ ABC-9012     │  │ (future)     │
│ 15,000 km    │   │ 22,000 km    │  │ 8,000 km     │  │ (not created)│
│ AVAILABLE    │   │ BOOKED       │  │ MAINTENANCE  │  │              │
└──────┬───────┘   └──────┬───────┘  └──────────────┘  └──────────────┘
       │                  │
       │                  │
       │ (one-to-many)    │ (one-to-many)
       │                  │
       ▼                  ▼
  ┌──────────┐      ┌──────────┐
  │ Booking  │      │ Booking  │
  │ #1001    │      │ #1002    │
  │ COMPLETED│      │ APPROVED │
  └──────────┘      └──────────┘
```

---

## Migration Impact Summary

### Phase 1: Add CarInstance Model
- Creates `rentals_carinstance` table
- No data migration yet
- Fully reversible

### Phase 2: Add car_instance FK to Booking
- Adds nullable column to `bookings_booking`
- No data changes
- Fully reversible

### Phase 3: Backfill Data
- Creates CarInstance records from existing Car data
- Logic:
  - If `Car.plate_number` exists → Create 1 instance with that plate
  - If `Car.quantity > 1` → Create N instances with auto-generated plates
- Updates existing Booking records (if applicable)
- **Critical phase** - requires careful testing

---

## Constraints & Validations

### CarInstance Constraints
1. `plate_number` must be unique across all instances
2. `mileage` cannot be negative or exceed 1,000,000 km
3. `car` FK must reference valid Car
4. `status` must be one of 4 defined choices

### Business Rule Constraints
1. Cannot delete CarInstance if assigned to active booking (IN_USE/BOOKED status)
2. Cannot assign same instance to overlapping bookings
3. MAINTENANCE instances excluded from availability calculations
4. Assignment must use `select_for_update()` to prevent race conditions

---

## Backward Compatibility Notes

### During Migration Period
- Old code referencing `Car.plate_number` will still work (field exists)
- Old code referencing `Car.status` will still work (field exists)
- New code should reference `CarInstance.plate_number` and `CarInstance.status`

### After Field Cleanup (Section 14)
- `Car.plate_number` will be removed
- `Car.mileage` (per-vehicle) will be removed
- `Car.status` (per-vehicle) will be removed or repurposed
- Templates/views must be updated before cleanup migration

---

## Expected Record Counts

### Example: 10 Car types with varying quantities

```
Car: Toyota Vios (quantity=3)
  → CarInstance: ABC-1234, ABC-5678, ABC-9012

Car: Honda Civic (quantity=2)
  → CarInstance: XYZ-1111, XYZ-2222

Car: Ford Ranger (quantity=1)
  → CarInstance: DEF-9999

Total: 10 Cars → 6 CarInstances (in this example)
```

### Formula
```
Total CarInstances = SUM(Car.quantity) for all Cars
```

---

## Next Steps

1. Review and approve this data model specification
2. Proceed to `business-rules.md` for logic definitions
3. Proceed to `migration-strategy.md` for implementation plan
4. Implement migrations in Section 2
