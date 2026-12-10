"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { call } from "./api";

export type Locale = "en" | "bn";
type Answer = "auto" | Locale;
const en = {
  newChat: "New chat", prompts: "Prompts", library: "Chat library", approvals: "Approvals",
  code: "Code workspace", repos: "Repository credentials", servers: "Servers", audit: "Audit log", users: "Users",
  settings: "Settings", recents: "Recents", signOut: "Sign out", working: "Working…",
  composer: "Message", placeholder: "How can I help?", reply: "Reply to TosAI…", send: "Send message",
  language: "Language", answerLanguage: "Answer language", automatic: "Use the message language",
  save: "Save", saved: "Language preferences saved.", failed: "Could not save language preferences.",
};
const bn: typeof en = {
  newChat: "নতুন চ্যাট", prompts: "প্রম্পট", library: "চ্যাট লাইব্রেরি", approvals: "অনুমোদন",
  code: "কোড ওয়ার্কস্পেস", repos: "রিপোজিটরি শংসাপত্র", servers: "সার্ভার", audit: "অডিট লগ", users: "ব্যবহারকারী",
  settings: "সেটিংস", recents: "সাম্প্রতিক", signOut: "সাইন আউট", working: "কাজ চলছে…",
  composer: "বার্তা", placeholder: "কীভাবে সাহায্য করতে পারি?", reply: "TosAI-কে উত্তর দিন…", send: "বার্তা পাঠান",
  language: "ভাষা", answerLanguage: "উত্তরের ভাষা", automatic: "বার্তার ভাষা ব্যবহার করুন",
  save: "সংরক্ষণ করুন", saved: "ভাষার পছন্দ সংরক্ষিত হয়েছে।", failed: "ভাষার পছন্দ সংরক্ষণ করা যায়নি।",
};
export const catalog = { en, bn };
export function formatLocale(locale: Locale) {
  const tag = locale === "bn" ? "bn-BD" : "en";
  const number = new Intl.NumberFormat(tag);
  const date = new Intl.DateTimeFormat(tag, { dateStyle: "medium", timeStyle: "short" });
  const digits = (value: string) => locale === "bn" ? value.replace(/[0-9]/g, (digit) => "০১২৩৪৫৬৭৮৯"[Number(digit)]) : value;
  return { number: { format: (value: number) => digits(number.format(value)) },
    date: { format: (value: number) => digits(date.format(value)) } };
}
type Settings = { enabled: boolean; locale: Locale; answer: Answer };
const initial: Settings = { enabled: false, locale: "en", answer: "auto" };
const Context = createContext({ settings: initial, save: async (_: Omit<Settings, "enabled">) => {} });

export function LocaleProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState(initial);
  useEffect(() => {
    let active = true;
    void call<Settings>("/settings/language").then((value) => { if (active) setSettings(value); }).catch(() => {});
    return () => { active = false; };
  }, []);
  useEffect(() => {
    document.documentElement.lang = settings.locale;
    return () => { document.documentElement.lang = "en"; };
  }, [settings.locale]);
  return <Context.Provider value={{ settings, save: async (json) => {
    setSettings(await call<Settings>("/settings/language", { method: "PUT", json }));
  } }}>{children}</Context.Provider>;
}

export function useLocale() {
  const context = useContext(Context);
  return { ...context, t: catalog[context.settings.locale], format: formatLocale(context.settings.locale) };
}

export function LanguageSettings() {
  const { settings, save, t } = useLocale();
  const [message, setMessage] = useState("");
  if (!settings.enabled) return null;
  return <section className="model-settings">
    <h2>{t.language}</h2>
    <form key={settings.locale + settings.answer} onSubmit={async (event) => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      setMessage("");
      try { await save({ locale: data.get("locale") as Locale, answer: data.get("answer") as Answer }); setMessage("ok"); }
      catch { setMessage("error"); }
    }}>
      <label>{t.language} <select name="locale" defaultValue={settings.locale}>
        <option value="en">English</option><option value="bn">বাংলা</option>
      </select></label>{" "}
      <label>{t.answerLanguage} <select name="answer" defaultValue={settings.answer}>
        <option value="auto">{t.automatic}</option><option value="en">English</option><option value="bn">বাংলা</option>
      </select></label>{" "}
      <button type="submit" className="btn">{t.save}</button>
    </form>
    {message && <p role="status">{message === "ok" ? t.saved : t.failed}</p>}
  </section>;
}
