# Storefront performance

Measured locally on 2026-11-04 using PostgreSQL and the test settings. These figures describe database work in the services and the production JavaScript build, not live-site response time or Core Web Vitals.

## Database work before and after

The uncached catalog fixture contains 64 products: half simple products and half variable products with three variants each (two active). Every product has an image and stock; the inventory assertions account for reservations and exclude inactive variants.

| Operation | Queries before | Queries after |
| --- | ---: | ---: |
| List and serialize 20 products | 66 | 4 |
| List and serialize 64 products | 196 | 4 |
| Fetch and serialize variable-product detail | 27 | 7 |
| Build nested menu with 20 visible children | 44 | 2 |
| Read five sliders with active/inactive slides | 7 | 2 |

Product serializers now consume the relations loaded by their querysets rather than applying filters/selects that discard the prefetch cache. Product list queries load inventory in batches and join variant inventory; detail queries also batch variant attributes and their definitions. Primary-image lookup uses loaded images when available. The CMS builds its menu tree from one batch of items and reads loaded slides without querying per slider.

No additional cross-request cache of product prices or stock was introduced. The existing API caches and their invalidation remain in place.

## Browser work

NextShop's entry bundle decreased from **161.54 kB to 74.39 kB**, or **52.60 kB to 26.63 kB gzip**. The **87.01 kB** carousel chunk loads only when a page contains an actual slider/carousel. Pages with carousels still need that chunk; this is a reduction of initial work on other pages, not a claim that every page transfers half as much JavaScript.

- Icon refresh converts new placeholders within the requested root and preserves existing SVG nodes.
- Filter changes cancel obsolete requests and ignore stale responses. Pagination stays bounded even for catalogs with thousands of pages.
- Default and NextShop hero sliders prioritize the first image and lazy-load subsequent images.

## Verification

```powershell
.venv/Scripts/python.exe -m pytest products/tests/test_storefront_performance.py products/tests/test_products.py products/tests/test_search.py cms/tests/test_cms.py --reuse-db
$env:RUN_BROWSER_TESTS='1'
.venv/Scripts/python.exe -m pytest tests/e2e/test_nextshop_ui.py --reuse-db
```

Run database-backed suites sequentially when sharing the same test database. The performance tests enforce fixed query budgets. Browser checks cover conditional carousel loading, icon identity, rapid filter changes, bounded pagination, mobile/desktop pages and checkout behavior.

Build changed NextShop source with `npm run build` from `themes/nextshop` and ship the manifest, entry bundle **and its generated carousel chunk** together.
