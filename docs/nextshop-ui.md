# NextShop UI refinements

The existing flat, hairline design in `sheet.css` remains the visual baseline. `src/styles/refinements.css` is the final shared layer for form accessibility, responsive behavior and page consistency. Edit source styles and run `npm run build` from `themes/nextshop`; Django serves the committed output under `static/themes/nextshop`.

## Customer-facing changes

- Checkout supports creating and selecting a delivery address without leaving the page. Field validation supports Persian and Arabic numerals, preserves values after failure and reports errors next to inputs.
- Shipping and tax calculations ignore superseded responses. Payment submissions cannot repeat while pending, and failed requests allow retry.
- Address, cart and gateway network failures offer retry controls.
- Mobile navigation offers home, products, wishlist, cart and account links with the live cart badge. It is hidden on product, cart and checkout pages, where purchasing controls take priority.
- Mobile menus trap keyboard focus and restore it when closed. Catalog controls have explicit labels and close/results controls.
- Mobile forms use 16px inputs, touch controls have 44px targets, long content and tables stay within their containers, and safe-area insets are respected.
- Downloads, subscriptions and server errors now have dedicated NextShop templates. Account navigation includes downloads and subscriptions.
- `[hidden]` remains authoritative even when component styles define `display`.
- Coupon/gift removal controls reflect the current cart payload, including saved codes after reload, and remain available if a removal request fails.

## Verification

Browser coverage lives in `tests/e2e/test_nextshop_ui.py`. It checks address creation, field errors, automatic selection, payment failure recovery, repeated-click prevention, summary widths and page overflow at 360, 390, 768 and 1280px. The page sweep checks mobile and desktop storefront/account/content pages, mobile menus and filters, JavaScript errors and navigation visibility. Screenshots are saved under pytest's temporary output directory.

```powershell
$env:RUN_BROWSER_TESTS='1'
.venv/Scripts/python.exe -m pytest tests/e2e/test_nextshop_ui.py tests/e2e/test_mobile_checkout.py tenants/tests/test_theme_engine.py tenants/tests/test_theme_settings.py payments/tests/test_checkout_safety.py --reuse-db
```

The existing mobile checkout suite covers successful and failed payments and tenant isolation using the shared controller in the default theme.
