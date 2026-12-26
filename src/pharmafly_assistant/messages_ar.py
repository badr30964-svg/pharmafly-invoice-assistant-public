"""Arabic texts shown to him by more than one screen or command."""

# one sentence, plain Arabic, no error code: he reads this on the pharmacy PC
SUPPLIER_UNKNOWN_AR = ("مش عارف المورد بتاع الفاتورة دي. صوّر الفاتورة بحيث يبان اسم "
                        "المورد فوق، أو ابعت الصورة لحد من الفريق.")

ORIENTATION_REFUSAL_AR = ("لم نتمكن من تحديد اتجاه الصفحة. صوّر الفاتورة بحيث تكون "
                          "الكتابة أفقية وواضحة، ثم أعد المحاولة.")

# licence refusals: one sentence each, no error codes, no traceback
LICENCE_EXPIRED_AR = ("انتهت مدة التجربة المجانية. للاستمرار، تواصل مع مالك البرنامج "
                      "لتفعيل النسخة.")
LICENCE_OTHER_MACHINE_AR = ("هذه النسخة مرخّصة لجهاز آخر. للاستمرار، تواصل مع مالك "
                            "البرنامج لتفعيل النسخة على هذا الجهاز.")
LICENCE_CLOCK_BACK_AR = ("تاريخ الجهاز أقدم من آخر تاريخ مسجّل للبرنامج. اضبط تاريخ "
                         "الجهاز ثم أعد التشغيل.")
LICENCE_INVALID_AR = "ملف الترخيص غير صالح. تواصل مع مالك البرنامج لإعادة إصداره."
LICENCE_MISSING_AR = "لم يتم العثور على ملف الترخيص. تواصل مع مالك البرنامج."
LICENCE_WEAK_AR = ("لم نتمكن من التعرف على هذا الجهاز بشكل مؤكد. تواصل مع مالك "
                   "البرنامج لإصدار ترخيص لهذا الجهاز.")

# a price list is not a purchase invoice: reading it would enter 35 lines that
# were never bought, so the page is refused by its own printed title
PRICE_LIST_AR = ("الصورة دي بيان أسعار مش فاتورة مشتريات، فمش هسجّل منها حاجة. "
                 "ابعت فاتورة الشراء نفسها وأنا أكمّل.")

# the page is a real invoice but its item table cannot be located on it
TABLE_NOT_FOUND_AR = ("مش قادر أحدد جدول الأصناف في الصورة. صوّر الفاتورة كاملة ومن غير ميل، "
                      "أو ابعت سكان.")

# the reading data for Arabic is missing, so the program would read Arabic as
# Latin junk and look like a bad photo. Refuse before the window opens.
TESSDATA_MISSING_AR = ("برنامج قراءة الفواتير ناقصه بيانات اللغة العربية، فمش هيقدر يقرا "
                       "الفاتورة صح. الملفات المفروضة تكون جوه مجلد البرنامج، ولو المشكلة "
                       "لسه موجودة كلّم حد من الفريق.")

# the three cells a line is written through: a value that cannot be read, or
# that does not look like a real value, is not guessed. The line stops.
CODE_UNREADABLE_AR = ("كود الصنف مش واضح في الصورة، فمش هكتبه من عندي. راجعه "
                      "واكتبه بنفسك وأنا أكمّل باقي السطر.")

QTY_NOT_WHOLE_AR = ("الكمية اللي في الفاتورة مش رقم صحيح واضح، فمش هكتبها من "
                    "عندي. راجعها وأنا أكمّل.")

EXPIRY_UNREADABLE_AR = ("تاريخ الصلاحية مش مقروء في السطر ده، فمش هكتبه من عندي. "
                        "راجعه وأنا أكمّل.")

EXPIRY_PAST_AR = ("تاريخ الصلاحية اللي في الفاتورة عدّى خلاص. راجعه قبل ما السطر "
                  "يتكتب في البرنامج.")

EXPIRY_FAR_AR = ("تاريخ الصلاحية أبعد من المتوقع بكتير. راجعه قبل ما السطر يتكتب "
                 "في البرنامج.")

# the day and the month were both small, so the paper's day-first reading and the
# other reading disagree about the month. The value is still keyed, and this is
# what the review window shows beside it.
EXPIRY_AMBIGUOUS_MONTH_AR = ("اليوم والشهر في تاريخ الصلاحية كلهم تحت ١٢، فممكن "
                             "يكون الشهر اتقرا بالعكس. راجع الشهر قبل الحفظ.")

# the supplier prints a deal as a plus form, 5+2, and the total goes into the
# quantity cell because the بونص column is never touched. The review window says
# so beside the value, so the number on screen is explainable.
QTY_BONUS_FOLDED_AR = ("البونص مدموج في الكمية: {raw} بقت {total}، وخانة البونص "
                       "بتفضل زي ما هي.")

# the check that catches a mistype: the cell is read back after typing and
# compared with what was sent. A blank read is a failure, not a pass.
READBACK_EMPTY_AR = ("مش قادر أقرا الخانة بعد ما كتبت فيها، فمش متأكد إن الكتابة "
                     "وصلت. السطر ده واقف لحد ما تراجعه.")

READBACK_MISMATCH_AR = ("اللي مكتوب في الخانة مش زي اللي أنا كتبته. السطر ده واقف "
                        "لحد ما تراجعه.")

# His instruction, 17 December 2026: nothing is saved until he has reviewed it
# himself. The review window says so in one line, above the buttons, so the
# screen he is looking at cannot be mistaken for a saved invoice.
NOTHING_SAVED_YET_AR = ("مفيش أي حاجة اتحفظت في البرنامج لسه. البرنامج بيكتب السطور "
                        "وبيقف، والحفظ قرارك انت بعد ما تراجع.")

# his words of 17 December, for the review window: the save there is our file,
# never the invoice. Saving in Pharma Fly is his alone.
REVIEW_SAVE_LABEL_AR = "حفظ المراجعة عندنا (ملف، مش في البرنامج)"
REVIEW_SAVED_FILE_AR = ("اتحفظت المراجعة في ملف عندنا:\n{path}\n\n"
                        "دي مش حفظ للفاتورة. الفاتورة في Pharma Fly لسه محتاجة "
                        "إنك تحفظها بنفسك بعد المراجعة.")

# what the probe proved and what it did not: the editor's text is visible, the
# grid's final values and the totals are not. Nothing may claim otherwise.
PER_CELL_ONLY_AR = ("التحقق هنا لكل خانة على حدة وقت الكتابة. مش تحقق من الفاتورة "
                    "كلها: شبكة الأصناف والمجاميع مش مقروءة من البرنامج.")

# the window stopped being the program in front, or a window opened on top, so the
# next keystroke would have gone somewhere we did not choose. Nothing was sent.
FOCUS_LOST_AR = ("التركيز خرج من البرنامج قبل ما يكتب السطر ده، فمكمّلتش. "
                 "راجع آخر سطر اتكتب وابعتلي.")

# the catalogue arrives as a copy of his own export, never from Pharma Fly, and
# a file he picked that we cannot use has to say which problem it was
CATALOG_IMPORT_OK_AR = ("تم استيراد {imported} صنف من {source}. الكتالوج فيه دلوقتي "
                        "{items} صنف و{barcodes} باركود.")
CATALOG_IMPORT_UNREADABLE_AR = ("الملف ده ما اتقراش ككتالوج. لازم يكون ملف CSV فيه عمود "
                                "الكود أو اسم الصنف زي تصدير الأصناف بالظبط.")
CATALOG_IMPORT_EMPTY_AR = ("الملف ما فيهوش ولا صنف. اتأكد إنه تصدير الأصناف الكامل "
                           "مش ملف تاني، وجرب تاني.")

# a supply is entered with the expiry cell blank; that keystroke is not proven
# on his machine yet, so the live line stops instead of guessing where Enter goes
EXPIRY_SKIP_UNPROVEN_AR = (
    "السطر ده مستلزم بلا صلاحية، وسيبان خانة الصلاحية فاضية مش متجرب على جهازك "
    "لسه: مش هكمّل السطر ده قبل تجربة الجهاز.")

# the file itself could not be opened as an image, which is not the same as a
# photo the reader could not make sense of
IMAGE_UNREADABLE_AR = (
    "الملف ده مش صورة مقروءة. جرّب صورة JPG أو PNG، أو صوّر الورقة تاني.")
# nothing more specific is known: keep the honest generic sentence
READ_FAILED_AR = "مقدرتش أقرا الصورة. جرّب صورة تانية أوضح."


# a page whose supplier we know but whose table we cannot cut: the photo is the
# problem, not the program, and he can fix that by taking another one
PHOTO_UNCLEAR_AR = ("الصورة دي مش واضحة كفاية لقراءة الأصناف. صوّر الورقة كاملة "
                    "ومسطحة ومن فوق مباشرة، وأنا أقراها.")
