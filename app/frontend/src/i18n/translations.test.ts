import { describe, it, expect } from "vitest";
import { LANGUAGES, TRANSLATIONS } from "./translations";
import type { LanguageCode, TranslationKey } from "./translations";

describe("translations", () => {
  // Collect all keys from the English translation as the reference set
  const referenceKeys = Object.keys(TRANSLATIONS.en) as TranslationKey[];

  it("every language in LANGUAGES has a TRANSLATIONS entry", () => {
    for (const lang of LANGUAGES) {
      expect(TRANSLATIONS).toHaveProperty(lang.code);
    }
  });

  it("every language has all translation keys", () => {
    for (const lang of LANGUAGES) {
      const keys = Object.keys(TRANSLATIONS[lang.code]);
      const missing = referenceKeys.filter((k) => !keys.includes(k));
      expect(missing, `${lang.code} is missing keys`).toEqual([]);
    }
  });

  it("no language has extra keys not in the reference set", () => {
    for (const lang of LANGUAGES) {
      const keys = Object.keys(TRANSLATIONS[lang.code]);
      const extra = keys.filter(
        (k) => !referenceKeys.includes(k as TranslationKey),
      );
      expect(extra, `${lang.code} has extra keys`).toEqual([]);
    }
  });

  it("no translation value is empty", () => {
    for (const lang of LANGUAGES) {
      for (const [key, value] of Object.entries(TRANSLATIONS[lang.code])) {
        expect(
          value.trim().length,
          `${lang.code}.${key} is empty`,
        ).toBeGreaterThan(0);
      }
    }
  });

  it("LANGUAGES entries have valid BCP-47 speech locales", () => {
    const bcp47 = /^[a-z]{2}-[A-Z]{2}$/;
    for (const lang of LANGUAGES) {
      expect(lang.speechLocale, `${lang.code} speechLocale`).toMatch(bcp47);
    }
  });

  it("LANGUAGES entries have non-empty ttsVoice", () => {
    for (const lang of LANGUAGES) {
      expect(lang.ttsVoice.length, `${lang.code} ttsVoice`).toBeGreaterThan(0);
    }
  });
});
