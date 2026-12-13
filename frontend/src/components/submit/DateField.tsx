import { useEffect, useRef } from 'react';
import type { Instance } from 'flatpickr/dist/types/instance';
import type { Options } from 'flatpickr/dist/types/options';
import 'flatpickr/dist/flatpickr.min.css';
import { loadDatePicker, whenIdle } from './deferred';

/**
 * Calendar/time picker.
 *
 * Uses Flatpickr for a calendar that opens on click in every browser, but
 * deliberately *without* `altInput`. That option left the source input visible
 * beside a second, unlabelled control, so every field rendered twice and the
 * required attribute lived on the hidden copy. Here the visible text input is
 * owned by Flatpickr and a separate hidden input carries the ISO value the
 * server expects, so there is exactly one control per field.
 */
type SevenDays = [string, string, string, string, string, string, string];
type TwelveMonths = [string, string, string, string, string, string, string, string, string, string, string, string];

const FINNISH_LOCALE = {
  firstDayOfWeek: 1,
  // Flatpickr names its controls in English ("Month", "Year", "Hour"); a Finnish screen
  // reader should hear Finnish.
  monthAriaLabel: 'Kuukausi',
  yearAriaLabel: 'Vuosi',
  hourAriaLabel: 'Tunti',
  minuteAriaLabel: 'Minuutti',
  scrollTitle: 'Vieritä vaihtaaksesi',
  toggleTitle: 'Vaihda',
  weekdays: {
    shorthand: ['Su', 'Ma', 'Ti', 'Ke', 'To', 'Pe', 'La'] as SevenDays,
    longhand: ['Sunnuntai', 'Maanantai', 'Tiistai', 'Keskiviikko', 'Torstai', 'Perjantai', 'Lauantai'] as SevenDays,
  },
  months: {
    shorthand: ['Tam', 'Hel', 'Mar', 'Huht', 'Tou', 'Kes', 'Hele', 'Elo', 'Syys', 'Lok', 'Marr', 'Jou'] as TwelveMonths,
    longhand: [
      'Tammikuu', 'Helmikuu', 'Maaliskuu', 'Huhtikuu', 'Toukokuu', 'Kesäkuu',
      'Heinäkuu', 'Elokuu', 'Syyskuu', 'Lokakuu', 'Marraskuu', 'Joulukuu',
    ] as TwelveMonths,
  },
};

const ENGLISH_LOCALE = { firstDayOfWeek: 1, hourAriaLabel: 'Hour', minuteAriaLabel: 'Minute' };

/** `2026-12-24` -> `24.12.2026` for the visible Finnish field. */
export function isoToDisplay(iso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
  return match ? `${match[3]}.${match[2]}.${match[1]}` : '';
}

/** `24.12.2026` or `24.12.26` -> `2026-12-24`; anything else becomes empty. */
export function displayToIso(display: string): string {
  const match = /^(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})$/.exec(display.trim());
  if (!match) return '';
  const [, day, month, rawYear] = match;
  const year = rawYear.length === 2 ? `20${rawYear}` : rawYear;
  return `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}`;
}

/** True when `iso` (YYYY-MM-DD) is a real calendar day; `2027-02-31` is not. */
function isRealIsoDate(iso: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!match) return false;
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return date.getUTCFullYear() === Number(match[1]) && date.getUTCMonth() === Number(match[2]) - 1
    && date.getUTCDate() === Number(match[3]);
}

/** The day typed in the field, or an invalid `Date` when that day does not exist. */
function typedDay(text: string): Date {
  const iso = displayToIso(text);
  if (!isRealIsoDate(iso)) return new Date(Number.NaN);
  const [year, month, day] = iso.split('-').map(Number);
  return new Date(year, month - 1, day);
}

/** `14:30`, `14.30` or `9:05` -> `14:30` / `09:05`; anything else becomes empty. */
export function displayToTime(display: string): string {
  const match = /^(\d{1,2})[:.](\d{2})$/.exec(display.trim());
  if (!match) return '';
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  return hours > 23 || minutes > 59 ? '' : `${String(hours).padStart(2, '0')}:${match[2]}`;
}

/** What the form should send for the text currently visible in the field. */
export function committedValue(text: string, mode: 'date' | 'time'): string {
  if (mode === 'time') return displayToTime(text);
  const iso = displayToIso(text);
  return isRealIsoDate(iso) ? iso : '';
}

type DateFieldProps = {
  id: string;
  name: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  invalid?: boolean;
  mode?: 'date' | 'time';
  describedBy?: string;
  labelledBy?: string;
  label?: string;
  locale?: string;
  placeholder?: string;
};

export function DateField({
  id, name, value, onChange, required, invalid, mode = 'date', describedBy, labelledBy, label, locale, placeholder,
}: DateFieldProps) {
  const displayRef = useRef<HTMLInputElement>(null);
  const pickerRef = useRef<Instance | null>(null);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  useEffect(() => {
    const input = displayRef.current;
    if (!input) return;
    const config: Partial<Options> = mode === 'date'
      ? {
          dateFormat: 'd.m.Y',
          allowInput: true,
          disableMobile: true,
          locale: locale === 'en' ? ENGLISH_LOCALE : FINNISH_LOCALE,
          ariaDateFormat: locale === 'en' ? 'l, j F Y' : 'l, j. F Y',
          // Flatpickr's own parser rolls an impossible day over (31.02. becomes 3 March) when
          // it rereads typed text, for example on a tap outside the calendar. Read the text the
          // way the form does, so an impossible day is left unsaved instead of becoming another.
          parseDate: (text: string) => typedDay(text),
          onChange: (_dates: Date[], text: string) => onChangeRef.current(committedValue(text ?? '', 'date')),
        }
      : {
          enableTime: true,
          noCalendar: true,
          dateFormat: 'H:i',
          allowInput: true,
          disableMobile: true,
          time_24hr: true,
          locale: locale === 'en' ? ENGLISH_LOCALE : FINNISH_LOCALE,
          onChange: (_dates: Date[], text: string) => onChangeRef.current(committedValue(text ?? '', 'time')),
        };

    // Flatpickr does not call onChange when typed text is committed by tapping
    // away, or when the picker's own hour/minute boxes are edited. Commit
    // whatever the field shows on every one of those paths so the value sent
    // always equals the value on screen.
    const commit = () => onChangeRef.current(committedValue(input.value, mode));
    config.onClose = commit;
    config.onValueUpdate = commit;

    // The month arrows are bare spans; give them a name and a role so they can be found.
    config.onReady = (_dates: Date[], _text: string, instance: Instance) => {
      const name = (element: HTMLElement | undefined, label: string) => {
        if (!element) return;
        element.setAttribute('role', 'button');
        element.setAttribute('tabindex', '0');
        element.setAttribute('aria-label', label);
        element.addEventListener('keydown', (event) => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            element.click();
          }
        });
      };
      name(instance.prevMonthNav, locale === 'en' ? 'Previous month' : 'Edellinen kuukausi');
      name(instance.nextMonthNav, locale === 'en' ? 'Next month' : 'Seuraava kuukausi');
    };

    // Arrow Down in the field opens the calendar and moves focus to a day. From there the
    // arrow keys move between days, Enter picks one and Esc closes it and returns to the field.
    const showCalendar = (instance: Instance, focusDay: boolean) => {
      instance.open();
      if (!focusDay) return;
      const days = instance.daysContainer;
      const target = days?.querySelector<HTMLElement>('.flatpickr-day.selected')
        ?? days?.querySelector<HTMLElement>('.flatpickr-day.today')
        ?? days?.querySelector<HTMLElement>('.flatpickr-day:not(.prevMonthDay):not(.nextMonthDay)');
      target?.focus();
    };
    // Focus or Arrow Down before Flatpickr has loaded: open the calendar once it attaches.
    let pendingOpen: 'open' | 'day' | null = null;
    const openCalendar = (event: KeyboardEvent) => {
      if (mode !== 'date' || event.key !== 'ArrowDown' || event.altKey) return;
      event.preventDefault();
      const instance = pickerRef.current;
      if (instance) showCalendar(instance, true);
      else { pendingOpen = 'day'; attach(); }
    };
    const focused = () => {
      if (pickerRef.current) return;
      pendingOpen ??= 'open';
      attach();
    };
    const unfocused = () => { pendingOpen = null; };

    // The text field and its commit listeners work at once; the calendar attaches when
    // Flatpickr has loaded (idle, or on focus).
    let cancelled = false;
    let picker: Instance | null = null;
    function attach() {
      void loadDatePicker().then(({ default: flatpickr }) => {
        if (cancelled || picker) return;
        picker = flatpickr(input!, config) as unknown as Instance;
        picker.calendarContainer?.classList.add('public-date-calendar', 'submit-date-calendar');
        pickerRef.current = picker;
        const open = pendingOpen;
        pendingOpen = null;
        if (open && document.activeElement === input) showCalendar(picker, open === 'day');
      }).catch((error) => console.error('Could not load the date picker', error));
    }
    input.addEventListener('change', commit);
    input.addEventListener('blur', commit);
    input.addEventListener('keydown', openCalendar);
    input.addEventListener('focus', focused);
    input.addEventListener('blur', unfocused);
    const cancelIdle = whenIdle(attach);
    return () => {
      cancelled = true;
      cancelIdle();
      input.removeEventListener('change', commit);
      input.removeEventListener('blur', commit);
      input.removeEventListener('keydown', openCalendar);
      input.removeEventListener('focus', focused);
      input.removeEventListener('blur', unfocused);
      picker?.destroy();
      pickerRef.current = null;
    };
  }, [mode, locale]);

  // Draft restore and Facebook import set state directly; push it to the widget, or to the
  // field itself while Flatpickr is still loading (it reads the field when it attaches).
  useEffect(() => {
    const next = mode === 'date' ? isoToDisplay(value) : value;
    const picker = pickerRef.current;
    if (!picker) {
      const input = displayRef.current;
      if (input && input.value !== next) input.value = next;
      return;
    }
    if ((picker.input.value ?? '') !== next) picker.setDate(next || '', false);
  }, [value, mode]);

  return (
    <>
      <input
        ref={displayRef}
        type="text"
        id={`${id}-display`}
        className="submit-date-display"
        defaultValue={mode === 'date' ? isoToDisplay(value) : value}
        placeholder={placeholder}
        autoComplete="off"
        required={required}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        aria-labelledby={labelledBy}
        aria-label={labelledBy ? undefined : label}
      />
      <input type="hidden" id={id} name={name} value={value} />
    </>
  );
}
