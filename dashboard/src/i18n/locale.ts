import { createContext, useContext } from "react";
import { date, dateTime, label, money, outcomes, statuses } from "../claims";
import { cost } from "../runs";
import { claims } from "./zh-claims";
import { runs } from "./zh-runs";
import { workspace } from "./zh-workspace";
import { values } from "./zh-values";

const messages = { ...claims, ...runs, ...workspace };
export type Message = keyof typeof messages;
export type Language = "en" | "zh-CN";
type Parameters = Record<string, number | string>;

export function createLocale(language: Language) {
  const chinese = language === "zh-CN";
  const t = (key: Message, args: Parameters = {}) =>
    (chinese ? messages[key] : key).replace(
      /\{(\w+)\}/g,
      (placeholder: string, name: string) =>
        Object.hasOwn(args, name) ? String(args[name]) : placeholder,
    );
  function text(value: string) {
    return Object.hasOwn(messages, value) ? t(value as Message) : value;
  }
  const translatedValue = (key: string) =>
    chinese && Object.hasOwn(values, key) ? values[key] : undefined;
  return {
    language,
    t,
    text,
    label: (value: string) => translatedValue(value) ?? text(label(value)),
    effort: (value: string) => translatedValue(value) ?? value,
    date: (value: string) => date(value, language),
    dateTime: (value: string) => dateTime(value, language),
    localDateTime: (value: string) =>
      new Date(value).toLocaleString(chinese ? language : "en-US"),
    money: (value: number) => money(value, language),
    cost,
    seconds: (value: number) => t("{value} s", { value: value.toFixed(1) }),
    status: (value: keyof typeof statuses) => text(statuses[value]),
    outcome: (value: keyof typeof outcomes | null) =>
      value ? text(outcomes[value]) : t("No decision"),
  };
}
export type Locale = ReturnType<typeof createLocale>;

export const LocaleContext = createContext<
  Locale & { switchLanguage: () => void }
>({
  ...createLocale("en"),
  switchLanguage: () => undefined,
});

export function useLocale() {
  return useContext(LocaleContext);
}
