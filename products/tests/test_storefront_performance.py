"""Query budgets for the uncached storefront paths (price/stock stay live)."""
from time import perf_counter

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cms.models import Menu, MenuItem, Page, Slide, Slider
from cms.services.cms import CMSService
from products.models import Inventory, Product, ProductAttribute, ProductAttributeValue, ProductImage, ProductVariant
from products.services.product import ProductService
from products.tests.test_products import store


@pytest.fixture
def performance_catalog(store):
    products = Product.objects.bulk_create([
        Product(store=store, name=f"Item {i}", slug=f"item-{i}", status="active",
                base_price=1000, product_type="variable" if i % 2 else "simple")
        for i in range(64)
    ])
    ProductImage.objects.bulk_create([
        ProductImage(product=p, image=f"/media/{p.slug}.jpg", is_primary=True) for p in products
    ])
    attr = ProductAttribute.objects.create(store=store, name="Size", slug="size")
    value = ProductAttributeValue.objects.create(attribute=attr, value="Medium", slug="medium")
    inventories = []
    for product in products:
        if product.product_type == "simple":
            inventories.append(Inventory(product=product, quantity=7, reserved=2))
        else:
            for index in range(3):
                variant = ProductVariant.objects.create(product=product, price=1000, is_active=index < 2)
                variant.attributes.add(value)
                inventories.append(Inventory(product=product, variant=variant, quantity=7, reserved=2))
    Inventory.objects.bulk_create(inventories)
    return products


@pytest.mark.django_db
@pytest.mark.parametrize("limit", [20, 64])
def test_catalog_query_budget(store, performance_catalog, limit):
    service = ProductService()
    started = perf_counter()
    with CaptureQueriesContext(connection) as queries:
        payload = [service.serialize_product_list(p) for p in service.list_products(store)[:limit]]
    print(f"catalog-{limit}: {len(queries)} queries, {(perf_counter() - started) * 1000:.1f} ms")
    assert len(payload) == limit
    assert all(p["available"] == (10 if p["product_type"] == "variable" else 5) for p in payload)
    assert all(p["image"].endswith(".jpg") for p in payload)
    assert len(queries) <= 6


@pytest.mark.django_db
def test_detail_uses_loaded_relations(store, performance_catalog):
    service = ProductService()
    with CaptureQueriesContext(connection) as queries:
        product = service.get_product(store, "item-1")
        payload = service.serialize_product_detail(product)
    print(f"detail: {len(queries)} queries")
    assert len(payload["variants"]) == 2
    assert payload["available"] == 10
    assert len(payload["attribute_options"]) == 1
    assert len(queries) <= 8


@pytest.mark.django_db
def test_cms_menu_query_budget_and_visibility(store):
    page = Page.objects.create(store=store, title="About", slug="about")
    menu = Menu.objects.create(store=store, name="Header", location="header")
    root = MenuItem.objects.create(menu=menu, label="Root", url="/", sort_order=0)
    for i in range(20):
        MenuItem.objects.create(menu=menu, parent=root, label=f"Child {i}", page=page, sort_order=i)
    hidden = MenuItem.objects.create(menu=menu, label="Hidden", is_active=False)
    MenuItem.objects.create(menu=menu, parent=hidden, label="Hidden child")
    cache.clear()
    with CaptureQueriesContext(connection) as queries:
        payload = CMSService().get_menus(store)
    print(f"menu-22: {len(queries)} queries")
    assert len(payload["header"]["items"]) == 1
    assert len(payload["header"]["items"][0]["children"]) == 20
    assert payload["header"]["items"][0]["children"][0]["url"] == "/page/about/"
    assert len(queries) <= 2


@pytest.mark.django_db
def test_slider_query_budget(store):
    for i in range(5):
        slider = Slider.objects.create(store=store, name=f"Slider {i}", slug="home" if i == 0 else f"slider-{i}")
        Slide.objects.create(slider=slider, title="Visible", image="/media/slide.jpg", is_active=True)
        Slide.objects.create(slider=slider, title="Hidden", image="/media/hidden.jpg", is_active=False)
    cache.clear()
    with CaptureQueriesContext(connection) as queries:
        payload = CMSService().get_slider(store)
    print(f"sliders-5: {len(queries)} queries")
    assert len(payload["slides"]) == 1
    assert len(queries) <= 2
