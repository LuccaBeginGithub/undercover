import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  createLocale,
  LocaleContext,
  useLocale,
  type Language,
} from "./locale";

const storageKey = "undercover-language";

export function LanguageProvider({
  children,
}: {
  readonly children: ReactNode;
}) {
  const [language, setLanguage] = useState<Language>(() =>
    localStorage.getItem(storageKey) === "zh-CN" ? "zh-CN" : "en",
  );

  useEffect(() => {
    document.documentElement.lang = language;
    document.title =
      language === "zh-CN"
        ? "UnderCover · 理赔工作区"
        : "UnderCover · Claims workspace";
  }, [language]);

  const value = useMemo(
    () => ({
      ...createLocale(language),
      switchLanguage() {
        const next = language === "en" ? "zh-CN" : "en";
        localStorage.setItem(storageKey, next);
        setLanguage(next);
      },
    }),
    [language],
  );

  return (
    <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>
  );
}

export function LanguageToggle() {
  const { language, switchLanguage, t } = useLocale();
  const chinese = language === "zh-CN";
  return (
    <button
      type="button"
      className="language-toggle"
      aria-label={t("Language") + (chinese ? " · English" : " · 中文")}
      onClick={switchLanguage}
    >
      <span lang={chinese ? "en" : "zh-CN"}>{chinese ? "EN" : "中文"}</span>
    </button>
  );
}
