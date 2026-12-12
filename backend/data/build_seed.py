"""Generates seed_catalog.json (kept in the repo so the catalog is reviewable/editable as data)."""
import json
from pathlib import Path

P = []


def add(sku, name, name_ar, brand, cat, price, cur, stock, rating, days, specs, tags=()):
    P.append(dict(sku=sku, name=name, name_ar=name_ar, brand=brand, category=cat, price=price, currency=cur,
                  stock=stock, rating=rating, days_ago=days, specs=specs, tags=list(tags)))


# laptops
add("LAP-001", "Lenovo IdeaPad Slim 3 15", "لينوفو آيديا باد سليم 3", "Lenovo", "laptops", 549, "USD", 14, 4.2, 3, {"ram_gb": 8, "storage_gb": 512, "screen_inches": 15.6, "cpu": "Intel Core i5-1235U", "os": "Windows 11"}, ["student", "office"])
add("LAP-002", "Lenovo IdeaPad Gaming 3", "لينوفو آيديا باد جيمنج 3", "Lenovo", "laptops", 799, "USD", 6, 4.4, 2, {"ram_gb": 16, "storage_gb": 512, "screen_inches": 15.6, "cpu": "AMD Ryzen 5 7535HS", "gpu": "NVIDIA RTX 3050", "refresh_hz": 120}, ["gaming"])
add("LAP-003", "Asus TUF Gaming F15", "أسوس توف جيمنج F15", "Asus", "laptops", 899, "USD", 9, 4.5, 5, {"ram_gb": 16, "storage_gb": 512, "screen_inches": 15.6, "cpu": "Intel Core i5-12500H", "gpu": "NVIDIA RTX 4050", "refresh_hz": 144}, ["gaming"])
add("LAP-004", "Acer Nitro V 15", "أيسر نيترو V 15", "Acer", "laptops", 2999, "ILS", 4, 4.3, 1, {"ram_gb": 16, "storage_gb": 512, "screen_inches": 15.6, "cpu": "Intel Core i5-13420H", "gpu": "NVIDIA RTX 4050", "refresh_hz": 144}, ["gaming"])
add("LAP-005", "HP Victus 16", "اتش بي فيكتوس 16", "HP", "laptops", 1049, "USD", 3, 4.4, 7, {"ram_gb": 16, "storage_gb": 1024, "screen_inches": 16.1, "cpu": "AMD Ryzen 7 7840HS", "gpu": "NVIDIA RTX 4060", "refresh_hz": 165}, ["gaming"])
add("LAP-006", "Dell Inspiron 15 3530", "ديل انسبايرون 15", "Dell", "laptops", None, "USD", 10, 4.0, 4, {"ram_gb": 8, "storage_gb": 512, "screen_inches": 15.6, "cpu": "Intel Core i5-1335U"}, ["office"])
add("LAP-007", "Apple MacBook Air 13 M2", "ماك بوك اير M2", "Apple", "laptops", 999, "USD", 20, 4.8, 2, {"ram_gb": 8, "storage_gb": 256, "screen_inches": 13.6, "cpu": "Apple M2", "os": "macOS"}, ["student", "ultrabook"])
add("LAP-008", "Apple MacBook Pro 14 Inch Space Grey", "ماك بوك برو 14", "Apple", "laptops", 2099, "USD", 5, 4.7, 45, {"ram_gb": 16, "storage_gb": 512, "screen_inches": 14.2, "cpu": "Apple M1 Pro", "os": "macOS"}, ["pro"])
add("LAP-009", "Lenovo Yoga 920", "لينوفو يوغا 920", "Lenovo", "laptops", 3900, "ILS", 2, 4.1, 20, {"ram_gb": 8, "storage_gb": 256, "screen_inches": 13.9, "cpu": "Intel Core i7-8550U"}, ["2-in-1"])
add("LAP-010", "Asus Vivobook 15", "أسوس فيفوبوك 15", "Asus", "laptops", 420, "JOD", 12, 4.0, 6, {"ram_gb": 8, "storage_gb": 512, "screen_inches": 15.6, "cpu": "Intel Core i3-1215U"}, ["student", "office"])
add("LAP-011", "MSI Thin GF63", "ام اس اي ثين GF63", "MSI", "laptops", 749, "USD", 0, 4.1, 3, {"ram_gb": 8, "storage_gb": 512, "screen_inches": 15.6, "cpu": "Intel Core i5-12450H", "gpu": "NVIDIA RTX 2050", "refresh_hz": 144}, ["gaming"])
add("LAP-012", "Lenovo ThinkPad E14 Gen 5", "لينوفو ثينك باد E14", "Lenovo", "laptops", 879, "USD", 8, 4.5, 90, {"ram_gb": 16, "storage_gb": 512, "screen_inches": 14, "cpu": "Intel Core i7-1355U"}, ["business"])
# smartphones
add("PHN-001", "Samsung Galaxy A55 5G", "سامسونج جالاكسي A55", "Samsung", "smartphones", 449, "USD", 25, 4.4, 2, {"ram_gb": 8, "storage_gb": 128, "screen_inches": 6.6, "battery_mah": 5000, "camera_mp": 50, "refresh_hz": 120})
add("PHN-002", "Samsung Galaxy S24", "سامسونج جالاكسي S24", "Samsung", "smartphones", 799, "USD", 11, 4.6, 3, {"ram_gb": 8, "storage_gb": 256, "screen_inches": 6.2, "battery_mah": 4000, "camera_mp": 50, "refresh_hz": 120})
add("PHN-003", "Apple iPhone 15", "ايفون 15", "Apple", "smartphones", 799, "USD", 15, 4.7, 2, {"ram_gb": 6, "storage_gb": 128, "screen_inches": 6.1, "battery_mah": 3349, "camera_mp": 48, "refresh_hz": 60})
add("PHN-004", "iPhone 13 Pro", "ايفون 13 برو", "Apple", "smartphones", 1149, "USD", 3, 4.6, 70, {"ram_gb": 6, "storage_gb": 128, "screen_inches": 6.1, "camera_mp": 12, "refresh_hz": 120})
add("PHN-005", "Xiaomi Redmi Note 13 Pro", "شاومي ريدمي نوت 13 برو", "Xiaomi", "smartphones", 1199, "ILS", 30, 4.3, 1, {"ram_gb": 8, "storage_gb": 256, "screen_inches": 6.67, "battery_mah": 5100, "camera_mp": 200, "refresh_hz": 120})
add("PHN-006", "Google Pixel 8a", "جوجل بكسل 8a", "Google", "smartphones", 499, "USD", 7, 4.5, 5, {"ram_gb": 8, "storage_gb": 128, "screen_inches": 6.1, "battery_mah": 4492, "camera_mp": 64, "refresh_hz": 120})
add("PHN-007", "Samsung Galaxy S10", "سامسونج جالاكسي S10", "Samsung", "smartphones", 349, "USD", 0, 4.0, 200, {"ram_gb": 8, "storage_gb": 128, "screen_inches": 6.1, "battery_mah": 3400, "camera_mp": 12})
add("PHN-008", "Realme 12 Pro", "ريلمي 12 برو", "Realme", "smartphones", 230, "JOD", 9, 4.2, 8, {"ram_gb": 8, "storage_gb": 256, "screen_inches": 6.7, "battery_mah": 5000, "camera_mp": 50, "refresh_hz": 120})
add("PHN-009", "OnePlus 12R", "ون بلس 12R", "OnePlus", "smartphones", 599, "USD", 5, 4.5, 4, {"ram_gb": 16, "storage_gb": 256, "screen_inches": 6.78, "battery_mah": 5500, "camera_mp": 50, "refresh_hz": 120})
add("PHN-010", "Huawei Nova 12i", "هواوي نوفا 12i", "Huawei", "smartphones", 899, "SAR", 13, 4.1, 10, {"ram_gb": 8, "storage_gb": 128, "screen_inches": 6.7, "battery_mah": 5000, "camera_mp": 108, "refresh_hz": 90})
# tablets
add("TAB-001", "Apple iPad 10th Gen", "ايباد الجيل العاشر", "Apple", "tablets", 349, "USD", 18, 4.6, 2, {"storage_gb": 64, "screen_inches": 10.9})
add("TAB-002", "Samsung Galaxy Tab S9 FE", "سامسونج تاب S9 FE", "Samsung", "tablets", 449, "USD", 10, 4.4, 3, {"ram_gb": 6, "storage_gb": 128, "screen_inches": 10.9, "battery_mah": 8000})
add("TAB-003", "Lenovo Tab M11", "لينوفو تاب M11", "Lenovo", "tablets", 799, "ILS", 12, 4.1, 5, {"ram_gb": 4, "storage_gb": 128, "screen_inches": 10.95, "battery_mah": 7040})
add("TAB-004", "Xiaomi Pad 6", "شاومي باد 6", "Xiaomi", "tablets", 329, "USD", 0, 4.5, 6, {"ram_gb": 8, "storage_gb": 256, "screen_inches": 11, "battery_mah": 8840, "refresh_hz": 144})
# headphones
add("AUD-001", "Sony WH-1000XM5", "سوني WH-1000XM5", "Sony", "headphones", 349, "USD", 8, 4.7, 2, {"noise_cancelling": "yes", "battery_hours": 30, "connectivity": "Bluetooth 5.2"}, ["wireless", "over-ear"])
add("AUD-002", "Bose QuietComfort 45", "بوز كوايت كومفورت 45", "Bose", "headphones", 279, "USD", 4, 4.6, 40, {"noise_cancelling": "yes", "battery_hours": 24, "connectivity": "Bluetooth 5.1"}, ["wireless", "over-ear"])
add("AUD-003", "Apple AirPods Pro 2", "ايربودز برو 2", "Apple", "headphones", 249, "USD", 22, 4.7, 1, {"noise_cancelling": "yes", "battery_hours": 6, "connectivity": "Bluetooth 5.3"}, ["wireless", "earbuds"])
add("AUD-004", "JBL Tune 760NC", "جي بي ال تيون 760NC", "JBL", "headphones", 399, "ILS", 15, 4.3, 3, {"noise_cancelling": "yes", "battery_hours": 35, "connectivity": "Bluetooth 5.0"}, ["wireless", "over-ear"])
add("AUD-005", "Anker Soundcore Life Q30", "انكر ساوندكور Q30", "Anker", "headphones", 79, "USD", 40, 4.4, 2, {"noise_cancelling": "yes", "battery_hours": 40, "connectivity": "Bluetooth 5.0"}, ["wireless", "over-ear"])
add("AUD-006", "Samsung Galaxy Buds FE", "سامسونج بادز FE", "Samsung", "headphones", 99, "USD", 0, 4.2, 5, {"noise_cancelling": "yes", "battery_hours": 6, "connectivity": "Bluetooth 5.2"}, ["wireless", "earbuds"])
add("AUD-007", "JBL Tune 520BT", "جي بي ال تيون 520BT", "JBL", "headphones", 49, "USD", 30, 4.3, 4, {"noise_cancelling": "no", "battery_hours": 57, "connectivity": "Bluetooth 5.3"}, ["wireless", "on-ear"])
# monitors
add("MON-001", "LG UltraGear 27GP850-B 27 inch", "ال جي الترا جير 27", "LG", "monitors", 399, "USD", 6, 4.6, 3, {"screen_inches": 27, "refresh_hz": 165, "resolution": "2560x1440"}, ["gaming"])
add("MON-002", "Dell S2721DGF 27 inch", "ديل S2721DGF", "Dell", "monitors", 349, "USD", 3, 4.5, 50, {"screen_inches": 27, "refresh_hz": 165, "resolution": "2560x1440"}, ["gaming"])
add("MON-003", "Samsung Odyssey G5 32 inch", "سامسونج اوديسي G5", "Samsung", "monitors", 1290, "ILS", 7, 4.4, 2, {"screen_inches": 32, "refresh_hz": 165, "resolution": "2560x1440"}, ["gaming", "curved"])
add("MON-004", "Asus VG249Q1A 24 inch", "أسوس VG249Q1A", "Asus", "monitors", 149, "USD", 20, 4.4, 1, {"screen_inches": 24, "refresh_hz": 165, "resolution": "1920x1080"}, ["gaming"])
# smartwatches
add("WCH-001", "Apple Watch Series 9 41mm", "ساعة ابل الإصدار 9", "Apple", "smartwatches", 399, "USD", 12, 4.7, 2, {"battery_hours": 18, "os": "watchOS"})
add("WCH-002", "Samsung Galaxy Watch6", "ساعة سامسونج جالاكسي 6", "Samsung", "smartwatches", 299, "USD", 9, 4.4, 3, {"battery_hours": 40, "os": "Wear OS"})
add("WCH-003", "Huawei Watch GT 4", "ساعة هواوي GT 4", "Huawei", "smartwatches", 160, "JOD", 6, 4.5, 4, {"battery_hours": 336})
# cameras
add("CAM-001", "Canon EOS R50 Kit", "كانون EOS R50", "Canon", "cameras", 799, "USD", 5, 4.6, 6, {"camera_mp": 24.2}, ["mirrorless"])
add("CAM-002", "Sony ZV-E10", "سوني ZV-E10", "Sony", "cameras", 699, "USD", 0, 4.5, 9, {"camera_mp": 24.2}, ["mirrorless", "vlog"])

DOC = {
    "description": (
        "Synthetic seeded catalog for the GRIDS product-research agent. Prices are illustrative sample data, "
        "not live offers. days_ago sets last_updated relative to seeding time (>30 days = stale). Some records "
        "intentionally have a missing price, stale data, zero stock, or overlap with DummyJSON products to "
        "exercise de-duplication and conflict handling."
    ),
    "products": P,
}

if __name__ == "__main__":
    out = Path(__file__).with_name("seed_catalog.json")
    out.write_text(json.dumps(DOC, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(P)} products to {out.name}")
