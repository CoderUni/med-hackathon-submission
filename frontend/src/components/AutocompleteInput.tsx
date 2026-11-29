import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";
import { ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

export type AutocompleteBadgeVariant = "in-house" | "external" | "recommended";

export interface AutocompleteBadge {
  text: string;
  variant: AutocompleteBadgeVariant;
}

export interface AutocompleteOption {
  id: string;
  value: string;
  label: string;
  sublabel?: string;
  badge?: AutocompleteBadge;
  secondaryBadge?: AutocompleteBadge;
}

export interface AutocompleteInputProps {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  onSelect: (option: AutocompleteOption) => void;
  options: AutocompleteOption[];
  placeholder?: string;
  required?: boolean;
  disabled?: boolean;
  emptyMessage?: string;
  className?: string;
  ariaLabel?: string;
  portalContainer?: HTMLElement | null;
}

const BADGE_CLASSES: Record<AutocompleteBadgeVariant, string> = {
  "in-house": "border-sky-200 bg-sky-50 text-sky-700",
  external: "border-amber-200 bg-amber-50 text-amber-800",
  recommended: "border-emerald-200 bg-emerald-50 text-emerald-700",
};

const ESTIMATED_DROPDOWN_HEIGHT = 268;

export function AutocompleteInput({
  id,
  value,
  onChange,
  onSelect,
  options,
  placeholder,
  required,
  disabled,
  emptyMessage,
  className,
  ariaLabel,
  portalContainer,
}: AutocompleteInputProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [highlightIndex, setHighlightIndex] = useState(-1);
  const [openUpward, setOpenUpward] = useState(false);
  const [portalStyle, setPortalStyle] = useState<CSSProperties | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const listboxId = useId();

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Node;
      const insideInput = containerRef.current?.contains(target) ?? false;
      const insideMenu = menuRef.current?.contains(target) ?? false;
      if (!insideInput && !insideMenu) {
        setIsOpen(false);
        setHighlightIndex(-1);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const updateMenuPosition = useCallback(() => {
    const inputEl = containerRef.current;
    if (!inputEl) return;

    const inputRect = inputEl.getBoundingClientRect();
    const spaceBelow = window.innerHeight - inputRect.bottom;
    const spaceAbove = inputRect.top;
    const shouldFlipUp =
      spaceBelow < ESTIMATED_DROPDOWN_HEIGHT && spaceAbove > spaceBelow;
    setOpenUpward(shouldFlipUp);

    if (portalContainer) {
      const hostRect = portalContainer.getBoundingClientRect();
      const left = inputRect.left - hostRect.left;
      const width = inputRect.width;
      if (shouldFlipUp) {
        setPortalStyle({
          position: "absolute",
          left: `${left}px`,
          width: `${width}px`,
          bottom: `${hostRect.bottom - inputRect.top + 4}px`,
        });
      } else {
        setPortalStyle({
          position: "absolute",
          left: `${left}px`,
          width: `${width}px`,
          top: `${inputRect.bottom - hostRect.top + 4}px`,
        });
      }
    } else {
      setPortalStyle(null);
    }
  }, [portalContainer]);

  useLayoutEffect(() => {
    if (!isOpen) return;
    updateMenuPosition();

    const handleReposition = () => updateMenuPosition();
    window.addEventListener("resize", handleReposition);
    window.addEventListener("scroll", handleReposition, true);
    return () => {
      window.removeEventListener("resize", handleReposition);
      window.removeEventListener("scroll", handleReposition, true);
    };
  }, [isOpen, options.length, updateMenuPosition]);

  useEffect(() => {
    if (!isOpen || highlightIndex < 0 || !listRef.current) return;
    const itemEl = listRef.current.children[highlightIndex] as
      | HTMLElement
      | undefined;
    itemEl?.scrollIntoView({ block: "nearest" });
  }, [highlightIndex, isOpen]);

  const effectiveHighlight =
    options.length === 0
      ? -1
      : highlightIndex >= options.length
      ? 0
      : highlightIndex;

  const commitSelection = (option: AutocompleteOption) => {
    onSelect(option);
    setIsOpen(false);
    setHighlightIndex(-1);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!isOpen) {
        setIsOpen(true);
        setHighlightIndex(options.length > 0 ? 0 : -1);
      } else if (options.length > 0) {
        setHighlightIndex((prev) => (prev < 0 ? 0 : (prev + 1) % options.length));
      }
      return;
    }

    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!isOpen) {
        setIsOpen(true);
        setHighlightIndex(options.length > 0 ? options.length - 1 : -1);
      } else if (options.length > 0) {
        setHighlightIndex((prev) =>
          prev <= 0 ? options.length - 1 : prev - 1
        );
      }
      return;
    }

    if (event.key === "Enter") {
      if (isOpen && effectiveHighlight >= 0 && options[effectiveHighlight]) {
        event.preventDefault();
        commitSelection(options[effectiveHighlight]);
      }
      return;
    }

    if (event.key === "Escape") {
      if (isOpen) {
        event.preventDefault();
        setIsOpen(false);
        setHighlightIndex(-1);
      }
      return;
    }

    if (event.key === "Tab") {
      setIsOpen(false);
      setHighlightIndex(-1);
    }
  };

  const showEmpty = isOpen && options.length === 0 && Boolean(emptyMessage);
  const showMenu = isOpen && (options.length > 0 || showEmpty);

  const menuContent = (
    <div
      ref={menuRef}
      style={portalContainer && portalStyle ? portalStyle : undefined}
      className={cn(
        "z-50 overflow-hidden rounded-md border border-slate-200 bg-white shadow-lg",
        portalContainer
          ? "pointer-events-auto"
          : cn(
              "absolute left-0 right-0",
              openUpward ? "bottom-full mb-1" : "top-full mt-1"
            )
      )}
    >
      {options.length > 0 ? (
        <ul
          ref={listRef}
          id={listboxId}
          role="listbox"
          className="max-h-64 overflow-y-auto py-1"
        >
          {options.map((option, index) => {
            const isHighlighted = index === effectiveHighlight;
            return (
              <li
                key={option.id}
                role="option"
                aria-selected={isHighlighted}
                onMouseEnter={() => setHighlightIndex(index)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  commitSelection(option);
                }}
                className={cn(
                  "flex cursor-pointer items-start justify-between gap-2 px-3 py-2 text-left text-sm transition-colors",
                  isHighlighted
                    ? "bg-sky-50 text-slate-950"
                    : "text-slate-800 hover:bg-slate-50"
                )}
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium leading-snug">
                    {option.label}
                  </div>
                  {option.sublabel && (
                    <div className="mt-0.5 truncate text-xs text-slate-500">
                      {option.sublabel}
                    </div>
                  )}
                </div>
                {(option.badge || option.secondaryBadge) && (
                  <div className="flex shrink-0 items-center gap-1 pt-0.5">
                    {option.secondaryBadge && (
                      <span
                        className={cn(
                          "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium leading-none",
                          BADGE_CLASSES[option.secondaryBadge.variant]
                        )}
                      >
                        {option.secondaryBadge.text}
                      </span>
                    )}
                    {option.badge && (
                      <span
                        className={cn(
                          "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium leading-none",
                          BADGE_CLASSES[option.badge.variant]
                        )}
                      >
                        {option.badge.text}
                      </span>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <div className="px-3 py-2.5 text-xs text-slate-500">
          {emptyMessage}
        </div>
      )}
    </div>
  );

  return (
    <div ref={containerRef} className={cn("relative", className)}>
      <input
        id={id}
        type="text"
        role="combobox"
        aria-expanded={showMenu}
        aria-controls={listboxId}
        aria-autocomplete="list"
        aria-label={ariaLabel}
        autoComplete="off"
        required={required}
        disabled={disabled}
        value={value}
        placeholder={placeholder}
        onFocus={() => {
          setIsOpen(true);
          setHighlightIndex(options.length > 0 ? 0 : -1);
        }}
        onClick={() => {
          if (!isOpen) {
            setIsOpen(true);
            setHighlightIndex(options.length > 0 ? 0 : -1);
          }
        }}
        onChange={(e) => {
          onChange(e.target.value);
          setIsOpen(true);
          setHighlightIndex(0);
        }}
        onKeyDown={handleKeyDown}
        className="flex h-9 w-full rounded-md border border-slate-300 bg-white py-1 pl-3 pr-8 text-sm text-slate-900 shadow-sm transition-colors placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 disabled:cursor-not-allowed disabled:opacity-50"
      />
      <ChevronDown
        className={cn(
          "pointer-events-none absolute right-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400 transition-transform",
          showMenu && "rotate-180 text-slate-600"
        )}
      />

      {showMenu &&
        (portalContainer
          ? portalStyle
            ? createPortal(menuContent, portalContainer)
            : null
          : menuContent)}
    </div>
  );
}
