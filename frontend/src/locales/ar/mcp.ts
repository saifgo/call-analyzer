import type { mcp as en } from "../en/mcp";
import type { Translation } from "../types";

export const mcp: Translation<typeof en> = {
  "mcp.title": "وصول الذكاء الاصطناعي (MCP)",
  "mcp.description":
    "اسمح لتطبيقات الذكاء الاصطناعي (Claude وChatGPT وCursor وVS Code وn8n…) بقراءة المكالمات والنصوص والتحليلات والتقييمات والملاحظات والتقارير، لتحليلها في جلستك الخاصة. للقراءة فقط: لا يمكنها تغيير أي شيء ولا الاتصال بأحد.",
  "mcp.address": "عنوان MCP",
  "mcp.oauthOn": "تسجيل الدخول مفعّل",
  "mcp.oauthOff": "الرموز فقط",
  "mcp.oauthOffHint":
    "التطبيقات التي تسجّل الدخول بنفسها (claude.ai وChatGPT وموصلات Claude Desktop) تحتاج إلى التطبيق عبر HTTPS: اضبط PUBLIC_URL في المشاركة والاستضافة. رموز API تعمل في كل مكان.",
  "mcp.howTo": "طريقة الربط",
  "mcp.howTo.connector":
    "claude.ai وClaude Desktop وChatGPT وغيرها من التطبيقات ذات الموصلات: أضف موصلًا مخصصًا بعنوان MCP. يفتح التطبيق صفحة هنا يسمح له فيها مسؤول.",
  "mcp.howTo.local": "يمكن لتطبيق على هذا الحاسوب أيضًا تشغيل الخادم بنفسه، دون رمز:",
  "mcp.tokens": "رموز API",
  "mcp.noTokens": "لا توجد رموز API بعد.",
  "mcp.tokenLabel": "الغرض منه",
  "mcp.tokenLabelPlaceholder": "مثلًا: Cursor على حاسوبي المحمول",
  "mcp.createToken": "إنشاء رمز",
  "mcp.revoke": "إلغاء",
  "mcp.revoked": "تم إلغاء الرمز",
  "mcp.tokenCreated": "رمز API جديد",
  "mcp.tokenCreatedHint":
    "انسخه الآن: لن يظهر مرة أخرى. أي شخص يملكه يمكنه قراءة بيانات المكالمات، فاحفظه ككلمة مرور.",
  "mcp.copy": "نسخ",
  "mcp.copied": "تم النسخ",
  "mcp.couldntCopy": "تعذّر النسخ: حدّد النص وانسخه يدويًا",
  "mcp.apps": "التطبيقات المتصلة",
  "mcp.noApps": "لم يسجّل أي تطبيق الدخول بعد.",
  "mcp.signOut": "تسجيل الخروج",
  "mcp.signedOut": "تم تسجيل خروج التطبيق",
  "mcp.as": "باسم {user}",
  "mcp.created": "أُنشئ في {date}",
  "mcp.since": "منذ {date}",
  "mcp.lastUsed": "آخر استخدام {date}",
  "mcp.neverUsed": "لم يُستخدم",
  "mcp.on": "مفعّل",
  "mcp.off": "متوقف",
  "mcp.enable": "السماح لتطبيقات الذكاء الاصطناعي",
  "mcp.offHint":
    "متوقف: لا يمكن لأي تطبيق ذكاء اصطناعي قراءة بيانات المكالمات، ويُرفض كل طلب. تُحفظ رموزك والتطبيقات المتصلة لحين إعادة التفعيل.",
  "mcp.turnedOn": "تم تفعيل وصول الذكاء الاصطناعي",
  "mcp.turnedOff": "تم إيقاف وصول الذكاء الاصطناعي",
  "mcp.getToken": "الحصول على رمز",
  "mcp.getTokenHint": "سمِّ الرمز باسم التطبيق أو الحاسوب الذي سيستخدمه، لتعرف أيّها تلغي لاحقًا.",
  "mcp.stillOff": "وصول الذكاء الاصطناعي ما زال متوقفًا: فعّله بالمفتاح ليعمل الرمز.",
  "mcp.yourToken": "رمزك",
  "mcp.setup.claudeCode": "Claude Code: شغّله في الطرفية",
  "mcp.setup.json": "Cursor وVS Code وClaude Desktop وغيرها من التطبيقات ذات ملف إعداد mcpServers",
  "mcp.setup.other": "أي تطبيق آخر (n8n…): العنوان، وهذه الترويسة",
  "mcp.howTo.token":
    "لـ Claude Code وCursor وn8n وغيرها من التطبيقات التي تقبل رمزًا. تحصل على الإعدادات جاهزة للصق مع الرمز.",
};
