# Google OAuth Integration - Setup & Implementation Guide

## Overview
This document outlines the Google OAuth integration for the Car Rental application, including profile picture extraction and display functionality.

## Changes Made

### 1. **Backend Configuration**

#### Settings.py Updates
- ✅ Configured `SOCIALACCOUNT_PROVIDERS` with Google OAuth credentials from environment variables
- ✅ Added allauth settings for email-based authentication:
  - `ACCOUNT_EMAIL_REQUIRED = True`
  - `ACCOUNT_USERNAME_REQUIRED = False`
  - `ACCOUNT_AUTHENTICATION_METHOD = 'email'`
  - `SOCIALACCOUNT_AUTO_SIGNUP = True`

#### User Profile Model
- ✅ Added `profile_picture` field to `Profile` model
- ✅ Profile pictures are stored using the existing `user_directory_path` function

#### Signal Handlers (New File: `users/signals.py`)
Created comprehensive signal handlers to:
- ✅ Automatically create user profiles when new users register
- ✅ Extract Google profile pictures during OAuth login/signup
- ✅ Download and save profile pictures from Google to user's media folder
- ✅ Handle both new user creation and existing user login scenarios

#### Apps Configuration
- ✅ Updated `users/apps.py` to import signals on app ready

### 2. **Frontend Updates**

#### Login Template (`users/templates/users/userLogIn.html`)
- ✅ Removed Facebook login button
- ✅ Enabled Google OAuth button with proper allauth template tag
- ✅ Enhanced button styling with hover effects and transitions
- ✅ Proper icon sizing and spacing

#### Signup Template (`users/templates/users/signup.html`)
- ✅ Removed Facebook signup button
- ✅ Enabled Google OAuth button with proper allauth template tag
- ✅ Consistent styling with login template

#### Navigation Template (`templates/partials/_nav.html`)
- ✅ Updated both desktop and mobile profile dropdowns
- ✅ Display Google profile picture when available
- ✅ Fallback to gradient placeholder with user's first initial when no profile picture exists
- ✅ Maintained ring styling and responsive design
- ✅ Proper alt text for accessibility

### 3. **Dependencies**
- ✅ Added `requests` library to `requirements.in` for downloading profile pictures

### 4. **Environment Configuration**
- ✅ Created `.env.example` with detailed Google OAuth setup instructions

---

## Setup Instructions

### Step 1: Google Cloud Console Setup

1. **Go to Google Cloud Console**: https://console.cloud.google.com/
2. **Create or Select a Project**
3. **Enable Google+ API**:
   - Go to "APIs & Services" > "Library"
   - Search for "Google+ API" and enable it
4. **Create OAuth 2.0 Credentials**:
   - Go to "APIs & Services" > "Credentials"
   - Click "Create Credentials" > "OAuth client ID"
   - Application type: "Web application"
   - Add Authorized redirect URIs:
     - `http://localhost:8000/accounts/google/login/callback/`
     - `http://127.0.0.1:8000/accounts/google/login/callback/`
     - Add production URLs when deploying
5. **Copy Client ID and Client Secret**

### Step 2: Environment Configuration

1. Create a `.env` file in the project root (copy from `.env.example`):
```bash
cp .env.example .env
```

2. Add your Google OAuth credentials:
```env
GOOGLE_CLIENT_ID=your-actual-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-actual-client-secret
```

### Step 3: Database Migration

Run migrations to add the profile_picture field:
```powershell
# Activate virtual environment
.\venv\Scripts\Activate

# Run migrations
python manage.py makemigrations
python manage.py migrate
```

### Step 4: Django Admin Configuration

1. **Run the development server**:
```powershell
python manage.py runserver
```

2. **Access Django Admin**: http://localhost:8000/admin/

3. **Configure Social Application**:
   - Go to "Sites" > "Social applications" > "Add social application"
   - Provider: Google
   - Name: Google OAuth
   - Client ID: (paste your client ID)
   - Secret key: (paste your client secret)
   - Sites: Select "example.com" or your site
   - Save

---

## Testing the Integration

### Test 1: Google Login with New User

1. Navigate to: http://localhost:8000/users/login/
2. Click "Continue with Google"
3. Select/login with a Google account
4. **Expected Results**:
   - ✅ User is created in the database
   - ✅ User profile is created automatically
   - ✅ Google profile picture is downloaded and saved
   - ✅ User is redirected to home page
   - ✅ Profile picture appears in navigation bar

### Test 2: Google Login with Existing User

1. Logout and login again with the same Google account
2. **Expected Results**:
   - ✅ User logs in successfully
   - ✅ Profile picture is displayed (not re-downloaded)
   - ✅ No duplicate profiles created

### Test 3: Regular Email/Password Signup

1. Navigate to: http://localhost:8000/users/signup/
2. Create account with email/password
3. **Expected Results**:
   - ✅ User is created successfully
   - ✅ User profile is created automatically
   - ✅ Navigation shows gradient placeholder with first letter of email
   - ✅ No profile picture (expected behavior)

### Test 4: Profile Picture Display

**For Users with Google Profile Picture**:
- Desktop: Circular avatar with ring, 40px (w-10)
- Mobile: Circular avatar with ring, 32px (w-8)
- Image covers the entire circle (object-cover)

**For Users without Profile Picture**:
- Desktop: Gradient blue circle with white first letter
- Mobile: Same styling, smaller size
- First letter of email displayed in uppercase

### Test 5: Responsive Design

- ✅ Test on desktop (1920x1080, 1366x768)
- ✅ Test on tablet (768px, 1024px)
- ✅ Test on mobile (375px, 414px)
- ✅ Profile dropdown works on all devices
- ✅ Google OAuth button is fully clickable and styled correctly

---

## Profile Picture Flow

```
User clicks "Continue with Google"
    ↓
Google OAuth redirect
    ↓
User authenticates with Google
    ↓
pre_social_login signal fires
    ↓
Extract picture URL from Google extra_data
    ↓
SocialAccount saved
    ↓
post_save signal fires
    ↓
Download profile picture from URL
    ↓
Save to user's profile (media/user_<id>/google_profile_<id>.jpg)
    ↓
Profile picture displayed in navigation
```

---

## Troubleshooting

### Issue: "Redirect URI mismatch"
**Solution**: Ensure the redirect URI in Google Console exactly matches:
- `http://localhost:8000/accounts/google/login/callback/`
- Include the trailing slash

### Issue: Profile picture not displaying
**Checklist**:
1. ✅ Check if `MEDIA_URL` and `MEDIA_ROOT` are configured in settings.py
2. ✅ Verify media URL is added to urlpatterns
3. ✅ Check if the image was downloaded (check media/user_<id>/ folder)
4. ✅ Inspect browser console for 404 errors
5. ✅ Ensure `user.profile` exists (check Django admin)

### Issue: "Social application not found"
**Solution**: Configure the Social Application in Django Admin (see Step 4 above)

### Issue: Signals not firing
**Solution**: Ensure `users/apps.py` has `ready()` method that imports signals

### Issue: Profile not created for Google users
**Solution**: Check that:
1. `post_save` signal for User model is registered
2. `users.signals` is imported in `apps.py`
3. Migration for profile_picture field is applied

---

## Code Locations

| Component | File Path |
|-----------|-----------|
| Settings | `config/settings.py` |
| User Model | `users/models.py` |
| Signal Handlers | `users/signals.py` |
| Apps Config | `users/apps.py` |
| Login Template | `users/templates/users/userLogIn.html` |
| Signup Template | `users/templates/users/signup.html` |
| Navigation | `templates/partials/_nav.html` |
| URL Config | `config/urls.py` |

---

## Security Considerations

1. ✅ Google credentials stored in environment variables (not committed to git)
2. ✅ Profile pictures only downloaded once (checked before re-downloading)
3. ✅ HTTPS required for production (configure in Google Console)
4. ✅ CSRF protection enabled for all forms
5. ✅ User authentication required to view profile pictures

---

## Next Steps (Optional Enhancements)

1. **Profile Picture Upload**: Allow users without Google OAuth to upload their own profile pictures
2. **Image Optimization**: Resize and optimize profile pictures on upload
3. **Cache Profile Pictures**: Use CDN or caching for faster loads
4. **Profile Update**: Allow users to change their profile picture
5. **Default Avatars**: Generate unique avatar patterns/colors per user

---

## Production Deployment Checklist

- [ ] Add production domain to Google OAuth authorized redirect URIs
- [ ] Set `DEBUG = False` in production
- [ ] Configure proper `ALLOWED_HOSTS`
- [ ] Use environment variables for all secrets
- [ ] Set up HTTPS/SSL certificate
- [ ] Configure media file storage (S3, CloudFront, etc.)
- [ ] Run `collectstatic` command
- [ ] Test OAuth flow on production domain
- [ ] Monitor error logs for OAuth issues

---

## Summary

✅ Google OAuth is now fully functional  
✅ Facebook login/signup removed  
✅ Profile pictures extracted from Google accounts  
✅ Gradient placeholder for non-Google users  
✅ Responsive design maintained  
✅ Signals handle automatic profile creation  
✅ Environment-based configuration for security  

**Status**: Ready for testing and deployment
