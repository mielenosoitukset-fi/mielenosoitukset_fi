import { createContext, useContext } from 'react';
import type { AppLocale } from './config';

/**
 * The page locale for components that sit under `App` but are not handed the config.
 * Finnish is the source copy; English overrides it; Swedish inherits Finnish.
 */
export const LocaleContext = createContext<AppLocale>('fi');

export const useLocale = (): AppLocale => useContext(LocaleContext);

/** The shape of a Finnish copy object with literal strings widened, so an English object can be typed against it. */
export type Widen<T> = T extends string ? string
  : T extends (...args: infer A) => infer R ? (...args: A) => R
  : T extends readonly (infer U)[] ? readonly Widen<U>[]
  : T extends object ? { readonly [K in keyof T]: Widen<T[K]> }
  : T;

/** English copy when the locale is English; the Finnish source otherwise. */
export function copyFor<T>(locale: AppLocale, fi: T, en: Widen<T>): Widen<T> {
  return locale === 'en' ? en : fi as Widen<T>;
}
