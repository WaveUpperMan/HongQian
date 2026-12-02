"""Exact Java BigDecimal (MathContext.DECIMAL64) and US DecimalFormat semantics.

Provides both Python host semantics and ArkTS runtime helpers matching JDK 21
under Locale.US (grouping ',', decimal '.', HALF_EVEN rounding). Kept separate
from floating.py so existing ARKTS_DOUBLE tests remain unmodified.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import math
import re
import struct
from .floating import double_string


class JavaBigDecimal:
    """Bounded exact decimal value matching Java BigDecimal.valueOf(double)."""

    __slots__ = ("value",)

    def __init__(self, value: Decimal):
        if not value.is_finite():
            raise ValueError("BigDecimal must be finite")
        self.value = value

    @classmethod
    def from_double(cls, d: float, error_cls=ValueError) -> "JavaBigDecimal":
        val = float(d)
        if not math.isfinite(val):
            raise error_cls("Java NumberFormatException: Infinite or NaN")
        text = double_string(val)
        return cls(Decimal(text))

    def add(self, other: "JavaBigDecimal") -> "JavaBigDecimal":
        return JavaBigDecimal(self.value + other.value)

    def sub(self, other: "JavaBigDecimal") -> "JavaBigDecimal":
        return JavaBigDecimal(self.value - other.value)

    def mul(self, other: "JavaBigDecimal") -> "JavaBigDecimal":
        return JavaBigDecimal(self.value * other.value)

    def div(self, other: "JavaBigDecimal", precision: int = 16, error_cls=ValueError) -> "JavaBigDecimal":
        if other.value == 0:
            raise error_cls("Java ArithmeticException: Division by zero")
        if precision <= 0:
            raise error_cls("Exact unbounded BigDecimal.divide without MathContext is unsupported")
        with localcontext() as ctx:
            ctx.prec = precision
            ctx.rounding = ROUND_HALF_EVEN
            res = self.value / other.value
        return JavaBigDecimal(res)

    def strip_trailing_zeros(self) -> "JavaBigDecimal":
        if self.value == 0:
            return JavaBigDecimal(Decimal(0))
        return JavaBigDecimal(self.value.normalize())

    def to_double(self) -> float:
        return float(str(self.value))


def _insert_grouping(int_digits: str) -> str:
    if len(int_digits) <= 3:
        return int_digits
    parts = []
    while len(int_digits) > 3:
        parts.append(int_digits[-3:])
        int_digits = int_digits[:-3]
    parts.append(int_digits)
    return ",".join(reversed(parts))


def decimal_format_us(value: float, min_fraction_digits: int = 0, max_fraction_digits: int = 3, grouping: bool = True) -> str:
    """Format a double matching JDK 21 DecimalFormat.getInstance(Locale.US)."""
    val = float(value)
    if math.isnan(val):
        return "\ufffd"
    neg = math.copysign(1.0, val) < 0.0
    if math.isinf(val):
        return "-\u221e" if neg else "\u221e"
    exact = Decimal(double_string(abs(val)))
    quant = Decimal(1) if max_fraction_digits == 0 else Decimal(f"1e-{max_fraction_digits}")
    rounded = exact.quantize(quant, rounding=ROUND_HALF_EVEN)
    sign_prefix = "-" if neg else ""
    fixed = format(rounded, "f")
    if "." in fixed:
        int_part, frac_part = fixed.split(".", 1)
    else:
        int_part, frac_part = fixed, ""
    while len(frac_part) > min_fraction_digits and frac_part.endswith("0"):
        frac_part = frac_part[:-1]
    if len(frac_part) < min_fraction_digits:
        frac_part = frac_part + ("0" * (min_fraction_digits - len(frac_part)))
    if grouping:
        int_part = _insert_grouping(int_part)
    return f"{sign_prefix}{int_part}.{frac_part}" if frac_part else f"{sign_prefix}{int_part}"


_DECIMAL_PARSE_GROUPED = re.compile(r"^-?(?:[0-9][0-9,]*(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_DECIMAL_PARSE_PLAIN = re.compile(r"^-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_JAVA_DOUBLE_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")


def decimal_parse_us(text: str, grouping: bool = True, error_cls=ValueError) -> float:
    """Parse a string matching JDK 21 DecimalFormat.getInstance(Locale.US).parse(text).doubleValue()."""
    if not isinstance(text, str) or not text:
        raise error_cls("Java ParseException: Unparseable number")
    pat = _DECIMAL_PARSE_GROUPED if grouping else _DECIMAL_PARSE_PLAIN
    m = pat.match(text)
    if not m:
        raise error_cls("Java ParseException: Unparseable number: " + text)
    raw = m.group(0).replace(",", "")
    if not any(ch.isdigit() for ch in raw):
        raise error_cls("Java ParseException: Unparseable number: " + text)
    try:
        val = float(raw)
    except ValueError as exc:
        raise error_cls("Java ParseException: " + str(exc)) from exc
    return val


def parse_double_general(text: str, error_cls=ValueError) -> float:
    """Parse a string matching JDK 21 Double.valueOf(String) / Double.parseDouble(String) for decimal syntax."""
    if not isinstance(text, str):
        raise error_cls("Java NumberFormatException")
    start = 0
    end = len(text)
    while start < end and ord(text[start]) <= 0x20:
        start += 1
    while end > start and ord(text[end - 1]) <= 0x20:
        end -= 1
    trimmed = text[start:end]
    if not trimmed or not _JAVA_DOUBLE_RE.fullmatch(trimmed):
        raise error_cls("Java NumberFormatException: For input string: " + text)
    return float(trimmed)


def parse_float32(text: str, error_cls=ValueError) -> float:
    """Parse a string matching JDK 21 Float.parseFloat(String) widened to IEEE-754 double."""
    val = parse_double_general(text, error_cls=error_cls)
    try:
        return struct.unpack("!f", struct.pack("!f", val))[0]
    except OverflowError:
        return math.copysign(math.inf, val)


_DECIMAL_PATTERN_RE = re.compile(r"^[#0,]+(?:\.[0#]+)?\Z")


def parse_decimal_format_pattern(pattern: str, error_cls=ValueError) -> tuple[int, int, bool]:
    """Parse a bounded US numeric DecimalFormat pattern into (min_frac, max_frac, grouping)."""
    if not isinstance(pattern, str) or not pattern or not _DECIMAL_PATTERN_RE.fullmatch(pattern):
        raise error_cls("Unsupported DecimalFormat pattern: " + repr(pattern))
    if "." in pattern:
        int_part, frac_part = pattern.split(".", 1)
    else:
        int_part, frac_part = pattern, ""
    if not int_part or "," in frac_part or int_part.startswith(",") or int_part.endswith(",") or ",," in int_part:
        raise error_cls("Unsupported DecimalFormat pattern: " + repr(pattern))
    grouping = "," in int_part
    if grouping:
        groups = int_part.split(",")
        if len(groups[-1]) != 3:
            raise error_cls("Only standard 3-digit grouping DecimalFormat patterns are supported: " + repr(pattern))
    int_digits = int_part.replace(",", "")
    if not any(ch in {"0", "#"} for ch in int_digits):
        raise error_cls("Unsupported DecimalFormat integer pattern: " + repr(pattern))
    # Reject invalid '#0' after '0' in fraction (e.g. '#0') or '0' before '#' in integer (e.g. '0#')
    if "0#" in int_digits or "#0" in frac_part:
        raise error_cls("Invalid DecimalFormat pattern digit ordering: " + repr(pattern))
    min_frac = frac_part.count("0")
    max_frac = len(frac_part)
    if max_frac > 12:
        raise error_cls("DecimalFormat pattern exceeds 12 fraction digits: " + repr(pattern))
    return min_frac, max_frac, grouping


ARKTS_DECIMAL = """class JavaBigDecimal {
  m: bigint;
  s: number;

  constructor(m: bigint, s: number) {
    this.m = m;
    this.s = s;
  }

  static pow10(n: number): bigint {
    let r: bigint = 1n;
    let b: bigint = 10n;
    let e: number = n;
    while (e > 0) {
      if ((e & 1) === 1) { r = r * b; }
      b = b * b;
      e = e >> 1;
    }
    return r;
  }

  static fromDouble(d: number): JavaBigDecimal {
    if (!Number.isFinite(d)) {
      throw new Error('Java NumberFormatException: Infinite or NaN');
    }
    const text: string = JavaDouble.text(d);
    const neg: boolean = text.startsWith('-');
    const body: string = neg ? text.slice(1) : text;
    let mantStr: string = body;
    let expVal: number = 0;
    const eIdx: number = body.indexOf('E');
    if (eIdx >= 0) {
      mantStr = body.slice(0, eIdx);
      expVal = Number.parseInt(body.slice(eIdx + 1), 10);
    }
    let scale: number = -expVal;
    const dotIdx: number = mantStr.indexOf('.');
    let digits: string = mantStr;
    if (dotIdx >= 0) {
      scale += mantStr.length - dotIdx - 1;
      digits = mantStr.slice(0, dotIdx) + mantStr.slice(dotIdx + 1);
    }
    let m: bigint = BigInt(digits);
    if (neg && m !== 0n) { m = -m; }
    return new JavaBigDecimal(m, scale);
  }

  static add(a: JavaBigDecimal, b: JavaBigDecimal): JavaBigDecimal {
    if (a.s === b.s) { return new JavaBigDecimal(a.m + b.m, a.s); }
    if (a.s > b.s) {
      return new JavaBigDecimal(a.m + b.m * JavaBigDecimal.pow10(a.s - b.s), a.s);
    }
    return new JavaBigDecimal(a.m * JavaBigDecimal.pow10(b.s - a.s) + b.m, b.s);
  }

  static sub(a: JavaBigDecimal, b: JavaBigDecimal): JavaBigDecimal {
    return JavaBigDecimal.add(a, new JavaBigDecimal(-b.m, b.s));
  }

  static mul(a: JavaBigDecimal, b: JavaBigDecimal): JavaBigDecimal {
    return new JavaBigDecimal(a.m * b.m, a.s + b.s);
  }

  static div(a: JavaBigDecimal, b: JavaBigDecimal, precision: number): JavaBigDecimal {
    if (b.m === 0n) {
      throw new Error('Java ArithmeticException: Division by zero');
    }
    if (a.m === 0n) {
      return new JavaBigDecimal(0n, 0);
    }
    const neg: boolean = (a.m < 0n) !== (b.m < 0n);
    const num: bigint = a.m < 0n ? -a.m : a.m;
    const den: bigint = b.m < 0n ? -b.m : b.m;
    const low: bigint = JavaBigDecimal.pow10(precision - 1);
    const high: bigint = low * 10n;
    let shift: number = precision - (num.toString().length - den.toString().length);
    const scaleCompare = (sh: number): bigint[] => {
      if (sh >= 0) {
        return [num * JavaBigDecimal.pow10(sh), den];
      }
      return [num, den * JavaBigDecimal.pow10(-sh)];
    };
    let pair: bigint[] = scaleCompare(shift);
    while (pair[0] < low * pair[1]) {
      shift += 1;
      pair = scaleCompare(shift);
    }
    while (pair[0] >= high * pair[1]) {
      shift -= 1;
      pair = scaleCompare(shift);
    }
    let q: bigint = pair[0] / pair[1];
    const r: bigint = pair[0] % pair[1];
    const twiceR: bigint = r * 2n;
    if (twiceR > pair[1] || (twiceR === pair[1] && (q & 1n) === 1n)) {
      q = q + 1n;
    }
    let outScale: number = a.s - b.s + shift;
    if (q >= high) {
      q = q / 10n;
      outScale -= 1;
    }
    return new JavaBigDecimal(neg ? -q : q, outScale);
  }

  static strip(a: JavaBigDecimal): JavaBigDecimal {
    if (a.m === 0n) { return new JavaBigDecimal(0n, 0); }
    let m: bigint = a.m;
    let s: number = a.s;
    while (m % 10n === 0n) {
      m = m / 10n;
      s -= 1;
    }
    return new JavaBigDecimal(m, s);
  }

  static toDouble(a: JavaBigDecimal): number {
    if (a.m === 0n) { return 0.0; }
    const neg: boolean = a.m < 0n;
    const digits: string = (neg ? -a.m : a.m).toString();
    const exp: number = -a.s;
    const raw: string = (neg ? '-' : '') + digits + (exp !== 0 ? ('e' + String(exp)) : '');
    return Number(raw);
  }
}

class JavaDecimalFormat {
  static groupInt(intStr: string): string {
    if (intStr.length <= 3) { return intStr; }
    let out: string = '';
    let i: number = intStr.length;
    while (i > 3) {
      out = ',' + intStr.slice(i - 3, i) + out;
      i -= 3;
    }
    return intStr.slice(0, i) + out;
  }

  static format(value: number, minFrac: number, maxFrac: number, grouping: boolean): string {
    if (Number.isNaN(value)) { return '\uFFFD'; }
    const neg: boolean = value < 0 || (value === 0 && (1 / value) < 0);
    const absVal: number = Math.abs(value);
    if (!Number.isFinite(absVal)) { return neg ? '-\u221E' : '\u221E'; }
    const bd: JavaBigDecimal = JavaBigDecimal.fromDouble(absVal);
    let scaledInt: bigint = 0n;
    if (bd.m !== 0n) {
      const shift: number = maxFrac - bd.s;
      if (shift >= 0) {
        scaledInt = bd.m * JavaBigDecimal.pow10(shift);
      } else {
        const den: bigint = JavaBigDecimal.pow10(-shift);
        scaledInt = bd.m / den;
        const rem: bigint = bd.m % den;
        const twice: bigint = rem * 2n;
        if (twice > den || (twice === den && (scaledInt & 1n) === 1n)) {
          scaledInt = scaledInt + 1n;
        }
      }
    }
    let rawDigits: string = scaledInt.toString();
    while (rawDigits.length <= maxFrac) {
      rawDigits = '0' + rawDigits;
    }
    let intPart: string = maxFrac > 0 ? rawDigits.slice(0, rawDigits.length - maxFrac) : rawDigits;
    let fracPart: string = maxFrac > 0 ? rawDigits.slice(rawDigits.length - maxFrac) : '';
    while (fracPart.length > minFrac && fracPart.endsWith('0')) {
      fracPart = fracPart.slice(0, fracPart.length - 1);
    }
    while (fracPart.length < minFrac) {
      fracPart = fracPart + '0';
    }
    if (grouping) {
      intPart = JavaDecimalFormat.groupInt(intPart);
    }
    const sign: string = neg ? '-' : '';
    return fracPart.length > 0 ? (sign + intPart + '.' + fracPart) : (sign + intPart);
  }

  static parse(text: string, grouping: boolean): number {
    if (text.length === 0) {
      throw new Error('Java ParseException: Unparseable number');
    }
    const re: RegExp = grouping
      ? /^-?(?:[0-9][0-9,]*(?:\\.[0-9]*)?|\\.[0-9]+)(?:[eE][+-]?[0-9]+)?/
      : /^-?(?:[0-9]+(?:\\.[0-9]*)?|\\.[0-9]+)(?:[eE][+-]?[0-9]+)?/;
    const match: RegExpMatchArray | null = text.match(re);
    if (match === null) {
      throw new Error('Java ParseException: Unparseable number');
    }
    const cleaned: string = match[0].replace(/,/g, '');
    if (!/[0-9]/.test(cleaned)) {
      throw new Error('Java ParseException: Unparseable number');
    }
    return Number(cleaned);
  }

  static parseDouble(text: string): number {
    let start: number = 0;
    let end: number = text.length;
    while (start < end && text.charCodeAt(start) <= 0x20) { start += 1; }
    while (end > start && text.charCodeAt(end - 1) <= 0x20) { end -= 1; }
    const trimmed: string = text.slice(start, end);
    if (!/^[+-]?(?:[0-9]+(?:\\.[0-9]*)?|\\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(trimmed)) {
      throw new Error('Java NumberFormatException');
    }
    return Number(trimmed);
  }

  static parseFloat(text: string): number {
    return Math.fround(JavaDecimalFormat.parseDouble(text));
  }
}"""
