# ممیزی فنی نسخه اولیه شکارچی نوبیتکس

تاریخ ممیزی: 2026-11-26  
نسخه مبنا: commit `9e10339` روی `main`  
شاخه بررسی: `audit/v2-engine`

## وضعیت ایمنی
- این ممیزی فقط روی شاخه جداگانه انجام می‌شود.
- فایل‌های `state.json` و `trades.csv` در شاخه اصلی دست‌نخورده می‌مانند.
- هیچ سفارش واقعی یا درخواست دارای احراز هویت اجرا نشده است.
- نسخه فعلی تا پایان آزمون‌ها نباید برای معامله واقعی استفاده شود.

## ایرادهای قطعی در کد

1. **قیمت موقعیت‌های باز ناقص به‌روزرسانی می‌شود.** کد ابتدا فهرست بازارها را بر اساس حجم به ۱۵ مورد محدود می‌کند و سپس فقط برای همان ۱۵ مورد `prices` می‌سازد. اگر بازار یک موقعیت باز از این فهرست خارج شود، آن موقعیت بدون قیمت تازه در `still_open` باقی می‌ماند و نه حد ضرر/سود آن بررسی می‌شود و نه ارزش شناور آن.
2. **کندل جاری می‌تواند وارد محاسبه سیگنال شود.** تابع `candles` فقط آرایه `c` را می‌خواند و زمان‌های `t` را کنار می‌گذارد؛ بنابراین بسته بودن آخرین کندل کنترل نمی‌شود.
3. **خطاهای ورود پنهان می‌شوند.** بلوک `except Exception: pass` خطاهای محاسبه/ثبت خرید را بدون گزارش حذف می‌کند.
4. **داده کندل و داده قیمت از نظر واحد و زمان کنترل متقابل نمی‌شوند.** نماد کندل با پسوند `IRT` ساخته می‌شود، درحالی‌که بازارهای اسکن‌شده `-rls` هستند. برای اندیکاتورهای نسبی، تفاوت مقیاس به‌تنهایی لزوماً مشکل‌ساز نیست؛ اما باید نگاشت نماد، قیمت مرجع و تازگی داده با آزمون API تأیید شود.
5. **فیلتر بازار محدود است.** تنها اسپرد و `volumeDst` معیار انتخاب هستند؛ عمق دفتر سفارش، حجم قابل‌اجرا نزدیک قیمت، تعداد معاملات و لغزش واقعی سنجیده نمی‌شود.
6. **نرخ کارمزد ثابت است.** `FEE=0.0025` برای هر سمت فرض شده؛ نرخ واقعی وابسته به سطح کاربری و نوع بازار/نقش سفارش است و باید تنظیم‌پذیر باشد.
7. **RSI پیاده‌سازی ساده دارد.** میانگین ساده تغییرات ۱۴ کندل به‌جای روش هموارسازی متداول وایلدر استفاده شده؛ این الزاماً خطای اجرایی نیست، اما تعریف اندیکاتور باید روشن و آزموده شود.
8. **کنترل توقف اضطراری و سقف زیان روزانه وجود ندارد.** سقف تعداد موقعیت و حد ضرر هر معامله کافی نیست.

## تطبیق اولیه حسابداری (محاسبه مستقیم از فایل‌های اصلی)

- سرمایه آغازین در کد: 100,000,000 ریال.
- سرمایه آزاد فعلی در state: 48,442,379.65005022 ریال.
- سرمایه اسمی پنج موقعیت باز: 50,000,000 ریال.
- جمع خریدها در CSV: 34؛ جمع فروش‌ها: 29؛ پنج خرید متناظر با پنج موقعیت باز فعلی است.
- مجموع ستون گرد‌شده net_profit در CSV: منفی 1,557,621 ریال.
- مقدار کامل state.profit: منفی 1,557,620.34994979 ریال.
- اختلاف فقط 0.65005021 ریال است و از گرد کردن net_profit هنگام ثبت CSV ناشی می‌شود.
- balance + open_notional برابر 98,442,379.65005022 ریال و start_balance + state.profit برابر 98,442,379.65005021 ریال است؛ اختلاف محاسباتی شناور حدود 0.000000015 ریال است.
- هیچ بازار تکراری در پنج موقعیت باز وجود ندارد.

**نتیجه:** در snapshot فعلی، state و دفتر معاملات از نظر حسابداری سازگارند. اختلاف بزرگ گزارش‌شده در بررسی اولیه ناشی از جمع‌بندی اشتباه بود و نباید به‌عنوان باگ حسابداری تلقی شود. برای جلوگیری از اختلاف‌های گردکردن در آینده، مقدار کامل سود در CSV نیز ذخیره شود یا قالب عددی مشخصی برای هر دو فایل تعریف شود.

## طرح اصلاح نسخه بعد

1. دریافت آمار همه بازارها و ساخت قیمت برای تمام موقعیت‌های باز، سپس انتخاب جداگانه فهرست نامزدها.
2. خواندن زمان کندل‌ها و حذف کندل ناتمام؛ اعتبارسنجی تعداد، ترتیب و تازگی داده.
3. اضافه‌کردن دفتر سفارش برای اندازه‌گیری عمق قابل‌اجرا، اسپرد مؤثر و تخمین لغزش.
4. تعریف مدل واحد مبلغ: سرمایه به ریال، مقدار دارایی، قیمت ورود، کارمزد خرید، ارزش خروج و کارمزد فروش.
5. محاسبه سود خالص با کارمزدهای مستقل خرید/فروش و هزینه لغزش؛ جلوگیری از ورود اگر بازده خالص مورد انتظار از آستانه عبور نکند.
6. افزودن سقف زیان روزانه، سقف مواجهه کل، توقف اضطراری و کنترل داده کهنه.
7. ثبت اتمیک/قابل‌بازیابی وضعیت و دفتر معاملات با شناسه یکتا برای هر موقعیت و کنترل سازگاری.
8. افزودن تست واحد برای محاسبات، داده‌های ناقص، بازار حذف‌شده از فهرست برتر، کندل ناتمام، کارمزد و بازیابی پس از توقف.

## وضعیت هسته محاسباتی نسخه دوم

- فایل `engine_core.py` در این شاخه اضافه شده است؛ مستقل از API و بدون امکان ارسال سفارش.
- مجموعه آزمون‌های نسخه دوم اکنون ۸۹ آزمون واحد در ۱۰ فایل دارد.
- GitHub Actions روی HEAD تأییدشده `231e6ea2bad8b37f412d78de46dd232389ab08df` با Python 3.11: **۸۹ موفق، ۰ ناموفق** (Run #96).
- آزمون‌ها EMA، RSI وایلدر، حذف کندل ناتمام، اعتبارسنجی کامل OHLCV و حجم کندل، کنترل ورودی نامعتبر، سود خالص با دو کارمزد، اسپرد، عمق دفتر سفارش، قیمت خروج لازم برای هدف خالص، پالایش آمار بازار، رتبه‌بندی نقدشوندگی، نگاشت نماد، تطبیق سود دفتر معاملات با state با تحمل گردکردن CSV، کنترل معادله موجودی و کشف موقعیت تکراری را پوشش می‌دهند.
- ابزار `audit_state.py` فقط‌خواندنی است و می‌تواند state و CSV واقعی Termux را بدون تغییر دادن آن‌ها تطبیق دهد.
- اتصال واقعی API هنوز از محیط اجرا آزمایش نشده است؛ بنابراین آزمون‌های فعلی فقط منطق محلی را تأیید می‌کنند، نه دسترس‌پذیری سرویس یا شکل پاسخ زنده آن.
- امتیازدهی چندعاملی فرصت با روند، RSI، شتاب، حجم نسبی، نوسان، اسپرد، عمق سفارش و بازده خالص مورد انتظار نیز به‌صورت مستقل آزمون شده است؛ کنترل سقف مواجهه، حد زیان روزانه، تعداد زیان متوالی و دوره توقف پس از زیان نیز آزموده شده‌اند؛ اسکنر یکپارچه فقط‌خواندنی نیز با داده‌های ساختگی آزموده شده و خطاهای هر بازار را گزارش می‌کند؛ اتصال زنده API، مدیریت کامل موقعیت‌ها و چرخه paper trading طولانی‌مدت هنوز آزموده نشده‌اند.

## معیار پذیرش
تا وقتی تست‌های حسابداری و داده، بک‌تست بدون نگاه به آینده، و paper trading پیوسته با گزارش قابل‌بازتولید تأیید نشده‌اند، هیچ فعال‌سازی معامله واقعی مجاز نیست.


## بازبینی تکمیلی و آزمون خودکار (2026-11-26)

- محاسبات مالی اکنون ورودی‌های NaN و بی‌نهایت را رد می‌کنند؛ نرخ کارمزد و لغزش نیز باید در بازه معتبر `[0, 1)` باشد.
- کنترل ریسک در صورت موجودی، اندازه معامله، مواجهه یا داده دفتر معاملات نامعتبر، ورود را مسدود می‌کند؛ داده سود فروش غیرمتناهی به‌عنوان دفتر معاملات نامعتبر گزارش می‌شود.
- محاسبه زیان روزانه، زمان معاملات را به منطقه زمانی چرخه تبدیل می‌کند تا فروش نزدیک نیمه‌شب در روز اشتباه محاسبه نشود.
- OHLCV شامل قیمت یا حجم NaN/Infinity رد می‌شود؛ زمان درخواست کندل نیز باید متناهی باشد؛ اسکنر داده کندل قدیمی‌تر از ۱۵ دقیقه یا دارای زمان آینده را رد می‌کند.
- GitHub Actions برای اجرای خودکار تست‌های بدون وابستگی اضافه شد.
- آخرین اجرای CI روی HEAD فعلی: **۸۹ تست موفق، صفر شکست** (Run #96).
- این نتیجه فقط تست‌های واحد روی GitHub runner را تأیید می‌کند؛ هنوز آزمون زنده API نوبیتکس، بک‌تست تاریخی واقعی و اجرای طولانی‌مدت Paper Trading محسوب نمی‌شود.


## Historical backtest v1 (research only)

- `backtest.py` replays closed public OHLCV candles; it enters at the next candle open to avoid same-candle lookahead.
- Stops and targets use estimated net prices after both-side fees, modeled spread, and slippage.
- If a candle touches both stop and target, stop-loss is assumed first (conservative ordering).
- Historical order books are not available from this public candle endpoint. Spread and slippage are assumptions, not measured historical fills; depth, queue position, partial fills, and market impact are not modeled.
- The backtest does not write `state.json` or `trades.csv`, and it never submits orders.
- Results must not be treated as proof of profitability. Validate across multiple periods and markets, include out-of-sample periods, and compare against paper trading before considering any live execution.

## Fail-closed diagnostics

- Position monitor output now includes pending exit markets and explicit entry-block reasons.
- The paper-cycle coordinator returns no proposals if the position monitor or market scanner fails.


## Backtest validation update (2026-11-26)

- CI exposed that the previous -0.8% net stop threshold was tighter than the modeled round-trip cost assumptions; a flat market could trigger the stop immediately after entry.
- The default net stop was changed to -2.0% in both the historical backtest and live paper-position monitor, while the default net target remains +1.2%; both are explicit in the returned assumptions.
- Added a monitor regression test proving that a flat quote does not trigger the stop solely because of modeled fees and slippage.
- Maximum drawdown now includes open-position PnL at adverse intrabar lows, with close-marked peaks; this is more informative than realized-only drawdown but does not model tick-level paths.
- Added tests for max holding time, end-of-data closure, take-profit, daily loss gate, consecutive-loss gate, and drawdown-basis disclosure, adverse intrabar mark-to-market drawdown, and close-marked peak tracking.
- Current verified CI: 89/89 passing.
