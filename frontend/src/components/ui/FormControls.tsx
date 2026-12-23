import {
  forwardRef,
  type InputHTMLAttributes,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react';
import { cn } from '@/lib/format';

interface FieldBaseProps {
  label?: string;
  error?: string;
  hint?: string;
}

const controlBase =
  'w-full rounded-xl border border-[#E6E2EE] bg-white px-3.5 text-sm text-[#161224] placeholder:text-[#847C99] shadow-[0_1px_2px_rgba(22,18,36,0.02)] transition-all duration-150 focus:border-[#6D4AFF] focus:outline-none focus:ring-3 focus:ring-[#F1ECFF] disabled:bg-[#F3F1F7] disabled:text-[#847C99]';

export const Input = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement> & FieldBaseProps
>(({ label, error, hint, className, id, ...props }, ref) => {
  const inputId = id || props.name;
  return (
    <div className="w-full min-w-0">
      {label && (
        <label htmlFor={inputId} className="mb-1.5 block text-xs font-semibold text-[#3C354D]">
          {label}
          {props.required && <span className="ml-0.5 text-[#C93654]">*</span>}
        </label>
      )}
      <input
        ref={ref}
        id={inputId}
        className={cn(
          controlBase,
          'h-10',
          error && 'border-[#E15270] focus:border-[#C93654] focus:ring-[#FFF1F3]',
          className,
        )}
        aria-invalid={Boolean(error)}
        {...props}
      />
      {error ? (
        <p className="mt-1.5 text-xs font-medium text-[#C93654]">{error}</p>
      ) : hint ? (
        <p className="mt-1.5 text-xs text-[#847C99]">{hint}</p>
      ) : null}
    </div>
  );
});
Input.displayName = 'Input';

export const Textarea = forwardRef<
  HTMLTextAreaElement,
  TextareaHTMLAttributes<HTMLTextAreaElement> & FieldBaseProps
>(({ label, error, hint, className, id, rows = 4, ...props }, ref) => {
  const inputId = id || props.name;
  return (
    <div className="w-full min-w-0">
      {label && (
        <label htmlFor={inputId} className="mb-1.5 block text-xs font-semibold text-[#3C354D]">
          {label}
          {props.required && <span className="ml-0.5 text-[#C93654]">*</span>}
        </label>
      )}
      <textarea
        ref={ref}
        id={inputId}
        rows={rows}
        className={cn(
          controlBase,
          'py-2.5',
          error && 'border-[#E15270] focus:border-[#C93654] focus:ring-[#FFF1F3]',
          className,
        )}
        aria-invalid={Boolean(error)}
        {...props}
      />
      {error ? (
        <p className="mt-1.5 text-xs font-medium text-[#C93654]">{error}</p>
      ) : hint ? (
        <p className="mt-1.5 text-xs text-[#847C99]">{hint}</p>
      ) : null}
    </div>
  );
});
Textarea.displayName = 'Textarea';

export const Select = forwardRef<
  HTMLSelectElement,
  SelectHTMLAttributes<HTMLSelectElement> & FieldBaseProps
>(({ label, error, hint, className, id, children, ...props }, ref) => {
  const inputId = id || props.name;
  return (
    <div className="w-full min-w-0">
      {label && (
        <label htmlFor={inputId} className="mb-1.5 block text-xs font-semibold text-[#3C354D]">
          {label}
          {props.required && <span className="ml-0.5 text-[#C93654]">*</span>}
        </label>
      )}
      <select
        ref={ref}
        id={inputId}
        className={cn(
          controlBase,
          'h-10 pr-8',
          error && 'border-[#E15270] focus:border-[#C93654] focus:ring-[#FFF1F3]',
          className,
        )}
        aria-invalid={Boolean(error)}
        {...props}
      >
        {children}
      </select>
      {error ? (
        <p className="mt-1.5 text-xs font-medium text-[#C93654]">{error}</p>
      ) : hint ? (
        <p className="mt-1.5 text-xs text-[#847C99]">{hint}</p>
      ) : null}
    </div>
  );
});
Select.displayName = 'Select';
