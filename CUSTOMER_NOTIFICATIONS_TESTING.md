# Customer Notifications - Testing Guide

## Overview
This guide helps you test the HTMX polling notification system for customers.

## Prerequisites
1. Django development server running
2. At least one non-staff customer user account
3. Database with Notification model migrated

## Testing Steps

### 1. Start the Development Server
```bash
python manage.py runserver
```

### 2. Create a Test Customer Notification

Find a customer user ID (non-staff user):
```bash
python manage.py shell
>>> from django.contrib.auth.models import User
>>> User.objects.filter(is_staff=False).values('id', 'username', 'email')
```

Create a test notification:
```bash
python manage.py create_test_customer_notification <user_id>
```

Example:
```bash
python manage.py create_test_customer_notification 5
```

### 3. Test HTMX Polling Behavior

1. **Login as Customer**
   - Navigate to: `http://localhost:8000/users/login/`
   - Login with customer credentials

2. **Check Notification Bell**
   - Look for bell icon in the top-right navigation
   - Badge should show notification count (e.g., "1")
   - Badge should pulse/animate

3. **Test Auto-Refresh (Polling)**
   - Open browser DevTools (F12) → Network tab
   - Filter for "customer_notifications_partial"
   - You should see requests every 15 seconds
   - Response should be 200 OK

4. **Test Dropdown**
   - Click the notification bell
   - Dropdown should appear with notification(s)
   - Each notification should show:
     - Icon (colored based on type)
     - Title and message
     - Timestamp (e.g., "2 minutes ago")
     - Related booking badge (if applicable)
   - Hover effects should work (arrow appears, background changes)

5. **Test Mark as Read**
   - Click on a notification item
   - Should redirect to notification link
   - Notification should be marked as read
   - Badge count should decrease
   - Item should disappear from dropdown

6. **Test Mark All Read**
   - Create multiple notifications (repeat step 2)
   - Click "Mark all read" button in dropdown header
   - All notifications should be marked as read
   - Badge should disappear
   - Dropdown should show "All Caught Up!" message

### 4. Test Rate Limiting

1. **Polling Rate Limit** (120 requests/minute)
   - Keep dropdown open for 1+ minute
   - Should see regular polling requests (every 15s = ~4 per minute)
   - Should NOT hit rate limit during normal usage

2. **Mark Read Rate Limit** (30 requests/minute)
   - Try clicking notifications rapidly
   - Should work normally for reasonable usage

3. **Mark All Rate Limit** (10 requests/minute)
   - Click "Mark all read" multiple times quickly
   - After 10 requests in 60 seconds, should get 429 error

### 5. Test Performance

1. **Query Optimization**
   - Open Django Debug Toolbar (if installed)
   - Check number of queries for notification polling
   - Should be minimal (1-2 queries max)

2. **Badge Update**
   - Create a new notification while logged in
   - Wait 15 seconds for polling
   - Badge count should update automatically
   - No page refresh needed

### 6. Test Different Notification Types

Create various notification types to test icons/colors:

```bash
python manage.py shell
>>> from django.contrib.auth.models import User
>>> from admin_panel.models import Notification
>>> user = User.objects.get(id=<user_id>)

# Booking Approved (green check)
>>> Notification.objects.create(
...     user=user,
...     audience=Notification.Audience.CUSTOMER,
...     notification_type=Notification.NotificationType.BOOKING_APPROVED,
...     title='Booking Approved',
...     message='Your booking has been approved!',
...     link='/bookings/my-bookings/',
... )

# Payment Success (emerald credit card)
>>> Notification.objects.create(
...     user=user,
...     audience=Notification.Audience.CUSTOMER,
...     notification_type=Notification.NotificationType.BOOKING_PAID,
...     title='Payment Successful',
...     message='Your payment has been processed successfully.',
...     link='/bookings/my-bookings/',
... )

# Booking Declined (red X)
>>> Notification.objects.create(
...     user=user,
...     audience=Notification.Audience.CUSTOMER,
...     notification_type=Notification.NotificationType.BOOKING_DECLINED,
...     title='Booking Declined',
...     message='Unfortunately, your booking request was declined.',
...     link='/bookings/my-bookings/',
... )

# Penalty Added (orange warning)
>>> Notification.objects.create(
...     user=user,
...     audience=Notification.Audience.CUSTOMER,
...     notification_type=Notification.NotificationType.PENALTY_ADDED,
...     title='Penalty Added',
...     message='A penalty has been added to your booking.',
...     link='/bookings/my-bookings/',
...     related_booking_id=123,
... )
```

### 7. Test Mobile Responsiveness

1. **Open DevTools Mobile View**
   - Press F12 → Toggle device toolbar (Ctrl+Shift+M)
   - Test on various screen sizes

2. **Check Mobile Behavior**
   - Notification bell should appear in mobile nav
   - Dropdown should work on mobile
   - Scrolling should work within dropdown
   - Touch interactions should work

## Expected Behavior Summary

| Action | Expected Result |
|--------|----------------|
| Page load | Notification count shows in badge |
| Wait 15s | HTMX polls and updates dropdown content |
| Click bell | Dropdown opens/closes smoothly |
| Hover notification | Background changes, arrow appears |
| Click notification | Redirects to link, marks as read |
| Click "Mark all read" | All notifications marked read, page reloads |
| No notifications | Shows "All Caught Up!" message |
| New notification created | Badge updates within 15 seconds |

## Troubleshooting

### Badge not updating
- Check browser console for HTMX errors
- Verify polling endpoint returns correct HTML
- Check that data-notification-count attribute exists in response

### Rate limit errors (429)
- Check Django cache is configured (default memory cache is fine)
- Reduce polling frequency if needed
- Check rate limit settings in views.py

### Notifications not appearing
- Verify notification has correct `audience` field (CUSTOMER or ALL)
- Check user is authenticated and not staff
- Verify database query in view is correct

### Styling issues
- Check Tailwind CSS is compiled (`npm run tailwind`)
- Verify FontAwesome is loaded
- Check Alpine.js is loaded (bell dropdown toggle)

## Performance Benchmarks

### Expected Query Counts
- Polling request: 1-2 queries
- Mark as read: 1 query
- Mark all read: 1 query

### Network Usage
- Polling frequency: Every 15 seconds
- Response size: ~2-10 KB (depending on notifications)
- Should NOT cause performance issues

## Security Considerations

✅ **Implemented:**
- Rate limiting on all endpoints
- User authentication required
- Audience filtering (customers can't see staff notifications)
- CSRF protection on POST requests
- Cache headers to prevent stale data

## Next Steps

After testing is complete:
1. Adjust polling frequency if needed (currently 15s)
2. Add push notifications (WebSocket/SSE) for real-time updates
3. Add notification preferences (email, SMS, etc.)
4. Create notification history page
5. Add notification categories/filters
6. Implement notification grouping (e.g., "3 new bookings")
