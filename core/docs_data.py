"""Documentation catalog shared by management interfaces."""

# slug → metadata for sidebar + index cards
DOC_PAGES: tuple[dict[str, str], ...] = (
    {
        "slug": "overview",
        "title": "نمای کلی تنظیمات",
        "icon": "menu_book",
        "summary": "کدام تنظیم در تب فرم است و کدام در JSON پیشرفته.",
    },
    {
        "slug": "json-templates",
        "title": "کتابخانه قالب‌های JSON",
        "icon": "data_object",
        "summary": "قالب‌های آماده برای کپی در تنظیمات پیشرفته و config روش ارسال.",
    },
    {
        "slug": "payment",
        "title": "پرداخت و زرین‌پال",
        "icon": "payments",
        "summary": "درگاه‌ها، Callback، URLهای API و حالت آزمایشی.",
    },
    {
        "slug": "shipping",
        "title": "ارسال و تعرفه",
        "icon": "local_shipping",
        "summary": "وزن بسته، منطقه، پیک، پس‌کرایه، سقف وزن پست، import/export گروهی تعرفه و محاسبه فاصله با GPS.",
    },
    {
        "slug": "location",
        "title": "موقعیت مکانی و فاصله",
        "icon": "location_on",
        "summary": "تنظیم مختصات GPS مبدا فروشگاه، محاسبه فاصله واقعی برای تعرفه مسافتی و ویجت GPS چک‌اوت.",
    },
    {
        "slug": "notifications",
        "title": "اعلان‌ها و پیامک",
        "icon": "notifications",
        "summary": "پیامک وضعیت مرسوله (SHIPPED/DELIVERED) و تنظیم کانال SMS فروشگاه.",
    },
)

