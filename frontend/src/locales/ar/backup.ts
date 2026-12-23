// الإعدادات > النسخ الاحتياطي (components/backup-panel.tsx).
import type { backup as en } from "../en/backup";
import type { Translation } from "../types";

export const backup: Translation<typeof en> = {
  "backup.title": "النسخ الاحتياطي",
  "backup.description":
    "نزّل كل شيء في ملف ZIP واحد: كل مكالمة مع نصها وتحليلها وتقييماتها ونتيجتها ونبرة الصوت، والتقييمات التي أعطاها الفريق، وجهات الاتصال، ومكالمات مكتب الاتصال، وتقارير التدريب. جداول Excel للقراءة، وكل البيانات بصيغة JSON. كلمات المرور ورموز الدخول لا تُضمَّن أبدًا.",
  "backup.includeAudio": "تضمين التسجيلات",
  "backup.audioSize": "حوالي {size} إضافية",
  "backup.period": "مكالمات الفترة",
  "backup.periodHint": "فقط مكالمات ونشاط مكتب الاتصال في هذه الفترة. جهات الاتصال والحملات وتقارير التدريب تُضمَّن دائمًا كاملة.",
  "backup.create": "إنشاء نسخة احتياطية",
  "backup.running": "جارٍ إنشاء النسخة الاحتياطية… قد يستغرق ذلك بضع دقائق، يمكنك مغادرة هذه الصفحة.",
  "backup.ready": "النسخة الاحتياطية جاهزة للتنزيل",
  "backup.failed": "فشل النسخ الاحتياطي",
  "backup.couldntDelete": "تعذّر حذف النسخة الاحتياطية",
  "backup.withAudio": "مع التسجيلات",
  "backup.calls_zero": "لا مكالمات",
  "backup.calls_one": "مكالمة واحدة",
  "backup.calls_two": "مكالمتان",
  "backup.calls_few": "{count} مكالمات",
  "backup.calls_many": "{count} مكالمة",
  "backup.calls_other": "{count} مكالمة",
  "backup.download": "تنزيل",
  "backup.deleteTitle": "حذف هذه النسخة الاحتياطية؟",
  "backup.deleteHint": "تُحذف نسخة {date} من الخادم. النسخ التي نزّلتها تبقى عندك.",
};
