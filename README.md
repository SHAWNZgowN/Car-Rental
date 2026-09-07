# Car Rental System

A modern, full-featured Car Rental management system built with Django and Tailwind CSS. This application handles vehicle rentals, booking management, user authentication, and payments via PayMongo.

## 🚀 Features

- **User Booking Flow**: Seamless car booking experience for customers.
- **Admin POS**: Point-of-Sale system for administrative tasks and walk-in bookings.
- **Inventory Management**: Track car availability and status.
- **Payment Integration**: Secure payments powered by PayMongo.
- **Cloud Storage**: Media assets managed via Cloudinary.
- **Modern UI**: Responsive design using Tailwind CSS.

## 🛠 Tech Stack

- **Backend**: Python 3.13, Django 5.2.8
- **Frontend**: Tailwind CSS, HTMX, Alpine.js
- **Database**: PostgreSQL (Neon DB)
- **Storage**: Cloudinary
- **Authentication**: Django Allauth (Google OAuth)
- **Deployment**: Render (configured via `build.sh`)

## 📋 Prerequisites

Before you begin, ensure you have the following installed:

- **Python 3.13+**
- **Node.js & npm** (Required for Tailwind CSS)
- **Git**

## ⚙️ Installation

1. **Clone the Repository**

    ```bash
    git clone <repository-url>
    cd Car-Rental
    ```

2. **Create and Activate Virtual Environment**

    ```bash
    python -m venv venv
    # Windows
    venv\Scripts\activate
    # macOS/Linux
    source venv/bin/activate
    ```

3. **Install Python Dependencies**

    ```bash
    pip install -r requirements.txt
    ```

4. **Install Node Dependencies**
    The project uses `django-tailwind`. You need to install the frontend dependencies.

    ```bash
    cd theme/static_src
    npm install
    cd ../..
    ```

## 🔧 Configuration

### 1. Environment Variables

Create a `.env` file in the root directory and add the following configuration.

> [!IMPORTANT]
> **NPM Path Configuration**: You MUST verify strictly the `NPM_BIN_PATH` in `config/settings.py`. The project currently has a hardcoded path. You might need to change it to your local npm path or override it in settings.

```ini
# Core Django
SECRET_KEY=your_secret_key_here
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1

# Database (Neon PostgreSQL recommended)
DATABASE_URL=postgres://user:password@host/dbname?sslmode=require

# PayMongo (Payments)
PAYMONGO_SECRET_KEY=sk_test_...
PAYMONGO_PUBLIC_KEY=pk_test_...
PAYMONGO_WEBHOOK_SECRET=wh_...

# Cloudinary (Media Storage)
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_api_key
CLOUDINARY_API_SECRET=your_api_secret

# Google OAuth (Optional - for Social Login)
GOOGLE_CLIENT_ID=your_google_client_id
GOOGLE_CLIENT_SECRET=your_google_client_secret
```

### 2. Database Setup

Apply the database migrations to set up the schema.

```bash
python manage.py migrate
```

### 3. Create Superuser

Create an admin account to access the Django admin panel.

```bash
python manage.py createsuperuser
```

## 🏃‍♂️ Running the Application

### Development Server

You can run the Django development server which will also handle the Tailwind CSS compilation if configured correctly, or you might need to run the tailwind watcher separately.

**Option 1: Standard Run**

```bash
python manage.py runserver
```

**Option 2: With Tailwind Watcher (Recommended for frontend changes)**
Open a separate terminal for the Tailwind watcher:

```bash
python manage.py tailwind start
```

Then run the Django server in your main terminal:

```bash
python manage.py runserver
```

## 🚀 Deployment

The project is configured for deployment on **Render**.

- `build.sh` handles the build process (install dependencies, collect static, migrate).
- Ensure you set all environment variables in your deployment dashboard.
- `DEBUG` should be set to `False` in production.

## 📂 Project Structure

- `config/`: Main project settings and configuration.
- `apps/`: Dedicated domain applications package container.
  - `apps/bookings/`: Booking logic and flows.
  - `apps/rentals/`: Core rental logic and car management.
  - `apps/admin_panel/`: Custom operational dashboard.
  - `apps/users/`: User management and authentication.
- `middleware/`: Custom middleware components.
- `theme/`: Tailwind CSS theme app.
