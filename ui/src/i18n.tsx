// Idiomas de la UI: los textos están en locales/<idioma>.json; t("clave", { variable }) reemplaza {variable}.
// El idioma sale del que eligió el usuario (se recuerda) o del navegador; si no hay traducción, inglés.
import { createContext, ReactNode, useContext, useState } from "react";
import en from "./locales/en.json";
import es from "./locales/es.json";
import pt from "./locales/pt.json";

const DICTIONARIES: Record<string, Record<string, string>> = { en, es, pt };
export const LANGUAGES = [{ value: "en", label: "English" }, { value: "es", label: "Español" },
                          { value: "pt", label: "Português" }];

type I18n = { lang: string; setLang: (lang: string) => void; t: (key: string, vars?: Record<string, unknown>) => string };
const Context = createContext<I18n>(null!);

function initial(): string {
  const saved = localStorage.getItem("teselia-lang") || navigator.language.slice(0, 2);
  return saved in DICTIONARIES ? saved : "en";
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setState] = useState(initial);
  const setLang = (value: string) => {
    localStorage.setItem("teselia-lang", value);
    setState(value);
  };
  const t = (key: string, vars: Record<string, unknown> = {}) =>
    (DICTIONARIES[lang][key] ?? en[key as keyof typeof en] ?? key)
      .replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? ""));
  return <Context.Provider value={{ lang, setLang, t }}>{children}</Context.Provider>;
}

export const useI18n = () => useContext(Context);
