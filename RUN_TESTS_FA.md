# اجرای آزمون‌های نسخه دوم در Termux

این نسخه روی شاخه جداگانه audit/v2-engine است؛ شاخه اصلی و فایل‌های فعال گوشی را تغییر نمی‌دهد.

## ۱) دریافت شاخه آزمایشی
```bash
cd ~/nobitex-hunter-bridge
git fetch origin audit/v2-engine
git checkout -B audit/v2-engine origin/audit/v2-engine
```

## ۲) اجرای آزمون‌ها
```bash
cd ~/nobitex-hunter-bridge
python -m unittest discover -v
```
آخرین اجرای تأییدشده GitHub Actions: ۱۲۵ آزمون موفق با Python 3.11 (Run #105). برای اجرای مجدد محلی از دستور بالا استفاده کن؛ نتیجه اجرای گوشی هنوز جداگانه تأیید نشده است.

## ۳) ممیزی فقط‌خواندنی فایل‌های واقعی گوشی
```bash
python audit_state.py --state ~/nobitex_hunter/state.json --trades ~/nobitex_hunter/trades.csv
```
این دستور فقط گزارش می‌دهد و هیچ فایلی را تغییر نمی‌دهد.

## نکته ایمنی
- دستور git checkout فقط شاخه داخل پوشه bridge را عوض می‌کند؛ فایل اصلی ~/nobitex_hunter_paper.py و داده‌های ~/nobitex_hunter/ را دست نمی‌زند.
- هنوز ربات اصلی را با نسخه دوم جایگزین نکن.
- هیچ کلید API یا رمز عبوری لازم نیست.
- تا وقتی اتصال API، بازیابی state و paper trading طولانی‌مدت آزموده نشده، معامله واقعی فعال نمی‌شود.
