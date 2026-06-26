import assert from 'node:assert/strict';
import { chromium } from '@playwright/test';

const {
    BASE_URL,
    CAR_ID,
    PICKUP_DATE,
    RETURN_DATE,
    PICKUP_TIME,
    PICKUP_LOCATION,
    SCENARIO,
    BLOCKED_DATE,
    VALID_ID_FRONT_PATH,
    VALID_ID_BACK_PATH,
    LICENSE_FRONT_PATH,
    LICENSE_BACK_PATH,
    PW_CHANNEL,
    SESSION_COOKIE_NAME,
    SESSION_COOKIE_VALUE,
} = process.env;

function required(name, value) {
    assert.ok(value, `Missing required env var: ${name}`);
    return value;
}

const baseUrl = required('BASE_URL', BASE_URL);
const carId = required('CAR_ID', CAR_ID);
const sessionCookieName = required('SESSION_COOKIE_NAME', SESSION_COOKIE_NAME);
const sessionCookieValue = required('SESSION_COOKIE_VALUE', SESSION_COOKIE_VALUE);

async function fillReadonlyInput(page, selector, value) {
    await page.locator(selector).evaluate((element, inputValue) => {
        element.removeAttribute('readonly');
        element.value = inputValue;
        element.dispatchEvent(new Event('input', { bubbles: true }));
        element.dispatchEvent(new Event('change', { bubbles: true }));
    }, value);
}

async function authenticate(page) {
    await page.context().addCookies([
        {
            name: sessionCookieName,
            value: sessionCookieValue,
            url: baseUrl,
        },
    ]);
}

async function openBooking(page) {
    await page.goto(`${baseUrl}/rentals/book-car/${carId}/`, {
        waitUntil: 'domcontentloaded',
    });
    await page.locator('[data-testid="booking-form"]').waitFor({ state: 'visible' });
}

async function completeStepOne(page) {
    await fillReadonlyInput(page, '[data-testid="pickup-date-input"]', required('PICKUP_DATE', PICKUP_DATE));
    await fillReadonlyInput(page, '[data-testid="return-date-input"]', required('RETURN_DATE', RETURN_DATE));
    await page.locator('[data-testid="pickup-time-input"]').fill(required('PICKUP_TIME', PICKUP_TIME));
    await page.locator('[data-testid="pickup-location-select"]').selectOption({
        value: required('PICKUP_LOCATION', PICKUP_LOCATION),
    });

    await Promise.all([
        page.waitForLoadState('networkidle'),
        page.locator('[data-testid="step1-continue"]').click(),
    ]);
}

async function completeStepTwo(page, { phone }) {
    await page.locator('[data-testid="first-name-input"]').fill('Juan');
    await page.locator('[data-testid="last-name-input"]').fill('Dela Cruz');
    await page.locator('[data-testid="fb-username-input"]').fill('juan.delacruz');
    await page.locator('[data-testid="phone-input"]').fill(phone);
    await page.locator('[data-testid="phone-input"]').blur();
}

async function runScenario(page) {
    switch (SCENARIO) {
        case 'unverified_invalid_phone': {
            await completeStepOne(page);
            await page.locator('#step-2').waitFor({ state: 'visible' });

            await completeStepTwo(page, { phone: '12345' });
            await page.locator('text=Enter a valid PH number').waitFor({ state: 'visible' });
            await expectDisabled(page, '[data-testid="step2-continue"]');

            await completeStepTwo(page, { phone: '09171234567' });
            await expectEnabled(page, '[data-testid="step2-continue"]');

            await Promise.all([
                page.waitForLoadState('networkidle'),
                page.locator('[data-testid="step2-continue"]').click(),
            ]);
            await page.locator('[data-testid="booking-summary"]').waitFor({ state: 'visible' });
            return;
        }
        case 'verified_skip': {
            await completeStepOne(page);
            await page.locator('[data-testid="booking-summary"]').waitFor({ state: 'visible' });
            assert.equal(await page.locator('#step-2').count(), 0, 'Verified user should skip step 2');
            return;
        }
        case 'self_drive_submit': {
            await completeStepOne(page);
            await page.locator('#step-2').waitFor({ state: 'visible' });
            await completeStepTwo(page, { phone: '09171234567' });

            await Promise.all([
                page.waitForLoadState('networkidle'),
                page.locator('[data-testid="step2-continue"]').click(),
            ]);
            await page.locator('[data-testid="booking-summary"]').waitFor({ state: 'visible' });

            await page.locator('[data-testid="valid-id-front-input"]').setInputFiles(required('VALID_ID_FRONT_PATH', VALID_ID_FRONT_PATH));
            await page.locator('[data-testid="valid-id-back-input"]').setInputFiles(required('VALID_ID_BACK_PATH', VALID_ID_BACK_PATH));
            await page.locator('[data-testid="license-front-input"]').setInputFiles(required('LICENSE_FRONT_PATH', LICENSE_FRONT_PATH));
            await page.locator('[data-testid="license-back-input"]').setInputFiles(required('LICENSE_BACK_PATH', LICENSE_BACK_PATH));

            await Promise.all([
                page.waitForURL(/\/bookings\/my-bookings\/$/, { timeout: 15000 }),
                page.locator('[data-testid="summary-submit"]').click(),
            ]);
            return;
        }
        case 'blocked_date_state': {
            await page.waitForFunction(
                blockedDate =>
                    Boolean(window.BookingDatePicker)
                    && Array.isArray(window.BookingDatePicker.blockedDates)
                    && window.BookingDatePicker.blockedDates.includes(blockedDate),
                required('BLOCKED_DATE', BLOCKED_DATE),
                { timeout: 15000 }
            );
            return;
        }
        default:
            throw new Error(`Unknown scenario: ${SCENARIO}`);
    }
}

async function expectDisabled(page, selector) {
    await page.waitForFunction(
        currentSelector => {
            const element = document.querySelector(currentSelector);
            return Boolean(element) && element.disabled;
        },
        selector,
        { timeout: 10000 }
    );
}

async function expectEnabled(page, selector) {
    await page.waitForFunction(
        currentSelector => {
            const element = document.querySelector(currentSelector);
            return Boolean(element) && !element.disabled;
        },
        selector,
        { timeout: 10000 }
    );
}

const browser = await chromium.launch(
    PW_CHANNEL
        ? { channel: PW_CHANNEL, headless: true }
        : { headless: true }
);
const page = await browser.newPage();

try {
    page.on('pageerror', error => {
        console.error(error);
    });

    await authenticate(page);
    await openBooking(page);
    await runScenario(page);
} finally {
    await browser.close();
}
