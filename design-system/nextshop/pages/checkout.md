# Checkout overrides

- Emphasize security badges above fold
- Sticky summary card on desktop
- Clear CTA label: «پرداخت امن»
- Preserve DOM IDs for core checkout.js
- Form fields: label above, min-height 44px, visible focus ring
- Loading: skeleton panels — not blank muted text only
- No fabricated delivery SLAs in copy

## In-page address entry

- `checkout-add-address-btn` opens `checkout-address-modal`; `checkout-address-form` uses the shared checkout controller.
- On success, select the returned address ID and recalculate shipping without navigating away.
- Keep entered values on failure, show field errors, normalize Persian/Arabic digits before validation.
- Small screens use a single-column, scrollable dialog with safe-area padding. Escape and Tab support are required.
- Payment stays disabled until the cart, address, shipping and gateway are ready; block duplicate submissions and restore the button after failure.
- Ignore stale shipping/tax responses after a selection changes.
- Below 960px use a full-width grid for both the form and summary, with the summary after the form.
- Hide floating/cart navigation on checkout to keep the buying flow clear.
